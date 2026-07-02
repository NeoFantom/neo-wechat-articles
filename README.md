# neo-wechat-articles

`neo-wechat-articles` 是一个面向 AI Agent 的 **微信公众号文章分析工作流 + 脚本工具集 + Codex skill**。

它不是微信公众号下载工具本体，也不 fork 上游项目；它把现有优秀工具组合起来，并补上 Agent 容易漏掉的两件事：

1. **如何完整拉取某个时间段内的文章列表**，避免分页、日期边界、多图文消息导致遗漏。
2. **如何收集文章的官方合集分类**，让 Agent 能按公众号自己定义的合集组织文章。

## 依赖与致谢

本项目依赖并致谢：

- [`tmwgsicp/wechat-download-api`](https://github.com/tmwgsicp/wechat-download-api)
  - 用于扫码登录、公众号搜索、文章列表、RSS/feed、Markdown/JSON 自动化接口。
- [`wechat-article/wechat-article-exporter`](https://github.com/wechat-article/wechat-article-exporter)
  - 用于 Web UI、批量导出、官方合集下载能力；其源码也验证了官方合集接口的调用方式。

本项目定位：

> **工具集 + 补丁式脚本 + Agent 工作流说明。**

本项目不提供微信凭证、不保存登录态、不绕过平台限制、不替代上游工具。

## 目录结构

```text
neo-wechat-articles/
├── README.md
└── neo-wechat-articles/
    ├── SKILL.md
    ├── agents/openai.yaml
    └── scripts/wechat_articles.py
```

## 安装为 Codex skill

```bash
mkdir -p ~/.codex/skills
cp -R neo-wechat-articles ~/.codex/skills/neo-wechat-articles
```

或者直接在本仓库中让 Agent 读取 `neo-wechat-articles/SKILL.md`。

## 前置工具

默认约定本地已有：

```text
/home/neo/tools/wechat-search/wechat-download-api
/home/neo/tools/wechat-search/wechat-article-exporter
```

启动 API：

```bash
cd /home/neo/tools/wechat-search/wechat-download-api
. .venv/bin/activate
uvicorn app:app --host 127.0.0.1 --port 5000
```

启动 Web UI：

```bash
cd /home/neo/tools/wechat-search/wechat-article-exporter
corepack yarn dev --host 127.0.0.1
```

登录：

- API 登录页：`http://localhost:5000/login.html`
- Exporter Web UI：`http://127.0.0.1:3000/`

请使用有权限的微信公众号管理员/运营者账号。若扫码后出现多个账号，请选择真正的公众号后台账号。

## 1. 完整拉取时间段文章列表

示例：拉取“光子盒”2026 年 6 月全部文章元数据：

```bash
python3 neo-wechat-articles/scripts/wechat_articles.py fetch-range \
  --query '光子盒' \
  --start 2026-06-01 \
  --end 2026-07-01 \
  --out /tmp/wechat-guangzihe-2026-06/articles-complete.json
```

如果已经知道 fakeid：

```bash
python3 neo-wechat-articles/scripts/wechat_articles.py fetch-range \
  --fakeid 'MzAxMTgyMDQ2Mw==' \
  --start 2026-06-01 \
  --end 2026-07-01 \
  --out /tmp/wechat-guangzihe-2026-06/articles-complete.json
```

完整性策略：

- 用微信后台 `appmsgpublish` 原始接口分页。
- 按“发布组”分页，`begin` 每次增加请求的 `count`，而不是返回文章数。
- 一条群发可能包含多篇文章，所以返回文章数可能大于 `count`。
- 一直拉到当前页最早文章早于 `--start`。
- 去重后再按 `[start, end)` 过滤。
- 输出 raw page summary，方便审计边界。

## 2. 官方合集分类

`wechat-download-api` 的公开文章列表接口不会保留合集字段，但微信原始响应里通常有：

- `appmsg_album_infos`
- `album_id`
- `pay_album_info`

分类：

```bash
python3 neo-wechat-articles/scripts/wechat_articles.py classify-albums \
  --articles /tmp/wechat-guangzihe-2026-06/articles-complete.json \
  --out /tmp/wechat-guangzihe-2026-06/albums.json \
  --markdown /tmp/wechat-guangzihe-2026-06/albums.md
```

抽样验证官方合集接口：

```bash
python3 neo-wechat-articles/scripts/wechat_articles.py album-sample \
  --albums /tmp/wechat-guangzihe-2026-06/albums.json \
  --fakeid 'MzAxMTgyMDQ2Mw==' \
  --out /tmp/wechat-guangzihe-2026-06/album-endpoint-sample.json
```

底层接口来自 `wechat-article-exporter` 的实现：

```text
https://mp.weixin.qq.com/mp/appmsgalbum?action=getalbum&__biz=<fakeid>&album_id=<album_id>&count=5&is_reverse=0&f=json
```

## 注意事项

- 不要把 cookie、token、二维码会话、私有导出内容提交到仓库。
- 本项目只面向授权访问和个人/团队内部合规分析。
- 微信接口可能受账号权限、风控、登录态有效期影响；遇到 `ret=200002 invalid args`，优先检查是否选错公众号后台账号或登录态不完整。

## License

本项目的工作流与脚本使用 MIT License。上游工具遵循各自仓库许可证。
