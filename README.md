# xmedi-wechat-monitor · 公众号文章监控

定时监控指定微信公众号的文章更新，新文章自动归档到 SQLite，并可通过 Webhook、Server酱或邮件推送通知。

数据来自 [极媒数据](https://www.xmedi.cn) 开放 API（微信公众号数据接口），按次计费、成功才扣费。

## 解决什么问题

- 需要持续跟踪一批公众号（竞品、行业媒体、客户账号）的发文动态，不想人工刷。
- 新文章需要落到自己的数据库里做归档，后续做分析或接入 AI 流程。
- 文章发布后想第一时间收到通知（Webhook / 微信 / 邮件）。

## 运行效果

```
2026-12-05 10:00:01 INFO 账户余额：9850 分
2026-12-05 10:00:03 INFO 「示例公众号」发现 1 篇新文章

公众号「示例公众号」发布新文章
标题：2026 年新媒体行业的三个变化
发布时间：2026-12-05 09:32
摘要：……
链接：https://mp.weixin.qq.com/s/xxxx

2026-12-05 10:00:03 INFO 本轮完成：新文章 1 篇，费用 15 分，错误 0 个
```

真实接口返回示例见 [examples/](examples/)。

## 支持平台

本仓库专注**微信公众号**。视频号监控见姊妹仓库 [xmedi-channels-monitor](https://github.com/xmedi-data/xmedi-channels-monitor)；抖音/小红书等平台数据接口见[极媒 API 目录](https://www.xmedi.cn/catalog)。

## 架构

```
cron/计划任务/常驻进程
        │
        ▼
   monitor.py ──► xmedi_client.py ──► 极媒 API（api.xmedi.cn）
        │                                    │
        ▼                                    │ 按次计费
   storage.py（SQLite 去重/归档）             │ 成功才扣费
        │                                    │
        ▼                                    │
   notify.py（Webhook / Server酱 / 邮件）◄───┘
```

调用的极媒接口：

| 用途 | 接口 | 说明 |
| --- | --- | --- |
| 按名称搜公众号 | `wechat.search.accounts` | 首次配置时解析 gh_id |
| 账号文章列表 | `wechat.accounts.posts` | 每轮监控调用 |
| 文章详情 | `wechat.articles.detail` | 可选，正文与元信息 |
| 文章数据 | `wechat.articles.metrics` | 可选，阅读/点赞/在看 |
| 余额查询 | `account.balance` | 免费，启动时自检 |

## 安装

要求 Python 3.8+，仅一个依赖 PyYAML。

```bash
git clone https://github.com/xmedi-data/xmedi-wechat-monitor.git
cd xmedi-wechat-monitor
pip install -r requirements.txt
```

## 配置

1. 在 [xmedi.cn](https://www.xmedi.cn) 注册并创建 API Key（控制台：https://www.xmedi.cn/console）。
2. 设置环境变量（Key 不写入任何文件）：

```bash
# Windows PowerShell
$env:XMEDI_API_KEY = "xm_live_..."
# macOS / Linux
export XMEDI_API_KEY="xm_live_..."
```

3. 复制 `config.example.yaml` 为 `config.yaml`，填入要监控的公众号。

不知道公众号的 `gh_id`？用内置的搜索工具：

```bash
python monitor.py --resolve "公众号名称"
```

会列出候选账号的 `gh_id`，复制进 `config.yaml` 即可。

## 运行

```bash
# 持续运行（按 config.yaml 的 interval_minutes 轮询，默认 30 分钟）
python monitor.py

# 只跑一轮（配合 cron / Windows 计划任务）
python monitor.py --once
```

## 定时运行

**Linux cron**（每 30 分钟）：

```
*/30 * * * * cd /opt/xmedi-wechat-monitor && XMEDI_API_KEY=xm_live_... /usr/bin/python3 monitor.py --once >> monitor.log 2>&1
```

**Windows 计划任务**：程序 `python.exe`，参数 `monitor.py --once`，起始位置填仓库目录，触发器按需设置；在系统环境变量中配置 `XMEDI_API_KEY`。

## 错误处理与日志

- 单账号失败不影响其他账号，错误计数写入日志。
- 余额不足（`INSUFFICIENT_BALANCE`）时监控主动停止并提示充值，避免无效轮询——失败调用不扣费。
- 通知发送失败只记警告，不影响归档。
- 所有文章落库前以 `app_msg_id + idx` 去重，重复轮询不会产生重复记录或重复通知。

## 使用限制

- 每次接口调用按次计费，费用见响应 `meta.cost_fen`（单位：分）；价格以[官网](https://www.xmedi.cn)为准。
- 文章列表接口返回公众号近期文章，监控粒度受轮询间隔影响，高频需求请调小 `interval_minutes` 并注意成本。
- 仅采集公开内容，请遵守相关平台规则与法律法规。

## 相关链接

- 极媒数据官网：https://www.xmedi.cn
- API 文档：https://www.xmedi.cn/docs
- 公众号数据 API 介绍：https://www.xmedi.cn/catalog/wechat
- MCP / AI Agent 接入：https://github.com/xmedi-data/xmedi-mcp

## 许可证

MIT，见 [LICENSE](LICENSE)。
