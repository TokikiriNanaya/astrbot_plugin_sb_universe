"""300英雄宅基地签到 - 异步 API 层

移植自 sb-universe 项目（原实现基于 requests 同步请求），改为 aiohttp 异步实现，
仅保留签到相关接口，去掉发帖/点赞/关注等社区任务逻辑。

接口与参数均来自前端源码逆向与实测抓包，注意前端枚举名与服务器实际用途不符，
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
MSGID_ACCOUNT_LOGIN = 1004      # 验证 Token / 登录
MSGID_GET_TASK_LIST = 1072      # 获取任务列表（task_config / task_info）
MSGID_SIGN_IN = 1073            # 签到（原枚举 RECEIVE_TASK_REWARD，仅需 unique_id）
MSGID_CLAIM_REWARD = 1074       # 领取任务奖励（原枚举 GET_BAG_LIST，task_id_list 逗号分隔批量）

DEFAULT_API_BASE_URL = "https://300zjd.tygms.cn/"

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

# 写操作：请求超时后不重试，避免重复执行（签到/领奖本身幂等，但保持原有防护策略）
_WRITE_MSGIDS = {MSGID_SIGN_IN, MSGID_CLAIM_REWARD}

logger = logging.getLogger("astrbot")


# ==================== 异常 ====================
class SBError(Exception):
    """插件业务异常基类"""


class TokenInvalidError(SBError):
    """Token 无效或已过期"""


class NetworkError(SBError):
    """网络异常（连接失败/超时）"""


def _parse_msg(msg: Any) -> Any:
    """解析响应中的 MSG 字段，兼容 dict 与 JSON 字符串两种格式"""
    if isinstance(msg, str):
        try:
            return json.loads(msg)
        except (json.JSONDecodeError, TypeError):
            return None
    return msg


def _merge_task_ids(task_ids) -> str:
    return ",".join(str(t) for t in task_ids if str(t).strip())


# ==================== HTTP 客户端 ====================
class SBClient:
    """300英雄宅基地 API 客户端（异步）

    用法：
        async with SBClient(**opts) as client:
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

    async def request(self, msgid: int, data: dict, token: str) -> dict:
        """发送接口请求

        Args:
            msgid: 接口号
            data: 业务参数
            token: 账号 token

        Returns:
            服务器返回的 JSON（dict）

        Raises:
            NetworkError: 网络异常 / 重试耗尽
            SBError: 响应格式异常
        """
        payload = dict(data)
        payload["token"] = token
        payload["msgid"] = msgid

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


# ==================== 业务接口 ====================
async def fetch_profile(client: SBClient, token: str) -> dict:
    """验证 token 并获取角色信息

    Returns:
        {"unique_id": str, "role_name": str, "role_id": str}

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
    }


async def sign_in(client: SBClient, token: str, unique_id: str) -> bool:
    """执行每日签到

    Returns:
        True 表示签到成功；False 表示服务器未接受（通常是今日已签到）
    """
    response = await client.request(MSGID_SIGN_IN, {"unique_id": unique_id}, token)
    return response.get("RES") == 0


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
    response = await client.request(
        MSGID_CLAIM_REWARD,
        {"unique_id": unique_id, "task_id_list": task_id_list},
        token,
    )
    return response.get("RES") == 0


def pick_claimable_tasks(task_data: dict) -> list[str]:
    """筛选可领取的任务ID：进度达标且尚未领取

    任务数据结构（服务器下发）：
        task_config: [{id, condition_times, title, ...}]
        task_info:   [{task_id, task_progress, reward_time, ...}]
    """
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

        if reward_time > 0:      # 已领取
            continue
        if progress >= need:     # 进度达标
            claimable.append(task_id)

    return claimable


@dataclass
class SignResult:
    """单账号签到结果"""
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


async def sign_account(
    client: SBClient,
    token: str,
    monthly_reward_ids: Optional[list] = None,
    known_role_name: str = "",
) -> SignResult:
    """执行单个账号的完整签到流程

    流程：验证 token → 签到 → 领取已达成的任务奖励 → 领取月度累计签到奖励

    Args:
        client: API 客户端
        token: 账号 token
        monthly_reward_ids: 月度累计签到奖励ID列表（未达天数会失败，忽略即可）
        known_role_name: 已保存的角色名（验证失败时用于展示）

    Returns:
        SignResult
    """
    result = SignResult(role_name=known_role_name or "未知角色")

    # 1. 验证 token（顺带刷新角色名）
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

    # 2. 签到
    try:
        signed = await sign_in(client, token, result.unique_id)
    except NetworkError as e:
        result.message = f"签到请求失败：{e}"
        return result
    except SBError as e:
        result.message = f"签到失败：{e}"
        return result

    result.ok = signed
    if not signed:
        # 服务器未接受：最常见原因是今日已签到
        result.already_signed = True
        result.message = "今日已签到"

    # 给服务器一点时间同步任务进度
    await asyncio.sleep(1.5)

    # 3. 领取已达成的任务奖励（签到任务本身即可领取）
    try:
        task_data = await get_task_list(client, token, result.unique_id)
        if task_data:
            claimable = pick_claimable_tasks(task_data)
            if claimable and await claim_rewards(client, token, result.unique_id, claimable):
                result.claimed = len(claimable)
    except (NetworkError, SBError) as e:
        logger.warning(f"[SB] 领取每日任务奖励失败: {e}")

    # 4. 月度累计签到奖励（未达天数时接口会失败，忽略）
    if monthly_reward_ids:
        try:
            await claim_rewards(client, token, result.unique_id, monthly_reward_ids)
        except (NetworkError, SBError) as e:
            logger.debug(f"[SB] 领取月度签到奖励失败（多人未达天数属正常）: {e}")

    if result.ok:
        result.message = "签到成功"
    return result
