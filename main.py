"""300英雄宅基地签到 - AstrBot 插件

每日自动签到（支持多账号）。移植自 sb-universe 脚本项目，仅保留签到链路：
验证 Token → 签到 → 领取已达成的任务奖励 → 领取月度累计签到奖励。

安全设计：
- Token 是账号登录凭据，**只允许私聊添加/查看/删除**，避免在群聊中泄露
- 账号按添加者（sender_id）隔离：只能看到和操作自己添加的账号
- 列表中的 Token 一律脱敏显示
- 账号数据存放在 AstrBot 插件 KV 存储中，不写入插件目录

推送：使用 AstrBot 自带的会话推送能力，无需额外的 OneBot 配置。
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
from datetime import datetime, timedelta
from typing import Optional

from astrbot.api import AstrBotConfig
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.star import Context, Star, register

# ---------------------------------------------------------------------------
# 加载同目录 sb_api 模块
#
# AstrBot 通过 `__import__("data.plugins.<目录名>.main")` 以**包路径**加载插件，
# 并不会把插件目录加入 sys.path，因此不能直接写 `import sb_api`（会 ModuleNotFoundError）。
# 这里按「相对导入 → 顶层导入 → 按文件路径加载」三级回退，兼容包导入、
# 直接运行脚本、以及插件目录被改名等各种情况。
# ---------------------------------------------------------------------------
try:                                    # 常规情况：作为包的一部分被导入
    from . import sb_api
except ImportError:                     # main.py 被当作顶层脚本执行
    try:
        import sb_api
    except ImportError:                 # sys.path 中找不到，按文件路径加载
        _sb_api_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sb_api.py")
        _spec = importlib.util.spec_from_file_location(
            "astrbot_plugin_sb_universe.sb_api", _sb_api_path
        )
        sb_api = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(sb_api)

# 注册顶层模块名，供下面的 from sb_api import 使用；
# 每次重载都强制覆盖，避免热重载后仍引用旧模块对象
sys.modules["sb_api"] = sb_api

from sb_api import (           # noqa: E402  （必须在 sb_api 加载之后）
    SBClient,
    SBError,
    SignResult,
    NetworkError,
    TokenInvalidError,
    fetch_profile,
    sign_account,
)

PLUGIN_NAME = "astrbot_plugin_sb_universe"
STORAGE_KEY = "accounts"

HELP_TEXT = """【300英雄宅基地签到】

📌 指令（Token 相关操作仅限私聊）
• /sb添加 <token>  添加账号
• /sb列表          查看我添加的账号
• /sb删除 <序号>   删除账号
• /sb签到          立即签到我的账号
• /sb帮助          查看本帮助

⏰ 自动签到：每天定时执行，结果自动推送到添加账号的私聊
⚙️ 时间与开关可在 AstrBot WebUI 的插件配置中修改

🔑 获取 Token：
1. 浏览器打开 https://300universe.tygms.com 并完成登录
2. 按 F12 → Network（网络）→ 任意一条请求 → Request Headers 或请求体中的 token
3. 复制 32 位字符串，私聊发送 /sb添加 <token>

⚠️ Token 等同于账号登录凭据，请勿发到群聊或提供给他人。"""


def _mask_token(token: str) -> str:
    """Token 脱敏展示，仅保留首尾各 4 位"""
    token = str(token or "")
    if len(token) <= 8:
        return "***"
    return f"{token[:4]}****{token[-4:]}"


def _parse_clock(value: str, default: tuple[int, int] = (8, 0)) -> tuple[int, int]:
    """解析配置中的 "HH:MM" 时间，非法值回退默认"""
    try:
        hour_s, minute_s = str(value).strip().split(":", 1)
        hour, minute = int(hour_s), int(minute_s)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    except (ValueError, AttributeError):
        pass
    return default


@register(PLUGIN_NAME, "Kiriya", "300英雄宅基地每日签到（多账号，Token 仅限私聊添加）", "v1.0.0")
class SBUniversePlugin(Star):
    """300英雄宅基地签到插件"""

    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self._auto_task: Optional[asyncio.Task] = None
        self._store_lock = asyncio.Lock()
        # 让 API 层日志走插件的独立 logger
        sb_api.logger = self.logger

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    async def initialize(self) -> None:
        """插件加载后启动每日签到定时任务"""
        if self.config.get("auto_sign_enable", True):
            self._auto_task = asyncio.create_task(self._auto_sign_loop())
            hour, minute = _parse_clock(self.config.get("auto_sign_time", "08:00"))
            self.logger.info(f"[SB] 每日自动签到已启用，时间 {hour:02d}:{minute:02d}")
        else:
            self.logger.info("[SB] 每日自动签到已关闭（可在插件配置中开启）")

    async def terminate(self) -> None:
        """插件卸载/重载时停止定时任务"""
        if self._auto_task and not self._auto_task.done():
            self._auto_task.cancel()
            try:
                await self._auto_task
            except (asyncio.CancelledError, Exception):
                pass
        self._auto_task = None

    # ------------------------------------------------------------------
    # 客户端与账号存储
    # ------------------------------------------------------------------
    def _new_client(self) -> SBClient:
        return SBClient(
            base_url=self.config.get("api_base_url", sb_api.DEFAULT_API_BASE_URL),
            timeout=self.config.get("request_timeout", 30),
            max_retries=self.config.get("max_retries", 3),
            retry_delay=self.config.get("retry_delay", 5),
        )

    async def _load_accounts(self) -> list[dict]:
        """读取全部账号（异常时返回空列表，不让插件崩溃）"""
        try:
            accounts = await self.get_kv_data(STORAGE_KEY, [])
        except Exception as e:
            self.logger.error(f"[SB] 读取账号数据失败: {e}")
            return []
        return accounts if isinstance(accounts, list) else []

    async def _save_accounts(self, accounts: list[dict]) -> bool:
        try:
            await self.put_kv_data(STORAGE_KEY, accounts)
            return True
        except Exception as e:
            self.logger.error(f"[SB] 保存账号数据失败: {e}")
            return False

    @staticmethod
    def _owned(accounts: list[dict], owner: str) -> list[dict]:
        """筛选某个用户添加的账号"""
        return [a for a in accounts if str(a.get("owner", "")) == str(owner)]

    # ------------------------------------------------------------------
    # 指令：添加账号（仅私聊）
    # ------------------------------------------------------------------
    @filter.command("sb添加", alias={"sbadd", "sb_add"})
    async def sb_add(self, event: AstrMessageEvent, token: str = ""):
        """添加账号：/sb添加 <token>（仅限私聊）"""
        event.stop_event()

        # 安全限制：Token 是账号凭据，禁止在群聊/公开场合提交
        if not event.is_private_chat():
            yield event.plain_result(
                "🔒 为防止 Token 泄露，添加账号只能在**私聊**中进行。\n"
                "请私聊机器人发送 /sb添加 <token>。"
            )
            return

        token = token.strip().strip('"').strip("'").replace(" ", "")
        if not token:
            yield event.plain_result("用法：/sb添加 <token>\n获取方式见 /sb帮助")
            return

        if len(token) < 16:
            yield event.plain_result("❌ Token 格式不正确（长度过短），请检查后重试。")
            return

        yield event.plain_result("⏳ 正在验证 Token，请稍候…")

        client = self._new_client()
        try:
            profile = await fetch_profile(client, token)
        except TokenInvalidError:
            yield event.plain_result(
                "❌ Token 无效或已过期。\n请在浏览器重新登录后重新获取 Token。"
            )
            return
        except NetworkError as e:
            yield event.plain_result(f"❌ 无法连接服务器：{e}\n请稍后重试。")
            return
        except SBError as e:
            yield event.plain_result(f"❌ 验证失败：{e}")
            return
        finally:
            await client.close()

        owner = event.get_sender_id()
        unique_id = profile["unique_id"]
        role_name = profile["role_name"]

        # 锁内只做数据读写，yield 一律放到锁外，避免持锁期间等待消息发送
        duplicate: Optional[dict] = None
        saved = False
        total = 0
        async with self._store_lock:
            accounts = await self._load_accounts()

            # 去重：同一 token 或同一角色（账号）只能添加一次
            duplicate = next(
                (
                    a for a in accounts
                    if a.get("token") == token or a.get("unique_id") == unique_id
                ),
                None,
            )
            if duplicate is None:
                accounts.append({
                    "token": token,
                    "unique_id": unique_id,
                    "role_name": role_name,
                    "owner": owner,
                    "umo": event.unified_msg_origin,
                    "added_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "last_sign_date": "",
                    "last_status": "",
                })
                saved = await self._save_accounts(accounts)
                total = len(self._owned(accounts, owner))

        if duplicate is not None:
            yield event.plain_result(
                f"⚠️ 该账号（{duplicate.get('role_name') or role_name}）已在列表中，无需重复添加。"
            )
            return

        if not saved:
            yield event.plain_result("❌ 保存失败，请查看 AstrBot 日志。")
            return

        yield event.plain_result(
            f"✅ 添加成功！\n角色：{role_name}\n"
            f"你当前共有 {total} 个账号。\n"
            f"发送 /sb签到 可立即签到。"
        )

    # ------------------------------------------------------------------
    # 指令：查看账号（仅私聊）
    # ------------------------------------------------------------------
    @filter.command("sb列表", alias={"sblist", "sb_list"})
    async def sb_list(self, event: AstrMessageEvent):
        """查看我添加的账号（仅限私聊）"""
        event.stop_event()

        if not event.is_private_chat():
            yield event.plain_result("🔒 账号列表包含敏感信息，请私聊查看。")
            return

        accounts = self._owned(await self._load_accounts(), event.get_sender_id())
        if not accounts:
            yield event.plain_result("你还没有添加账号。\n私聊发送 /sb添加 <token> 开始使用。")
            return

        today = datetime.now().strftime("%Y-%m-%d")
        lines = [f"【我的账号】共 {len(accounts)} 个", ""]
        for index, acc in enumerate(accounts, 1):
            signed_today = acc.get("last_sign_date") == today
            if signed_today:
                status = "今日已签到" if acc.get("last_status") in ("ok", "already") else "今日签到异常"
            else:
                status = "今日未签到"
            lines.append(
                f"{index}. {acc.get('role_name') or '未知角色'}\n"
                f"   Token：{_mask_token(acc.get('token', ''))}｜{status}"
            )
        lines.append("\n发送 /sb签到 立即签到，/sb删除 <序号> 删除账号")
        yield event.plain_result("\n".join(lines))

    # ------------------------------------------------------------------
    # 指令：删除账号（仅私聊）
    # ------------------------------------------------------------------
    @filter.command("sb删除", alias={"sbdel", "sb_del"})
    async def sb_del(self, event: AstrMessageEvent, target: str = ""):
        """删除账号：/sb删除 <序号>（仅限私聊）"""
        event.stop_event()

        if not event.is_private_chat():
            yield event.plain_result("🔒 账号操作请在私聊中进行。")
            return

        owner = event.get_sender_id()
        target = target.strip()
        if not target:
            yield event.plain_result("用法：/sb删除 <序号>\n序号可通过 /sb列表 查看。")
            return

        removed: Optional[dict] = None
        saved = False
        remaining = 0
        has_accounts = True

        async with self._store_lock:
            accounts = await self._load_accounts()
            mine = self._owned(accounts, owner)
            if not mine:
                has_accounts = False
            else:
                # 优先按序号匹配
                if target.isdigit():
                    index = int(target)
                    if 1 <= index <= len(mine):
                        removed = mine[index - 1]
                # 再按角色名精确匹配
                if removed is None:
                    removed = next(
                        (a for a in mine if str(a.get("role_name", "")) == target),
                        None,
                    )

                if removed is not None:
                    removed_token = removed.get("token")
                    accounts = [
                        a for a in accounts
                        if not (
                            str(a.get("owner", "")) == str(owner)
                            and a.get("token") == removed_token
                        )
                    ]
                    saved = await self._save_accounts(accounts)
                    remaining = len(self._owned(accounts, owner))

        if not has_accounts:
            yield event.plain_result("你还没有添加账号。")
            return

        if removed is None:
            yield event.plain_result(
                f"❌ 未找到账号「{target}」。\n发送 /sb列表 查看序号后再试。"
            )
            return

        if not saved:
            yield event.plain_result("❌ 删除失败，请查看 AstrBot 日志。")
            return

        yield event.plain_result(
            f"🗑️ 已删除账号：{removed.get('role_name') or '未知角色'}\n"
            f"剩余 {remaining} 个账号。"
        )

    # ------------------------------------------------------------------
    # 指令：立即签到
    # ------------------------------------------------------------------
    @filter.command("sb签到", alias={"sbsign", "sb_sign"})
    async def sb_sign(self, event: AstrMessageEvent):
        """立即签到我的账号"""
        event.stop_event()

        owner = event.get_sender_id()
        accounts = self._owned(await self._load_accounts(), owner)
        if not accounts:
            yield event.plain_result(
                "你还没有添加账号。\n请私聊发送 /sb添加 <token> 添加，详见 /sb帮助。"
            )
            return

        yield event.plain_result(f"⏳ 正在签到 {len(accounts)} 个账号，请稍候…")
        results = await self._sign_accounts(accounts)

        async with self._store_lock:
            all_accounts = await self._load_accounts()
            self._apply_results(all_accounts, results)
            await self._save_accounts(all_accounts)

        yield event.plain_result(self._format_results(results))

    @filter.command("sb帮助", alias={"sbhelp", "sb_help"})
    async def sb_help(self, event: AstrMessageEvent):
        """查看使用帮助"""
        event.stop_event()
        yield event.plain_result(HELP_TEXT)

    # ------------------------------------------------------------------
    # 签到执行
    # ------------------------------------------------------------------
    async def _sign_accounts(self, accounts: list[dict]) -> list[tuple[dict, SignResult]]:
        """串行签到（避免并发触发风控），返回 (账号, 结果) 列表"""
        monthly_ids = self.config.get("monthly_reward_ids", [2001, 2002, 2003, 2004]) or []
        results: list[tuple[dict, SignResult]] = []

        client = self._new_client()
        try:
            for acc in accounts:
                token = str(acc.get("token", ""))
                role_name = str(acc.get("role_name", ""))
                if not token:
                    results.append((acc, SignResult(role_name=role_name, message="Token 缺失")))
                    continue
                try:
                    result = await sign_account(
                        client,
                        token,
                        monthly_reward_ids=monthly_ids,
                        known_role_name=role_name,
                    )
                except Exception as e:      # 单账号异常不影响其他账号
                    self.logger.error(f"[SB] 账号 {role_name} 签到异常: {e}")
                    result = SignResult(role_name=role_name, message=f"签到异常：{e}")
                results.append((acc, result))
                await asyncio.sleep(1)      # 账号之间稍作间隔
        finally:
            await client.close()

        return results

    @staticmethod
    def _apply_results(all_accounts: list[dict], results: list[tuple[dict, SignResult]]) -> None:
        """把签到结果写回账号记录（用于列表状态与当天去重）

        注意：结果里的账号对象可能来自上一次 KV 读取，不能直接原地修改，
        需按 unique_id / token 在最新列表中定位目标记录。
        """
        today = datetime.now().strftime("%Y-%m-%d")

        index: dict[tuple[str, str], dict] = {}
        for record in all_accounts:
            if not isinstance(record, dict):
                continue
            uid = str(record.get("unique_id") or "")
            token = str(record.get("token") or "")
            if uid:
                index[("uid", uid)] = record
            if token:
                index[("token", token)] = record

        for acc, result in results:
            candidates = [
                ("uid", str(result.unique_id or "")),
                ("uid", str(acc.get("unique_id") or "")),
                ("token", str(acc.get("token") or "")),
            ]
            target = next(
                (index[key] for key in candidates if key[1] and key in index),
                None,
            )
            if target is None:
                continue

            target["role_name"] = result.role_name or target.get("role_name", "")
            if result.unique_id:
                target["unique_id"] = result.unique_id
            target["last_sign_date"] = today
            if result.token_invalid:
                target["last_status"] = "invalid"
            elif result.ok or result.already_signed:
                target["last_status"] = "ok"
            else:
                target["last_status"] = "error"

    @staticmethod
    def _format_results(results: list[tuple[dict, SignResult]]) -> str:
        """格式化签到结果为文本"""
        today = datetime.now().strftime("%Y-%m-%d")
        lines = [f"【300英雄宅基地签到】{today}", "━━━━━━━━━━━━"]

        for _, result in results:
            detail = result.message or ("签到成功" if result.ok else "签到失败")
            if result.claimed:
                detail += f"，领取 {result.claimed} 项奖励"
            if result.token_invalid:
                detail += "\n   ↳ 请私聊 /sb添加 <token> 重新添加"
            lines.append(f"{result.status_icon} {result.role_name}：{detail}")

        success = sum(1 for _, r in results if r.ok or r.already_signed)
        lines.append("━━━━━━━━━━━━")
        lines.append(f"成功 {success} / 共 {len(results)} 个账号")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # 每日自动签到
    # ------------------------------------------------------------------
    async def _auto_sign_loop(self) -> None:
        """每天在配置时间执行签到"""
        while True:
            try:
                hour, minute = _parse_clock(self.config.get("auto_sign_time", "08:00"))
                now = datetime.now()
                target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
                if target <= now:
                    target += timedelta(days=1)

                wait_seconds = (target - now).total_seconds()
                self.logger.info(
                    f"[SB] 下次自动签到：{target.strftime('%Y-%m-%d %H:%M:%S')}"
                    f"（{wait_seconds / 3600:.1f} 小时后）"
                )
                await asyncio.sleep(wait_seconds)

                await self._run_auto_sign()

            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.logger.error(f"[SB] 自动签到循环异常: {e}")
                await asyncio.sleep(60)

    async def _run_auto_sign(self) -> None:
        """执行所有账号的自动签到，并按用户推送到各自私聊会话"""
        accounts = await self._load_accounts()
        if not accounts:
            self.logger.info("[SB] 没有已添加的账号，跳过自动签到")
            return

        # 今天已成功签到的账号跳过（AstrBot 重启后不重复签到）
        today = datetime.now().strftime("%Y-%m-%d")
        pending = [
            a for a in accounts
            if not (a.get("last_sign_date") == today and a.get("last_status") in ("ok", "invalid"))
        ]
        if not pending:
            self.logger.info("[SB] 所有账号今日已签到，跳过")
            return

        self.logger.info(f"[SB] 开始自动签到，共 {len(pending)} 个账号")
        results = await self._sign_accounts(pending)

        async with self._store_lock:
            all_accounts = await self._load_accounts()
            self._apply_results(all_accounts, results)
            await self._save_accounts(all_accounts)

        self.logger.info("[SB] 自动签到完成：\n" + self._format_results(results))

        if not self.config.get("push_result", True):
            return

        # 按用户分组推送，避免把别人的账号信息发给你
        grouped: dict[str, list[tuple[dict, SignResult]]] = {}
        for acc, result in results:
            umo = str(acc.get("umo", ""))
            if umo:
                grouped.setdefault(umo, []).append((acc, result))

        for umo, group in grouped.items():
            try:
                text = self._format_results(group)
                await self.context.send_message(umo, MessageChain().message(text))
            except Exception as e:
                self.logger.error(f"[SB] 推送签到结果失败 ({umo}): {e}")
