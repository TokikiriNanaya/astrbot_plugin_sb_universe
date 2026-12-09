# 300英雄宅基地自动任务（AstrBot 插件）

每日自动完成宅基地日常任务，支持多账号。由 [sb-universe](https://github.com/TokikiriNanaya/sb-universe) 脚本项目完整移植重构而来，**功能与脚本版一致**。

## ✨ 功能

一次执行即可完成当日全部日常：

| 任务 | 说明 |
|------|------|
| 签到 | 领取签到礼包 |
| 查询战绩 | 战绩与历史战绩查询 |
| 共鸣引擎 | 游玩共鸣引擎并领取奖励 |
| 发帖 | 普通帖 / **图文帖**（自动上传内置图片） |
| 浏览 / 点赞 / 收藏 / 评论 | 全部在本次新发的帖子上完成，随后删除 |
| 关注 | 从社区帖子动态挑选真实作者，关注后**即时取关**，账号不残留关注 |
| 购买道具 | 任务固定商品 |
| 分享帖子 | 发源帖 → 转发 → 删除两帖 |
| 分享战绩 | 任务动作上报 |
| 领奖 | 每日任务奖励、月度累计签到奖励、共鸣引擎奖励 |

其他特性：

- 🔁 **任务闭环补足**：检查今日任务缺口 → 补足 → 复查，最多 3 轮；某类型补足后缺口无进展会自动停止，不无限重试
- 🧹 **帖子自动清理**：只删除脚本生成的任务帖（标题+简介双重校验），不会误删你的帖子；发帖超时会先确认是否已发布，避免重复发帖
- 🔐 **Token 仅限私聊添加**：Token 等同于账号登录凭据，群聊中一律拒绝
- 👤 **账号隔离**：每个用户只能查看/删除自己添加的账号
- ⏰ **每日定时**：结果自动推送到你的私聊（走 AstrBot 自带推送）
- 📅 **当天去重**：同一天重启 AstrBot 不会重复执行

## 📦 安装

1. 在 AstrBot WebUI 的「插件」页面安装，或手动放入：

```bash
cd AstrBot/data/plugins
git clone https://github.com/TokikiriNanaya/astrbot_plugin_sb_universe
```

2. 重启 AstrBot 或在插件页点击重载
3. 私聊机器人发送 `/sb添加 <token>` 添加账号

依赖：`aiohttp`（AstrBot 已内置）

## 💬 指令

| 指令 | 别名 | 说明 |
|------|------|------|
| `/sb任务` | `sbtask` | 执行完整日常任务（耗时几分钟） |
| `/sb签到` | `sbsign` | 只做签到 + 领奖（快速） |
| `/sb添加 <token>` | `sbadd` | 添加账号（**仅私聊**） |
| `/sb列表` | `sblist` | 查看我添加的账号，Token 脱敏（**仅私聊**） |
| `/sb删除 <序号>` | `sbdel` | 删除账号，也支持按角色名（**仅私聊**） |
| `/sb帮助` | `sbhelp` | 查看帮助 |

> `/sb任务` 与定时任务都会跑完整流程；只想快速拿签到奖励时用 `/sb签到`。

## 🔑 获取 Token

1. 浏览器打开 https://300universe.tygms.com 并完成登录
2. `F12` → Network（网络）→ 任选一条请求
3. 在 Request Headers 或请求体中找到 `token`（32 位字符串）并复制
4. 私聊机器人：`/sb添加 <token>`

> Token 会在添加时校验有效性，无效/过期会直接拒绝保存。

## ⚙️ 配置

在 AstrBot WebUI → 插件 → 300英雄宅基地 → 配置：

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `auto_sign_enable` | bool | `true` | 是否每天自动执行完整任务 |
| `auto_sign_time` | string | `08:00` | 自动执行时间（24 小时制，服务器时区） |
| `push_result` | bool | `true` | 完成后推送到添加账号的私聊 |
| `monthly_reward_ids` | list | `[2001,2002,2003,2004]` | 月度累计签到奖励 ID，留空关闭 |
| `resonance_reward_id` | string | `3003` | 共鸣引擎奖励任务 ID，留空关闭 |
| `request_delay` | float | `1.0` | 任务步骤间隔（秒），过小易触发风控 |
| `max_extra_posts` | int | `5` | 补足时最多额外发帖数 |
| `follow_candidate_max_pages` | int | `5` | 关注任务查找候选作者的最大翻页数 |
| `api_base_url` | string | `https://300zjd.tygms.cn/` | API 地址，一般无需修改 |
| `request_timeout` | int | `30` | 请求超时（秒） |
| `max_retries` | int | `3` | 网络/发帖失败重试次数 |
| `retry_delay` | int | `5` | 重试间隔（秒） |

## 🔒 安全说明

- **Token 只通过私聊提交**，群聊中 `/sb添加` 会被直接拒绝
- `/sb列表` 中 Token 仅显示 `abcd****wxyz` 形式
- 账号数据保存在 AstrBot 插件 KV 存储，不写入插件目录，插件更新不会丢失
- 账号按添加者隔离，其他用户无法看到或删除你的账号

## 🗂️ 项目结构

```
astrbot_plugin_sb_universe/
├── main.py              # 插件主体：指令、账号管理、任务编排、定时执行
├── sb_api.py            # 异步 API 层：全部接口封装与任务缺口分析
├── metadata.yaml        # 插件元数据
├── _conf_schema.json    # 插件配置项定义
├── requirements.txt     # 依赖
└── README.md
```

## 🏗️ 与脚本版的关系

| | 脚本版 sb-universe | 本插件 |
|---|---|---|
| 运行方式 | 本地 Python + 系统定时任务 | AstrBot 插件 |
| 功能范围 | 完整日常任务 | **完整日常任务（一致）** |
| 通知方式 | OneBot HTTP 推送（需额外配置） | AstrBot 自带会话推送 |
| 账号管理 | config.yaml 手写 | 聊天指令添加，KV 存储 |
| 网络层 | requests（同步） | aiohttp（异步） |

接口常量与参数来自前端源码逆向与实测抓包，接口行为与脚本版保持一致；
关注任务、图文帖、发帖幂等确认、任务无进展检测等细节逻辑也已一并移植。

## 📝 更新日志

### v1.1.0

- ✨ 补齐完整日常任务：查询战绩、共鸣引擎、发帖（含图文帖）、浏览、点赞、收藏、评论、关注、购买、分享帖子/战绩、任务缺口闭环补足
- ✨ 新增 `/sb任务` 指令；`/sb签到` 保留为快速签到
- ✨ 移植发帖幂等确认、任务帖清理、关注后即时取关、无进展检测
- 🎛️ 新增 `request_delay` / `max_extra_posts` / `follow_candidate_max_pages` / `resonance_reward_id` 配置

### v1.0.0

- 从 sb-universe 脚本移植为 AstrBot 插件（仅签到链路）

## 📄 许可证

AGPL-3.0
