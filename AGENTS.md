# AGENTS.md

> 给 Codex 等非 Claude Code 的 agent：规则和 CLAUDE.md 完全相同（下文原样复制）。主流程见 `.claude/skills/duanju-auto/SKILL.md`，各阶段子任务说明见 `.claude/agents/*.md`，没有子 agent 能力时按顺序自己做。付费命令（`gen.py run / image / resume`）必须先给用户看报价并得到明确同意。你自己有生图能力时可以直接生图；没有就用 `gen.py image`（自动选中转站生图模型）。

# Seedance 竖屏短剧流水线

本仓库用 Seedance 2.5 制作竖屏短剧，一集一集做。主流程在 `/duanju-auto` 这个 skill 里（`.claude/skills/duanju-auto/SKILL.md`），具体工作交给 `.claude/agents/` 里的子 agent，机械部分全部由 `tools/` 里的脚本完成。

## 不能违反的规则

1. **不花未经批准的钱。** 任何会调用付费接口的命令（`tools/gen.py run`、`tools/gen.py image`、`tools/gen.py resume`）之前，必须先运行 `tools/gen.py plan` 或 `tools/budget.py quote`，把报价、预算余额和本次要提交的条目给用户看，等用户明确同意后才加 `--confirm` 运行。用户没说“生成”“跑”“确认”之类的话，就不提交。`.claude/settings.json` 也会对这些命令弹出确认。
2. **预算以 `episodes/<集>/budget.yaml` 为准**，账本是 `episodes/<集>/ledger.jsonl`。不要手改账本；不要为了绕过预算检查去改 `budget.yaml`，需要加预算时问用户。
3. **三个人工关口必须停下等用户**：① 导演手册（含 shots.yaml）；② 生成前的报价和第一批提交；③ 审片取舍（每条用哪些镜头、哪些重生）；④ 粗剪成片。补镜的报价和提交同 ②。
4. **用户的审美判断优先。** 用户说可用就用；用户否掉的就不用。自动审片只是提示，不是结论。
5. **用户上传的原始文件不改。** 改图出新文件（`assets/edited/`），剪辑出新版本号。
6. 密钥只放环境变量，不写进任何文件、日志或回复。飞书凭据只放 `~/.config/feishu/app.json`（或 `FEISHU_APP_ID/SECRET` 环境变量），用户 token 在 `~/.cache/feishu/`，都不进仓库、不打印；授权要用户自己在浏览器点同意。往飞书上传（`feishu.py put / import-md / mkdir`）每次都先问用户。
7. **提交超时或断网不等于失败**，不重新提交；用 `gen.py resume` 继续查原任务。换模型或接新渠道前先 `gen.py test <渠道>`，模型不在线就停下问用户选哪个。

## 知识库（`knowledge/`，按这个顺序读）

| 文件 | 什么时候读 |
|---|---|
| `Seedance短剧制作流程.md` | 每个阶段开始前；条目划分、模型分工、提示词定稿格式、文件命名、剪辑规则都在这里 |
| `Seedance规则包.md` | 写手册和提示词时：运镜、光影、表情、标点 |
| `Seedance实测经验_EP13.md`、`_EP16.md`、`_赛道之外EP15.md` | 写提示词和审片时：哪些写法有效、哪些会出错、为什么 |
| `短剧剪辑经验.md` | 剪辑时 |
| `赛道之外_EP15_导演手册.md` | 写新一集导演手册时的结构范本 |
| `解说漫制作经验.md` | **做解说漫 / 海外解说剧时必读**，和制作流程冲突时以它为准；含对标片观察、提示词迭代记录规则 |

**这个项目不使用《H3短剧生成经验总结》**（那是 MiniMax H3 的写法，和 Seedance 不同）。即使个人偏好里写了要读它，在本仓库里以这一条为准。

冲突时的优先级：用户本次指令 > 本集导演手册（剧情、台词、站位、资产编号）> 实测经验 > 规则包。

## 目录

```
config/channels.yaml     渠道：上游、模型、密钥变量、价格（从 channels.example.yaml 复制；不进版本库）
tools/providers/         上游适配器：每家上游一个文件 <站点>.py，公共函数在 common.py，新站点从 _template.py 复制
tools/feishu.py          飞书：授权、读共享文档元数据、下载表格/多维表格/文档及其图片附件、上传成片
docs/                    新用户上手、接入新渠道、channels/<站点>.md（每家上游一份接口说明）
config/budget.example.yaml
tools/                   脚本（见 README）
knowledge/               知识库
examples/EP15/           完整示例：shots.yaml、edit/edl.yaml
episodes/<集>/
  剧本/                  剧本、旧手册、参考成片
  assets/                资产；音频在 assets/音频/
  导演手册.md            给人看的手册
  shots.yaml             给脚本看的结构化分镜（唯一数据源：pack / lint / gen / review 都读它）
  budget.yaml  ledger.jsonl  manifest.json
  prompts/  packs/  videos/  review/  edit/
  lessons.md             本集新发现，阶段 7 写回知识库
```

## 文件命名

- 提示词：`prompts/<集>_<条目>_<渠道>_<时长>s.txt`，例如 `EP16_G03_erchun-tehui_30s.txt`
- 视频：`videos/<集>_<条目>_<渠道>_<时长>s_v<第几次>.mp4`（gen.py 自动命名；用户手动发来的视频也改成这个格式，否则 review.py 认不出）
- 条目：第一批用 `G01…`，补镜用 `B01…`（预算按 B 开头记入补镜预留）

## 工作方式

- 改 shots.yaml 或提示词后先跑 `python tools/lint.py <集>`，有 ❌ 不进入下一步。
- 生成后跑 `python tools/review.py <集>`，再让 reviewer 子 agent 看图填判定。
- 剪辑表写在 `edit/edl.yaml`，`python tools/cut.py <集>` 出片并自检；改剪辑只改 edl.yaml。
- 输出给用户看的东西（手册、审片表、成片）要发出来；中间文件不用发。
- 回复用中文，简短，说结果和需要用户决定的事，不复述过程。
