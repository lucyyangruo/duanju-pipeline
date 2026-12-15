# 上游：字字动画

| 项 | 内容 |
|---|---|
| 站点标识 | `zizi`（适配器 `tools/providers/zizi.py`） |
| 控制台 / 文档 | https://zizidonghua.com/console/token ；文档 https://zizidonghua.com/api-docs/video-generation 、/api-docs/model/doubao-seedance-2-5 |
| Base URL | `https://zizidonghua.com` |
| 接口风格 | 自有 /v8 统一视频协议（JSON），素材收公网 URL 或 base64 |
| 鉴权 | `Authorization: Bearer ${ZIZI_API_KEY}`（令牌 `default`，分组 default） |
| 计价单位 | 元；按秒，`GET /api/pricing` 实时取 `model_price`（元/秒）× 分组倍率 |
| 接入状态 | 只读自检通过、mock 通过；真实试跑待用户同意 |
| 最近核对 | 2026-12-09 |

## 渠道

| 渠道名 | 模型 | 计价 | 时长 | 用途 |
|---|---|---|---|---|
| `zizi-sd25-youhui` | `doubao-seedance-2-5-优惠版-720p` | ¥0.68/秒 | 4–15 秒（上限以提交校验为准） | 最便宜的 2.5 720p |
| `zizi-sd25` | `doubao-seedance-2-5-720p` | ¥1.06/秒 | 4–15 秒 | 标准线 |

另有 `-480p`（¥0.52）、`-1080p`（¥2.73）、`-flash-480p/720p`（¥0.40/0.87）、`-video-*`（带参考视频，按参考视频时长 + 输出时长计费）。**分辨率写在模型名里，不要再传 resolution。**

## 调用流程

1. **素材**：`common.public_urls` → base64 data URL（站点支持 base64）。
2. **提交**：`POST /v8/videos/generations` `{model, prompt, duration, aspect_ratio:"9:16", reference_images:[{url, role:"reference_image"}], reference_audios:[{url}]}`；只有 HTTP 200 算成功，读 `id`（没有就读 `task_id`）。
3. **轮询**：`GET /v8/videos/generations/{id}` → `data.status`：SUCCESS / FAILURE（忽略大小写），其余为处理中；失败原因 `data.fail_reason`。
4. **取片**：`data.url` 签名地址不带密钥下载；没有时 `GET /v1/videos/{id}/content`（带密钥、跟随跳转）。临时地址会过期。

## 注意事项

- Seedance 2.5：不写 role 的图一律当参考图；首帧 / 首尾帧必须显式写 role。
- 参考音频：单条 2–15 秒、合计 ≤ 15 秒，**不收 WAV**（用 MP3）。
- 提交被拒不扣费，任务失败自动退款（`refund_on_fail: true`）。
- 503 `no_available_channel` / `model_not_found` 多半是模型名错，不要重试。
- 回执不含扣费，按报价记账，到控制台“使用日志”核对。

## 验收记录

| 日期 | 项目 | 结果 |
|---|---|---|
| 2026-12-09 | 只读自检（模型在线、任务接口、/api/pricing 报价） | ✅ |
| 2026-12-09 | mock 全流程（/zz 假接口） | ✅ |
| | 真实试跑 1 条 | 待用户同意 |
