# 上游：cmaker（诚迈 cmaker 聚合平台）

| 项 | 内容 |
|---|---|
| 站点标识 | `cmaker`（适配器 `tools/providers/cmaker.py`） |
| Base URL | `https://cmaker.tk66.cn/v1` |
| 接口风格 | OpenAI 兼容 + 平台异步扩展（创建返回 202 任务，`/tasks/{id}` 查状态） |
| 鉴权 | `Authorization: Bearer <Key>`；Key 只放环境变量 |
| 密钥 | `ERCHUN_API_KEY`（erchun-key）、`LYR_API_KEY`（lyr-key）：同一平台分开计价，**同一模型两把 Key 价格可能不同** |
| Key 权限 | `models:read`、`media:write`、`generate:video`、`tasks:read`；生图加 `generate:image`；查余额加 `account:read` |
| 计价单位 | 积分（点），`GET /pricing` 是当前账号的实时价 |
| 接入状态 | v1：只读自检通过，mock 全流程通过；真实提交在旧脚本里跑过多集（特惠版、承梦） |
| 最近核对 | 2026-12-09 |

## 渠道（channels.yaml）

| 渠道名 | 模型 | 计价 | 用途 |
|---|---|---|---|
| `erchun-tehui` / `lyr-tehui` | `官转特价:Seedance 2.5 - xuanxuan` | 按条（4–30 秒同价）；lyr-key 5.76 点，erchun-key 6.72 点 | 对白主力、解说剧主力；按条划分用 15 / 30 秒 |
| `erchun-chengmeng` | `SD 2.5 线路1-承梦` 720p | 按秒 | 补镜、单句对白、反打 |
| `lyr-chengmeng-480p` | `SD 2.5 线路1-承梦` 480p | 按秒 | 解说剧降本 |
| `image-cmaker` | `TT Image 2.5-必安` 2k | 按张 | agent 没有生图能力时的默认生图 |

价格以 `python tools/gen.py test <渠道>` 的实时报价为准，上表只是核对当天的值。

## 调用流程

1. **上传素材**：每个文件 `POST /media/uploads`（multipart，字段 `file`，一次一个）→ `media_id`。图片按上传顺序对应 `@图1、@图2…`，音频对应 `@音频1…`。
2. **提交**：
   - 视频 `POST /videos`，JSON：`model`、`prompt`、`seconds`、`aspect_ratio`、`input_images: [{media_id}]`、`input_audios: [{media_id}]`，`send_resolution: true` 时带 `resolution`
   - 图片 `POST /images/generations`，JSON：`model`、`prompt`、`n: 1`、`response_format: url`、`aspect_ratio`、`input_images`
   - 请求头 `Idempotency-Key`（gen.py 每次提交生成一个，记进 manifest）
   - 返回 202，`id` 是任务号
3. **轮询**：`GET /tasks/{id}`，`status`：`completed / succeeded / success` 成功；`failed / error / canceled / cancelled / expired` 失败；其他继续等。
4. **取片**：视频 `GET /tasks/{id}/content`，302 跳到签名地址，**跳转后的请求不带 Key**；图片 `GET /tasks/{id}/result`，读 `data[0].url` 或 `b64_json`。
5. **查价**：`GET /pricing`，按 `model` 取 `pricing.billing_mode`：`video_per_generation` 按条，`video_per_second` 按秒乘时长（按 `resolution` 取档），`image_per_generation` 按 `quality` 取档；按 token 计价的模型不报价，gen.py 会拒绝提交。

## 注意事项

- **模型会下架或改名**。“Seedance 2.5 特惠版”在 2026-12-09 已下架。换模型前先 `gen.py models <渠道>` 看在线列表，由用户选定，先小批量试片。
- **出片慢、成功率不稳**：官转特价近 6 小时成功率约 77%，平均约 23 分钟。渠道已设 `timeout: 5400`、`poll_interval: 30`；超时只是不再等，任务保留，之后 `gen.py resume` 继续查，**不要重新提交**。
- 任务回执里没有扣费金额：账本按报价记，实际扣费去平台 `/usage` 核对。失败是否退款没有确认，所以没写 `refund_on_fail`。
- 上传限制：单 Key 最多 10 个并发，每分钟 300 次；临时素材 24 小时过期。
- “特惠版 / 官转特价”这类按条模型：带音频参考时，有的模型要求同时有图片或视频（`audio_requires_image_or_video`），看 `/catalog`。
- 平台 `/catalog` 有每个模型的参数允许值和 6 小时统计；`/categories` 里分类名含“官方”的才是官方模型。

## 自检

```bash
export ERCHUN_API_KEY=... LYR_API_KEY=...
python tools/gen.py test lyr-tehui
python tools/gen.py models lyr-tehui
```

## 变更记录

| 日期 | 变更 |
|---|---|
| 2026-12-09 | v1：接入流水线；特惠版下架，tehui 渠道改用官转特价 Seedance 2.5 |
