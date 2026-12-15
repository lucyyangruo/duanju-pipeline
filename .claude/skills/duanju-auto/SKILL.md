---
name: duanju-auto
description: 用 Seedance 2.5 自动化制作一集竖屏短剧（导演手册→自检→提示词→报价→生成→审片→补镜→剪辑→经验更新），调用本仓库 tools/ 脚本和已部署的视频/图像 API，带预算护栏。用法：/duanju-auto EP16（可加“从阶段 N 开始”）。
---

# 一集短剧的自动化流程

参数：集数（如 `EP16`），可选“从阶段 N 开始”。下面 `<集>` 指它，`E` 指 `episodes/<集>`。

**每个 ✋ 必须停下，把结果发给用户，等回复。** 用户没有明确同意，不进入下一阶段，更不提交任何付费任务。用户随时可以说“从阶段 N 开始”或“只做 G03”。

开始前读 `CLAUDE.md`。不读《H3短剧生成经验总结》。

## 阶段 0 · 准备

1. `E` 不存在：问用户本集预算（总额、补镜预留比例），然后 `python tools/new_ep.py <集> --budget <总额> [--reserve 0.3] [--assets <资产文件夹>] [--feishu <飞书链接>…]`，请用户把剧本放进 `E/剧本/`、资产放进 `E/assets/`。
   - 用户给的是**飞书链接**（资产表、剧本文档、多维表格、文件夹）：先 `python tools/feishu.py status`；没授权或过期就请用户按 `docs/新用户上手.md` 第 3 节配置并运行 `python tools/feishu.py login`（需要用户在浏览器里点同意，你不碰账号密码）。然后 `feishu.py meta <链接>` 看结构，`feishu.py pull <链接> E/assets/飞书/<名字>`（剧本文档拉到 `E/剧本/飞书/`）。读 `清单.csv`，按“行首文字 / 列名”把图片和音色对到人物、场景、道具，列一张对照表给用户确认；对不上的问用户，不猜。
2. `config/channels.yaml` 不存在：从 `config/channels.example.yaml` 复制，按用户实际有的密钥删改，然后逐个 `python tools/gen.py test <渠道>`。每家上游的说明在 `docs/channels/<站点>.md`。test 报模型不在线时，`gen.py models <渠道>` 列出在线模型，让用户选，不自己换。
3. 生图（缺的道具、人物状态版、场景改图）：你自己有生图能力（如 Codex）可以直接用；没有就用 `python tools/gen.py image …`，不写 `--channel` 会自动选：本机有 codex 用 codex，否则用中转站生图模型 `image-cmaker`（按张计费，先报价、用户同意后加 `--confirm`）。
4. `python tools/budget.py quote <集>`（shots.yaml 还没有时跳过）——让用户心里有数。

## 阶段 1 · 导演手册 ✋

交给 **director** 子 agent：读 `E/剧本/`、`E/assets/` 的文件清单、知识库，写 `E/导演手册.md` 和 `E/shots.yaml`（格式照 `examples/EP15/shots.yaml`）。
- 创作上拿不准的（台词改写、取舍、站位）由 director 列成问题，你转给用户，不要替用户决定。
- director 交回后跑 `python tools/lint.py <集> --yaml-only`，把 ❌ 交回 director 改到没有。
- `python tools/budget.py quote <集>`：第一批报价超出上限就回到 director 调条目或渠道。

✋ 把手册（可读版）、条目表（条目 / 渠道 / 时长 / 报价）、待确认的问题发给用户。用户的修改由 director 落实，回到本阶段开头。

## 阶段 2 · 手册自检

交给 **auditor** 子 agent：按《制作流程》第三节逐条检查手册和 shots.yaml，输出问题清单和修改；director 改完后再跑 lint。
把问题和改动简要列给用户（不需要等确认，除非涉及剧情或台词）。

## 阶段 3 · 提示词

交给 **prompt-writer** 子 agent：每条一个 `E/prompts/<集>_<条目>_<渠道>_<时长>s.txt`。
- `python tools/lint.py <集>`：❌ 交回 prompt-writer 改到没有；⚠ 由它逐条判断改或说明理由。
- `python tools/pack.py <集> --zip`：按上传顺序打包（`packs/<条目>/图01_…`、`音频01_…`、`上传顺序.txt`）。

## 阶段 4 · 报价与生成 ✋（花钱）

1. `python tools/gen.py plan <集> --all`，把输出原样发给用户：每条的渠道、时长、价格、图/音频数量、预算余额；有 ❌ 的条目说明原因。
2. **✋ 等用户明确说“生成 / 确认 / 跑”**，以及要跑哪些条目。用户也可以选择自己手动去平台生成，把视频发回来（改成标准文件名放进 `E/videos/`）。
3. 用户同意后：`python tools/gen.py run <集> --entries <用户同意的条目> --confirm`（在后台运行，长任务用 run_in_background）。中断了用 `python tools/gen.py resume <集>`（只轮询已提交的任务，不会重复扣费；运行前同样要用户知情）。
4. 跑完 `python tools/budget.py status <集>`，把已用 / 剩余告诉用户。失败的条目报告错误原因，不自动重试——重试也要花钱，问用户。

## 阶段 5 · 审片 ✋

1. `python tools/review.py <集>`（只审新视频）。
2. 交给 **reviewer** 子 agent：逐条看 `E/review/<视频>/shot_XX.jpg`、`sheet.jpg`、`review.json`，对照手册和 shots.yaml 填每个镜头的判定（可用 / 局部可用＋入出点 / 重生＋原因＋归因：提示词问题还是模型局限），写回 `review.json` 的 verdicts 和 `review.md`。判定必须引用帧证据（哪张图、几秒）。
3. 把审片表发给用户：先列需要决定的（重生的、穿帮可接受与否的），再列可用的。
✋ 用户确认取舍。用户的判断覆盖 reviewer 的判断，写回 review.json。

## 阶段 6 · 补镜 ✋（花钱）

1. 能后期解决的（裁切放大、翻转、静帧收尾、换环境声、剪掉）先提方案让用户选。
2. 必须重生的：director 在 shots.yaml 里加 `B01…` 条目（同场景、同模型或制作流程推荐的补镜渠道），prompt-writer 写提示词 → lint → pack。
3. 同阶段 4：`gen.py plan <集> --entries B01 …` → ✋ 用户同意 → `run … --confirm`。补镜记入补镜预留；预留不够时停下问用户，不挪用。
4. 新视频回到阶段 5 审片。

## 阶段 7 · 剪辑 ✋

1. 交给 **editor** 子 agent：根据确认后的 review.json 和手册写 `E/edit/edl.yaml`（格式照 `examples/EP15/edit/edl.yaml`），场次之间默认 0.5 秒闪黑、结尾 1 秒黑；帧率 `auto`（以导入素材为准）。
2. `python tools/cut.py <集>`，读 `edit/<输出>_check.md`：剪辑点切到台词、环境声里有人声、不在剪辑点上的硬切——交回 editor 修 edl.yaml 再跑。
3. 把成片和缩略图表发给用户，附：总时长、每场时长、需要用户决定的取舍。
4. 用户要求同步到飞书时：问清目标文件夹，`feishu.py put <文件夹token> <成片>`（单文件 >20MB 先压成 480p 再传，上传后回下载校验）；审片表、手册用 `feishu.py import-md <文件夹token> <md>`。上传是对外操作，每次都要用户点头。
✋ 按用户反馈改 edl.yaml，输出新版本号（v2、v3…），不覆盖旧版。

## 阶段 8 · 经验更新

交给 **lessons** 子 agent：汇总本集手册改动、lint 命中、审片问题和归因、用户的修改意见、剪辑处理，写 `E/lessons.md`，并起草对 `knowledge/` 各文档的修改（只写有证据的结论，未验证的标“待验证”）。
把草稿给用户看，同意后写进 `knowledge/`；如果用户同时在用 claude.ai 项目，提醒他把更新同步过去。
lint.py 里能机械检查的新规则，也一并提出加到 `tools/lint.py`。

## 收尾

告诉用户：成片位置、预算用了多少（`budget.py status`）、下集可以直接复用的东西。
