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
- 🔐 **Token 仅限私聊添加**：Token 等同于账号登录凭据，群聊中一律拒绝；其余指令不限场合
- 🚨 **Token 失效处理**：检测到失效即标记该账号、私聊通知添加者，并停止后续执行，直到重新添加新 Token
- 🏷️ **账号名称回显**：添加成功会返回账号名称、角色ID、账号ID 与脱敏 Token
- ⏰ **每日定时**：结果自动推送到添加账号的私聊（走 AstrBot 自带推送）
- 📅 **当天去重**：同一天重启 AstrBot 不会重复执行

## 📦 安装

1. 在 AstrBot WebUI 的「插件」页面安装，或手动放入：

```bash
cd AstrBot/data/plugins
git clone https://github.com/TokikiriNanaya/astrbot_plugin_sb_universe
```

2. 重启 AstrBot 或在插件页点击重载
3. 私聊机器人发送 `/sb 添加 <token>` 添加账号

依赖：`aiohttp`（AstrBot 已内置）

## 💬 指令

所有指令统一以 `/sb` + 空格 + 关键字 的形式发送。

| 指令 | 说明 |
|------|------|
| `/sb 签到` | 执行**全部**日常任务（耗时几分钟） |
| `/sb 添加 <token>` | 添加账号（**仅私聊**）；同名账号会更新 Token 并恢复执行 |
| `/sb 列表` | 查看所有已添加账号，Token 脱敏 |
| `/sb 删除 <序号>` | 按序号删除账号（序号同列表），也支持按账号名称 |
| `/sb 获取token教程` | 查看 Token 获取方法（含控制台一键提取脚本） |
| `/sb 帮助` | 查看帮助（只发 `/sb` 也可以） |

> 只有「添加」需要在私聊中进行，其余指令群聊/私聊都可以。
> `/sb 签到` 就是完整日常流程（签到、发帖、点赞、关注、购买、共鸣、分享、领奖等），没有另外的"快速签到"。

## 🔑 获取 Token

发送 `/sb 获取token教程` 可直接查看教程，步骤：

1. 打开浏览器
2. 登录 300 宇宙 https://300universe.tygms.com/
3. 按 `F12` 打开开发者工具，切到「控制台 / Console」
4. 粘贴下面这段代码并回车：

```javascript
javascript:(()=>{try{const v=localStorage.getItem('ClientToken');if(!v){alert('未找到 ClientToken！请先登录300宇宙，再重试。');return;}const t=document.createElement('textarea');t.value=v;document.body.appendChild(t);t.select();const ok=document.execCommand('copy');t.remove();if(ok)alert('获取成功！ClientToken已复制到剪贴板。');else prompt('请手动复制：',v);}catch(e){alert('获取失败：'+e.message)}})();
```

5. 提示「获取成功」即已复制到剪贴板（若弹出输入框请手动复制其中内容）
6. 私聊机器人发送：`/sb 添加 <token>`

> Token 会在添加时校验有效性，无效/过期会直接拒绝保存。
> 若 Token 之后失效，插件会自动标记并私聊通知你，重新用 `/sb 添加` 提交新 Token 即可恢复。
>
> ⚠️ **300 宇宙重复登录会顶号**：同一账号在其它浏览器/设备再次登录，会让旧 Token 立即失效。
> 获取 Token 后请勿再次登录；若确实重新登录了，需要重新获取 Token 并用 `/sb 添加` 更新。

## ⚙️ 配置

在 AstrBot WebUI → 插件 → 300英雄宅基地 → 配置：

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `auto_sign_enable` | bool | `true` | 是否每天自动执行完整任务 |
| `auto_sign_time` | string | `08:00` | 自动执行时间（24 小时制，服务器时区） |
| `push_result` | bool | `true` | 完成后推送到添加账号的私聊 |
| `monthly_reward_ids` | list | `["2001","2002","2003","2004"]` | 月度累计签到奖励 ID（字符串列表），清空则不领取 |
| `notify_token_invalid` | bool | `true` | Token 失效时私聊通知添加者 |
| `resonance_reward_id` | string | `3003` | 共鸣引擎奖励任务 ID，留空关闭 |
| `request_delay` | float | `1.0` | 任务步骤间隔（秒），过小易触发风控 |
| `max_extra_posts` | int | `5` | 补足时最多额外发帖数 |
| `follow_candidate_max_pages` | int | `5` | 关注任务查找候选作者的最大翻页数 |
| `api_base_url` | string | `https://300zjd.tygms.cn/` | API 地址，一般无需修改 |
| `request_timeout` | int | `30` | 请求超时（秒） |
| `max_retries` | int | `3` | 网络/发帖失败重试次数 |
| `retry_delay` | int | `5` | 重试间隔（秒） |

## 🔒 安全说明

- **只有「添加账号」强制私聊**，群聊中 `/sb添加` 会被直接拒绝；其他指令不限
- `/sb列表` 展示**全部**已添加账号（账号名称 + 脱敏 Token），不区分添加者
- `/sb删除` 按列表中的序号删除，群聊中同样可用（请自行控制群成员权限）
- Token 在列表与添加回显中仅显示 `abcd****wxyz` 形式
- 账号数据保存在 AstrBot 插件 KV 存储，不写入插件目录，插件更新不会丢失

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

> 开发阶段版本号固定为 v1.0.0，不再随每次改动递增。

### 未发布

- ✨ 指令统一为 `/sb` + 空格 + 关键字 的形式（如 `/sb 签到`、`/sb 添加 <token>`）
- ✨ 新增 `/sb 获取token教程`：含控制台一键提取 ClientToken 的脚本
- 🎛️ 版本号固定为 v1.0.0（开发阶段不做版本迭代）

### v1.3.0

- 🚨 新增 Token 失效处理：检测到失效后标记账号（`invalid`）、私聊通知添加者一次，并停止该账号后续执行
- 🔄 重新添加同名账号的 Token 即视为更新，自动清除失效标记并恢复执行（以账号名称为唯一标识）
- 🎛️ 新增配置项 `notify_token_invalid`（默认开启）
- 🐛 修复「月度累计签到奖励ID」配置项一直 loading：`list` 类型仅支持字符串数组，且 `editor_mode` 只适用于 `text` 类型

### v1.2.0

- 🔧 仅「添加账号」限制私聊，其余指令（签到/列表/删除）群聊也可使用
- 🏷️ 添加账号时回显账号名称、角色ID、账号ID 与脱敏 Token
- 📋 `/sb列表` 改为列出全部已添加账号（名称 + 脱敏 Token），不再按添加者过滤
- 🔁 取消"快速签到"与"完整任务"的区分：`/sb签到` 即执行全部日常任务，`/sb任务` 作为别名保留

### v1.1.0

- ✨ 补齐完整日常任务：查询战绩、共鸣引擎、发帖（含图文帖）、浏览、点赞、收藏、评论、关注、购买、分享帖子/战绩、任务缺口闭环补足
- ✨ 移植发帖幂等确认、任务帖清理、关注后即时取关、无进展检测
- 🎛️ 新增 `request_delay` / `max_extra_posts` / `follow_candidate_max_pages` / `resonance_reward_id` 配置

### v1.0.0

- 从 sb-universe 脚本移植为 AstrBot 插件（仅签到链路）

## 📄 许可证

AGPL-3.0
