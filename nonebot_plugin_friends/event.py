import json
import time
from typing import Dict, List, Union

from nonebot.adapters.onebot.v11 import Bot
from nonebot.log import logger

from .config import (
    FriendRequest,
    FriendRequestEncoder,
    GroupFriendRequest,
    GroupFriendRequestEncoder,
    config,
)

friend_file = config.frined_paht.joinpath("friend.json")
group_file = config.frined_paht.joinpath("group.json")


def create_directories():
    """创建目录"""
    friend_file.parent.mkdir(parents=True, exist_ok=True)
    group_file.parent.mkdir(parents=True, exist_ok=True)


create_directories()


async def get_request_data() -> List[FriendRequest]:
    """获取全部好友申请信息"""
    try:
        with friend_file.open(mode="r", encoding="utf-8") as f:
            friend_dict_list: List[dict] = json.load(f)
            return [FriendRequest(**friend_dict) for friend_dict in friend_dict_list]
    except (FileNotFoundError, json.JSONDecodeError):
        return []


async def save_request_data(friend_requests: List[FriendRequest]) -> None:
    """保存好友申请信息"""
    with friend_file.open(mode="w", encoding="utf-8") as f:
        friend_dict_list = [
            fr.model_dump() if hasattr(fr, "model_dump") else fr.dict()
            for fr in friend_requests
        ]
        json.dump(
            friend_dict_list,
            f,
            cls=FriendRequestEncoder,
            ensure_ascii=False,
            indent=4,
        )


def record(kind, user, group=0):
    path = friend_file.with_name("history.json")
    try:
        rows = json.loads(path.read_text("utf8")) if path.exists() else []
        rows.append(f"{time.strftime('%m-%d %H:%M')} {kind} {user}" + (f" 群 {group}" if group else ""))
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows[-100:],ensure_ascii=False),"utf8")
        tmp.replace(path)
    except (OSError, ValueError, AttributeError):
        logger.warning("保存审批记录失败")


def history():
    path = friend_file.with_name("history.json")
    return json.loads(path.read_text("utf8"))[-10:] if path.exists() else []


async def save_msg(msg: FriendRequest) -> None:
    """好友事件添加保存"""
    friend_requests = await get_request_data()
    logger.info("添加到待处理名单中")
    friend_requests = [fr for fr in friend_requests if fr.add_id != msg.add_id] + [msg]
    await save_request_data(friend_requests)
    record("好友申请",msg.add_id)


async def pass_request(add_id: Union[int, str, None], bot: Bot) -> str:
    """同意好友事件
    - str: qq号
    - int: 信息号
    - None: 无"""
    friend_requests = await get_request_data()

    if not friend_requests:
        return "暂时没有申请"

    if add_id is None:
        logger.info("开始同意最近一次好友请求")
        add_id = str(friend_requests[-1].add_id)

    logger.info("同意指定好友事件")
    return await pass_one(friend_requests, add_id, bot)


async def pass_one(
    friend_requests: List[FriendRequest],
    add_id: Union[int, str],
    bot: Bot,
) -> str:
    """同意好友操作"""
    for one_request in friend_requests:
        if (isinstance(add_id, int) and add_id in one_request.add_message_id) or (
            isinstance(add_id, str) and add_id == str(one_request.add_id)
        ):
            if not config.accepts(one_request.add_id):
                return "当前名单不允许通过"
            await approve_request(bot, one_request)
            record("已通过好友",one_request.add_id)
            current = await get_request_data()
            await save_request_data([item for item in current if item != one_request])
            return f"已经同意{one_request.add_nickname}({one_request.add_id})的好友申请"

    return "没有找到可以同意的申请"


async def approve_request(bot: Bot, request: FriendRequest) -> None:
    """同意好友请求的具体操作"""
    await bot.set_friend_add_request(
        flag=request.add_flag,
        approve=True,
        remark="",
    )


async def get_group_request_data():
    """获取全部群聊申请信息"""
    try:
        with group_file.open(mode="r", encoding="utf-8") as f:
            data: Dict[str, List[Dict[str, Union[str, int]]]] = json.load(f)
            friend_requests: Dict[str, List[GroupFriendRequest]] = {
                key: [GroupFriendRequest(**item) for item in value]  # type: ignore
                for key, value in data.items()
            }
    except (FileNotFoundError, json.decoder.JSONDecodeError):
        friend_requests = {}
    return friend_requests


async def save_group_request_data(friend_requests: Dict[str, List[GroupFriendRequest]]):
    _request = await get_group_request_data()
    _request.update(friend_requests)
    """保存群聊申请信息"""
    with group_file.open(mode="w", encoding="utf-8") as f:
        json.dump(
            _request,
            f,
            cls=GroupFriendRequestEncoder,
            ensure_ascii=False,
            indent=4,
        )


async def save_group_msg(msg: GroupFriendRequest, group_id: str) -> None:
    """群聊事件添加"""
    friend_requests = await get_group_request_data()
    logger.info("添加到待处理名单中")
    friend_requests.setdefault(group_id, [])

    friend_requests[group_id] = [
        fr
        for fr in friend_requests[group_id]
        if fr.sub_type != msg.sub_type
        or (msg.sub_type == "add" and fr.add_id != msg.add_id)
    ] + [msg]
    await save_group_request_data(friend_requests)
    record("群邀请" if msg.sub_type=="invite" else "入群申请",msg.add_id,msg.add_group)


async def pass_group_request(
    add_id: Union[int, str, None],
    group_id: str,
    bot: Bot,
) -> str:
    """同意群聊事件
    - str: qq号
    - int: 信息号
    - None: 无"""
    friend_requests = await get_group_request_data()

    pending = [r for r in friend_requests.get(group_id, []) if r.sub_type == "add"]
    if not pending:
        return "暂时没有申请"
    if add_id is None:
        add_id = str(pending[-1].add_id)
    for req in pending:
        if add_id == req.add_message_id or add_id == str(req.add_id):
            return await approve_group(req, bot)
    return "没有找到可以同意的申请"


async def approve_group(req: GroupFriendRequest, bot: Bot, *, approve=True) -> str:
    if approve and req.sub_type=="invite" and not config.accepts(req.add_id,req.add_group):
        return "当前名单不允许通过"
    await bot.set_group_add_request(
        flag=req.add_flag, approve=approve, sub_type=req.sub_type
    )
    record(("已通过" if approve else "已拒绝")+("群邀请" if req.sub_type=="invite" else "入群申请"),req.add_id,req.add_group)
    key = str(req.add_group)
    current = await get_group_request_data()
    await save_group_request_data({key: [r for r in current.get(key, []) if r != req]})
    if req.sub_type == "invite":
        return f"已同意加入群 {req.add_group}" if approve else f"已拒绝群 {req.add_group} 的邀请"
    return f"已同意 {req.add_id} 的入群申请"


async def pass_invite(
    bot: Bot, *, group_id: str = "", reply_id: Union[int, None] = None, approve: bool = True
) -> Union[str, None]:
    groups = await get_group_request_data()
    for key, requests in groups.items():
        for req in requests:
            if req.sub_type != "invite":
                continue
            ids = req.add_message_id
            if (group_id and group_id == key) or (
                reply_id is not None and isinstance(ids, list) and reply_id in ids
            ):
                return await approve_group(req, bot, approve=approve)
    return None
