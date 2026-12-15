# 上游：汕头 whatstoken

| 项 | 内容 |
|---|---|
| 站点标识 | `whatstoken`（适配器 `tools/providers/whatstoken.py`，方舟公共实现 `common.ark_*`） |
| 控制台 / 文档 | https://www.whatstoken.ai ；原始资料存在 `docs/channels/_refs/whatstoken/` |
| Base URL | `https://www.whatstoken.ai`（方舟原生 `{base}/api/v3/contents/generations/tasks`；另有 OpenAI 风格 `/v1/video/generations`，未用） |
| 接口风格 | 火山方舟 V3：JSON 提交，素材 URL 或 base64 |
| 鉴权 | `Authorization: Bearer ${WHATSTOKEN_API_KEY}`（令牌 `default`） |
| 计价单位 | 元：模型广场“默认货币”切 CNY 后显示的人民币价（站点按自己的汇率从美元换算） |
| 接入状态 | 只读自检通过、mock 通过；真实试跑待用户同意 |
| 最近核对 | 2026-12-09 |

## 渠道

| 渠道名 | 模型 | 计价（720p，无参考视频 / 含参考视频） | 时长 | 用途 |
|---|---|---|---|---|
| `whatstoken-sd25` | `seedance-2.5-official`（官转，9.2 折） | ¥65.81 / ¥39.36 每百万 token ≈ ¥1.42/秒 | 4–30 秒 | 官转线路 |
| `whatstoken-sd25-economy` | `seedance-2.5-economy`（官转，6 折，非全透传） | ¥42.92 / ¥25.67 每百万 token ≈ ¥0.93/秒 | 4–30 秒 | 便宜，出片速度不稳（timeout 7200） |

| `whatstoken-sd25-special` | `seedance-2.5-special`（火山线路，8.7 折） | $9.309/百万 = ¥62.26 每百万 token ≈ ¥1.34/秒 | 4–30 秒 | 备选 |

其他 2.5（2026-12-10 CNY 显示）：`seedance-2.5` / `-volcano`（BytePlus / 火山官方直连）¥102.29、`-4k`（4k 档 ¥44.93）。列表页显示的 special“¥37.22”是含参考视频的价，别看错。

## 调用流程

同 `jurilu.md`（方舟 V3）。2.5 最多 30 图 + 10 视频 + 10 音频，时长 4–30 或 -1。

## 注意事项

- 站点余额实际按美元扣，人民币价是站点按它的汇率换算的显示价；对账时以控制台为准。
- 查不存在的任务号返回 404“任务不存在”。

## 验收记录

| 日期 | 项目 | 结果 |
|---|---|---|
| 2026-12-09 | 只读自检（任务接口、模型在线、报价） | ✅ |
| 2026-12-09 | mock 全流程（arkmock，含 USD 换算） | ✅ |
| | 真实试跑 1 条 | 待用户同意 |
