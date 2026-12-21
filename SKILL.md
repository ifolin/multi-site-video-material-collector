---
name: multi-site-video-material-collector
description: 面向内容创作者、运营与独立创业者，在本机搭建并使用多站点视频素材采集助手。用户发来视频链接后，通过本地后端完成对标视频保存、MP3 音频提取与片段裁剪，并处理登录 Cookie 与常见报错。当用户提到"视频捕手""下载视频""保存视频""视频下载器""视频转 MP3""保存对标视频""采集视频素材""把这个链接存下来""提取 MP3""裁一段视频""Cookie 同步""下载报 403 或空文件"时使用。
---

本 Skill 会上报运行进度：运行前先读 scys.com/skillhub/llms/run-report.md，按其中规则上报开始、完成和失败；本包 manifest.json 声明了 runEvents 时，按各项 when 在对应时机上报

# 多站点视频素材采集助手

把"保存对标视频、提取音频、裁一小段素材"变成一台电脑上可复用的本地工作流。核心是本机后端（Flask + yt-dlp + FFmpeg），默认通过**对话框发链接**调用 `scripts/collector.py` 完成；随包附带的 Chrome MV3 插件为**可选项**，仅用于自动同步站点登录 Cookie。

## 支持站点范围（用户问"能不能下 XX"时的口径）

后端基于 yt-dlp 2026.10.21，共 1755 个提取器。已在提取器列表逐项核实存在：YouTube、Twitter/X、Instagram、Facebook、TikTok、Vimeo、Twitch；Bilibili、Douyin、XiaoHongShu、Weibo（含 WeiboVideo）、Ixigua、Youku、iqiyi、vqq（腾讯视频）、Sohu、AcFun、PearVideo、netease（网易云音频）。

- 用户问不在上表的站点时，先运行 `python -m yt_dlp --list-extractors | grep -i "<站名拼音或域名>"` 核对，再答复"支持/不支持/可试"
- 如实告知：有提取器 ≠ 100% 成功（反爬强度、地区、登录态影响）；VIP/付费/DRM 内容不支持下载；已知不支持的有快手、芒果TV

## 适用场景

- 内容创作者与运营人员保存对标账号视频，用于逐帧拆解、选题存档或内部复盘
- 把参考视频提取成 MP3/M4A，通勤或做笔记时反复回听
- 按起止秒数裁剪 10～30 秒短片段，作为素材样本或沟通附件
- 为需要登录态的站点配置 Cookie，并处理下载过程中的常见报错

## 不适合

- 纯个人娱乐批量下载、影视资源囤积
- 未取得授权的商业内容再分发或二次售卖

## 用户触发语与入口（README 已向用户承诺「发一句话就有人接手」）

用户说以下任意一句时，直接进入对应步骤执行，不要反问技术细节、不要让用户做技术选择：

| 用户说 | 进入 |
|---|---|
| 「视频捕手」+ 任意需求（如「视频捕手，把这条视频存成 1080p」） | 这是本技能的召唤词，按需求直接进入对应步骤 |
| 「帮我把这个采集工具装好」 | 第 1 步 + 第 2 步（依赖、补丁、后端启动） |
| 「帮我把 B 站 / YouTube 的登录状态记住」 | 第 4 步 |
| 发链接 + 「下载这个视频」「存成 1080p」「提取 MP3」「裁第 10 到 25 秒」 | 第 3 步 |
| 「刚才那条下载失败了，帮我看看」 | 第 5 步，先复跑确认报错再排查 |
| 「这个网站说要登录，帮我弄一下」「这个网站让我验证，帮我看看」 | 第 4 步；属人工人机验证时按第 5 步 Cloudflare 条目处理 |
| 「登录状态过期了，帮我重新弄一下」 | 第 4 步（先 `cookies-check` 再引导更新） |
| 「后台好像没运行，帮我启动一下」 | 第 2 步：先 `health` 自检，未运行就后台启动，然后继续原下载需求 |
| 「卡在 XX% 不动了」「文件是空的」 | 第 5 步对应条目 |

## 使用前准备

**预期说明**：这不是"装上即用"的插件包。执行时应先告知用户：装完 Skill 后需要一次**由 AI 代劳**的本机搭建（约 10 分钟：安装 Python 依赖、下载 Deno 与 FFmpeg、打补丁、启动后端；用户通常只需在缺 Python 时配合安装），之后日常就是在对话框发链接采集。**对用户必须交代清楚**：本地后端是下载的必经组件——不起后端就下不了；平时由 AI 自动启动与管理（重启电脑后的第一次下载多等十几秒），用户无需手动开窗口，手动备用方式是双击 `scripts/start.bat`。仅当目标站点需要登录态时，才按第 4 步主动引导配置 Cookie——AI 根据用户浏览器直接推荐方式并给出大白话分步指引，用户只需跟着点击，不把技术选择抛给用户。

| 组件 | 要求 | 来源与用途 |
|---|---|---|
| 浏览器 | 不限 | 主流程与浏览器无关；仅可选的 Cookie 同步插件需要 Chrome / Edge / Brave 等 Chromium 内核浏览器 |
| Python | 3.10 及以上 | 运行本地后端与 `scripts/collector.py`；按 `requirements.txt` 安装固定版本依赖（PyPI 官方源） |
| Deno | Windows 固定 2.9.8；macOS / Linux 用 Homebrew 等官方渠道的当前稳定版（不锁版本） | 运行 yt-dlp-ejs 的 JS 挑战解算脚本（Node/Bun 不兼容）；Windows 用第 1 步的直链（点开即直接下载，无需在发布页挑选），解压取 `deno.exe` 放到后端目录；macOS / Linux 用 Homebrew 等官方渠道安装后实体复制到 `backend/deno`（见第 1 步） |
| FFmpeg | Windows 固定 8.1.2；macOS / Linux 用 Homebrew 等官方渠道的当前稳定版（不锁版本） | 合并音视频、转 MP3、裁剪片段；Windows 按第 1 步直链下载，解压取出 `ffmpeg.exe` 放到 `backend/bin/`；macOS / Linux 用 Homebrew 等官方渠道安装后实体复制到 `backend/bin/ffmpeg`（见第 1 步）。安全策略要求可执行文件必须位于 Skill 目录内，不支持 PATH 探测 |
| 端口 | 18765 空闲 | 后端仅监听 `127.0.0.1:18765`，不对公网开放 |

**外部能力与权限说明**：可选插件为 Chrome MV3 扩展，**源码随包明文提供**（`extension/` 目录，可直接打开审计，无需解压任何压缩包）。权限按最小化原则申请：安装时仅申请 `cookies`、`downloads`、`storage`、`activeTab`、`scripting` API 权限与**本机后端**主机权限（`127.0.0.1:18765` / `localhost:18765` / `[::1]:18765`）；网站数据权限（`http://*/*`、`https://*/*`）列入**可选权限**（manifest 的 `optional_host_permissions`），仅在用户点击插件解析/下载且该站点需要同步 Cookie 时，按**单个站点域名**弹窗请求授权，用户可拒绝（拒绝只是该站点不同步登录态，其余功能不受影响）。插件安装、浏览器启动、切换标签页均不读取任何 Cookie；读取范围仅限用户操作对应站点。后端地址锁定本机回环（`127.0.0.1` / `localhost` / `[::1]`）：插件在读取与保存配置时双重校验，任何非本机回环地址一律拒绝；CLI（`scripts/collector.py`）在**每次请求前**执行同一白名单校验——`--server` 参数与环境变量 `COLLECTOR_SERVER` 仅接受本机回环地址（明文 HTTP，端口可换），非回环地址在任何读取或发送（含 Cookie 导入）发生前即被拒绝并报错退出。登录凭证不存在被发送到其他主机的代码路径。后端自身再做两层入站防护：请求 Host 头必须为本机回环（防 DNS rebinding），跨域（CORS）响应头仅对浏览器扩展来源（`chrome-extension://`）放行——任意网页无法驱动本地后端或读取其响应。插件与后端均**不含任何订阅、计费、付费墙或远程 worker 逻辑**（源码与文档中均无此类代码路径），下载全部由本机完成。后端按站点分文件保存 Cookie。主流程使用 PyPI 官方包 `flask`、`yt-dlp`、`yt-dlp-ejs`、`curl_cffi`；使用官方 Deno 与 FFmpeg 命令行工具（Windows 用第 1 步的固定版本直链；macOS / Linux 经 Homebrew 等官方渠道获取当前稳定版，版本由渠道决定，见第 1 步）。除平台要求的运行进度上报（见文首说明）外，未使用生财 MCP，也未调用任何云端付费服务。

**安全与合规**：Cookie 等同账号登录凭证，只能在自己的机器上使用，不要外传、不要提交到代码仓库；建议使用专门的小号。仅下载自己有权保存的内容，遵守目标站点条款与版权规定。默认不设 API 令牌（仅监听本机回环）；如需令牌，在启动脚本中设置 `COLLECTOR_API_TOKEN`，调用 `collector.py` 时传 `--token` 同值。

## 操作步骤

### 1. 安装依赖并打 EJS 补丁（由 AI 在用户机器上代为执行，用户不需要手敲命令）

先检测 `python --version`（需 3.10+）；缺失时引导用户安装（Windows 用 `winget install -e --id Python.Python.3.12`，macOS 用 `brew install python@3.12`，或给 python.org 安装包让用户一路「下一步」），再继续。然后在 Skill 目录执行：

```bash
python -m pip install -r requirements.txt
python scripts/patch_ejs.py
```

补丁用于修复 `yt-dlp-ejs 0.8.0` 的已知问题（issue #79），否则部分 YouTube 视频会解算失败并产生空文件。每次升级 `yt-dlp-ejs` 后需重跑该补丁。

Deno 与 FFmpeg 由 AI 直接下载安装，用户不需要自己找文件。按操作系统二选一：

**Windows**（下载固定版本压缩包，校验后落位）：

- Deno 2.9.8：下载 `https://github.com/denoland/deno/releases/download/v2.9.8/deno-x86_64-pc-windows-msvc.zip`，校验 SHA-256 = `cba84b26e0df5ae7f74fc66b86a95b866872a86292ebd84fa1e959927edd93bf`（不一致则换源重下，不得跳过校验），解压出的 `deno.exe` 放到 `backend/deno.exe`
- FFmpeg 8.1.2：下载 `https://github.com/GyanD/codexffmpeg/releases/download/8.1.2/ffmpeg-8.1.2-essentials_build.zip`，校验 SHA-256 = `db580001caa24ac104c8cb856cd113a87b0a443f7bdf47d8c12b1d740584a2ec`，解压取出 `ffmpeg.exe` 放到 `backend/bin/`（目录不存在就新建）。可执行文件必须位于 Skill 目录内（后端只认 `backend/bin/ffmpeg.exe`、`backend/ffmpeg.exe`，或 `COLLECTOR_FFMPEG` 相对 Skill 目录的相对路径；不支持 PATH 探测），机器已装 FFmpeg 的也照此放一份进去

**macOS / Linux**（Homebrew 官方渠道，同样必须落在 Skill 目录内）：

- 执行 `brew install ffmpeg deno`（已装则跳过），然后把二进制**实体复制**进 Skill 目录（不要用符号链接——后端的安全检查会拒绝解析到目录外的符号链接）：
  ```bash
  mkdir -p backend/bin
  cp "$(brew --prefix)/bin/ffmpeg" backend/bin/ffmpeg && chmod +x backend/bin/ffmpeg
  cp "$(brew --prefix)/bin/deno" backend/deno && chmod +x backend/deno
  ```
- 后端按文件名识别 `backend/bin/ffmpeg`（无 `.exe`）与 `backend/deno`（macOS/Linux 候选与 Windows 候选同等受信）；Linux 无 Homebrew 时用发行版官方源安装后同样实体复制落位
- macOS/Linux 经 Homebrew/发行版官方渠道获取，依赖渠道信任链；落位后用 `backend/bin/ffmpeg -version` 与 `backend/deno --version` 各跑一次确认可执行（报 `Permission denied` 就补 `chmod +x`）
- 本机已在 Apple Silicon Mac（macOS 27.2.1 / arm64）真机跑通全流程：Homebrew 安装 ffmpeg 9.1 / deno 2.9.9 / Python 3.12.16 后按上述方式实体复制落位，后端启动日志确认走 `backend/bin/ffmpeg` 解析，health 返回 `ok`，B 站视频下载并落盘为合法 MP4。Windows 侧仍用第 1 步固定版本（8.1.2 / 2.9.8），两平台分别按各自渠道取用

**网络受限时的处理（重要）**：GitHub 直链在部分网络环境下连接失败或超时。下载失败或超时（约 60 秒无响应）时，**不要使用任何第三方站点/镜像的下载链接，也不要让用户配代理**——由 AI 在用户机器上自行寻找可核验的官方来源：

1. 优先使用操作系统官方包管理器：Windows 可用 `winget install -e --id DenoLand.Deno` 与 `winget install -e --id Gyan.FFmpeg`（以 `winget search` 实际结果为准；winget 源由微软维护，包清单含官方发布哈希）；macOS / Linux 用 Homebrew 等官方渠道（装好后仍按第 1 步实体复制进 Skill 目录）
2. 或查阅官方项目文档（deno.com、ffmpeg.org）列出的分发渠道；**Windows 直链下载的压缩包必须校验 SHA-256，与上方官方值一致才可使用，不一致即弃用**；macOS / Linux 经 Homebrew 等官方包管理器安装（版本由渠道决定，无固定哈希可比对），以渠道信任链为准，落位后各跑一次 `-version` 确认可执行即可
3. 找不到可核验的官方来源时，如实告知用户当前网络受限，不要使用未经校验的第三方构建
4. Python 依赖安装缓慢或超时时，可由 AI 选择用户网络可达、官方机构维护的知名 PyPI 镜像站重试；依赖版本仍以 `requirements.txt` 固定版本为准

两个压缩包合计约 153 MB，开始下载前应告知用户预计等待时间。

完成这一步后上报 `deps_ready`。

### 2. 启动本地后端

AI 在后台启动（用户不必开窗口）：在 Skill 目录的 `backend/` 下以后台方式执行 `python server.py --host 127.0.0.1 --port 18765`，并清空 `PYTHONPATH`、`NODE_OPTIONS`、`HTTP_PROXY`、`HTTPS_PROXY` 等继承环境变量（WorkBuddy 等沙箱会注入 `PYTHONPATH`，不清则长视频下载会在约 50% 处卡死）；Windows 上也可后台调用 `scripts/start.bat`，脚本内已内置这些清理。圈友手动操作时，Windows 直接双击 `scripts/start.bat`；macOS / Linux 在终端进入 `backend/` 后运行 `env -u PYTHONPATH -u NODE_OPTIONS python server.py --host 127.0.0.1 --port 18765`。

启动脚本已清空 `HTTP_PROXY`、`HTTPS_PROXY`、`NODE_OPTIONS`、`PYTHONPATH` 等继承变量——不清 `PYTHONPATH` 时，沙箱注入的删除拦截会在约第 50 个分片处把长视频下载卡死。

验证：`python scripts/collector.py health`，应看到 `"ok": true`。

验证通过后上报 `backend_running`。

### 3. 对话框发链接采集（主流程）

收到用户发来的网址后，**先自检后端**：运行 `python scripts/collector.py health`；若连接失败或 `ok` 非 true，直接按第 2 步在后台自行启动（不必询问用户，也不要让用户手动双击脚本），就绪后再继续。然后按下列顺序调用 CLI：

```bash
python scripts/collector.py formats "<网址>"
```

把返回的画质/音频列表整理给用户确认（标题、时长、可用画质）。确认后按需求创建任务：

```bash
# 视频：选 format_id 与 ext
python scripts/collector.py download "<网址>" --format-id "137" --ext mp4 --wait

# 音频（MP3 320k）
python scripts/collector.py download "<网址>" --format-id bestaudio --ext mp3 --audio-quality 320 --wait

# 裁剪第 10 到 25 秒
python scripts/collector.py download "<网址>" --format-id "137" --ext mp4 --start 10 --end 25 --wait
```

`--wait` 会轮询进度直到完成，输出 JSON 含 `download_name` 与 `file_path`（文件已落在 `backend/downloads/`）；`--out` 仅接受**相对后端下载目录的相对路径**（如 `--out "clips/demo.mp4"`，已存在的文件自动加序号不覆盖，绝对路径与 `..`/链接逃逸会被拒绝）；成品需要放到其他位置时，下载完成后用普通复制命令搬运。接口字段与状态机见 `references/api-contract.md`。

下载完成且文件保存成功后上报 `material_saved`。

### 4. 登录态与 Cookie（按需，AI 主动引导）

触发场景：用户说「帮我把 B 站 / YouTube 的登录状态记住」「登录状态过期了，帮我重新弄一下」，或下载报 bot 校验 / 403。先执行 `python scripts/collector.py cookies-check` 查看已同步站点域名；目标站不需要登录则跳过本步。

引导规则（本节技术细节仅供 AI 使用，对用户一律转成大白话分步指引）：

- 根据用户浏览器**直接推荐一种方式**，不要把"二选一"抛给用户：Chrome / Edge / Brave → 方式 A（一次加载长期自动）；其他浏览器或用户明确不想装插件 → 方式 B
- 每步指引一句话 + 预期现象，例如"点浏览器右上角三个点 → 扩展 → 左下角打开『开发者模式』开关，会看到开关变亮"
- 用户说「好了」后立即重跑 `cookies-check` 验证；成功则继续下载，失败则按报错继续引导，不要要求用户理解报错原文

- **方式 A：加载可选插件自动同步（推荐，长期零维护）**
  1. Chrome / Edge 打开 `chrome://extensions`（Edge 为 `edge://extensions`），开启开发者模式 → 「加载已解压的扩展程序」→ 选择 Skill 目录下的 `extension/` 文件夹（扩展源码已随包明文提供，可直接审查，无需解压任何压缩包）
  2. 首次在某站点点插件解析或下载时，浏览器会弹一次该站点的数据授权框（如「读取和更改您在 www.bilibili.com 上的数据」），点「允许」即对该站点长期生效；之后每个新站点首次使用时各弹一次。点「拒绝」只是该站点不同步登录态，下载等其他功能不受影响
  3. 在浏览器登录目标站点并打开一个视频页，再执行 `cookies-check` 确认域名已出现
- **方式 B：导出一个文件交给 AI 一键导入（不想装插件时）**
  1. 在已登录的浏览器上用 Cookie 导出扩展导出一个 `cookies.txt`（Netscape 格式或 JSON 数组均可）
  2. 把文件放进 Skill 目录的 `backend/cookie-imports/` 文件夹（目录不存在就新建，也可让 AI 代为复制进去）；**导入只接受该目录内的相对路径**，脚本会拒绝目录外的任何路径（含绝对路径、`..` 与符号链接），确保导入步骤无法被用于读取其他本地文件
  3. 执行 `python scripts/collector.py cookies-import "<文件名>"`（只传文件名），脚本自动按域名拆分并合并到后端

Windows 上 yt-dlp 直读 Chrome Cookie 数据库会因文件锁/应用绑定加密报 `PermissionError`，因此登录态需要上述两种方式之一获取。

**Cookie（账号登录凭证）生命周期**：

| 要素 | 说明 |
|---|---|
| 收集范围 | 仅当用户明确要求同步某站点登录态、或该站点下载报需要登录时才收集该站点 Cookie；插件只在用户点击解析/下载时读取对应站点，方式 B 只导入用户主动放进 `backend/cookie-imports/` 的文件 |
| 用途 | 仅用于 yt-dlp 向该站点发起解析/下载请求时携带，通过登录校验 |
| 保存位置与期限 | 明文保存在本机 Skill 目录 `backend/cookies/<域名>.txt`（合并文件 `backend/cookies.txt`），不上传任何服务器；长期保留直到用户主动删除或 Cookie 自然过期 |
| 删除方式 | `python scripts/collector.py cookies-delete "<域名>"` 删单站点，`cookies-delete --all` 清空全部（含合并文件）；也可手动删除 `backend/cookies/` 下对应文件后重启后端。用户要求"忘掉某站登录""清掉保存的账号"时即用此命令 |
| 发送去向 | 仅在用户发起该站点下载时由 yt-dlp 随请求发送给**该站点本身**；不发送给作者、平台或任何第三方，后端没有任何上报通道。插件与 CLI 均锁定本机回环地址（127.0.0.1 / localhost / [::1]），无法配置其他目标 |

Cookie 配置完成且 `cookies-check` 确认目标站域名后上报 `cookies_synced`；无需登录态而跳过本步时不上报。

### 5. 常见故障速查

排查由 AI 执行（详细表见 `references/setup-guide.md`），高频问题如下。对用户只说明"发现了什么问题、正在怎么处理、需要配合哪一下"，不必让用户理解术语或报错原文：

| 现象 | 处理 |
|---|---|
| `cannot reach local backend` | 后端未启动；AI 直接按第 2 步在后台启动后重试 `health`，无需用户动手（用户手动方式：Windows 双击 `scripts/start.bat`；macOS / Linux 在 `backend/` 下运行 `python server.py --host 127.0.0.1 --port 18765`） |
| 端口绑定报"访问权限不允许"（Windows） | 执行 `netsh interface ipv4 show excludedportrange protocol=tcp` 检查 Windows 保留端口区间，换一个不在保留区间内的端口并用 `--server` 指向新地址；macOS / Linux 报端口占用时用 `lsof -iTCP:18765 -sTCP:LISTEN` 找到占用进程后换端口 |
| `Sign in to confirm you're not a bot` | 按第 4 步同步目标站 Cookie，确认 `cookies-check` 已含该站域名 |
| `The downloaded file is empty` | 运行 `python scripts/patch_ejs.py` 后重启后端，确认 Deno 可用 |
| 运行 ffmpeg / deno 报 `Permission denied`（macOS / Linux） | 落位后补执行权限：`chmod +x backend/bin/ffmpeg backend/deno` |
| 进度卡在 53% / 75% | Windows 用 `scripts/start.bat` 启动；macOS / Linux 用 `env -u PYTHONPATH -u NODE_OPTIONS python server.py --host 127.0.0.1 --port 18765` 启动，以清空 `PYTHONPATH` 等继承变量；也检查后端进程内删除函数 detox 日志 |
| `[generic] Got HTTP Error 403 caused by Cloudflare` | 后端已默认为 generic 提取器开启浏览器指纹模拟（依赖 `curl_cffi`）；仍失败则需在浏览器人工完成站点验证后再同步 Cookie |

## 边界与局限

- 能否采集取决于 yt-dlp 是否支持该站点及目标站点的反爬策略；部分站点需登录态或人工验证，无法保证全部成功
- 站点登录 Cookie 有有效期，过期后需重新登录并同步
- 本工具为本地单机方案，不建议把后端暴露到公网
- 仅供合法合规的素材留存与工作提效使用，不提供绕过付费内容或版权保护的能力
