from unittest.mock import AsyncMock, Mock
from types import SimpleNamespace

import nonebot
import pytest
from nonebot.adapters.onebot.v11 import (
    GroupRequestEvent,
    FriendRequestEvent,
    PrivateMessageEvent,
    Message,
)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    try:
        nonebot.get_driver()
    except ValueError:
        nonebot.init(frined_paht=tmp_path)
    from nonebot_plugin_friends import event, matcher

    monkeypatch.setattr(event, "friend_file", tmp_path / "friend.json")
    monkeypatch.setattr(event, "group_file", tmp_path / "group.json")
    monkeypatch.setattr(event.config, "master_id", ["10", "11"])
    bot = AsyncMock()
    bot.send_private_msg.side_effect = [{"message_id": n} for n in range(100, 110)]
    bot.send_group_msg.return_value = {"message_id": 20}
    return event, matcher, bot


def request(kind):
    return GroupRequestEvent(
        time=1,
        self_id=2,
        post_type="request",
        request_type="group",
        sub_type=kind,
        group_id=30,
        user_id=40,
        comment="hello",
        flag=kind,
    )


def private(uid):
    return PrivateMessageEvent(
        time=1,
        self_id=2,
        post_type="message",
        message_type="private",
        sub_type="friend",
        user_id=uid,
        message_id=7,
        font=0,
        message=Message("/pass"),
        original_message=Message("/pass"),
        raw_message="/pass",
        sender={"user_id": uid},
    )


@pytest.mark.asyncio
async def test_invite_and_add(lab):
    data, m, bot = lab
    await m.handle_group(bot, request("invite"))
    bot.send_group_msg.assert_not_called()
    bot.get_group_info.assert_not_called()
    assert {c.kwargs["user_id"] for c in bot.send_private_msg.await_args_list} == {
        10,
        11,
    }
    await m.handle_group(bot, request("add"))
    assert bot.send_group_msg.await_args.kwargs["group_id"] == 30
    assert await data.pass_invite(bot, reply_id=101)
    bot.set_group_add_request.assert_awaited_once_with(
        flag="invite", approve=True, sub_type="invite"
    )
    assert await data.pass_invite(bot, group_id="30") is None
    await data.pass_group_request("40", "30", bot)
    bot.set_group_add_request.assert_awaited_with(
        flag="add", approve=True, sub_type="add"
    )
    assert (await data.get_group_request_data())["30"] == []


@pytest.mark.asyncio
async def test_old_data_and_reply(lab):
    data, m, bot = lab
    data.friend_file.write_text('[{"add_id":77,"add_comment":"","add_flag":"old"}]')
    for uid in (50, 60):
        await m.handle_friend(
            bot,
            FriendRequestEvent(
                time=1,
                self_id=2,
                post_type="request",
                request_type="friend",
                user_id=uid,
                comment="",
                flag=str(uid),
            ),
        )
    msg = private(10)
    msg.reply = SimpleNamespace(message_id=100)
    handler = Mock(send=AsyncMock())
    await m.handle_approval(bot, msg, handler, Message())
    bot.set_friend_add_request.assert_awaited_once_with(
        flag="50", approve=True, remark=""
    )
    await data.pass_request(None, bot)
    assert bot.set_friend_add_request.await_args.kwargs["flag"] == "60"
    await data.pass_request("77", bot)
    assert bot.set_friend_add_request.await_args.kwargs["flag"] == "old"
    assert await data.get_request_data() == []


@pytest.mark.asyncio
async def test_permission_and_retry(lab):
    data, m, bot = lab
    assert await m.agree_qq_add.permission(bot, private(10))
    assert not await m.agree_qq_add.permission(bot, private(99))
    await m.handle_group(bot, request("invite"))
    bot.set_group_add_request.side_effect = RuntimeError
    with pytest.raises(RuntimeError):
        await data.pass_invite(bot, group_id="30")
    bot.set_group_add_request.side_effect = None
    await m.handle_approval(
        bot, private(10), Mock(send=AsyncMock()), Message("邀请 30")
    )
    assert bot.set_group_add_request.await_count == 2
    assert not (await data.get_group_request_data())["30"]


@pytest.mark.asyncio
async def test_group_roles_and_isolation(lab):
    from nonebot.adapters.onebot.v11 import GroupMessageEvent

    data, m, bot = lab
    await m.handle_group(bot, request("invite"))
    await m.handle_group(bot, request("add"))
    for role in ("member", "admin", "owner"):
        event = GroupMessageEvent(
            time=1,
            self_id=2,
            post_type="message",
            message_type="group",
            sub_type="normal",
            group_id=30,
            user_id=90,
            message_id=8,
            font=0,
            message=Message("/pass 40"),
            original_message=Message("/pass 40"),
            raw_message="/pass 40",
            sender={"user_id": 90, "role": role},
        )
        assert bool(await m.agree_qq_add.permission(bot, event)) == (role != "member")
    await m.handle_approval(bot, event, Mock(send=AsyncMock()), Message("40"))
    bot.set_group_add_request.assert_awaited_once_with(
        flag="add", approve=True, sub_type="add"
    )
    assert (await data.get_group_request_data())["30"][0].sub_type == "invite"


@pytest.mark.asyncio
async def test_policy_and_decline(lab,monkeypatch):
    event,m,bot=lab
    monkeypatch.setattr(event.config,"invite_block",{30})
    await m.handle_group(bot,request("invite"))
    assert not await event.get_group_request_data()
    monkeypatch.setattr(event.config,"invite_block",set())
    await m.handle_group(bot,request("invite"))
    await event.pass_invite(bot,group_id="30",approve=False)
    bot.set_group_add_request.assert_awaited_once_with(flag="invite",approve=False,sub_type="invite")
    assert "已拒绝" in event.history()[-1]
    assert await event.pass_invite(bot,group_id="30") is None
