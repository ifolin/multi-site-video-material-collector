# 多站点视频素材采集助手（视频捕手）

浏览器插件 + 本地后端的视频采集工具：内置 **1700+ 站点解析器**（基于 yt-dlp），支持画质选择、MP3 提取、按秒裁剪片段。本仓库同时是生财 SkillHub 同名 Skill 的源码。

## 两种用法

| 用法 | 适合 | 说明 |
|---|---|---|
| **AI Skill 版（推荐）** | 使用 WorkBuddy 等支持 Skill 的 AI 助手 | 在 SkillHub 安装「多站点视频素材采集助手」，之后在对话框发视频链接即可，后端由 AI 自动启动管理，无需手动配置 |
| **浏览器插件版** | 想要「打开视频页点一下就下载」的体验 | 用本仓库 `extension/` + `backend/`，按下节步骤装一次即可 |

## 浏览器插件版安装（Chrome / Edge / Brave）

1. 确保已安装 **Python 3.10+**（[python.org](https://www.python.org)）
2. 克隆或下载本仓库，进入仓库目录
3. 安装后端依赖：`python -m pip install -r requirements.txt`
4. 下载两个运行组件（首次手动，之后不再需要；均为固定版本，下载后建议校验 SHA-256）：
   - **Deno 2.9.8**：[直链下载](https://github.com/denoland/deno/releases/download/v2.9.8/deno-x86_64-pc-windows-msvc.zip)（SHA-256 `cba84b26e0df5ae7f74fc66b86a95b866872a86292ebd84fa1e959927edd93bf`），解压取出 `deno.exe` 放到 `backend/` 目录；GitHub 连不上时的镜像（阿里 npmmirror，与官方文件哈希一致）：`https://registry.npmmirror.com/-/binary/deno/v2.9.8/deno-x86_64-pc-windows-msvc.zip`
   - **FFmpeg 8.1.2**：[直链下载](https://github.com/GyanD/codexffmpeg/releases/download/8.1.2/ffmpeg-8.1.2-essentials_build.zip)（SHA-256 `db580001caa24ac104c8cb856cd113a87b0a443f7bdf47d8c12b1d740584a2ec`），解压取出 `ffmpeg.exe` 放到 `backend/bin/` 目录（没有就新建）；GitHub 连不上时的镜像：`https://registry.npmmirror.com/-/binary/ffmpeg-static/b6.1.1/ffmpeg-win32-x64`（裸二进制，重命名为 `ffmpeg.exe`，SHA-256 `04e1307997530f9cf2fe35cba2ca7e8875ca91da02f89d6c7243df819c94ad00`，Gyan 构建 6.1.1）
   - Python 依赖安装缓慢时使用国内镜像：`python -m pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/`；无论哪个源，下载后务必校验 SHA-256
5. 打 EJS 补丁：`python scripts/patch_ejs.py`（修复 yt-dlp-ejs 0.8.0 已知问题；之后升级 yt-dlp-ejs 需重跑）
6. 启动后端：双击 `scripts/start.bat`，浏览器访问 `http://127.0.0.1:18765/health` 返回 `"ok": true` 即就绪
7. 加载插件：浏览器打开 `chrome://extensions` → 开启开发者模式 → 「加载已解压的扩展程序」→ 选择 `extension/` 目录
8. 打开任意支持站点的视频页，点插件图标即可解析下载；点击时会自动把**当前站点**的登录 Cookie 同步给后端（仅当前站点、仅在你点击时读取；安装、启动浏览器、切换标签页均不读取任何 Cookie）

## 支持站点（部分实测）

| 类别 | 站点 |
|---|---|
| 海外视频 | **YouTube**、X（Twitter）、Instagram、Facebook、TikTok、Vimeo、Twitch |
| 国内视频 | **B站**、**抖音**、**小红书**、微博、西瓜视频、优酷、爱奇艺、腾讯视频、搜狐视频、AcFun、梨视频 |
| 国内音频 | 网易云音乐 |

解析器总数 1700+（yt-dlp 2026.10.21），不在表内的站点可一试。如实说明：付费/VIP/DRM 内容不支持下载；已知不支持快手、芒果TV。

## 后端说明

- 仅监听 `127.0.0.1:18765`，不对公网开放
- 下载文件保存在 `backend/downloads/`
- 登录 Cookie 按域名存于 `backend/cookies/`，等同账号凭证，请勿外传或提交到版本库
- 插件与后端的接口契约见 `references/api-contract.md`，搭建与故障排查见 `references/setup-guide.md`

## 免责声明

本项目仅供个人学习与合法合规的素材留存使用，不提供绕过付费内容或版权保护的能力；请遵守目标站点服务条款与当地法律法规。
