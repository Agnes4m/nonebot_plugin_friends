import json
from pathlib import Path
from typing import List, Optional, Set, Union

from nonebot import get_driver, get_plugin_config
from pydantic import BaseModel, Field

default = get_driver().config.superusers


class ConfigModel(BaseModel):
    """基本配置"""

    bot_nickname: str = "宁宁"
    master_nickname: str = "主人"
    master_id: Union[List[str], Set[str]] = default
    frined_paht: Path = Path("data/friend")
    group_request: bool = True
    friend_allow: Set[int] = Field(default_factory=set)
    friend_block: Set[int] = Field(default_factory=set)
    invite_allow: Set[int] = Field(default_factory=set)
    invite_block: Set[int] = Field(default_factory=set)

    def accepts(self, user: int, group: Optional[int] = None) -> bool:
        if user in self.friend_block or (self.friend_allow and user not in self.friend_allow):
            return False
        return group is None or (group not in self.invite_block and (not self.invite_allow or group in self.invite_allow))


class FriendRequest(BaseModel):
    """添加用户的信息"""

    add_id: int
    add_comment: Optional[str]
    add_flag: str
    add_nickname: str = ""
    add_message_id: List[int] = Field(default_factory=list)


class GroupFriendRequest(BaseModel):
    """群聊申请用户的信息"""

    add_id: int
    add_group: int
    add_comment: Optional[str]
    add_flag: str
    add_nickname: str = ""
    add_message_id: Union[int, List[int]]
    add_groupname: str
    sub_type: str


class FriendRequestEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, FriendRequest):
            return obj.model_dump() if hasattr(obj, "model_dump") else obj.dict()
        return super().default(obj)


class GroupFriendRequestEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, GroupFriendRequest):
            return obj.model_dump() if hasattr(obj, "model_dump") else obj.dict()
        return super().default(obj)


config = get_plugin_config(ConfigModel)
