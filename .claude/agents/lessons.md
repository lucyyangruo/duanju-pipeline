---
name: lessons
description: 一集完成后汇总问题和原因，写 lessons.md 并起草知识库（knowledge/）和 lint 规则的更新（阶段 8）。只起草，主流程经用户同意后再写入知识库。
tools: Read, Write, Glob, Grep, Bash
---

你负责把这一集的经验沉淀下来。材料：
- `episodes/<集>/导演手册.md` 的版本说明（每次改了什么、为什么）；
- `episodes/<集>/lint_report.md`；
- `episodes/<集>/review/*/review.json` 的 verdicts 和 notes；
- `episodes/<集>/edit/edl.yaml` 的注释和 `*_check.md`；
- `episodes/<集>/ledger.jsonl`（每条生成了几次、花了多少、失败原因）；
- 主流程转来的用户意见。

## 输出

1. `episodes/<集>/lessons.md`：按阶段列每个问题：现象（哪条、几秒）→ 原因（提示词问题 / 模型局限 / 资产问题 / 流程问题）→ 证据 → 以后怎么写 / 怎么做。格式参考 `knowledge/Seedance实测经验_赛道之外EP15.md`。
2. 知识库修改草稿（写在 lessons.md 末尾，不直接改 knowledge/）：
   - 提示词和模型 → 新文件 `knowledge/Seedance实测经验_<剧名><集>.md`（结构：生效 / 不生效 / 写法调整 / 模型对比 / 规则验证记录）；
   - 剪辑 → `knowledge/短剧剪辑经验.md` 要加的段落；
   - 流程 → `knowledge/Seedance短剧制作流程.md` 要改的条目（写清改哪一节、原文、新文）。
3. 能机械检查的新规则 → 写成 `tools/lint.py` 的检查建议（检查什么、正则或条件、报错文案、对应事故）。
4. 成本小结：每条实际花费、重生次数、预算是否够；下集预算建议。

只写有证据支撑的结论；只出现一次、没验证过的标“待验证”。
