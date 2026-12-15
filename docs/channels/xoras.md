# 上游：Xoras

| 项 | 内容 |
|---|---|
| 站点标识 | `xoras`（适配器 `tools/providers/xoras.py`） |
| 控制台 / 文档 | https://aixoras.com/console/keys ；文档 https://aixoras.com/docs （视频生成对接文档 v4 · 2026-09-23）；价格 https://aixoras.com/model-pricing |
| Base URL | `https://api.aixoras.com`（控制台写的 `https://aixoras.com/v1` 也通） |
| 接口风格 | new-api 风格异步任务：`POST /v1/video/generations` → `task_id`；`GET /v1/video/generations/{id}` |
| 鉴权 | `Authorization: Bearer ${XORAS_API_KEY}`（令牌“cm测试”，分组“跟随”） |
| 计价单位 | 价目表和余额显示“$”额度；站点公开配置 `price=1`、`usd_exchange_rate=1`（`/api/status`），即支付宝 / 微信充 ¥1 得 $1 额度，按元记账。首次充值时核对一次 |
| 接入状态 | 只读自检通过、mock 通过；余额 0，充值后才能试跑 |
| 最近核对 | 2026-12-09 |

## 渠道

| 渠道名 | 模型 | 计价 | 时长 | 素材上限 |
|---|---|---|---|---|
| `xoras-sd25` | `seedance-2.5`（分组“Seedance满血”，倍率 1.00） | 按秒：480p ¥0.4 / **720p ¥0.8** / 1080p ¥1.9 每秒（折合 720p ≈ ¥37/百万 token） | 4–30 秒 | 图 30、视频 10、音频 10 |

另有 `seedance-2.5-flash`（0.3 起）、`seedance-2.0` / `-fast` / `-mini`。价目表写“标价为官方价，单位美元 / 秒”。

## 调用流程

1. **提交**：`POST /v1/video/generations` `{model, prompt, duration, resolution:"720p", aspect_ratio:"9:16", reference_images:[URL 或 data URI], reference_audios:[URL], generate_audio:true}`。Seedance 不要传首尾帧字段；提示词 ≤ 3000 字；参考音频必须同时有参考图。
2. **轮询**：`GET /v1/video/generations/{task_id}` → `data.status`（SUCCESS / FAILURE，忽略大小写）；失败也可能 HTTP 200，看 `data.error`。
3. **取片**：`data.video_url` / `data.result_url` / `data.url`，不带密钥下载。

## 注意事项

- 参考音频只收 URL：渠道配 `asset_host: {image: data, audio: vercel}`。如果 Xoras 的 Seedance 节点在国内拉不到 vercel.app，要换国内可访问的存储。
- `/v1/models` 不列视频模型（自检会提示，不代表不可用）。
- 价目表写“标价为官方价，单位美元 / 秒”，实际按站点 1:1 额度折人民币。

## 验收记录

| 日期 | 项目 | 结果 |
|---|---|---|
| 2026-12-09 | 只读自检（任务接口、密钥） | ✅ |
| 2026-12-09 | mock 全流程（/xo 假接口） | ✅ |
| | 真实试跑 1 条 | 余额 $0、汇率待确认 |
