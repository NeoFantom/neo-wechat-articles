---
name: neo-wechat-articles
description: Search, list, classify, export, and analyze WeChat Official Account articles with local toolchains. Use when Neo or a user asks to fetch a complete article list for a WeChat/微信公众号 account over a date range, verify no missing pages, classify articles by official WeChat album/合集, export Markdown/JSON/RSS corpora, or analyze a public account's article history using wechat-download-api and wechat-article-exporter.
---

# Neo WeChat Articles

Use this skill to operate a local WeChat Official Account article-analysis toolchain. It is a workflow + scripts layer over upstream tools; keep credentials out of prompts, logs, and repos.

## Local dependencies

- API backend: `/home/neo/tools/wechat-search/wechat-download-api`
  - Upstream: `https://github.com/tmwgsicp/wechat-download-api`
  - Best for Agent/API automation: search account, fetch complete article metadata, RSS/feed, Markdown export.
- Web/UI exporter: `/home/neo/tools/wechat-search/wechat-article-exporter`
  - Upstream: `https://github.com/wechat-article/wechat-article-exporter`
  - Best for browser workflow, official album UI, multi-format export.

Do not commit upstream source clones, cookies, QR sessions, tokens, private exports, or account credentials.

## Start tools

- API: `cd /home/neo/tools/wechat-search/wechat-download-api && . .venv/bin/activate && uvicorn app:app --host 127.0.0.1 --port 5000`
- Exporter UI: `cd /home/neo/tools/wechat-search/wechat-article-exporter && corepack yarn dev --host 127.0.0.1`
- Login: open `http://localhost:5000/login.html` for API, or `http://127.0.0.1:3000/` for exporter. Use an authorized Official Account admin/operator. If WeChat shows multiple accounts, select an actual Official Account with backend article-search permission.

Verify login before real work:

```bash
curl -sS http://127.0.0.1:5000/api/admin/status
curl -sS --get --data-urlencode 'query=人民日报' http://127.0.0.1:5000/api/public/searchbiz
```

If every `searchbiz` query returns `ret=200002, msg=invalid args`, treat it as an invalid/incomplete backend session or wrong account selection, not as “target account not found”. Re-login and choose the correct Official Account.

## Complete article list for a date range

Prefer the bundled script; it calls the same WeChat backend endpoint as `wechat-download-api` and preserves raw album fields.

```bash
python3 neo-wechat-articles/scripts/wechat_articles.py fetch-range \
  --fakeid 'MzAxMTgyMDQ2Mw==' \
  --start 2026-06-01 \
  --end 2026-07-01 \
  --out /tmp/wechat-guangzihe-2026-06/articles-complete.json
```

Completeness rules used by the script:

1. Page by publish groups: call `appmsgpublish` with `begin = 0, count, 2*count...`; increment `begin` by the requested page size, not by returned article count, because one publish group can contain multiple articles.
2. Continue until the oldest timestamp on a fetched page is earlier than `--start`.
3. Deduplicate by `aid`, then `link`, then title/time fallback.
4. Filter only `start <= timestamp < end` in Asia/Shanghai time.
5. Save raw page summaries and full filtered metadata so later agents can audit boundaries.
6. Inspect the first excluded page around the start boundary if results look suspicious.

Use `--query <公众号名>` instead of `--fakeid` when the API service is running and should resolve the account automatically.

## Official album / 合集 classification

`wechat-download-api`'s public `/api/public/articles` response drops album fields, but WeChat's raw `appmsgpublish` response includes `appmsg_album_infos`, `album_id`, and `pay_album_info`. Classify from the raw metadata:

```bash
python3 neo-wechat-articles/scripts/wechat_articles.py classify-albums \
  --articles /tmp/wechat-guangzihe-2026-06/articles-complete.json \
  --out /tmp/wechat-guangzihe-2026-06/albums.json \
  --markdown /tmp/wechat-guangzihe-2026-06/albums.md
```

The script groups articles by official album membership. One article can belong to multiple albums; report membership count separately from unique article count. Articles without `appmsg_album_infos` go into `no_album_articles`.

To verify album metadata against WeChat's official album endpoint, use:

```bash
python3 neo-wechat-articles/scripts/wechat_articles.py album-sample \
  --albums /tmp/wechat-guangzihe-2026-06/albums.json \
  --fakeid 'MzAxMTgyMDQ2Mw==' \
  --out /tmp/wechat-guangzihe-2026-06/album-endpoint-sample.json
```

Underlying endpoint, confirmed from `wechat-article-exporter`:

```text
https://mp.weixin.qq.com/mp/appmsgalbum?action=getalbum&__biz=<fakeid>&album_id=<album_id>&count=5&is_reverse=0&f=json
```

## Export/search after metadata is complete

- For Agent corpus: use `wechat-download-api` feed endpoints or article links to export Markdown/JSON into a temp/project data directory, then search locally with `rg`, `fd`, and `jq`.
- For official album batch export and UI selection: use `wechat-article-exporter` `/dashboard/album`.
- Always cite local file paths and original article URLs in final analysis.

## Compliance boundary

Use only authorized account access and documented tool flows. Do not bypass platform restrictions, scrape credentials, automate QR/login without explicit authorization, or commit exported private data.
