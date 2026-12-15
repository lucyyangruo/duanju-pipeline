# 上游：codex（本机 Codex CLI 生图）

| 项 | 内容 |
|---|---|
| 站点标识 | `codex`（适配器 `tools/providers/codex.py`） |
| 调用方式 | 本机 `codex exec -i <参考图>… -- "<生图要求>"`，Codex 用自带的生图工具出图并存到临时目录 |
| 鉴权 | 本机 `codex login`；不需要 API Key |
| 计价 | 走 Codex 订阅额度，流水线按 0 记账 |
| 接入状态 | v1：历史上人物三视图、道具、场景改图都用它 |

## 渠道

| 渠道名 | 用途 |
|---|---|
| `image-codex` | 人物三视图（按《人物三视图工作流程》）、道具、场景改图 |

## 选用规则

`gen.py image` 不写 `--channel` 时按 `defaults.image_channels` 的顺序选：本机装了 codex 就用 `image-codex`，没有就落到中转站生图模型 `image-cmaker`（按张计费，走图像预算）。

## 注意事项

- 同步执行，一张最多等 `timeout`（默认 900 秒）；不能 `resume`，失败直接重跑。
- 并发不要太高（默认 3），Codex 自身有速率限制。
