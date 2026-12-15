# 版本记录

## v1.1（1.1.0）· 2026-12-09

- 接入 6 家中转站：巨日禄 `jurilu`、wetoken `wetoken`、汕头 `whatstoken`、深圳 `runy`（方舟 V3 协议，公共实现 `common.ark_*` + `_ark.py`）、字字动画 `zizi`（自有 /v8 协议、`/api/pricing` 实时报价）、Xoras `xoras`（/v1/video/generations）；每家一个适配器和一份 `docs/channels/<站点>.md`。erchun 即 cmaker，沿用。
- 只收 URL 的上游：`common.public_urls` 默认把素材转 base64 随请求发；可选发到 Vercel 项目 `duanju-assets` 长期保留（`*.vercel.app` 在中国大陆被墙，国内上游拉不到，只给海外节点用），可按素材类型分开配。
- 出口代理：渠道 `proxy` / `proxy_ssh`，站点拦海外 IP 时经国内机器 `ssh -D` 隧道（自动起）；runy 经 tailnet 上的国内机器接通。
- 按 token 计价：`price.per_million_tokens`，tokens/秒按分辨率和画幅算（480p 按 480×854，与官方价目表 2.5 480p ¥0.67/秒、720p ¥1.51/秒一致）；实扣按回执 `usage` 算。
- 价格都取各站人民币报价，预算币种改为元；cmaker“点”、Xoras“$”额度用 `defaults.fx` 换算，没有汇率的渠道拒绝报价。
- 素材默认发 Vercel 临时地址（`asset_host` 默认 vercel），最后使用 30 分钟后自动删除并重新部署（`DJ_VERCEL_TTL_MIN`，`tools/vercel_assets.py list|clean`，gen.py 跑完自动清）；国内上游拉不到时渠道改 `asset_host: data`。
- 新增渠道：cmaker 冲量版-2 / 轩渠道2 按秒 / 火山2.5官转（lyr、erchun 各一套），whatstoken special；runy 2.5 先按 ¥70/百万估价。
- mock_api 增加方舟（`/ark`）、字字动画（`/zz`）、Xoras（`/xo`）假接口。

## v1（1.0.0）· 2026-12-09

第一个可交付给其他 agent 使用的版本。

- 上游适配层：每家上游一个文件 `tools/providers/<站点>.py`，公共函数在 `common.py`，新站点从 `_template.py` 复制；渠道用 `provider:` 指定。
- 接入 cmaker 聚合平台（先上传再提交、幂等键、302 取片不带密钥、`/pricing` 实时报价）和本机 Codex 生图。
- “Seedance 2.5 特惠版”下架：`erchun-tehui / lyr-tehui` 改用“官转特价:Seedance 2.5 - xuanxuan”（按条）。
- 按渠道设置 `max_parallel / timeout / poll_interval`，并发按渠道分组限制；观察超时不算失败，`gen.py resume` 续查。
- `gen.py test` 查模型是否在线、余额、报价；新增 `gen.py models`。
- 生图不指定渠道时自动选：本机有 codex 用 codex，否则用中转站生图模型 `image-cmaker`。
- 飞书命令行 `tools/feishu.py`：授权、自动续期、读共享文档元数据、下载表格 / 多维表格 / 文档及图片附件（附 `清单.csv`）、上传成片、md 导入；`new_ep.py --feishu`。
- 文档：`docs/新用户上手.md`、`docs/接入新渠道.md`、`docs/channels/`（cmaker 样板 + 空模板）、`AGENTS.md`、`requirements.txt`。
- 移除没有真实接口的占位渠道（官方按条、v6k 特价 / BB），等拿到接口后按模板接入。
