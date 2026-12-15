# Seedance 短剧流水线 v1

把《赛道之外》EP15 走通的整套流程固定下来：**导演手册 → 自检 → 提示词 → 报价 → 生成 → 审片 → 补镜 → 剪辑 → 经验更新**。
Claude Code 负责判断（写手册、写提示词、看图审片、写剪辑表），`tools/` 里的脚本负责机械部分（检查、打包、调 API、记账、拆帧、剪辑），每个花钱或需要审美判断的地方停下来等你。

```
你 ──/duanju-auto EP16──▶ Claude Code（主流程，.claude/skills/duanju-auto）
                            ├─ director      写 导演手册.md + shots.yaml
                            ├─ auditor       只读自检
                            ├─ prompt-writer 写提示词 txt
                            ├─ reviewer      看帧审片，填 review.json
                            ├─ editor        写 edl.yaml
                            └─ lessons       汇总经验，起草知识库更新
                          tools/：lint · pack · budget · gen · review · cut · combo · new_ep · mock_api
```

## 1. 安装

```bash
# 需要 Python 3.10+、ffmpeg（含 ffprobe）
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

用 Claude Code 打开这个文件夹（自动读 `CLAUDE.md`、`.claude/`）；其他 agent 读 `AGENTS.md`。新用户要准备什么见 **`docs/新用户上手.md`**。版本见 `VERSION`、`CHANGELOG.md`。

## 2. 接入上游渠道

```bash
cp config/channels.example.yaml config/channels.yaml
export ERCHUN_API_KEY=...  LYR_API_KEY=...      # channels.yaml 里引用的环境变量
python tools/gen.py test lyr-tehui              # 只读：模型是否在线、余额、报价；不扣费
python tools/gen.py models lyr-tehui            # 列出平台当前在线模型和价格
```

每家上游一个适配器文件 `tools/providers/<站点>.py`，一份说明 `docs/channels/<站点>.md`；渠道用 `provider: <站点>` 指定：

| provider | 上游 | 说明 |
|---|---|---|
| `cmaker` | 诚迈 cmaker 聚合平台 | 视频主力（官转特价 Seedance 2.5 按条、承梦按秒）、中转站生图；价格从 `/pricing` 实时取 |
| `codex` | 本机 codex CLI | 生图，不按张计费 |
| `jurilu` | 巨日禄 drawstar | 方舟协议，Seedance 2.5 按 token（¥） |
| `wetoken` | wetoken | 方舟协议，Seedance 2.5 按 token（¥） |
| `whatstoken` | 汕头 whatstoken | 方舟协议，Seedance 2.5 official / economy 按 token（取 CNY 显示价） |
| `runy` | 深圳 runy | 方舟协议；站点拦海外 IP，经 tailnet 国内机器 ssh 代理 |
| `xoras` | Xoras | /v1/video/generations，Seedance 2.5 按秒（$ 额度，充值 1 元 = 1$） |
| `zizi` | 字字动画 | 自有 /v8 协议，Seedance 2.5 按秒（¥），实时查价 |
| `mock` / `arkmock` | `tools/mock_api.py` | 不花钱试跑（multipart / cmaker / 方舟 / 字字动画） |

只收 URL 的上游（方舟几家、字字动画、Xoras）默认把素材转成 base64 随请求发；也可以 `asset_host: vercel` 发到 Vercel 项目 `duanju-assets`（`https://duanju-assets.vercel.app/a/<哈希>`，长期保留、公开），但 `*.vercel.app` 在中国大陆被墙，国内上游拉不到。价格都取各站人民币报价；渠道币种不是元时按 `defaults.fx` 换算，没汇率就不报价。站点拦海外 IP 时渠道写 `proxy` / `proxy_ssh` 走国内机器。

每个渠道可以单独写 `max_parallel`（同时在跑几条，按渠道分开限流）、`timeout`、`poll_interval`，没写用 `defaults`。生图不指定渠道时按 `defaults.image_channels` 自动选：本机有 codex 用 codex，没有就用中转站生图模型。

接新上游（要向对方要什么、怎么写适配器、怎么验收）见 **`docs/接入新渠道.md`**。

## 2.5 飞书

资产表、剧本在飞书上，或成片要回传飞书：配置和用法见 `docs/新用户上手.md` 第 3 节。

```bash
python tools/feishu.py login | status
python tools/feishu.py meta <链接>
python tools/feishu.py pull <链接> <本地目录>        # 表格/多维表格/文档 + 图片附件 + 清单.csv
python tools/feishu.py put <文件夹token> <文件>…    # 上传成片
```

## 3. 做一集

```bash
python tools/new_ep.py EP16 --budget 260 --reserve 0.3 --assets ~/Downloads/v1资产
# 把剧本放进 episodes/EP16/剧本/
```

在 Claude Code 里：

```
/duanju-auto EP16
```

它会按阶段推进，以下地方一定停下等你：

| 关口 | 你要做的 |
|---|---|
| 导演手册 | 审手册、回答创作问题（台词、取舍、站位） |
| 报价 | 看 `gen.py plan` 的报价和预算余额，说“生成”才会提交（Claude Code 还会再弹一次权限确认） |
| 审片 | 确认每条用哪些镜头、哪些重生；你的判断覆盖自动审片 |
| 补镜报价 | 同报价 |
| 粗剪 | 看成片，提修改；每次改出一个新版本 |

也可以随时说“从阶段 5 开始”“只重做 G03”，或者自己去平台手动生成，把视频按标准文件名放进 `videos/` 再让它审。

## 4. 预算护栏

`episodes/<集>/budget.yaml`（每集可以不一样）：

```yaml
total: 260           # 本集总预算
reserve: 0.30        # 补镜预留：<1 是比例，≥1 是金额
max_takes: 1         # 第一批每条最多生成几次
max_patch_takes: 2   # 每条补镜最多几次
image_budget: 20     # 改图预算（从总预算里扣）
```

- 第一批上限 = 总额 − 补镜预留 − 改图预算；G 开头的条目记第一批，B 开头的记补镜，改图记图像。三块互不挪用，不够就停下问你。
- 每次提交前按渠道查价；超上限、超次数、没价格的条目都会被拒绝。
- 和已成功的某次**完全相同**（提示词 + 素材 + 渠道 + 时长）的任务不会重复提交，除非加 `--force`（仍受次数限制）。
- 账本 `ledger.jsonl` 记录每次提交的报价和实际扣费；`python tools/budget.py status EP16` 随时看。
- 中断（断网、关机）后 `python tools/gen.py resume EP16` 只继续轮询已提交的任务，不会重复扣费。

## 5. 脚本一览

| 命令 | 作用 |
|---|---|
| `python tools/new_ep.py EP16 --budget 260` | 新建一集的目录和预算 |
| `python tools/lint.py EP16 [--yaml-only]` | 检查 shots.yaml 和提示词：台词量、镜头时长、静音镜头、OS 闭嘴、起幅动作、落幅“看着”、姿态和服装区分点、禁用道具、@图编号……规则全部来自实测事故 |
| `python tools/pack.py EP16 [--zip]` | 按上传顺序打包每条的参考图、音频、提示词（手动上传平台时用） |
| `python tools/combo.py out.png a.png b.png:l,t,r,b` | 多张道具图拼成一张（灰底、等高） |
| `python tools/budget.py quote|status EP16` | 报价 / 已用和剩余 |
| `python tools/gen.py test|models <渠道>` | 渠道只读自检 / 列在线模型和价格 |
| `python tools/gen.py plan EP16 --all` | 提交计划（不花钱） |
| `python tools/gen.py run EP16 --entries G01 G02 --confirm` | 提交、轮询、下载、记账 |
| `python tools/gen.py resume EP16` | 继续轮询未完成的任务 |
| `python tools/gen.py image EP16 --name X --image a.png --prompt "…" [--mask m.png] [--channel …] --confirm` | 生图 / 改图，输出到 `assets/edited/X.png`，原图不动；不写渠道自动选 |
| `python tools/feishu.py pull <链接> <目录>` | 下载飞书共享表格 / 文档及图片附件 |
| `python tools/review.py EP16` | 拆镜头、人声段、音高，导出每镜三帧和缩略图表，和 shots.yaml 对齐 |
| `python tools/cut.py EP16` | 按 `edit/edl.yaml` 出片；帧率跟素材走；自检剪辑点是否切到台词 |

## 6. 不花钱试一遍

```bash
python tools/mock_api.py --port 8765 &                  # 假 API：返回带文字的测试画面
export DJ_CHANNELS=config/channels.mock.yaml             # 指向假 API 的渠道配置
export DJ_EPISODES=/tmp/dj_test                          # 试跑剧集放在别处，不碰正式目录
python tools/new_ep.py EP15 --budget 80
cp examples/EP15/shots.yaml $DJ_EPISODES/EP15/
cp examples/EP15/prompts/*.txt $DJ_EPISODES/EP15/prompts/
#   把 EP15 的资产（v1资产、音频、combos、edited、refs）放进 $DJ_EPISODES/EP15/assets/
python tools/budget.py quote EP15
python tools/gen.py plan EP15 --all
python tools/gen.py run EP15 --entries G01 B02 --confirm
python tools/gen.py run EP15 --entries G01 --confirm     # 再跑一次：会被去重拦下
python tools/budget.py status EP15
```

提示词里写 `MOCKFAIL` 可以模拟失败任务。`channels.mock.yaml` 里的 `cm-*` 渠道走模拟 cmaker 协议（上传 → JSON 提交 → 302 取片），`cm-tejia` 设了 `max_parallel: 1` 用来验证按渠道限流。`ark-yuan / ark-usd / ark-nofx` 走模拟方舟协议（验证 token 计价、美元换算、没汇率拒绝报价），`zz-720p` 走模拟字字动画。

## 7. 示例与知识库

- `examples/EP15/shots.yaml`：《赛道之外》EP15 的完整结构化分镜（回填）；`examples/EP15/prompts/`：EP15 实际投喂的 7 条提示词（原样保留，`lint.py` 会在它们身上标出 EP15 真实出过事故的地方：静音镜头没写“没有任何人声”、起幅有动作、姿态只写在总控等，可以当反例看）；`examples/EP15/budget.yaml`：预算示例；`examples/EP15/edit/edl.yaml`：用户最终认可的 v3 粗剪剪辑表（94.5 秒）。用 EP15 的素材跑 `cut.py` 能逐帧复现 v3。
- `knowledge/`：制作流程 v1.3、规则包、实测经验（EP13、EP16、赛道之外 EP15）、剪辑经验 v2、EP15 导演手册。阶段 8 会起草更新，经你同意后写回；如果你同时在用 claude.ai 的项目，记得把更新同步过去。
