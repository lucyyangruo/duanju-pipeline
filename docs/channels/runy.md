# 上游：深圳 runy

| 项 | 内容 |
|---|---|
| 站点标识 | `runy`（适配器 `tools/providers/runy.py`，方舟公共实现 `common.ark_*`） |
| 控制台 | https://runy.yitd.cn/app/workbench/api-keys |
| Base URL | `https://runy.yitd.cn`（任务接口 `{base}/api/v3/contents/generations/tasks`） |
| 接口风格 | 火山方舟 V3：JSON 提交，素材 base64；真人素材要先进站点素材库（AK/SK 签名 `/v1/video?Action=CreateAsset`，未接） |
| 鉴权 | `Authorization: Bearer ${RUNY_API_KEY}`（令牌“诚迈内测”） |
| 余额 | `GET {base}/v1/account/balance` → `data.available_balance`（元） |
| 计价单位 | 元；按 token |
| 网络 | ⚠ 站点前的阿里云 WAF（Tengine，`acw_tc` cookie）**拦海外 IP**：流水线服务器 <海外服务器IP>（美国 netcup 机房）所有请求都返回 405；国内 IP 正常。渠道写 `proxy` + `proxy_ssh`，经 tailnet 上的国内机器 <国内代理机>（<国内代理机tailnet地址>，太原电信）走 `ssh -D` 隧道，适配器自动起隧道 |
| 接入状态 | 经代理只读自检通过（余额 ¥61.73）、mock 通过；真实试跑待用户同意 |
| 最近核对 | 2026-12-09 |

## 渠道

| 渠道名 | 模型 | 计价 | 时长 | 用途 |
|---|---|---|---|---|
| `runy-sd25` | `doubao-seedance-2-5` | **价格未公布**（price 留空，不报价、不会提交） | 4–30 秒 | 问到价格后启用 |
| `runy-sd25-flash` | `doubao-seedance-2.5-flash` | ¥46/百万 token ≈ ¥0.99/秒 | 4–30 秒 | 备用 |

其他模型：`doubao-seedance-2-0-fast`（¥37）、`-2-0-mini`、`doubao-seedance-2.0`。

## 代理

```yaml
proxy: "socks5h://127.0.0.1:1081"     # 所有接口请求走它
proxy_ssh: "root@<国内代理机tailnet地址>"        # 端口没开时自动 ssh -f -N -D 127.0.0.1:1081 起隧道（需要免密 ssh）
```

成片下载先直连（CDN 一般不限地区），失败再走代理。换了服务器或国内机器时改这两行；服务器本身在国内就删掉。

## 待解决

- 问站点 2.5 标准版单价，填进 `runy-sd25` 的 `price.per_million_tokens`。

## 验收记录

| 日期 | 项目 | 结果 |
|---|---|---|
| 2026-12-09 | 直连只读自检 | ❌ WAF 405（海外 IP） |
| 2026-12-09 | 经 tailnet 国内机器代理只读自检（任务接口、余额） | ✅ |
| 2026-12-09 | mock 全流程（arkmock） | ✅ |
