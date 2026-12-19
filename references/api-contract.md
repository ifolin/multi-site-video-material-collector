# 插件 ⇄ 后端 API 契约（自建后端必须逐字段兼容）

## 通用请求头（每个请求都带）

```
Content-Type: application/json
X-API-Token: <apiToken，默认本地自建值>
X-User-ID: <chrome.storage.sync.userId，随机 UUID>
X-Brand: video-material-collector
```

## 1. 列出画质 — `POST /formats`

请求体：
```json
{ "url": "https://www.youtube.com/watch?v=..." }
```

> `url` 不限于 YouTube：后端直接交给 yt-dlp，任何受支持站点或直链都可以。插件侧取的是当前标签页 URL；直链若没有 codec 元数据，按扩展名兜底展示格式。

响应体：
```json
{
  "title": "视频标题",
  "thumbnail": "https://i.ytimg.com/...",
  "duration": 213,
  "has_ffmpeg": true,
  "formats": [
    {
      "format_id": "137",
      "ext": "mp4",
      "resolution": "1080p",
      "has_video": true,
      "has_audio": false,
      "filesize": 12345678,
      "note": "1080p"
    }
  ]
}
```

前端行为：
- `403` → 提示 "Invalid API token"；`429` → "Server busy"；非 2xx → 读取 `detail` 字段作为错误文案
- `formats` 按 `has_video+has_audio` 权重降序、再按 `resolution` 的数字部分降序排序
- `has_ffmpeg === false` → 显示 "ffmpeg not found" 提示，只展示合并格式
- 响应会被缓存在 localStorage 24 小时（key `fmt_<url>`）

## 2. 创建下载任务 — `POST /download`

请求体：
```json
{
  "url": "https://www.youtube.com/watch?v=...",
  "format_id": "137",
  "ext": "mp4",
  "audio_quality": "320",
  "start": 12.5,
  "end": 95.0
}
```

> `audio_quality` / `start` / `end` 仅在 MP3 模式出现；`start`/`end` 为秒数浮点。

响应体：
```json
{ "task_id": "uuid", "worker_url": "http://127.0.0.1:18765" }
```

前端行为：
- `429` 且 `detail.code === "daily_limit_reached"` → 每日限额提示
- `429` 且 `detail` 字符串含 "wait" → 稍后重试提示
- 把 `task_id` / `worker_url` 写入 URL query，随后轮询 `worker_url`

## 3. 查询进度 — `GET /progress/{task_id}`

响应体：
```json
{
  "status": "downloading",
  "progress": 45,
  "phase": "downloading",
  "speed": 2500000,
  "format_info": {
    "resolution": "1080p",
    "ext": "mp4",
    "has_video": true,
    "has_audio": true
  },
  "download_name": "video.mp4",
  "error": null
}
```

`status` 状态机：`queued` → `downloading` → `done` / `error`

`phase` 取值（决定文案）：`""`（空→"Connecting to YouTube..."）、`video`、`audio`、`merging`、`converting`、`uploading`（→"Almost done"）

前端行为：每 1s 轮询；出错重试 3 次后提示断连；`done` → 触发 `/file/{task_id}` 下载

## 4. 下载文件 — `GET /file/{task_id}`

带同样的三个 `X-*` 请求头（`chrome.downloads.download` 的 `headers` 参数）。响应为文件二进制流。

## 5. 可选辅助端点（可空实现）

- `POST /pw-status` — 付费墙状态上报，可 200 空响应
- `POST /internal/delivery-stats` — 下载耗时统计，可 200 空响应
- `GET|POST /cancel/{task_id}?token=...` — 取消任务（页面关闭时 sendBeacon），可 200 空响应

## 6. Cookie 同步 — `POST /cookies`

插件按访问站点推送；请求体：

```json
{
  "content": "# Netscape HTTP Cookie File\n...",
  "count": 12,
  "domains": ["https://www.youtube.com/", "https://www.bilibili.com/"]
}
```

响应体：

```json
{
  "ok": true,
  "rows": 12,
  "sites": { "youtube.com": 8, "bilibili.com": 4 },
  "total_rows": 24,
  "reported": 12,
  "path": "<Skill 安装目录>/backend/cookies.txt"
}
```

后端按可注册域名分组存入 `backend/cookies/<域名>.txt`，再合并成 `cookies.txt`；同站点新值覆盖旧值，不同站点互不覆盖。`count` / `domains` 为可选诊断字段，旧版只发 `content` 也能正常工作。

## 7. Cookie 删除 — `POST /cookies/delete`

Cookie 是账号登录凭证，只存在用户本机；本端点是文档化的删除路径（对应 CLI `cookies-delete`）。

请求体（二选一）：

```json
{ "site": "bilibili.com" }
```

```json
{ "all": true }
```

响应体（单站点）：

```json
{ "ok": true, "deleted": ["bilibili.com"], "already_empty": false, "total_rows": 20 }
```

响应体（全部）：

```json
{ "ok": true, "deleted": ["bilibili.com", "youtube.com"], "merged_file_removed": true }
```

行为：`site` 按可注册域名归一化后删除 `backend/cookies/<域名>.txt` 并重建合并文件；`all` 清空 `backend/cookies/` 并删除 `backend/cookies.txt`，此后 yt-dlp 不再携带任何 Cookie。`site` 未存过时返回 `"already_empty": true`（幂等）。

> 另：`scripts/collector.py cookies-import` 仅接受 `backend/cookie-imports/` 目录内的相对路径文件；绝对路径、`..` 与符号链接一律拒绝，导入步骤不能被用于读取其他本地文件。

## 8. 关键约束

- 插件是 **Manifest V3**，`download.html` 通过 `chrome.downloads.download({url, headers})` 拉取文件；本地后端必须允许跨域（CORS）并接受自定义请求头。
- 前端不解析后端返回的文件名路径，`download_name` 就是保存用的文件名。
- 服务端返回的 `worker_url` 可以是与 `/formats` 不同的地址（原设计支持独立 worker）；本地自建直接填 `http://127.0.0.1:18765`。
