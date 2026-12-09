# 300英雄宅基地签到（AstrBot 插件）

每日自动签到插件，支持多账号。由 [sb-universe](https://github.com/TokikiriNanaya/sb-universe) 脚本项目移植重构而来，**只保留签到链路**，去掉了发帖、点赞、关注等社区任务。

## ✨ 功能

- 🔐 **Token 仅限私聊添加**：Token 等同于账号登录凭据，群聊中一律拒绝，避免泄露
- 👤 **账号隔离**：每个用户只能查看/删除自己添加的账号，互不干扰
- 🔁 **多账号支持**：一个用户可添加多个账号，串行签到避免风控
- ⏰ **每日自动签到**：定时执行，结果自动推送到你的私聊（走 AstrBot 自带推送）
- 🎁 **奖励自动领取**：签到后自动领取已达成的任务奖励与月度累计签到奖励
- 📅 **当天去重**：同一天重启 AstrBot 不会重复签到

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
| `/sb添加 <token>` | `sbadd` | 添加账号（**仅私聊**） |
| `/sb列表` | `sblist` | 查看我添加的账号，Token 脱敏（**仅私聊**） |
| `/sb删除 <序号>` | `sbdel` | 删除账号，也支持按角色名（**仅私聊**） |
| `/sb签到` | `sbsign` | 立即签到我的账号 |
| `/sb帮助` | `sbhelp` | 查看帮助 |

## 🔑 获取 Token

1. 浏览器打开 https://300universe.tygms.com 并完成登录
2. `F12` → Network（网络）→ 任选一条请求
3. 在 Request Headers 或请求体中找到 `token`（32 位字符串）并复制
4. 私聊机器人：`/sb添加 <token>`

> Token 会在插件中添加时校验有效性，无效/过期会直接拒绝保存。

## ⚙️ 配置

在 AstrBot WebUI → 插件 → 300英雄宅基地签到 → 配置：

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `auto_sign_enable` | bool | `true` | 是否每天自动签到 |
| `auto_sign_time` | string | `08:00` | 自动签到时间（24 小时制，服务器时区） |
| `push_result` | bool | `true` | 自动签到完成后推送到添加账号的私聊 |
| `monthly_reward_ids` | list | `[2001,2002,2003,2004]` | 月度累计签到奖励 ID，留空关闭 |
| `api_base_url` | string | `https://300zjd.tygms.cn/` | API 地址，一般无需修改 |
| `request_timeout` | int | `30` | 请求超时（秒） |
| `max_retries` | int | `3` | 网络失败重试次数 |
| `retry_delay` | int | `5` | 重试间隔（秒） |

## 🔒 安全说明

- **Token 只通过私聊提交**，群聊中 `/sb添加` 会被直接拒绝并提示私聊操作
- `/sb列表` 中 Token 仅显示 `abcd****wxyz` 形式
- 账号数据保存在 AstrBot 插件 KV 存储中，不写入插件目录，插件更新不会丢失
- 账号按添加者隔离，其他用户无法看到或删除你的账号

## 🗂️ 项目结构

```
astrbot_plugin_sb_universe/
├── main.py              # 插件主体：指令、账号管理、定时签到
├── sb_api.py            # 异步 API 层：登录验证、签到、领奖
├── metadata.yaml        # 插件元数据
├── _conf_schema.json    # 插件配置项定义
├── requirements.txt     # 依赖
└── README.md
```

## 🏗️ 与脚本版的关系

本插件移植自 [sb-universe](https://github.com/TokikiriNanaya/sb-universe)：

| | 脚本版 sb-universe | 本插件 |
|---|---|---|
| 运行方式 | 本地 Python + 定时任务 | AstrBot 插件 |
| 功能范围 | 签到 + 发帖/点赞/关注/浏览等完整日常任务 | 仅签到 + 领奖 |
| 通知方式 | OneBot HTTP 推送（需额外配置） | AstrBot 自带会话推送 |
| 账号管理 | config.yaml 手写 | 聊天指令添加，KV 存储 |
| 网络层 | requests（同步） | aiohttp（异步） |

接口常量与参数来自前端源码逆向与实测抓包，接口行为与脚本版保持一致。

## 📝 更新日志

### v1.0.0

- 从 sb-universe 脚本移植为 AstrBot 插件
- 支持多账号、私聊限定添加、账号隔离、定时自动签到与结果推送

## 📄 许可证

AGPL-3.0
