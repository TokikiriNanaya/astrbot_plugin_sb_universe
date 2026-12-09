"""300英雄宅基地 - 异步 API 层（完整版）

移植自 sb-universe 项目（原实现基于 requests 同步请求），改为 aiohttp 异步实现。
覆盖签到、发帖、浏览、点赞、收藏、评论、关注、购买、共鸣引擎、分享、战绩查询与领奖。

接口与参数均来自前端源码逆向与实测抓包。注意前端枚举名与服务器实际用途不符，
此处按**实际用途**命名常量（详见 sb-universe 项目的 msgid.py 注释）。

依赖：aiohttp（AstrBot 已内置）
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any, Optional

import aiohttp

# ==================== 接口常量 ====================
# 账号 / 任务
MSGID_ACCOUNT_LOGIN = 1004        # 验证 Token / 登录
MSGID_GET_ROLE_INFO = 1009        # 查询战绩（AccountID/Guid/RoleName/RoleID）
MSGID_GET_USER_INFO = 1011        # 查询历史战绩（RoleID/MatchType/SearchIndex）
MSGID_GET_TASK_LIST = 1072        # 获取任务列表（task_config / task_info / daily_sign）
MSGID_SIGN_IN = 1073              # 签到（原枚举 RECEIVE_TASK_REWARD，仅需 unique_id）
MSGID_CLAIM_REWARD = 1074         # 领取任务奖励（原枚举 GET_BAG_LIST，逗号分隔批量）
MSGID_TASK_ACTION = 1116          # 任务动作（action: resonance_game / record_share）

# 帖子
MSGID_UPLOAD_IMAGE = 1016         # 上传图片（unique_id + img_key + img_type + img_bas64）
MSGID_PUBLISH_POST = 1017         # 发帖 / 转发（from_post）
MSGID_LIKE_POST = 1018            # 点赞（like_type: 1=赞 2=取消）
MSGID_COLLECT_POST = 1023         # 收藏（collect_type: 1=收藏 2=取消）
MSGID_COMMENT_POST = 1028         # 评论（原枚举 GET_PERSONAL_POSTS）
MSGID_GET_FANS_LIST = 1027        # 我的发布列表（参数 unique_id + other_unique_id + pages）
MSGID_GET_POST_LIST = 1033        # 社区帖子列表（作者 = 帖子的 unique_id 字段）
MSGID_VIEW_POST = 1056            # 浏览帖子（post_id）
MSGID_DELETE_POST = 1085          # 删除（type=1 删帖 / 2、3 删回复）

# 社交 / 商城
MSGID_FOLLOW = 1029               # 关注/取关（follow_id + follow_type 1/2）
MSGID_BUY_ITEM = 1068             # 购买道具（shop_item_id=26, address_id=0）

DEFAULT_API_BASE_URL = "https://300zjd.tygms.cn/"

# 写操作：请求超时后不重试，避免重复执行
_WRITE_MSGIDS = {
    MSGID_UPLOAD_IMAGE, MSGID_PUBLISH_POST, MSGID_LIKE_POST, MSGID_COLLECT_POST,
    MSGID_COMMENT_POST, MSGID_FOLLOW, MSGID_BUY_ITEM, MSGID_SIGN_IN,
    MSGID_CLAIM_REWARD, MSGID_DELETE_POST, MSGID_TASK_ACTION,
}

# 请求头：与原项目保持一致，伪装成游戏内嵌浏览器
HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Cache-Control": "no-cache",
    "Content-Type": "application/json",
    "Origin": "https://300universe.tygms.com",
    "Pragma": "no-cache",
    "Referer": "https://300universe.tygms.com/",
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/134.0.0.0 Mobile Safari/537.36"
    ),
}

# 任务动作标识（实测确认）
RESONANCE_ACTION = "resonance_game"
SHARE_ACTION_RECORD = "record_share"

# 图文帖任务用内置图片：程序生成的 256x256 蓝色渐变 PNG（无外部依赖、无隐私内容）
TASK_POST_IMAGE_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAQAAAAEACAIAAADTED8xAAAFBklEQVR42u3TB5sIBByA8f9nEGVTtsO5w9mbs/c88+x59t6cvQkl"
    "QqSUCCWFKCkRIkV9m/7f432f5/cVfjHw8H8SVgw49K+ElQHeSFgx4OAbCSsDvJawov/B1xJW9D/wj4RlAMED7P9bwsoArySs6Lf/"
    "lYQV/fb9JWEZQPAAe19KWFG696WElQFeSFhRuueFhJUB/pSwonT3cwkr+u5+LmFlgGcSVvTd9UzCygBPJazos/OphJUB/pCwMsAT"
    "CSv67HgiYWWAxxJW9N7+WMLKAL9LWAYQPEDlIwkrelU+krCi17bfJKwM8KuEZQDBA2x9KGFFz60PJazoueUXCcsAogd4IGFFj80P"
    "JKwM8LOEFT02/SRhGUD0APclrOi+8b6ElQHuSVjRfcM9CSsD/ChhZYC7ElZ0W39XwsoAdySs6LbujoSVAW5LWNF13W0JK7qu/UHC"
    "MoDgAdZ8L2FlgFsSVnRZc0vCii6rv5OwDCB4gFU3JazovOqmhJUBvpWwovPKbyQsAwgeYMUNCSs6rbghYWWA6xJWdFp+XcLKANck"
    "rOi47JqElQG+lrAywFUJKzouvSphZYArElZ0WHJFwsoAX0lYBhA8wOLLEla0X3xZwor2i76UsDLAFxKWAQQPUHFJwoqSiksSVpQs"
    "/FzCMoDoAT6TsKJkwUUJK9otuChhRbv5n0pYBhA9wAUJK9rOuyBhZYDzEla0nXtewsoAn0hYGeCchBVt5pyTsDLAWQkr2sw+K2Fl"
    "gDMSVhTPPiNhRfGsjyWsDHBaworimaclrAxwSsKKopmnJKwomvGRhGUAwQNMPylhRevpJyWsDPChhBWtp30gYRlA8ADlJySsKCw/"
    "IWFlgOMSVhROPS5hZYBjEla0mnJMwsoA70tYGeCohBWtJh+VsDLAEQkrWk46ImFlgMMSlgEEDzDxkISVAQ5KWNFiwkEJKwMckLAM"
    "IHiAsv0SVhSU7ZewomD8PgnLAKIH2CthRcG4PRJWNB+3R8KK5mN3S1gGED3ALgkrmo3ZJWFlgJ0SVjQbvVPCygA7JKwMsF3Ciqaj"
    "tktYGaBSwoqmIyslrAywTcKKJiO3SVgZZMRWCSsDbJGwosnwLRJWBtgsYUXj4ZslrGg8bJOEZQDBAwzdKGFFo6EbJawMsEHCikZD"
    "1ktYBhA8wOB1ElY0HLxOwsoAayWsaDhorYSVAdZIWNFw4GoJKxoMXC1hZYBVElY0GLBKwsoAKyWseK//SgkrA6yQsAwgeIB+yyWs"
    "DLBMwop3S5dJWBlgqYRlAMED9F0iYUX9vkskrKjfZ7GEZQDRAyySsKJ+7woJK+r1rpCwol6vhRKWAUQPsEDCiro9F0hYGWC+hBV1"
    "e8yTsAwgeoC5ElbU6T5XwsoAcySsqNNtjoSVAWZLWFG722wJK2p3nSVhZYCZElbU7jJTwsoAMySsqNVlhoQVtTpPl7AMIHiATtMk"
    "rAxQLmFFzU7lElbU7DhVwjKA4AE6TJGwokaHKRJWBpgsYUWN9pMlrAwwScKKGiUTJayoXjJRwsoAEySsqN5ugoSVAcokrHinbZmE"
    "lQHGS1gGEDxAm3ESVgYYK2HF28VjJawMMEbCMoDgAYpGS1hRrWi0hBXVWo+SsDLASAnLAIIHKBwhYUXVwhESVlRtNVzCMoDoAYZJ"
    "WPFWy2ESVgYYKmHFWy2GSFgGED3AYAkrqhQMlrAywCAJK6o0HyRhZYCBEpYBhPY/FSAslgiJ1T8AAAAASUVORK5CYII="
)
TASK_POST_IMAGE_TYPE = "png"

logger = logging.getLogger("astrbot")


# ==================== 异常 ====================
class SBError(Exception):
    """插件业务异常基类"""


class TokenInvalidError(SBError):
    """Token 无效或已过期"""


class NetworkError(SBError):
    """网络异常（连接失败/超时）"""


# ==================== 工具 ====================
def _parse_msg(msg: Any) -> Any:
    """解析响应中的 MSG 字段，兼容 dict 与 JSON 字符串两种格式"""
    if isinstance(msg, str):
        try:
            return json.loads(msg)
        except (json.JSONDecodeError, TypeError):
            return None
    return msg


def _extract_items(response: Any) -> list[dict]:
    """提取列表类接口条目，兼容三种格式：
    1. 数组 [ {...} ]
    2. 对象映射 {"1": {...}}
    3. 带 RES 包装的 {"RES":0, "1": {...}}（跳过 RES/ERR/MSG）
    """
    if isinstance(response, list):
        return [v for v in response if isinstance(v, dict)]
    if isinstance(response, dict):
        return [
            v for k, v in response.items()
            if k not in ("RES", "ERR", "MSG") and isinstance(v, dict)
        ]
    return []


def _merge_task_ids(task_ids) -> str:
    return ",".join(str(t) for t in task_ids if str(t).strip())


# ==================== HTTP 客户端 ====================
class SBClient:
    """300英雄宅基地 API 客户端（异步）

    用法：
        async with SBClient(...) as client:
            profile = await fetch_profile(client, token)
    """

    def __init__(
        self,
        base_url: str = DEFAULT_API_BASE_URL,
        timeout: float = 30,
        max_retries: int = 3,
        retry_delay: float = 5,
    ):
        self.base_url = (base_url or DEFAULT_API_BASE_URL).strip()
        self.timeout = max(5, int(timeout))
        self.max_retries = max(1, int(max_retries))
        self.retry_delay = max(0, float(retry_delay))
        self._session: Optional[aiohttp.ClientSession] = None

    async def __aenter__(self) -> "SBClient":
        return self

    async def __aexit__(self, *_) -> None:
        await self.close()

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout)
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    @staticmethod
    def _payload(msgid: int, data: dict, token: str) -> dict:
        payload = dict(data)
        payload["token"] = token
        payload["msgid"] = msgid
        return payload

    async def request(self, msgid: int, data: dict, token: str) -> dict:
        """发送接口请求

        Raises:
            NetworkError: 网络异常 / 重试耗尽
            SBError: 响应格式异常
        """
        payload = self._payload(msgid, data, token)
        last_error: Optional[Exception] = None

        for attempt in range(1, self.max_retries + 1):
            try:
                session = await self._get_session()
                async with session.post(self.base_url, json=payload, headers=HEADERS) as resp:
                    if resp.status != 200:
                        raise NetworkError(f"HTTP {resp.status}")
                    return await resp.json(content_type=None)

            except asyncio.TimeoutError as e:
                last_error = NetworkError("请求超时")
                if msgid in _WRITE_MSGIDS:
                    # 请求可能已被服务器执行，重试有重复风险
                    raise NetworkError("请求超时（写操作不重试）") from e
                if attempt < self.max_retries:
                    logger.warning(f"[SB] 请求超时，{self.retry_delay}s 后重试 ({attempt}/{self.max_retries})")
                    await asyncio.sleep(self.retry_delay)

            except aiohttp.ClientError as e:
                last_error = NetworkError(f"网络错误：{e}")
                if attempt < self.max_retries:
                    logger.warning(f"[SB] 网络异常，{self.retry_delay}s 后重试 ({attempt}/{self.max_retries}): {e}")
                    await asyncio.sleep(self.retry_delay)

            except (ValueError, json.JSONDecodeError) as e:
                raise SBError(f"响应解析失败：{e}") from e

        raise last_error if isinstance(last_error, SBError) else NetworkError("请求失败")

    async def send_no_wait(self, msgid: int, data: dict, token: str, timeout: float = 5.0) -> None:
        """发出请求但不等待结果（删除等清理操作），异常忽略不重试"""
        try:
            session = await self._get_session()
            async with session.post(
                self.base_url,
                json=self._payload(msgid, data, token),
                headers=HEADERS,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                await resp.read()
        except Exception as e:
            logger.debug(f"[SB] send_no_wait 忽略异常 (msgid={msgid}): {e}")


# ==================== 账号 ====================
async def fetch_profile(client: SBClient, token: str) -> dict:
    """验证 token 并获取角色信息

    Returns:
        {"unique_id", "role_name", "role_id", "account_id", "guid"}

    Raises:
        TokenInvalidError: token 无效/过期
        NetworkError: 网络异常
    """
    response = await client.request(MSGID_ACCOUNT_LOGIN, {}, token)

    if not response.get("MSG"):
        raise TokenInvalidError("Token 无效或已过期")

    msg = _parse_msg(response.get("MSG"))
    if not isinstance(msg, dict) or not msg.get("UniqueId"):
        raise TokenInvalidError("Token 校验失败（返回数据异常）")

    return {
        "unique_id": str(msg["UniqueId"]),
        "role_name": str(msg.get("JumpwRoleName") or "未知角色"),
        "role_id": str(msg.get("JumpwRoleId") or ""),
        "account_id": str(msg.get("JumpwUID") or ""),
        "guid": str(msg.get("JumpwGuid") or ""),
    }


async def sign_in(client: SBClient, token: str, unique_id: str) -> bool:
    """签到（领取签到礼包）"""
    response = await client.request(MSGID_SIGN_IN, {"unique_id": unique_id}, token)
    return response.get("RES") == 0


async def play_resonance_game(client: SBClient, token: str) -> bool:
    """游玩共鸣引擎（任务动作上报）"""
    response = await client.request(MSGID_TASK_ACTION, {"action": RESONANCE_ACTION}, token)
    return response.get("RES") == 0


async def share_action(client: SBClient, token: str, action: str) -> bool:
    """上报分享类任务动作（如 record_share 分享战绩）"""
    response = await client.request(MSGID_TASK_ACTION, {"action": action}, token)
    return response.get("RES") == 0


# ==================== 战绩 ====================
async def query_performance(client: SBClient, token: str, account_id: str,
                            guid: str, role_id: str, role_name: str = "") -> bool:
    """查询战绩"""
    response = await client.request(MSGID_GET_ROLE_INFO, {
        "AccountID": account_id,
        "Guid": guid,
        "RoleName": role_name,
        "RoleID": role_id,
    }, token)
    return response.get("RES") == 0


async def query_history(client: SBClient, token: str, role_id: str,
                        match_type: int = 1, search_index: int = 1) -> bool:
    """查询历史战绩"""
    response = await client.request(MSGID_GET_USER_INFO, {
        "RoleID": role_id,
        "MatchType": match_type,
        "SearchIndex": search_index,
    }, token)
    return response.get("RES") == 0


# ==================== 帖子 ====================
async def like_post(client: SBClient, token: str, unique_id: str,
                    post_id: int, like_type: int = 1) -> bool:
    """点赞 / 取消点赞（like_type: 1=赞 2=取消）"""
    response = await client.request(MSGID_LIKE_POST, {
        "unique_id": unique_id, "posts_id": post_id, "like_type": like_type,
    }, token)
    return response.get("RES") == 0


async def collect_post(client: SBClient, token: str, unique_id: str,
                       post_id: int, collect_type: int = 1) -> bool:
    """收藏 / 取消收藏（collect_type: 1=收藏 2=取消）"""
    response = await client.request(MSGID_COLLECT_POST, {
        "unique_id": unique_id, "posts_id": post_id, "collect_type": collect_type,
    }, token)
    return response.get("RES") == 0


async def comment_post(client: SBClient, token: str, unique_id: str,
                       post_id: int, content: str) -> bool:
    """评论帖子"""
    response = await client.request(MSGID_COMMENT_POST, {
        "unique_id": unique_id,
        "posts_id": post_id,
        "content": content,
        "imgs": "",
        "links": "{}",
        "ats": "{}",
        "extras": "{}",
    }, token)
    return response.get("RES") == 0


async def upload_image(client: SBClient, token: str, unique_id: str,
                       img_b64: str, img_type: str = "png",
                       img_key: str = "image|1") -> Optional[str]:
    """上传图片，返回服务器文件名（用于发帖 imgs.url）"""
    response = await client.request(MSGID_UPLOAD_IMAGE, {
        "unique_id": unique_id,
        "img_key": img_key,
        "img_type": img_type,
        "img_bas64": img_b64,
    }, token)

    if response.get("RES") != 0:
        return None
    msg = _parse_msg(response.get("MSG"))
    if isinstance(msg, dict):
        name = msg.get(img_key)
        if name:
            return str(name)
    return None


async def create_post(client: SBClient, token: str, unique_id: str, title: str,
                      brief: str, content: str, imgs: str = "",
                      tabs_id: int = 401, from_post: int = 0) -> Optional[int]:
    """发帖（from_post>0 时为转发），返回帖子ID"""
    response = await client.request(MSGID_PUBLISH_POST, {
        "unique_id": unique_id,
        "title": title,
        "tabs_id": tabs_id,
        "brief": brief,
        "content": content,
        "imgs": imgs,
        "links": "{}",
        "topics": "",
        "is_open": True,
        "ats": "{}",
        "from_post": from_post,
        "is_vote": False,
        "extras": "{}",
    }, token)

    if response.get("RES") != 0:
        return None
    msg = _parse_msg(response.get("MSG"))
    if not isinstance(msg, dict):
        return None
    post_id = msg.get("Posts_Id")
    return int(post_id) if post_id is not None else None


async def delete_post(client: SBClient, token: str, post_id: int,
                      delete_type: int = 1) -> bool:
    """删除帖子（发出即走，不等待响应）"""
    await client.send_no_wait(MSGID_DELETE_POST, {"type": delete_type, "value": post_id}, token)
    return True


async def view_post(client: SBClient, token: str, unique_id: str, post_id: int) -> bool:
    """浏览帖子"""
    response = await client.request(MSGID_VIEW_POST, {
        "unique_id": unique_id, "post_id": post_id,
    }, token)
    return response.get("RES") == 0


async def get_post_list(client: SBClient, token: str, unique_id: str,
                        pages: int = 1, tabs_id: int = 401,
                        post_type: int = 1) -> list[dict]:
    """社区帖子列表

    实测：响应顶层为数组，作者是帖子自身的 unique_id 字段（旧版 userInfo.uid 已失效）

    Returns:
        [{"postid": int, "uid": str}]
    """
    response = await client.request(MSGID_GET_POST_LIST, {
        "unique_id": unique_id,
        "tabs_id": tabs_id,
        "pages": pages,
        "type": post_type,
    }, token)

    posts = []
    for item in _extract_items(response):
        if item.get("id"):
            posts.append({
                "postid": int(item["id"]),
                "uid": str(item.get("unique_id") or ""),
            })
    return posts


async def get_my_posts(client: SBClient, token: str, unique_id: str,
                       pages: int = 1) -> list[dict]:
    """我的发布列表（用于清理残留任务帖）

    Returns:
        [{"postid": int, "title": str, "brief": str}]
    """
    response = await client.request(MSGID_GET_FANS_LIST, {
        "unique_id": unique_id,
        "other_unique_id": unique_id,
        "pages": pages,
    }, token)

    posts = []
    for item in _extract_items(response):
        if item.get("id"):
            posts.append({
                "postid": int(item["id"]),
                "title": item.get("title") or "",
                "brief": item.get("brief") or "",
            })
    return posts


# ==================== 社交 ====================
async def follow_user(client: SBClient, token: str, unique_id: str,
                      follow_id: str, follow_type: int = 1) -> bool:
    """关注 / 取消关注（follow_type: 1=关注 2=取消）"""
    response = await client.request(MSGID_FOLLOW, {
        "unique_id": unique_id,
        "follow_id": follow_id,
        "follow_type": follow_type,
    }, token)
    return response.get("RES") == 0


# ==================== 任务 ====================
async def get_task_list(client: SBClient, token: str, unique_id: str) -> Optional[dict]:
    """获取今日任务（服务器每日随机下发）"""
    response = await client.request(MSGID_GET_TASK_LIST, {"unique_id": unique_id}, token)
    if response.get("RES") != 0:
        logger.warning(f"[SB] 获取任务列表失败: {response}")
        return None
    msg = _parse_msg(response.get("MSG"))
    return msg if isinstance(msg, dict) else None


async def claim_rewards(client: SBClient, token: str, unique_id: str, task_ids) -> bool:
    """批量领取任务奖励（task_id_list 逗号分隔）"""
    task_id_list = _merge_task_ids(task_ids)
    if not task_id_list:
        return False
    response = await client.request(MSGID_CLAIM_REWARD, {
        "unique_id": unique_id, "task_id_list": task_id_list,
    }, token)
    return response.get("RES") == 0


async def buy_item(client: SBClient, token: str, unique_id: str,
                   shop_item_id: int = 26, address_id: int = 0) -> bool:
    """购买道具（任务固定商品 26 / 地址 0）"""
    response = await client.request(MSGID_BUY_ITEM, {
        "unique_id": unique_id,
        "shop_item_id": shop_item_id,
        "address_id": address_id,
    }, token)
    return response.get("RES") == 0


# ==================== 任务缺口分析 ====================
def pick_claimable_tasks(task_data: dict) -> list[str]:
    """筛选可领取的任务ID：进度达标且尚未领取"""
    if not isinstance(task_data, dict):
        return []

    task_config = task_data.get("task_config") or []
    task_info = task_data.get("task_info") or []
    info_map = {
        str(item.get("task_id")): item
        for item in task_info
        if isinstance(item, dict)
    }

    claimable: list[str] = []
    for task in task_config:
        if not isinstance(task, dict) or task.get("id") is None:
            continue
        task_id = str(task.get("id"))
        need = task.get("condition_times") or 0
        info = info_map.get(task_id) or {}
        progress = info.get("task_progress", 0) or 0
        reward_time = info.get("reward_time", 0) or 0

        if reward_time > 0:
            continue
        if progress >= need:
            claimable.append(task_id)

    return claimable


def calc_task_gaps(task_data: dict) -> dict:
    """解析任务列表，计算各类型任务的缺口（仅 group==0 的每日任务）

    任务类型（实测）：
        1 签到 / 2 发帖 / 3 点赞 / 4 关注 / 5 购买 / 6 查询战绩 /
        10 浏览 / 13 收藏 / 14 分享帖子 / 15 分享战绩 / 16 共鸣引擎 / 17 图文帖
    """
    gaps = {
        "sign": 0, "publish": 0, "post_image": 0, "like": 0, "follow": 0,
        "buy": 0, "stats": 0, "view": 0, "resonance": 0,
        "collect": 0, "share_post": 0, "share_record": 0,
    }
    if not isinstance(task_data, dict):
        return gaps

    info_map = {
        str(t.get("task_id")): t
        for t in (task_data.get("task_info") or [])
        if isinstance(t, dict)
    }
    unsupported: set[tuple] = set()

    for task in task_data.get("task_config") or []:
        if not isinstance(task, dict) or task.get("group") != 0:
            continue
        task_id = str(task.get("id"))
        task_type = task.get("task_type")
        times = task.get("condition_times") or 0
        info = info_map.get(task_id) or {}
        progress = info.get("task_progress", 0) or 0
        reward_time = info.get("reward_time", 0) or 0

        if reward_time > 0:
            continue
        gap = max(0, times - progress)
        if gap <= 0:
            continue

        key = {
            1: "sign", 2: "publish", 17: "post_image", 3: "like", 4: "follow",
            5: "buy", 6: "stats", 10: "view", 13: "collect",
            14: "share_post", 15: "share_record", 16: "resonance",
        }.get(task_type)

        if key is None:
            unsupported.add((task_type, task.get("title") or ""))
        elif key == "sign":
            gaps[key] = max(gaps[key], gap)
        else:
            gaps[key] += gap

    if unsupported:
        desc = ", ".join(f"{title}(type={ty})" for ty, title in sorted(unsupported))
        logger.warning(f"[SB] 检测到暂不支持自动完成的任务类型: {desc}")

    return gaps


@dataclass
class SignResult:
    """单账号签到结果（快速签到用）"""
    role_name: str
    ok: bool = False
    unique_id: str = ""
    token_invalid: bool = False
    already_signed: bool = False
    claimed: int = 0
    message: str = ""

    @property
    def status_icon(self) -> str:
        if self.token_invalid:
            return "❌"
        if self.ok:
            return "✅"
        if self.already_signed:
            return "⏭️"
        return "⚠️"


async def sign_account(client: SBClient, token: str, monthly_reward_ids: Optional[list] = None,
                       known_role_name: str = "") -> SignResult:
    """快速签到：验证 → 签到 → 领取已达成的任务奖励 → 领取月度签到奖励"""
    result = SignResult(role_name=known_role_name or "未知角色")

    try:
        profile = await fetch_profile(client, token)
    except TokenInvalidError as e:
        result.token_invalid = True
        result.message = str(e)
        return result
    except NetworkError as e:
        result.message = f"网络异常：{e}"
        return result

    result.unique_id = profile["unique_id"]
    result.role_name = profile["role_name"]

    try:
        signed = await sign_in(client, token, result.unique_id)
    except (NetworkError, SBError) as e:
        result.message = f"签到请求失败：{e}"
        return result

    result.ok = signed
    if not signed:
        result.already_signed = True
        result.message = "今日已签到"

    await asyncio.sleep(1.5)

    try:
        task_data = await get_task_list(client, token, result.unique_id)
        if task_data:
            claimable = pick_claimable_tasks(task_data)
            if claimable and await claim_rewards(client, token, result.unique_id, claimable):
                result.claimed = len(claimable)
    except (NetworkError, SBError) as e:
        logger.warning(f"[SB] 领取每日任务奖励失败: {e}")

    if monthly_reward_ids:
        try:
            await claim_rewards(client, token, result.unique_id, monthly_reward_ids)
        except (NetworkError, SBError) as e:
            logger.debug(f"[SB] 领取月度签到奖励失败（未达天数属正常）: {e}")

    if result.ok:
        result.message = "签到成功"
    return result
