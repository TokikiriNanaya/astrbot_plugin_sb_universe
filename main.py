"""300英雄宅基地 - AstrBot 插件（完整功能）

每日自动任务，完整移植自 sb-universe 脚本项目：
签到 → 查询战绩 → 共鸣引擎 → 清理残留任务帖 → 发帖（含图文帖）→
浏览/点赞/收藏/评论/删除 → 购买道具 → 任务缺口闭环补足（含关注任务）→ 领取全部奖励。

安全设计：
- Token 是账号登录凭据，只允许私聊添加/查看/删除
- 账号按添加者（sender_id）隔离，列表中的 Token 脱敏
- 账号数据存放在 AstrBot 插件 KV 存储，不写入插件目录

推送：使用 AstrBot 自带的会话推送能力，无需额外的 OneBot 配置。
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
from dataclasses import dataclass, field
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
    NetworkError,
    TokenInvalidError,
    fetch_profile,
)

PLUGIN_NAME = "astrbot_plugin_sb_universe"
STORAGE_KEY = "accounts"

# 发帖相关常量
TASK_POST_TITLE_PREFIX = "这是一个任务帖子"
TASK_POST_TABS_ID = 401

TOKEN_TUTORIAL = """【获取 Token 教程】

1. 打开浏览器
2. 登录 300 宇宙 https://300universe.tygms.com/
3. 按 F12 打开开发者工具，切到「控制台 / Console」
4. 粘贴下面这段代码并回车：

javascript:(()=>{try{const v=localStorage.getItem('ClientToken');if(!v){alert('未找到 ClientToken！请先登录300宇宙，再重试。');return;}const t=document.createElement('textarea');t.value=v;document.body.appendChild(t);t.select();const ok=document.execCommand('copy');t.remove();if(ok)alert('获取成功！ClientToken已复制到剪贴板。');else prompt('请手动复制：',v);}catch(e){alert('获取失败：'+e.message)}})();

5. 提示「获取成功」即已复制到剪贴板（若弹出输入框请手动复制其中内容）
6. 私聊发送：/sb 添加 <token>

⚠️ 重要：重复登录会顶号
300 宇宙同一账号重复登录会把之前的登录顶下线，旧 Token 会立即失效。
• 获取 Token 后，请不要再在其它浏览器 / 设备上登录该账号
• 如果确实需要重新登录，登录后必须重新获取 Token，并用 /sb 添加 更新
• 插件检测到 Token 失效会私聊通知你，并停止该账号的自动任务

⚠️ Token 等同于账号登录凭据，请勿发到群聊或提供给他人。"""

HELP_TEXT = """【300英雄宅基地】自动日常任务

📌 指令（仅「添加」需要在私聊中进行，其余不限）
• /sb 签到       执行全部日常任务
• /sb 添加 <token>  添加账号（仅私聊；同名账号会更新 Token）
• /sb 列表       查看已添加的账号
• /sb 删除 <序号>   删除账号
• /sb 获取token教程  查看 Token 获取方法
• /sb 帮助       查看本帮助

📋 日常任务包含
签到、查询战绩、共鸣引擎、发帖（含图文帖）、浏览、点赞、收藏、评论、
关注（关注后自动取关）、购买道具、分享帖子/战绩、任务缺口闭环补足、领取全部奖励

⏰ 每天定时自动执行（默认静默，只记录日志，可在配置中开启结果推送）
⚙️ 执行时间与开关可在 AstrBot WebUI 的插件配置中修改

⚠️ Token 等同于账号登录凭据，请勿发到群聊或提供给他人。"""


# ==================== 工具 ====================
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


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ==================== 单账号任务执行器 ====================
@dataclass
class TaskReport:
    """单账号任务执行报告"""
    role_name: str
    steps: list[tuple[str, bool, str]] = field(default_factory=list)
    token_invalid: bool = False
    error: str = ""

    def add(self, name: str, ok: bool, detail: str = "") -> None:
        self.steps.append((name, ok, detail))

    @property
    def failed(self) -> int:
        return sum(1 for _, ok, _ in self.steps if not ok)


class TaskRunner:
    """单个账号的完整日常任务执行器（移植自 sb-universe 的 TaskRunner，改为异步）"""

    def __init__(self, client: SBClient, token: str, profile: dict, config,
                 log, delay: float = 1.0, max_retries: int = 3,
                 retry_delay: float = 5.0, max_extra_posts: int = 5,
                 follow_max_pages: int = 5):
        self.client = client
        self.token = token
        self.unique_id = profile["unique_id"]
        self.role_name = profile["role_name"]
        self.account_id = profile["account_id"]
        self.guid = profile["guid"]
        self.role_id = profile["role_id"]

        self.config = config
        self.log = log
        self.delay = max(0.2, float(delay))
        self.max_retries = max(1, int(max_retries))
        self.retry_delay = max(0.0, float(retry_delay))
        self.max_extra_posts = max(0, int(max_extra_posts))
        self.follow_max_pages = max(1, int(follow_max_pages))

        self.report = TaskReport(role_name=self.role_name)

    # ------------------------------------------------------------------
    # 通用
    # ------------------------------------------------------------------
    async def _pause(self) -> None:
        await asyncio.sleep(self.delay)

    def _log_step(self, name: str, ok: bool, detail: str = "") -> None:
        self.report.add(name, ok, detail)
        icon = "✅" if ok else "⚠️"
        self.log.info(f"[SB] {icon} {name}{('：' + detail) if detail else ''}")

    # ------------------------------------------------------------------
    # 主流程
    # ------------------------------------------------------------------
    async def run(self) -> TaskReport:
        """执行完整日常任务（异常在内部消化，不影响其他步骤）"""
        self.log.info(f"[SB] 开始执行日常任务：{self.role_name}")

        # 1. 查询战绩
        await self._task_query_stats()

        # 2. 签到
        await self._task_sign_in()

        # 3. 游玩共鸣引擎
        await self._task_play_resonance_game()

        # 4. 清理残留任务帖
        await self._task_cleanup_stale_posts()

        # 5. 按今日任务缺口决定是否发帖（无相关任务就不发，避免无意义刷帖）
        task_data = await self._get_task_data()
        if task_data:
            gaps = sb_api.calc_task_gaps(task_data)
            need_post = any(
                gaps.get(k, 0) > 0
                for k in ("publish", "post_image", "view", "like", "collect")
            )
            need_image = gaps.get("post_image", 0) > 0
        else:
            # 任务列表获取失败时退回旧行为：照常发帖
            need_post, need_image = True, False

        post_id = None
        if need_post:
            post_id = await self._task_create_post(with_image=need_image)
            if post_id:
                viewed = await self._task_view_post_with_retry(post_id)
                if viewed:
                    await self._task_like(post_id)
                    await self._task_collect(post_id)
                    await self._task_comment(post_id)
                else:
                    self._log_step("浏览帖子", False, "重试后仍失败，跳过点赞/收藏/评论")
            else:
                self._log_step("发帖", False, "重试后仍未成功，跳过帖子相关操作")
        else:
            self.log.info("[SB] 今日无发帖/浏览/点赞/收藏任务，跳过发帖")

        # 6. 购买道具
        await self._task_buy_item()

        # 7. 任务缺口闭环补足（分享任务可复用上面的帖子作为源帖）
        await self._task_fulfill_daily_tasks(reuse_post_id=post_id)

        # 8. 删除主流程帖子
        if post_id:
            await self._task_delete_post(post_id)

        # 9. 领取全部奖励
        await self._task_claim_monthly_rewards()
        await self._task_claim_resonance_reward()
        await self._task_claim_rewards()

        # 10. 兜底清理本次运行残留的任务帖
        await self._task_cleanup_stale_posts()

        self.log.info(
            f"[SB] 日常任务完成：{self.role_name}，"
            f"步骤 {len(self.report.steps)} 项，异常 {self.report.failed} 项"
        )
        return self.report

    # ------------------------------------------------------------------
    # 基础任务
    # ------------------------------------------------------------------
    async def _task_query_stats(self) -> None:
        """查询战绩（两个接口）"""
        try:
            ok1 = await sb_api.query_performance(
                self.client, self.token, self.account_id, self.guid, self.role_id,
            )
            await self._pause()
            ok2 = await sb_api.query_history(self.client, self.token, self.role_id)
            await self._pause()
            self._log_step("查询战绩", ok1 or ok2)
        except (NetworkError, SBError) as e:
            self._log_step("查询战绩", False, str(e))

    async def _task_sign_in(self) -> None:
        try:
            ok = await sb_api.sign_in(self.client, self.token, self.unique_id)
            await self._pause()
            self._log_step("签到", ok, "" if ok else "服务器未接受（可能今日已签到）")
        except (NetworkError, SBError) as e:
            self._log_step("签到", False, str(e))

    async def _task_play_resonance_game(self) -> None:
        try:
            ok = await sb_api.play_resonance_game(self.client, self.token)
            await self._pause()
            self._log_step("共鸣引擎", ok)
        except (NetworkError, SBError) as e:
            self._log_step("共鸣引擎", False, str(e))

    async def _task_buy_item(self) -> None:
        try:
            ok = await sb_api.buy_item(self.client, self.token, self.unique_id)
            await self._pause()
            self._log_step("购买道具", ok)
        except (NetworkError, SBError) as e:
            self._log_step("购买道具", False, str(e))

    # ------------------------------------------------------------------
    # 帖子相关
    # ------------------------------------------------------------------
    @staticmethod
    def _is_task_post(post: dict) -> bool:
        """判断是否为脚本生成的任务帖（标题+简介双重校验，避免误删用户帖子）"""
        title = post.get("title") or ""
        brief = post.get("brief") or ""
        return title.startswith(TASK_POST_TITLE_PREFIX) and brief == TASK_POST_TITLE_PREFIX

    async def _find_just_created_post(self) -> Optional[int]:
        """发帖超时后确认帖子是否已实际发布（避免重复发帖）"""
        try:
            posts = await sb_api.get_my_posts(self.client, self.token, self.unique_id)
        except (NetworkError, SBError):
            return None
        for post in posts:
            if self._is_task_post(post):
                return post["postid"]
        return None

    async def _task_cleanup_stale_posts(self) -> None:
        """清理历史残留任务帖（只删任务帖）"""
        try:
            posts = await sb_api.get_my_posts(self.client, self.token, self.unique_id)
        except (NetworkError, SBError) as e:
            self._log_step("清理残留帖", False, str(e))
            return

        removed = 0
        for post in posts:
            if not self._is_task_post(post):
                continue
            await sb_api.delete_post(self.client, self.token, post["postid"])
            removed += 1
            await self._pause()

        if removed:
            self._log_step("清理残留帖", True, f"删除 {removed} 个")

    async def _task_create_post(self, with_image: bool = False) -> Optional[int]:
        """发帖（失败自动确认重试；带图时先上传内置图片）"""
        title = f"{TASK_POST_TITLE_PREFIX} - {_now_str()}"
        brief = TASK_POST_TITLE_PREFIX
        content = TASK_POST_TITLE_PREFIX
        imgs = ""

        if with_image:
            img_name = None
            try:
                img_name = await sb_api.upload_image(
                    self.client, self.token, self.unique_id,
                    sb_api.TASK_POST_IMAGE_B64, sb_api.TASK_POST_IMAGE_TYPE,
                )
            except (NetworkError, SBError) as e:
                self.log.warning(f"[SB] 上传图片异常: {e}")

            if img_name:
                content = f"[image|1] {TASK_POST_TITLE_PREFIX}"
                imgs = json.dumps({"image|1": {"url": img_name, "extra": ""}},
                                  ensure_ascii=False)
            else:
                self.log.warning("[SB] 图片上传失败，降级为普通帖（图文帖任务将无法计数）")

        for attempt in range(1, self.max_retries + 1):
            post_id = None
            try:
                post_id = await sb_api.create_post(
                    self.client, self.token, self.unique_id,
                    title, brief, content, imgs, TASK_POST_TABS_ID,
                )
            except (NetworkError, SBError) as e:
                self.log.warning(f"[SB] 发帖异常: {e}")

            if post_id:
                await self._pause()
                self._log_step("发帖", True, f"{'带图' if imgs else '普通'}（ID {post_id}）")
                return post_id

            # 请求可能超时但帖子已发布：先确认再决定是否重发
            confirmed = await self._find_just_created_post()
            if confirmed:
                await self._pause()
                self._log_step("发帖", True, f"已发布并复用（ID {confirmed}）")
                return confirmed

            if attempt < self.max_retries:
                self.log.warning(
                    f"[SB] 发帖失败，{self.retry_delay}s 后重试 ({attempt}/{self.max_retries})"
                )
                await asyncio.sleep(self.retry_delay)

        return None

    async def _task_view_post_with_retry(self, post_id: int) -> bool:
        """浏览帖子（带重试，成功后才继续点赞等操作）"""
        for attempt in range(1, self.max_retries + 1):
            try:
                if await sb_api.view_post(self.client, self.token, self.unique_id, post_id):
                    self._log_step("浏览帖子", True)
                    await self._pause()
                    return True
            except (NetworkError, SBError) as e:
                self.log.warning(f"[SB] 浏览帖子异常: {e}")

            if attempt < self.max_retries:
                await asyncio.sleep(self.retry_delay)

        return False

    async def _task_like(self, post_id: int) -> None:
        try:
            ok = await sb_api.like_post(self.client, self.token, self.unique_id, post_id, 1)
            await self._pause()
            self._log_step("点赞", ok)
        except (NetworkError, SBError) as e:
            self._log_step("点赞", False, str(e))

    async def _task_collect(self, post_id: int) -> None:
        try:
            ok = await sb_api.collect_post(self.client, self.token, self.unique_id, post_id, 1)
            await self._pause()
            self._log_step("收藏", ok)
        except (NetworkError, SBError) as e:
            self._log_step("收藏", False, str(e))

    async def _task_comment(self, post_id: int) -> None:
        try:
            ok = await sb_api.comment_post(
                self.client, self.token, self.unique_id, post_id, f"水 - {_now_str()}"
            )
            await self._pause()
            self._log_step("评论", ok)
        except (NetworkError, SBError) as e:
            self._log_step("评论", False, str(e))

    async def _task_delete_post(self, post_id: int) -> None:
        """删除帖子（发出即走）"""
        await sb_api.delete_post(self.client, self.token, post_id)
        await self._pause()

    async def _task_share_post(self, reuse_post_id: Optional[int] = None) -> bool:
        """分享帖子：源帖 → 转发 → 删除

        传入 reuse_post_id（主流程已发的帖子）时直接复用它作为源帖，不再新发一帖；
        复用时不删除源帖，留给主流程统一删除。
        """
        reused = reuse_post_id is not None
        source_id = reuse_post_id if reused else await self._task_create_post(with_image=False)
        if not source_id:
            return False

        share_id = None
        try:
            share_id = await sb_api.create_post(
                self.client, self.token, self.unique_id,
                f"{TASK_POST_TITLE_PREFIX} - 分享", TASK_POST_TITLE_PREFIX,
                TASK_POST_TITLE_PREFIX, "", TASK_POST_TABS_ID, from_post=source_id,
            )
        except (NetworkError, SBError) as e:
            self.log.warning(f"[SB] 转发帖子异常: {e}")

        await self._pause()
        if share_id:
            await sb_api.delete_post(self.client, self.token, share_id)
            await self._pause()
        if not reused:
            await sb_api.delete_post(self.client, self.token, source_id)
            await self._pause()
        return bool(share_id)

    # ------------------------------------------------------------------
    # 任务缺口分析
    # ------------------------------------------------------------------
    async def _get_task_data(self) -> Optional[dict]:
        try:
            return await sb_api.get_task_list(self.client, self.token, self.unique_id)
        except (NetworkError, SBError) as e:
            self.log.warning(f"[SB] 获取任务列表失败: {e}")
            return None

    async def _fetch_follow_gap(self) -> Optional[int]:
        task_data = await self._get_task_data()
        if not task_data:
            return None
        return sb_api.calc_task_gaps(task_data).get("follow", 0)

    async def _task_fulfill_follow(self, gap: int) -> None:
        """关注任务补足：从社区帖子列表动态找作者（每次不同的人），
        关注后复查进度确认计数，随即取关，直到补齐或候选耗尽。"""
        if gap <= 0:
            return

        tried: set[str] = set()
        made = 0
        orig_gap = gap

        for page in range(1, self.follow_max_pages + 1):
            if made >= orig_gap:
                break
            try:
                posts = await sb_api.get_post_list(
                    self.client, self.token, self.unique_id, pages=page
                )
            except (NetworkError, SBError) as e:
                self.log.warning(f"[SB] 获取社区帖子失败: {e}")
                break
            if not posts:
                break

            for post in posts:
                if made >= orig_gap:
                    break
                uid = post.get("uid") or ""
                if not uid or uid == self.unique_id or uid in tried:
                    continue
                tried.add(uid)

                try:
                    if not await sb_api.follow_user(
                        self.client, self.token, self.unique_id, uid, 1
                    ):
                        continue      # 已关注过/当日已计，换下一位
                except (NetworkError, SBError):
                    continue
                await self._pause()

                # 关注后复查任务进度，确认是否被计数
                new_gap = await self._fetch_follow_gap()

                # 无论是否计数都立即取关，保持账号不残留关注
                try:
                    await sb_api.follow_user(
                        self.client, self.token, self.unique_id, uid, 2
                    )
                except (NetworkError, SBError):
                    pass
                await self._pause()

                if new_gap is not None and new_gap < gap:
                    gap = new_gap
                    made += 1

        if made:
            self._log_step("关注补足", True, f"成功 {made} 次")
        else:
            self._log_step("关注补足", False, "候选作者均不可用或已关注过")

    async def _task_fulfill_daily_tasks(self, reuse_post_id: Optional[int] = None) -> None:
        """任务闭环：检查 → 补足 → 复查，最多 3 轮；缺口无进展则停止补足该类型

        Args:
            reuse_post_id: 主流程已发的帖子ID，分享帖子任务可直接复用为源帖（少发一帖）
        """
        max_rounds = 3
        stubborn: set[str] = set()
        prev_gaps: Optional[dict] = None
        summary: list[str] = []

        for round_idx in range(1, max_rounds + 1):
            task_data = await self._get_task_data()
            if not task_data:
                self._log_step("任务补足", False, "获取任务列表失败")
                return

            gaps = sb_api.calc_task_gaps(task_data)

            # 无进展检测
            if prev_gaps is not None:
                for key in list(gaps):
                    if gaps[key] > 0 and gaps[key] >= prev_gaps.get(key, 0):
                        stubborn.add(key)
                        self.log.warning(f"[SB] 任务类型[{key}] 补足后缺口未减少，停止补足")
                for key in stubborn:
                    gaps[key] = 0

            if sum(gaps.values()) == 0:
                if stubborn:
                    self._log_step(
                        "任务补足", False,
                        f"无法自动完成: {', '.join(sorted(stubborn))}"
                    )
                else:
                    self._log_step("任务补足", True, "全部可自动化任务已完成")
                return

            self.log.info(f"[SB] 第{round_idx}轮任务缺口: {gaps}")
            await self._execute_fulfillment(gaps, task_data, reuse_post_id)
            reuse_post_id = None        # 主流程帖只复用一次
            prev_gaps = gaps

            if round_idx == max_rounds:
                remaining = [k for k, v in (prev_gaps or {}).items() if v > 0]
                summary = sorted(set(remaining) | stubborn)

        self._log_step("任务补足", False, f"仍有未完成: {', '.join(summary)}")

    async def _execute_fulfillment(self, gaps: dict, task_data: dict,
                                   reuse_post_id: Optional[int] = None) -> None:
        """按缺口执行补足动作"""
        # 1. 签到补足（daily_sign>0 表示今日已签到）
        if gaps["sign"] > 0:
            if (task_data.get("daily_sign") or 0) > 0:
                self.log.info("[SB] 今日已签到，跳过签到补足")
            else:
                for _ in range(gaps["sign"]):
                    try:
                        await sb_api.sign_in(self.client, self.token, self.unique_id)
                    except (NetworkError, SBError):
                        break
                    await self._pause()

        # 2. 共鸣引擎
        for _ in range(gaps["resonance"]):
            try:
                await sb_api.play_resonance_game(self.client, self.token)
            except (NetworkError, SBError):
                break
            await self._pause()

        # 3. 查询战绩
        for _ in range(gaps["stats"]):
            try:
                await sb_api.query_performance(
                    self.client, self.token, self.account_id, self.guid, self.role_id
                )
                await self._pause()
                await sb_api.query_history(self.client, self.token, self.role_id)
            except (NetworkError, SBError):
                break
            await self._pause()

        # 4. 购买
        for _ in range(gaps["buy"]):
            try:
                await sb_api.buy_item(self.client, self.token, self.unique_id)
            except (NetworkError, SBError):
                break
            await self._pause()

        # 5. 发帖补足（每帖同时贡献 发帖/图文帖/浏览/点赞/收藏）
        need_posts = max(
            gaps["publish"], gaps["post_image"], gaps["view"], gaps["like"], gaps["collect"]
        )
        post_count = min(need_posts, self.max_extra_posts)
        for _ in range(post_count):
            with_image = gaps["post_image"] > 0
            post_id = await self._task_create_post(with_image=with_image)
            if not post_id:
                break
            if await self._task_view_post_with_retry(post_id):
                await self._task_like(post_id)
                await self._task_collect(post_id)
                await self._task_comment(post_id)
            await self._task_delete_post(post_id)

            gaps["publish"] = max(0, gaps["publish"] - 1)
            if with_image:
                gaps["post_image"] = max(0, gaps["post_image"] - 1)
            gaps["view"] = max(0, gaps["view"] - 1)
            gaps["like"] = max(0, gaps["like"] - 1)
            gaps["collect"] = max(0, gaps["collect"] - 1)

        remaining = max(gaps["view"], gaps["like"], gaps["collect"], gaps["post_image"])
        if remaining > 0:
            self.log.warning(f"[SB] 新帖不足以覆盖浏览/点赞/收藏，仍有 {remaining} 次未补足")

        # 6. 分享帖子（有主流程帖时复用它作为源帖，不再单独发源帖）
        for _ in range(gaps["share_post"]):
            if not await self._task_share_post(reuse_post_id):
                break
            reuse_post_id = None        # 只复用一次

        # 7. 分享战绩（TASK_ACTION 上报）
        for _ in range(gaps["share_record"]):
            try:
                await sb_api.share_action(
                    self.client, self.token, sb_api.SHARE_ACTION_RECORD
                )
            except (NetworkError, SBError):
                break
            await self._pause()

        # 8. 关注
        if gaps["follow"] > 0:
            await self._task_fulfill_follow(gaps["follow"])

    # ------------------------------------------------------------------
    # 领奖
    # ------------------------------------------------------------------
    async def _task_claim_monthly_rewards(self) -> None:
        """领取月度累计签到奖励（未达天数会失败，属正常）"""
        ids = self.config.get("monthly_reward_ids", [2001, 2002, 2003, 2004]) or []
        if not ids:
            return
        try:
            await sb_api.claim_rewards(self.client, self.token, self.unique_id, ids)
            await self._pause()
        except (NetworkError, SBError) as e:
            self.log.debug(f"[SB] 月度签到奖励领取失败（未达天数属正常）: {e}")

    async def _task_claim_resonance_reward(self) -> None:
        """领取共鸣引擎奖励（固定任务ID）"""
        reward_id = str(self.config.get("resonance_reward_id", "3003") or "").strip()
        if not reward_id:
            return
        try:
            await sb_api.claim_rewards(self.client, self.token, self.unique_id, [reward_id])
            await self._pause()
        except (NetworkError, SBError) as e:
            self.log.debug(f"[SB] 共鸣引擎奖励领取失败: {e}")

    async def _task_claim_rewards(self) -> None:
        """领取已完成的每日任务奖励"""
        task_data = await self._get_task_data()
        if not task_data:
            self._log_step("领取任务奖励", False, "获取任务列表失败")
            return

        claimable = sb_api.pick_claimable_tasks(task_data)
        if not claimable:
            self._log_step("领取任务奖励", True, "暂无可领取任务")
            return

        try:
            ok = await sb_api.claim_rewards(
                self.client, self.token, self.unique_id, claimable
            )
            await self._pause()
            self._log_step("领取任务奖励", ok, f"{len(claimable)} 项")
        except (NetworkError, SBError) as e:
            self._log_step("领取任务奖励", False, str(e))


# ==================== 插件 ====================
@register(PLUGIN_NAME, "Kiriya", "300英雄宅基地每日自动任务（多账号，Token 仅限私聊添加）", "v1.1.0")
class SBUniversePlugin(Star):
    """300英雄宅基地自动任务插件"""

    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self._auto_task: Optional[asyncio.Task] = None
        self._store_lock = asyncio.Lock()
        self._run_lock = asyncio.Lock()     # 防止手动/定时任务并发执行
        # 让 API 层日志走插件的独立 logger
        sb_api.logger = self.logger

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    async def initialize(self) -> None:
        if self.config.get("auto_sign_enable", True):
            self._auto_task = asyncio.create_task(self._auto_sign_loop())
            hour, minute = _parse_clock(self.config.get("auto_sign_time", "08:00"))
            self.logger.info(f"[SB] 每日自动任务已启用，时间 {hour:02d}:{minute:02d}")
        else:
            self.logger.info("[SB] 每日自动任务已关闭（可在插件配置中开启）")

    async def terminate(self) -> None:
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
        return [a for a in accounts if str(a.get("owner", "")) == str(owner)]

    async def _send_message(self, event: AstrMessageEvent, text: str) -> bool:
        """主动向当前会话推送消息

        不走事件结果链：部分环境（astrbot_enhance_mode 等）会在
        after_message_sent 阶段停止事件传播，导致后续 yield 的消息发不出去。
        """
        try:
            await self.context.send_message(
                event.unified_msg_origin, MessageChain().message(text)
            )
            return True
        except Exception as e:
            self.logger.error(f"[SB] 主动发送消息失败: {e}")
            return False

    # ------------------------------------------------------------------
    # 任务执行
    # ------------------------------------------------------------------
    async def _run_account_tasks(self, acc: dict) -> TaskReport:
        """执行单个账号的完整日常任务"""
        role_name = str(acc.get("role_name") or "未知角色")
        token = str(acc.get("token") or "")
        if not token:
            report = TaskReport(role_name=role_name)
            report.add("Token", False, "缺失")
            return report

        client = self._new_client()
        try:
            profile = await fetch_profile(client, token)
        except TokenInvalidError:
            await client.close()
            report = TaskReport(role_name=role_name, token_invalid=True)
            report.add("Token 校验", False, "已失效，请私聊 /sb 添加 重新添加")
            return report
        except (NetworkError, SBError) as e:
            await client.close()
            report = TaskReport(role_name=role_name)
            report.add("Token 校验", False, f"网络异常：{e}")
            return report

        try:
            runner = TaskRunner(
                client, token, profile, self.config, self.logger,
                delay=self.config.get("request_delay", 1.0),
                max_retries=self.config.get("max_retries", 3),
                retry_delay=self.config.get("retry_delay", 5),
                max_extra_posts=self.config.get("max_extra_posts", 5),
                follow_max_pages=self.config.get("follow_candidate_max_pages", 5),
            )
            return await runner.run()
        except Exception as e:      # 单账号异常不影响其他账号
            self.logger.error(f"[SB] 账号 {role_name} 任务异常: {e}", exc_info=True)
            report = TaskReport(role_name=role_name, error=str(e))
            report.add("任务执行", False, f"异常：{e}")
            return report
        finally:
            await client.close()

    async def _run_accounts(self, accounts: list[dict]) -> list[tuple[dict, TaskReport]]:
        """串行执行多个账号，返回 (账号, 报告)"""
        results: list[tuple[dict, TaskReport]] = []
        for acc in accounts:
            results.append((acc, await self._run_account_tasks(acc)))
            await asyncio.sleep(1)
        return results

    @staticmethod
    def _match_account_record(all_accounts: list[dict], acc: dict) -> Optional[dict]:
        """以「账号名称」为唯一标识匹配记录（回退 unique_id / token）"""
        role_name = str(acc.get("role_name") or "")
        if role_name:
            for rec in all_accounts:
                if str(rec.get("role_name") or "") == role_name:
                    return rec
        uid = str(acc.get("unique_id") or "")
        if uid:
            for rec in all_accounts:
                if str(rec.get("unique_id") or "") == uid:
                    return rec
        token = str(acc.get("token") or "")
        if token:
            for rec in all_accounts:
                if rec.get("token") == token:
                    return rec
        return None

    def _mark_invalid_tokens(self, results: list[tuple[dict, TaskReport]],
                             all_accounts: list[dict]) -> list[dict]:
        """标记 Token 失效的账号，返回本次需要推送通知的记录

        每个账号只在「由有效变为失效」时通知一次，之后不再重复打扰；
        标记后再执行任务时会直接跳过该账号，直到用户重新添加新 Token。
        """
        notify_enabled = bool(self.config.get("notify_token_invalid", True))
        today = datetime.now().strftime("%Y-%m-%d")
        to_notify: list[dict] = []

        for acc, report in results:
            if not report.token_invalid:
                continue
            record = self._match_account_record(all_accounts, acc)
            if record is None:
                continue

            was_invalid = bool(record.get("invalid"))
            record["invalid"] = True
            record["invalid_at"] = _now_str()
            record["last_status"] = "invalid"
            record["last_run_date"] = today

            if was_invalid or not notify_enabled:
                continue
            if not str(record.get("umo") or ""):
                self.logger.warning(
                    f"[SB] 账号 {record.get('role_name')} Token 失效，但缺少推送会话"
                )
                continue
            to_notify.append(record)

        return to_notify

    async def _notify_invalid_tokens(self, records: list[dict]) -> None:
        """私聊通知添加者：该账号 Token 已失效"""
        for record in records:
            role_name = record.get("role_name") or "未知角色"
            umo = str(record.get("umo") or "")
            try:
                await self.context.send_message(umo, MessageChain().message(
                    "【300英雄宅基地】⚠️ 账号 Token 已失效\n\n"
                    f"账号名称：{role_name}\n"
                    f"时间：{_now_str()}\n\n"
                    "已停止该账号的自动任务，后续不会再尝试执行。\n"
                    "请重新获取 Token 后私聊发送：\n"
                    "/sb 添加 <新token>\n\n"
                    "账号名称不变时会直接更新 Token，更新后自动恢复。"
                ))
                self.logger.info(f"[SB] 已私聊通知 Token 失效：{role_name}")
            except Exception as e:
                self.logger.error(f"[SB] Token 失效通知发送失败 ({role_name}): {e}")

    def _apply_reports(self, all_accounts: list[dict],
                       results: list[tuple[dict, TaskReport]]) -> None:
        """把执行结果写回账号记录（按 unique_id / token 匹配最新列表中的对象）"""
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

        for acc, report in results:
            candidates = [
                ("uid", str(acc.get("unique_id") or "")),
                ("token", str(acc.get("token") or "")),
            ]
            target = next(
                (index[key] for key in candidates if key[1] and key in index),
                None,
            )
            if target is None:
                continue
            target["role_name"] = report.role_name or target.get("role_name", "")
            target["last_run_date"] = today
            if report.token_invalid:
                target["last_status"] = "invalid"
            elif report.error or report.failed:
                target["last_status"] = "partial"
            else:
                target["last_status"] = "ok"

    @staticmethod
    def _format_reports(results: list[tuple[dict, TaskReport]]) -> str:
        """格式化任务结果为消息文本"""
        today = datetime.now().strftime("%Y-%m-%d")
        lines = [f"【300英雄宅基地】{today}", "━━━━━━━━━━━━"]

        for _, report in results:
            if report.token_invalid:
                header = f"❌ {report.role_name}"
            elif report.failed:
                header = f"⚠️ {report.role_name}"
            else:
                header = f"✅ {report.role_name}"
            lines.append(header)
            for name, ok, detail in report.steps:
                suffix = f"：{detail}" if detail else ""
                lines.append(f"  {'·' if ok else '×'} {name}{suffix}")
            lines.append("")

        total = len(results)
        ok_count = sum(1 for _, r in results if not r.token_invalid and not r.failed)
        lines.append("━━━━━━━━━━━━")
        lines.append(f"账号 {ok_count}/{total} 全部步骤正常")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # 指令
    # ------------------------------------------------------------------
    async def _cmd_sign(self, event: AstrMessageEvent):
        """执行全部日常任务"""
        owner = event.get_sender_id()
        mine = self._owned(await self._load_accounts(), owner)
        # Token 失效的账号已被标记，不再尝试执行
        accounts = [a for a in mine if not a.get("invalid")]
        if not accounts:
            if mine:
                yield event.plain_result(
                    "⚠️ 你添加的账号 Token 均已失效，已停止自动执行。\n"
                    "请重新获取 Token 后私聊发送 /sb 添加 <token> 更新"
                    "（账号名称不变时会直接更新，不会重复添加）。"
                )
            else:
                yield event.plain_result(
                    "你还没有添加账号。\n发送 /sb 添加 <token> 添加（需私聊），详见 /sb帮助。"
                )
            return

        if self._run_lock.locked():
            yield event.plain_result("⏳ 已有任务正在执行，请等当前批次结束后再试。")
            return

        # 长任务先主动推送一条即时反馈（不依赖 yield，避免被 after_message_sent 钩子中断）
        await self._send_message(
            event,
            f"🔄 开始执行日常任务（{len(accounts)} 个账号）\n"
            f"包含签到/发帖/浏览/点赞/收藏/关注/购买/共鸣/分享/领奖，"
            f"预计需要几分钟，完成后会发送结果…",
        )

        async with self._run_lock:
            results = await self._run_accounts(accounts)

            async with self._store_lock:
                all_accounts = await self._load_accounts()
                invalid_to_notify = self._mark_invalid_tokens(results, all_accounts)
                self._apply_reports(all_accounts, results)
                await self._save_accounts(all_accounts)
            await self._notify_invalid_tokens(invalid_to_notify)

        # 结果同样主动推送，避免第二次 yield 被事件钩子拦掉
        text = self._format_reports(results)
        if not await self._send_message(event, text):
            yield event.plain_result(text)

    async def _cmd_add(self, event: AstrMessageEvent, token: str = ""):
        """添加账号（仅限私聊）"""
        # 安全限制：Token 是账号凭据，禁止在群聊/公开场合提交
        if not event.is_private_chat():
            yield event.plain_result(
                "🔒 为防止 Token 泄露，添加账号只能在**私聊**中进行。\n"
                "请私聊机器人发送：/sb 添加 <token>"
            )
            return

        token = token.strip().strip('"').strip("'").replace(" ", "").replace("\n", "")
        if not token:
            yield event.plain_result("用法：/sb 添加 <token>\n获取方式见：/sb 获取token教程")
            return

        if len(token) < 16:
            yield event.plain_result("❌ Token 格式不正确（长度过短），请检查后重试。")
            return

        # 注意：这里不再先 yield「正在验证」。
        # 某些环境（如 astrbot_enhance_mode 插件）会在 after_message_sent 阶段
        # 停止事件传播，导致本次事件的第二次 yield 无法送达（表现为发完提示就没反应）。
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

        duplicate: Optional[dict] = None
        updated = False
        saved = False
        total = 0
        async with self._store_lock:
            accounts = await self._load_accounts()
            # 以「账号名称」为唯一标识匹配已有账号（Token 变更后重新添加即视为更新）
            existing = next(
                (a for a in accounts if str(a.get("role_name") or "") == role_name),
                None,
            )
            if existing is None:
                existing = next(
                    (
                        a for a in accounts
                        if a.get("unique_id") == unique_id or a.get("token") == token
                    ),
                    None,
                )

            if existing is not None and existing.get("token") == token \
                    and not existing.get("invalid"):
                # 同一个仍然有效的 Token，无需重复添加
                duplicate = existing
            elif existing is not None:
                # 账号已存在但 Token 变了（或之前失效）：更新 Token 并恢复执行
                existing.update({
                    "token": token,
                    "unique_id": unique_id,
                    "role_name": role_name,
                    "owner": owner,
                    "umo": event.unified_msg_origin,
                    "invalid": False,
                    "invalid_at": "",
                    "last_status": "",
                    "last_run_date": "",
                    "updated_at": _now_str(),
                })
                saved = await self._save_accounts(accounts)
                updated = True
                total = len(accounts)
            else:
                accounts.append({
                    "token": token,
                    "unique_id": unique_id,
                    "role_name": role_name,
                    "owner": owner,
                    "umo": event.unified_msg_origin,
                    "added_at": _now_str(),
                    "invalid": False,
                    "invalid_at": "",
                    "last_run_date": "",
                    "last_status": "",
                })
                saved = await self._save_accounts(accounts)
                total = len(accounts)

        if duplicate is not None:
            yield event.plain_result(
                f"⚠️ 账号「{duplicate.get('role_name') or role_name}」的 Token 与列表中一致且有效，无需重复添加。"
            )
            return

        if not saved:
            yield event.plain_result("❌ 保存失败，请查看 AstrBot 日志。")
            return

        # 添加结果仅回给操作者本人（本指令已限定私聊，回复即为私聊消息）
        role_id = profile.get("role_id") or "-"
        account_id = profile.get("account_id") or "-"
        title = "已更新 Token" if updated else "添加成功"
        tip = "该账号已恢复自动执行。" if updated else "发送 /sb 签到 执行日常任务。"
        yield event.plain_result(
            f"✅ {title}！\n"
            f"账号名称：{role_name}\n"
            f"角色ID：{role_id}\n"
            f"账号ID：{account_id}\n"
            f"Token：{_mask_token(token)}\n"
            f"当前共 {total} 个账号。\n"
            f"{tip}"
        )

    async def _cmd_list(self, event: AstrMessageEvent):
        """查看已添加的全部账号"""
        accounts = await self._load_accounts()
        if not accounts:
            yield event.plain_result(
                "还没有添加任何账号。\n发送 /sb 添加 <token> 添加（需私聊）。"
            )
            return

        today = datetime.now().strftime("%Y-%m-%d")
        lines = [f"【已添加账号】共 {len(accounts)} 个", ""]
        for index, acc in enumerate(accounts, 1):
            if acc.get("invalid"):
                status = "❌ Token 已失效（已停止执行）"
            else:
                status = {
                    "ok": "今日已执行",
                    "partial": "今日部分失败",
                }.get(acc.get("last_status"), "今日未执行")
                if acc.get("last_run_date") != today:
                    status = "今日未执行"
            lines.append(
                f"{index}. {acc.get('role_name') or '未知角色'}\n"
                f"   Token：{_mask_token(acc.get('token', ''))}｜{status}"
            )
        lines.append("\n/sb 签到 执行日常任务，/sb 删除 <序号> 删除账号")
        yield event.plain_result("\n".join(lines))

    async def _cmd_del(self, event: AstrMessageEvent, target: str = ""):
        """删除账号：/sb 删除 <序号>（序号同 /sb 列表）"""
        target = target.strip()
        if not target:
            yield event.plain_result("用法：/sb 删除 <序号>\n序号可通过 /sb 列表 查看。")
            return

        removed: Optional[dict] = None
        saved = False
        remaining = 0
        has_accounts = True

        async with self._store_lock:
            accounts = await self._load_accounts()
            if not accounts:
                has_accounts = False
            else:
                # 序号与 /sb 列表 一致（全局序号）
                if target.isdigit():
                    index = int(target)
                    if 1 <= index <= len(accounts):
                        removed = accounts[index - 1]
                if removed is None:
                    removed = next(
                        (a for a in accounts if str(a.get("role_name", "")) == target),
                        None,
                    )

                if removed is not None:
                    removed_token = removed.get("token")
                    accounts = [a for a in accounts if a.get("token") != removed_token]
                    saved = await self._save_accounts(accounts)
                    remaining = len(accounts)

        if not has_accounts:
            yield event.plain_result("还没有添加任何账号。")
            return

        if removed is None:
            yield event.plain_result(
                f"❌ 未找到账号「{target}」。\n发送 /sb 列表 查看序号后再试。"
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
    # 指令统一入口：/sb <关键字> [参数]
    # ------------------------------------------------------------------
    @staticmethod
    def _extract_args(event: AstrMessageEvent, keyword: str = "") -> str:
        """取出 /sb 之后的参数文本

        AstrBot 按空格切分命令参数，长参数（如 token）有被截断的风险，
        因此优先从完整消息文本中剥离命令前缀，取不到时回退到注入的 keyword。
        """
        raw = str(event.get_message_str() or "").strip()
        parsed = ""
        lower = raw.lower()
        # 兼容 /sb、#sb（部分用户/配置使用 # 作为命令前缀）与裸 sb
        for prefix in ("/sb", "#sb", "sb"):
            if lower.startswith(prefix):
                parsed = raw[len(prefix):].strip()
                break

        injected = str(keyword or "").strip()
        if not injected:
            return parsed
        # 两者取更完整的一个
        return max((parsed, injected), key=len)

    @filter.command("sb")
    async def sb_entry(self, event: AstrMessageEvent, keyword: str = ""):
        """统一入口：/sb 签到 | 列表 | 添加 <token> | 删除 <序号> | 获取token教程"""
        event.stop_event()

        args = self._extract_args(event, keyword)
        parts = args.split(maxsplit=1)
        sub = parts[0].strip().lower() if parts else ""
        arg = parts[1].strip() if len(parts) > 1 else ""

        if sub in ("", "帮助", "help", "?", "菜单", "指令"):
            yield event.plain_result(HELP_TEXT)
            return

        if sub in ("教程", "token", "获取token", "获取token教程", "token教程", "gettoken"):
            yield event.plain_result(TOKEN_TUTORIAL)
            return

        if sub in ("签到", "sign", "任务", "task"):
            async for result in self._cmd_sign(event):
                yield result
            return

        if sub in ("添加", "add"):
            async for result in self._cmd_add(event, arg):
                yield result
            return

        if sub in ("列表", "list", "ls"):
            async for result in self._cmd_list(event):
                yield result
            return

        if sub in ("删除", "del", "delete", "rm", "移除"):
            async for result in self._cmd_del(event, arg):
                yield result
            return

        yield event.plain_result(f"❓ 未识别的指令：{parts[0] if parts else args}\n\n{HELP_TEXT}")

    # ------------------------------------------------------------------
    # 每日自动任务
    # ------------------------------------------------------------------
    async def _auto_sign_loop(self) -> None:
        """每天在配置时间执行完整日常任务"""
        while True:
            try:
                hour, minute = _parse_clock(self.config.get("auto_sign_time", "08:00"))
                now = datetime.now()
                target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
                if target <= now:
                    target += timedelta(days=1)

                wait_seconds = (target - now).total_seconds()
                self.logger.info(
                    f"[SB] 下次自动任务：{target.strftime('%Y-%m-%d %H:%M:%S')}"
                    f"（{wait_seconds / 3600:.1f} 小时后）"
                )
                await asyncio.sleep(wait_seconds)

                await self._run_auto_tasks()

            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.logger.error(f"[SB] 自动任务循环异常: {e}")
                await asyncio.sleep(60)

    async def _run_auto_tasks(self) -> None:
        """执行所有账号的自动任务，并按用户推送到各自私聊会话"""
        accounts = await self._load_accounts()
        if not accounts:
            self.logger.info("[SB] 没有已添加的账号，跳过自动任务")
            return

        today = datetime.now().strftime("%Y-%m-%d")
        # Token 已失效的账号不再尝试执行，等待用户重新添加
        invalid_accounts = [a for a in accounts if a.get("invalid")]
        pending = [
            a for a in accounts
            if not a.get("invalid")
            and not (a.get("last_run_date") == today and a.get("last_status") == "ok")
        ]
        if invalid_accounts:
            self.logger.info(
                f"[SB] 跳过 {len(invalid_accounts)} 个 Token 已失效的账号"
                f"（{'、'.join(str(a.get('role_name')) for a in invalid_accounts)}）"
            )
        if not pending:
            self.logger.info("[SB] 没有需要执行的账号（今日已执行或 Token 失效）")
            return

        if self._run_lock.locked():
            self.logger.warning("[SB] 已有任务在执行，本次自动任务跳过")
            return

        async with self._run_lock:
            self.logger.info(f"[SB] 开始自动任务，共 {len(pending)} 个账号")
            results = await self._run_accounts(pending)

            async with self._store_lock:
                all_accounts = await self._load_accounts()
                invalid_to_notify = self._mark_invalid_tokens(results, all_accounts)
                self._apply_reports(all_accounts, results)
                await self._save_accounts(all_accounts)
            await self._notify_invalid_tokens(invalid_to_notify)

        self.logger.info("[SB] 自动任务完成：\n" + self._format_reports(results))

        # 自动任务默认不推送结果（只写日志）；需要推送时把配置 push_result 打开
        if not self.config.get("push_result", False):
            self.logger.info("[SB] 自动任务结果仅记录日志（push_result 未开启）")
            return

        # 按用户分组推送，避免把别人的账号信息发给你
        grouped: dict[str, list[tuple[dict, TaskReport]]] = {}
        for acc, report in results:
            umo = str(acc.get("umo", ""))
            if umo:
                grouped.setdefault(umo, []).append((acc, report))

        for umo, group in grouped.items():
            try:
                await self.context.send_message(
                    umo, MessageChain().message(self._format_reports(group))
                )
            except Exception as e:
                self.logger.error(f"[SB] 推送结果失败 ({umo}): {e}")
