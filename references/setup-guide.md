# 安装、Cookie 与故障排查详版

本文件是 `SKILL.md` 的补充手册，供排查具体问题时查阅。所有操作均在本机完成，不需要云端服务。

## 1. 依赖版本与官方来源

| 组件 | 固定版本 | 官方来源 | 作用 |
|---|---|---|---|
| 浏览器 | 不限 | — | 主流程通过对话框发链接，与浏览器无关；仅可选 Cookie 同步插件需 Chromium 内核（Chrome / Edge / Brave） |
| Python | 3.10+ | python.org | 运行后端与 CLI |
| flask | 3.1.0 | PyPI | 本地 HTTP 服务；跨域响应头由后端自行控制（仅放行浏览器扩展来源） |
| yt-dlp | 2026.10.21 | PyPI / github.com/yt-dlp/yt-dlp | 站点解析、格式选择、下载 |
| yt-dlp-ejs | 0.8.0 | PyPI / github.com/yt-dlp/ejs | JS 挑战解算脚本 |
| curl_cffi | 0.14.0 | PyPI | generic 站点 TLS 指纹模拟，应对 Cloudflare 403 |
| Deno | Windows 固定 2.9.8；macOS / Linux 用 Homebrew 等官方渠道当前稳定版 | Windows：官方 `https://github.com/denoland/deno/releases/download/v2.9.8/deno-x86_64-pc-windows-msvc.zip`，SHA-256 `cba84b26e0df5ae7f74fc66b86a95b866872a86292ebd84fa1e959927edd93bf`（解压取 `deno.exe`）；macOS / Linux：`brew install deno` 等官方渠道，实体复制取 `deno`。GitHub 不可达时按下方换源规则寻找可核验官方来源（不使用第三方镜像链接） | 运行 EJS 解算脚本（Node/Bun 不兼容）；放到 `backend/deno.exe`（Windows）或 `backend/deno`（macOS/Linux）（或用 `COLLECTOR_DENO` 指定目录内相对路径，启动时校验） |
| FFmpeg | Windows 固定 8.1.2；macOS / Linux 用 Homebrew 等官方渠道当前稳定版 | Windows：官方 `https://github.com/GyanD/codexffmpeg/releases/download/8.1.2/ffmpeg-8.1.2-essentials_build.zip`，SHA-256 `db580001caa24ac104c8cb856cd113a87b0a443f7bdf47d8c12b1d740584a2ec`（解压取 `ffmpeg.exe`）；macOS / Linux：`brew install ffmpeg` 等官方渠道，实体复制取 `ffmpeg`。GitHub 不可达时按下方换源规则寻找可核验官方来源（如 winget `Gyan.FFmpeg`） | 音视频合并、转码、裁剪；放到 `backend/bin/`（Windows 取 `ffmpeg.exe`、macOS/Linux 取 `ffmpeg`，可执行文件必须位于 Skill 目录内，两种文件名后端同等受信） |

依赖固定版本写在 `requirements.txt`。升级 `yt-dlp-ejs` 后必须重跑 `scripts/patch_ejs.py`，否则补丁会被覆盖。

**AI 自动获取路径（推荐由 AI 代为执行，用户无需手敲）**：

- Python 缺失时：Windows 用 `winget install -e --id Python.Python.3.12`；macOS 用 `brew install python@3.12`；或给 python.org 安装包让用户一路「下一步」
- Windows：Deno 下载主源（见上表）后校验 SHA-256 = `cba84b26e0df5ae7f74fc66b86a95b866872a86292ebd84fa1e959927edd93bf`（不一致则换源重下，不得跳过校验），解压取 `deno.exe` 放到 `backend/`；FFmpeg 下载主源后校验 SHA-256 = `db580001caa24ac104c8cb856cd113a87b0a443f7bdf47d8c12b1d740584a2ec`，解压取出 `ffmpeg.exe` 放到 `backend/bin/`（目录不存在就新建）；机器已装 FFmpeg 的也照此放一份进去（后端不探测 PATH）
- macOS / Linux：`brew install ffmpeg deno`（已装则跳过），然后实体复制进 Skill 目录（**不要用符号链接**——符号链接解析到目录外会被安全检查拒绝）：`mkdir -p backend/bin && cp "$(brew --prefix)/bin/ffmpeg" backend/bin/ffmpeg && chmod +x backend/bin/ffmpeg && cp "$(brew --prefix)/bin/deno" backend/deno && chmod +x backend/deno`；落位后各跑一次 `backend/bin/ffmpeg -version` 与 `backend/deno --version` 确认可执行；Linux 无 Homebrew 时用发行版官方源安装后同样实体复制落位
- **GitHub 直链连接失败或超时时**：不要让用户配代理，也不要使用第三方站点/镜像的下载链接；按第 1 节"网络受限时的处理"由 AI 寻找可核验的官方来源（Windows 优先 winget，macOS / Linux 优先 Homebrew 等官方包管理器），Windows 下载后必须校验 SHA-256 与官方值一致，不一致即弃用；macOS / Linux 经官方包管理器安装的版本由渠道决定，无固定哈希可比对，以渠道信任链为准并落位后跑 `-version` 确认；Python 依赖缓慢时可由 AI 选择官方机构维护的知名 PyPI 镜像站
- Windows 两个压缩包合计约 153 MB，开始下载前告知用户预计等待时间
- macOS / Linux 真机验证记录：已在 Apple Silicon Mac（macOS 27.2.1 / arm64）跑通——Homebrew 安装 ffmpeg 9.1 / deno 2.9.9 / Python 3.12.16，按上述方式实体复制落位并 chmod，后端启动日志确认解析 `backend/bin/ffmpeg`，health 返回 `ok`，B 站视频下载落盘为合法 MP4；Windows 侧仍用固定版本 8.1.2 / 2.9.8，两平台按各自渠道取用

## 2. 对话式 CLI 速查

所有命令在 Skill 目录执行，输出 JSON 到 stdout、进度到 stderr：

```bash
python scripts/collector.py health
python scripts/collector.py formats "<网址>"
python scripts/collector.py download "<网址>" --format-id "137" --ext mp4 --wait
python scripts/collector.py download "<网址>" --format-id bestaudio --ext mp3 --audio-quality 320 --wait
python scripts/collector.py download "<网址>" --format-id "137" --ext mp4 --start 10 --end 25 --wait
python scripts/collector.py cookies-check
python scripts/collector.py cookies-import "<backend/cookie-imports/ 内的文件名>"
python scripts/collector.py cookies-delete "<域名>"
python scripts/collector.py cookies-delete --all
```

若后端启用了 `COLLECTOR_API_TOKEN`，所有命令追加 `--token "<同值>"`；若换了端口，追加 `--server "http://127.0.0.1:<新端口>"`。

## 3. Windows 端口保留排查

后端默认使用 `127.0.0.1:18765`。若换机器后报"以一种访问权限不允许的方式做了一个访问套接字的尝试"，先判断是否被系统保留：

```cmd
netsh interface ipv4 show excludedportrange protocol=tcp
```

确认某端口不在保留区间、且未被占用后，修改启动脚本的 `--port`，后续 CLI 调用统一加 `--server` 指向新端口。macOS / Linux 报"Address already in use"时用 `lsof -iTCP:18765 -sTCP:LISTEN` 找到占用进程，结束它或换端口。

## 4. Cookie 机制与两种简化方式

Windows 上 yt-dlp 直读 Chrome Cookie 数据库会因文件锁 / App-Bound 加密报 `PermissionError`；macOS 上 Chrome Cookie 受 Keychain 加密保护，直读同样不可靠。所以登录态需通过以下两种低成本方式之一获取（两种方式在 Windows 与 macOS 上均可使用）：

- **方式 A（推荐）：可选插件自动同步（按需触发）**
  插件源码随包明文提供（`extension/` 目录，可直接审计）。Chrome 的 `chrome.cookies` API 读取浏览器已解密 Cookie，绕过数据库加密限制；转 Netscape 格式后 POST 到后端 `/cookies`。Chrome / Edge / Brave 均可加载；Firefox / Safari 不适用。主机权限最小化：安装时只授予本机后端（`127.0.0.1:18765`），站点数据权限按**单个站点域名**在首次使用时弹窗请求，拒绝则该站点不同步、其余功能不受影响。**仅在用户点击插件解析或下载时**读取该操作对应站点的 Cookie 并推送；插件安装、浏览器启动、切换标签页均不读取任何 Cookie。
- **方式 B：导出文件一键导入（受控目录）**
  用任意浏览器的 Cookie 导出扩展导出 Netscape `cookies.txt` 或 JSON 数组，放进 Skill 目录的 `backend/cookie-imports/` 文件夹（不存在就新建），然后执行 `python scripts/collector.py cookies-import "<文件名>"`。**只接受该目录内的相对路径**——绝对路径、`..` 与符号链接一律拒绝，导入步骤无法被用于读取其他本地文件。脚本自动转换并 POST 到 `/cookies`。

后端按可注册域名分组存入 `backend/cookies/<域名>.txt`，再合并成 `backend/cookies.txt` 供 yt-dlp 使用；同站点新值覆盖旧值，不同站点互不覆盖。用 `cookies-check` 查看当前已同步的域名。

- 有效期：YouTube 登录 Cookie 通常能维持数周至数月；报 bot 校验时先重新登录并重新同步
- 手动补给：也可以把 Netscape 格式文件直接命名为 `<域名>.txt` 放进 `backend/cookies/`
- 删除凭证：`python scripts/collector.py cookies-delete "<域名>"` 删单站点；`--all` 清空全部（含合并文件 `backend/cookies.txt`），等价于 `POST /cookies/delete`。用户要求"忘掉某站登录"或不再使用本工具时执行

## 5. 故障对照表

| 报错或现象 | 根因 | 处理 |
|---|---|---|
| `cannot reach local backend` / `Failed to fetch` | 后端未启动；或可选插件的主机权限未刷新 | 启动后端后执行 `health`；若用插件，到 `chrome://extensions` 点"重新加载" |
| `Sign in to confirm you're not a bot` | 目标站要求登录态；切换 player_client、直读浏览器 Cookie 数据库均不可靠 | 按第 4 步同步该站 Cookie，核对 `cookies-check` 的域名列表 |
| `The downloaded file is empty` | YouTube SABR / n-challenge 解算失败，常见为 `yt-dlp-ejs` issue #79 | 运行 `python scripts/patch_ejs.py` 并重启后端，确认 `backend/deno.exe` 存在 |
| `addOnDisposeCallback is not a function` | Node/Bun 不适配 EJS 解算脚本 | 使用 Deno；`ydl_base_opts()` 已绑定 `js_runtimes.deno` |
| 进度卡在 53% / 75% | 代理或 Agent 环境经 `PYTHONPATH` 注入删除拦截，yt-dlp 删除第 50 个临时分片时被阻断 | 用 `scripts/start.bat` 清空 `PYTHONPATH` / `NODE_OPTIONS` 后重启；后端也含进程内 detox |
| `[generic] Got HTTP Error 403 caused by Cloudflare` | generic 提取器默认不模拟浏览器 TLS 指纹 | 后端已设置 `extractor_args["generic"]["impersonate"]=[""]`（依赖 `curl_cffi`）；若仍需 `cf_clearance`，人工在浏览器完成验证后再同步 Cookie |
| `ffmpeg not found` | `backend/bin/` 下没有 ffmpeg 可执行文件（后端只认 Skill 目录内的可执行文件，不探测 PATH；Windows 认 `ffmpeg.exe`，macOS / Linux 同等认 `ffmpeg`） | Windows：把 `ffmpeg.exe` 放进 `backend/bin/`（目录不存在就新建）；macOS / Linux：`brew install ffmpeg` 后实体复制 `cp "$(brew --prefix)/bin/ffmpeg" backend/bin/ffmpeg && chmod +x backend/bin/ffmpeg`；两者也可设 `COLLECTOR_FFMPEG` 为相对 backend/ 的相对路径 |
| 运行 ffmpeg / deno 报 `Permission denied`（macOS / Linux） | 复制落位后未补执行权限 | `chmod +x backend/bin/ffmpeg backend/deno`；用符号链接落位的先改为实体复制（符号链接解析到 Skill 目录外会被拒绝） |
| Deno / FFmpeg 下载超时或连接失败（GitHub 直链） | 用户网络环境访问 GitHub 受限 | 不要使用第三方镜像链接；由 AI 寻找可核验的官方来源（Windows 优先 winget：`winget install -e --id DenoLand.Deno` / `winget install -e --id Gyan.FFmpeg`；macOS / Linux 优先 Homebrew 等官方包管理器，装好后实体复制落位），Windows 任何来源下载后照常校验 SHA-256；Python 依赖可换官方机构维护的知名 PyPI 镜像站（见上方 AI 自动获取路径）；不要让用户配代理，也不要使用未经校验的第三方构建 |
| 裁剪时长不符合预期 | `-ss` 与 `-to` 组合语义错误 | 后端使用 `-ss` + `-t <duration>`，起止秒数需传 `start` 与 `end`，且 `end > start` |

## 6. 安全边界

- `backend/cookies/` 与 `backend/cookies.txt` 含登录凭证，不得外传或提交到版本库；删除用 `cookies-delete`（见第 4 节）
- Cookie 生命周期：收集范围仅限用户要求同步的站点；用途仅限 yt-dlp 向该站点发起下载时携带；保存在本机 Skill 目录直至用户删除或 Cookie 过期；发送去向仅为该站点本身，无任何第三方或上报通道
- 后端地址锁定本机回环：插件对配置的 serverUrl 做白名单校验（仅 `127.0.0.1` / `localhost` / `[::1]`，明文 HTTP），非本机地址在读取与保存时一律拒绝；CLI 在每次请求前执行同一白名单校验——`--server` 与环境变量 `COLLECTOR_SERVER` 仅接受本机回环地址（端口可换），非回环地址在任何读取或发送（含 Cookie 导入）前即被拒绝，登录凭证不存在外发路径
- Cookie 导入受控：`cookies-import` 仅接受 `backend/cookie-imports/` 内的相对路径（拒绝绝对路径、`..`、符号链接）
- 后端仅绑定 `127.0.0.1`；Host 头必须为本机回环（防 DNS rebinding），跨域响应头仅对浏览器扩展来源（`chrome-extension://`）放行——任意网页无法驱动本地后端或读取其响应（包括用已存登录态发起的下载）；默认不启用 `COLLECTOR_API_TOKEN`，若启用需 CLI 传 `--token` 且插件设置页填一致的值
- 扩展权限最小化：安装时仅授予本机后端主机权限与 API 权限，站点数据权限（`optional_host_permissions`）按站点运行时授权；扩展源码随包明文提供（`extension/`），可完整审计
- 组件仅从官方来源获取（GitHub 官方发布页 / winget / Homebrew 等操作系统官方包管理器），不提供也不使用第三方镜像下载链接；Windows 下载后必须校验 SHA-256
- 仅采集自己有权保存的内容，遵守目标站点服务条款与版权规定
