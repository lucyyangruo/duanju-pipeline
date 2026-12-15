# 上游：巨日禄 drawstar

| 项 | 内容 |
|---|---|
| 站点标识 | `jurilu`（适配器 `tools/providers/jurilu.py`，方舟公共实现 `common.ark_*`） |
| 控制台 / 文档 | https://ai.drawstar.tech ；文档 https://ai.drawstar.tech/docs/xinglang |
| Base URL | `https://ai.drawstar.tech/doubao`（任务接口 `{base}/api/v3/contents/generations/tasks`） |
| 接口风格 | 火山方舟 V3：JSON 提交，素材 URL 或 base64（或站点 `asset://`） |
| 鉴权 | `Authorization: Bearer ${JURILU_API_KEY}`（控制台令牌 `lhz-test`） |
| 计价单位 | 元；按 token，分组 seedance2 0.7 倍 |
| 接入状态 | 只读自检通过、mock 通过；真实试跑待用户同意 |
| 最近核对 | 2026-12-09 |

## 渠道

| 渠道名 | 模型 | 计价 | 时长 | 素材上限 | 用途 |
|---|---|---|---|---|---|
| `jurilu-sd25` | `doubao-seedance-2-5-260628` | 720p 无参考视频 ¥49/百万 token ≈ ¥1.06/秒（官方 ¥70 的 0.7 倍）（带参考视频 ¥29.4，1080p ¥53.9） | 4–30 秒 | 先按图 9 / 音频 3 | 按秒主力备选 |

其他模型：`doubao-seedance-2-5-flash-261115`、`doubao-seedance-2-0*`。`/v1/models` 不列视频模型。

## 调用流程

1. **素材**：本地图 / 音频经 `common.public_urls` 转成 base64 data URL 随请求发（火山方舟在国内，拉不到 vercel.app）。站点另有 `POST https://ai.drawstar.tech/v1/assets/upload?model=…` `{url, asset_type}` 换 `asset://`，真人素材审核需要时再接。
2. **提交**：`POST {base}/api/v3/contents/generations/tasks`，`{model, content:[text, image_url(role=reference_image)…, audio_url(role=reference_audio)…], ratio:"9:16", resolution:"720p", duration, generate_audio:true, watermark:false}` → `id`。不支持幂等键，提交不自动重试。
3. **轮询**：`GET …/tasks/{id}`，`status`：queued / running / succeeded / failed / cancelled / expired；错误在 `error.code/message`。
4. **取片**：`content.video_url`，签名地址 24 小时有效，不带密钥下载。
5. **实扣**：`usage.completion_tokens × 单价`。

## 注意事项

- 提交报错不扣费；任务失败不扣费（`refund_on_fail: true`）。
- 查不存在的任务号返回 404 `task_not_found`（自检用它验证密钥）。

## 自检

```bash
source ~/.config/duanju/keys.env
python tools/gen.py test jurilu-sd25
```

## 验收记录

| 日期 | 项目 | 结果 |
|---|---|---|
| 2026-12-09 | 只读自检（任务接口、密钥、报价） | ✅ |
| 2026-12-09 | mock 全流程（arkmock：提交、轮询、下载、记账、去重、失败、超时续查、汇率） | ✅ |
| | 真实试跑 1 条 | 待用户同意 |
