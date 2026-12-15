# 上游：wetoken

| 项 | 内容 |
|---|---|
| 站点标识 | `wetoken`（适配器 `tools/providers/wetoken.py`，方舟公共实现 `common.ark_*`） |
| 控制台 | https://wetoken.top/console/user-v2/token |
| Base URL | `https://www.wetoken.top`（任务接口 `{base}/api/v3/contents/generations/tasks`） |
| 接口风格 | 火山方舟 V3：JSON 提交，素材 URL 或 base64 |
| 鉴权 | `Authorization: Bearer ${WETOKEN_API_KEY}`（令牌“诚迈内测”） |
| 计价单位 | 元；按 token |
| 接入状态 | 只读自检通过、mock 通过；真实试跑待用户同意 |
| 最近核对 | 2026-12-09 |

## 渠道

| 渠道名 | 模型 | 计价 | 时长 | 素材上限 | 用途 |
|---|---|---|---|---|---|
| `wetoken-sd25` | `doubao-seedance-2-5-260628` | 无参考视频 ¥70/百万 token ≈ ¥1.51/秒；带参考视频 ¥42 | 4–30 秒 | 先按图 9 / 音频 3 | 备用 |

`/v1/models` 可查在线模型（含 2.0 / 2.0-fast / 2.0-mini / 1.x）。

## 调用流程

同 `jurilu.md`（方舟 V3）：素材 base64 → `POST /api/v3/contents/generations/tasks` → `GET …/{id}` → `content.video_url` 不带密钥下载 → `usage` 算实扣。

## 计价待核实

- 模型说明写“含视频 ¥42/M、不含视频 ¥70/M tokens”，价目表 / 计费页却是“按次计费 ¥7/次（default 分组）”。渠道先按 ¥70/百万报价（偏高），第一次试片后看控制台“费用流水”定。
- `hazel-video-2-5`（即梦账号聚合，/v1/videos，统一 ¥10/百万 token，480P–4K，5–30 秒）不在当前密钥的 /v1/models 里，没接；要用先问站点开通。

## 注意事项

- 查不存在的任务号返回 400 `task_not_exist`（new-api 包装），自检据此判断密钥有效。
- 失败退款按方舟规则设 `refund_on_fail: true`，首条真实失败时核对一次。

## 自检

```bash
python tools/gen.py test wetoken-sd25
```

## 验收记录

| 日期 | 项目 | 结果 |
|---|---|---|
| 2026-12-09 | 只读自检（任务接口、模型在线、报价） | ✅ |
| 2026-12-09 | mock 全流程（arkmock） | ✅ |
| | 真实试跑 1 条 | 待用户同意 |
