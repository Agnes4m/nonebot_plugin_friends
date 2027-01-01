import asyncio
import time

from nonebot.adapters.onebot.v11 import (
    GROUP_ADMIN,
    GROUP_OWNER,
    Bot,
    FriendRequestEvent,
    GroupMessageEvent,
    GroupRequestEvent,
    Message,
    MessageEvent,
    MessageSegment,
    PrivateMessageEvent,
)
from nonebot.exception import ActionFailed
from nonebot.log import logger
from nonebot.matcher import Matcher
from nonebot.params import CommandArg
from nonebot.permission import SUPERUSER, Permission
from nonebot.plugin import on_command, on_request

from .config import FriendRequest, GroupFriendRequest, config
from .event import (
    get_group_request_data,
    get_request_data,
    history,
    pass_group_request,
    pass_invite,
    pass_request,
    save_group_msg,
    save_msg,
)
from .utils import add_friend, add_group_friend

friend_add = on_request(add_friend, priority=1)
group_friend_add = on_request(add_group_friend, priority=1)


async def notify(bot: Bot, text: str) -> list[int]:
    ids = []
    for master in set(config.master_id):
        uid = master.removeprefix("onebot:")
        if not uid.isdecimal():
            continue
        try:
            result = await bot.send_private_msg(
                user_id=int(uid), message=MessageSegment.text(text)
            )
            ids.append(result["message_id"])
        except ActionFailed:
            logger.warning(f"无法私聊通知管理员 {uid}")
    if not ids:
        logger.warning("未能通知管理员，请检查 master_id 和私聊权限")
    return ids


@friend_add.handle()
async def handle_friend(bot: Bot, event: FriendRequestEvent):
    if not config.accepts(event.user_id):
        return
    when = time.strftime("%Y年%m月%d日 %H:%M:%S", time.localtime(event.time))
    ids = await notify(
        bot,
        f"QQ：{event.user_id} 请求添加{config.bot_nickname}为好友！\n请求添加时间：{when}\n验证信息：{event.comment}",
    )
    await save_msg(
        FriendRequest(
            add_id=event.user_id,
            add_comment=event.comment,
            add_flag=event.flag,
            add_message_id=ids,
        )
    )


@group_friend_add.handle()
async def handle_group(bot: Bot, event: GroupRequestEvent):
    when = time.strftime("%Y年%m月%d日 %H:%M:%S", time.localtime(event.time))
    if event.sub_type == "invite" and not config.accepts(event.user_id,event.group_id):
        return
    info = f"时间：{when}\n验证信息：{event.comment}"
    if event.sub_type == "invite":
        # 机器人尚未入群，不能依赖群资料查询或群内发送。
        ids = await notify(
            bot,
            f"QQ：{event.user_id} 邀请机器人加入群 {event.group_id}\n{info}\n回复本消息同意，或使用 同意 邀请 {event.group_id}",
        )
    else:
        result = await bot.send_group_msg(
            group_id=event.group_id,
            message=MessageSegment.text(f"QQ：{event.user_id} 申请加入本群！\n{info}"),
        )
        ids = result["message_id"]
    await save_group_msg(
        GroupFriendRequest(
            add_id=event.user_id,
            add_group=event.group_id,
            add_comment=event.comment,
            add_flag=event.flag,
            add_message_id=ids,
            add_groupname=str(event.group_id),
            sub_type=event.sub_type,
        ),
        str(event.group_id),
    )


async def is_master(event: MessageEvent) -> bool:
    return (
        str(event.user_id) in config.master_id
        or f"onebot:{event.user_id}" in config.master_id
    )


agree_qq_add = on_command(
    "pass",
    aliases={"允许", "通过", "同意"},
    permission=SUPERUSER | Permission(is_master) | GROUP_ADMIN | GROUP_OWNER,
    priority=2,
)


# 多位管理员可能同时回复同一条通知，查询和审批必须串行。
_approval_lock = asyncio.Lock()


@agree_qq_add.handle()
async def handle_approval(
    bot: Bot, event: MessageEvent, matcher: Matcher, arg: Message = CommandArg()
):
    text = arg.extract_plain_text().strip()
    reply = event.reply.message_id if event.reply else None
    async with _approval_lock:
        if isinstance(event, PrivateMessageEvent):
            if reply is not None:
                result = await pass_invite(bot, reply_id=reply)
                if result is None:
                    result = await pass_request(reply, bot)
            elif text.startswith("邀请") and text[2:].strip().isdecimal():
                result = (
                    await pass_invite(bot, group_id=text[2:].strip())
                    or "没有找到对应的群邀请"
                )
            elif not arg or text.isdecimal():
                result = await pass_request(text or None, bot)
            else:
                return
        elif isinstance(event, GroupMessageEvent) and (
            reply is not None or text.isdecimal()
        ):
            result = await pass_group_request(
                reply if reply is not None else text, str(event.group_id), bot
            )
        else:
            return
    matcher.stop_propagation()
    await matcher.send(MessageSegment.text(result))


manage = on_command("申请管理", permission=SUPERUSER | Permission(is_master), priority=2)


@manage.handle()
async def manage_requests(bot: Bot, event: PrivateMessageEvent, matcher: Matcher, arg: Message = CommandArg()):
    text = arg.extract_plain_text().strip()
    async with _approval_lock:
        if text == "记录":
            result = "\n".join(history()) or "暂无处理记录"
        elif text.startswith("拒绝邀请") and text[4:].strip().isdecimal():
            result = await pass_invite(bot, group_id=text[4:].strip(), approve=False) or "没有找到对应的群邀请"
        elif not text:
            friends = await get_request_data()
            groups = await get_group_request_data()
            lines = [f"好友 {r.add_id}" for r in friends]
            lines.extend(f"群邀请 {r.add_group} · 来自 {r.add_id}" for rows in groups.values() for r in rows if r.sub_type == "invite")
            result = "\n".join(lines[-30:]) or "没有待处理的好友申请或群邀请"
        else:
            result = "申请管理 [记录 / 拒绝邀请 群号]"
    await matcher.send(MessageSegment.text(result))
