#!/usr/bin/env python3
"""WeChat Official Account article range and official-album helpers.

This script intentionally avoids printing token/cookie values. It reads credentials
from a local wechat-download-api credentials file or environment variables.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, time as dtime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

SH_TZ = timezone(timedelta(hours=8))
DEFAULT_API_BASE = "http://127.0.0.1:5000"
DEFAULT_CREDENTIALS = "/home/neo/tools/wechat-search/wechat-download-api/data/.credentials.json"
MP_APPMSGPUBLISH = "https://mp.weixin.qq.com/cgi-bin/appmsgpublish"
MP_APPMSGALBUM = "https://mp.weixin.qq.com/mp/appmsgalbum"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


class UserError(RuntimeError):
    pass


@dataclass
class Credentials:
    token: str
    cookie: str


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def parse_date_start(value: str) -> datetime:
    # Date-only strings are interpreted as Asia/Shanghai midnight.
    if len(value) == 10:
        return datetime.combine(datetime.fromisoformat(value).date(), dtime.min, tzinfo=SH_TZ)
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=SH_TZ)


def ts_to_local(ts: int | float | None) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(float(ts), SH_TZ).strftime("%Y-%m-%d %H:%M:%S")


def article_ts(article: Dict[str, Any]) -> int:
    return int(article.get("update_time") or article.get("create_time") or article.get("publish_time") or 0)


def article_key(article: Dict[str, Any]) -> str:
    return str(article.get("aid") or article.get("link") or f"{article.get('title','')}@{article_ts(article)}")


def read_credentials(path: str) -> Credentials:
    token = os.environ.get("WECHAT_TOKEN", "")
    cookie = os.environ.get("WECHAT_COOKIE", "")
    p = Path(path).expanduser()
    if (not token or not cookie) and p.exists():
        data = load_json(p)
        token = token or str(data.get("token") or "")
        cookie = cookie or str(data.get("cookie") or "")
    if not token or not cookie:
        raise UserError(
            "Missing WeChat credentials. Login through wechat-download-api first, "
            "or set WECHAT_TOKEN and WECHAT_COOKIE."
        )
    return Credentials(token=token, cookie=cookie)


def http_json(url: str, *, params: Optional[Dict[str, Any]] = None, headers: Optional[Dict[str, str]] = None, timeout: int = 30) -> Any:
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:500]
        raise UserError(f"HTTP {e.code} for {url}: {body}") from e
    try:
        return json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as e:
        raise UserError(f"Non-JSON response from {url}: {raw[:300]!r}") from e


def resolve_fakeid(api_base: str, query: str, exact: bool = True) -> Dict[str, Any]:
    data = http_json(f"{api_base.rstrip('/')}/api/public/searchbiz", params={"query": query})
    if not data.get("success"):
        raise UserError(f"searchbiz failed: {data.get('error') or data}")
    accounts = data.get("data", {}).get("list", [])
    if not accounts:
        raise UserError(f"No account matched query: {query}")
    chosen = None
    if exact:
        chosen = next((a for a in accounts if a.get("nickname") == query), None)
    chosen = chosen or accounts[0]
    if not chosen.get("fakeid"):
        raise UserError(f"Matched account has no fakeid: {chosen}")
    return chosen


def parse_publish_page(result: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], int]:
    base = result.get("base_resp", {})
    if base.get("ret") != 0:
        raise UserError(f"WeChat appmsgpublish error: ret={base.get('ret')} msg={base.get('err_msg')}")
    publish_page = result.get("publish_page", {})
    if isinstance(publish_page, str):
        publish_page = json.loads(publish_page)
    if not isinstance(publish_page, dict):
        raise UserError(f"Unexpected publish_page type: {type(publish_page).__name__}")
    publish_list = publish_page.get("publish_list") or []
    articles: List[Dict[str, Any]] = []
    for group in publish_list:
        publish_info = group.get("publish_info", {})
        if isinstance(publish_info, str):
            try:
                publish_info = json.loads(publish_info)
            except json.JSONDecodeError:
                continue
        if not isinstance(publish_info, dict):
            continue
        for article in publish_info.get("appmsgex", []) or []:
            if isinstance(article, dict):
                articles.append(article)
    return articles, int(publish_page.get("total_count") or 0)


def fetch_raw_page(fakeid: str, creds: Credentials, begin: int, count: int) -> Tuple[Dict[str, Any], List[Dict[str, Any]], int]:
    params = {
        "begin": begin,
        "count": count,
        "fakeid": fakeid,
        "type": "101_1",
        "free_publish_type": 1,
        "sub_action": "list_ex",
        "token": creds.token,
        "lang": "zh_CN",
        "f": "json",
        "ajax": 1,
    }
    headers = {"User-Agent": UA, "Referer": "https://mp.weixin.qq.com/", "Cookie": creds.cookie}
    result = http_json(MP_APPMSGPUBLISH, params=params, headers=headers)
    articles, total = parse_publish_page(result)
    return result, articles, total


def command_fetch_range(args: argparse.Namespace) -> int:
    start_dt = parse_date_start(args.start)
    end_dt = parse_date_start(args.end)
    if end_dt <= start_dt:
        raise UserError("--end must be after --start; use an exclusive end such as 2026-07-01 for June.")
    start_ts = int(start_dt.timestamp())
    end_ts = int(end_dt.timestamp())

    fakeid = args.fakeid
    account: Optional[Dict[str, Any]] = None
    if not fakeid:
        if not args.query:
            raise UserError("Provide --fakeid or --query.")
        account = resolve_fakeid(args.api_base, args.query, exact=not args.no_exact)
        fakeid = account["fakeid"]

    creds = read_credentials(args.credentials)
    all_articles: List[Dict[str, Any]] = []
    page_summaries: List[Dict[str, Any]] = []
    begin = args.begin
    total_count = 0

    while begin <= args.max_begin:
        _raw, page_articles, total_count = fetch_raw_page(fakeid, creds, begin, args.count)
        timestamps = [article_ts(a) for a in page_articles if article_ts(a)]
        oldest = min(timestamps) if timestamps else 0
        newest = max(timestamps) if timestamps else 0
        page_summaries.append(
            {
                "begin": begin,
                "requested_count": args.count,
                "returned_articles": len(page_articles),
                "oldest_time": ts_to_local(oldest),
                "newest_time": ts_to_local(newest),
            }
        )
        all_articles.extend(page_articles)
        print(
            f"page begin={begin} returned_articles={len(page_articles)} "
            f"oldest={ts_to_local(oldest)} newest={ts_to_local(newest)}",
            file=sys.stderr,
        )
        if not page_articles:
            break
        if oldest and oldest < start_ts:
            break
        begin += args.count
        if args.sleep > 0:
            time.sleep(args.sleep)

    seen: set[str] = set()
    deduped: List[Dict[str, Any]] = []
    for article in all_articles:
        key = article_key(article)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(article)

    ranged = [a for a in deduped if start_ts <= article_ts(a) < end_ts]
    ranged.sort(key=article_ts, reverse=True)
    observed_album_fields = sorted({k for a in ranged for k in a.keys() if "album" in k.lower()})

    output = {
        "account": account,
        "fakeid": fakeid,
        "range": {
            "start": start_dt.isoformat(),
            "end_exclusive": end_dt.isoformat(),
            "timezone": "Asia/Shanghai",
        },
        "paging": {
            "page_size_publish_groups": args.count,
            "pages_fetched": len(page_summaries),
            "page_summaries": page_summaries,
            "total_count_reported_by_wechat": total_count,
        },
        "counts": {
            "raw_articles_fetched": len(all_articles),
            "dedup_articles_fetched": len(deduped),
            "range_articles": len(ranged),
        },
        "observed_album_fields": observed_album_fields,
        "articles": ranged,
        "article_index": [
            {
                "time": ts_to_local(article_ts(a)),
                "title": a.get("title", ""),
                "aid": a.get("aid", ""),
                "link": a.get("link", ""),
                "album_titles": [x.get("title", "") for x in normalize_albums(a)],
            }
            for a in ranged
        ],
    }
    write_json(Path(args.out), output)
    print(json.dumps({"fakeid": fakeid, "range_articles": len(ranged), "out": args.out}, ensure_ascii=False))
    return 0


def normalize_albums(article: Dict[str, Any]) -> List[Dict[str, Any]]:
    albums = article.get("appmsg_album_infos") or article.get("album_info") or []
    if isinstance(albums, dict):
        albums = [albums]
    if not isinstance(albums, list):
        return []
    normalized = []
    for album in albums:
        if not isinstance(album, dict):
            continue
        album_id = str(album.get("id") or album.get("album_id") or album.get("appmsg_album_id") or "").strip()
        title = str(album.get("title") or album.get("album_title") or album_id or "未命名合集").strip()
        if not album_id and not title:
            continue
        normalized.append({"id": album_id or title, "title": title})
    return normalized


def command_classify_albums(args: argparse.Namespace) -> int:
    data = load_json(Path(args.articles))
    articles = data.get("articles", data if isinstance(data, list) else [])
    if not isinstance(articles, list):
        raise UserError("Input must be fetch-range output or a JSON list of articles.")

    albums: Dict[str, Dict[str, Any]] = {}
    no_album: List[Dict[str, Any]] = []
    observed_fields = sorted({k for a in articles if isinstance(a, dict) for k in a.keys() if "album" in k.lower()})

    for article in articles:
        if not isinstance(article, dict):
            continue
        item = {
            "time": ts_to_local(article_ts(article)),
            "title": article.get("title", ""),
            "aid": article.get("aid", ""),
            "link": article.get("link", ""),
        }
        memberships = normalize_albums(article)
        if not memberships:
            no_album.append(item)
            continue
        for album in memberships:
            key = f"{album['id']}::{album['title']}"
            bucket = albums.setdefault(
                key,
                {"id": album["id"], "title": album["title"], "count": 0, "articles": []},
            )
            bucket["count"] += 1
            bucket["articles"].append(item)

    album_list = sorted(albums.values(), key=lambda x: (-int(x["count"]), x["title"]))
    output = {
        "source": str(args.articles),
        "unique_article_count": len(articles),
        "album_field_observed": observed_fields,
        "album_group_count": len(album_list),
        "classified_article_memberships": sum(int(x["count"]) for x in album_list),
        "no_album_count": len(no_album),
        "albums": album_list,
        "no_album_articles": no_album,
    }
    write_json(Path(args.out), output)
    if args.markdown:
        write_album_markdown(Path(args.markdown), output)
    print(json.dumps({"album_group_count": len(album_list), "no_album_count": len(no_album), "out": args.out}, ensure_ascii=False))
    return 0


def write_album_markdown(path: Path, output: Dict[str, Any]) -> None:
    lines = ["# 微信公众号官方合集分类", ""]
    lines.append(f"- 文章数：{output['unique_article_count']}")
    lines.append(f"- 合集数：{output['album_group_count']}")
    lines.append(f"- 合集 membership 数：{output['classified_article_memberships']}")
    lines.append(f"- 未检测到合集字段：{output['no_album_count']}")
    lines.append("")
    for album in output["albums"]:
        lines.append(f"## {album['title']} ({album['count']})")
        lines.append("")
        for article in album["articles"]:
            lines.append(f"- {article['time']} {article['title']}")
            if article.get("link"):
                lines.append(f"  {article['link']}")
        lines.append("")
    lines.append("## 未检测到官方合集字段")
    lines.append("")
    for article in output["no_album_articles"]:
        lines.append(f"- {article['time']} {article['title']}")
        if article.get("link"):
            lines.append(f"  {article['link']}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def command_album_sample(args: argparse.Namespace) -> int:
    data = load_json(Path(args.albums))
    albums = data.get("albums", [])
    if not albums:
        raise UserError("No albums in input.")
    results = []
    for album in albums[: args.limit]:
        params = {
            "action": "getalbum",
            "__biz": args.fakeid,
            "album_id": album["id"],
            "count": args.count,
            "is_reverse": args.is_reverse,
            "f": "json",
        }
        result = http_json(MP_APPMSGALBUM, params=params, headers={"User-Agent": UA})
        resp = result.get("getalbum_resp", {}) if isinstance(result, dict) else {}
        base = resp.get("base_info", {}) if isinstance(resp, dict) else {}
        articles = resp.get("article_list", []) if isinstance(resp, dict) else []
        if isinstance(articles, dict):
            articles = [articles]
        results.append(
            {
                "input_album": {"id": album.get("id"), "title": album.get("title"), "local_count": album.get("count")},
                "ret": result.get("base_resp", {}).get("ret") if isinstance(result, dict) else None,
                "err_msg": result.get("base_resp", {}).get("err_msg") if isinstance(result, dict) else None,
                "base_info": {k: base.get(k) for k in ["title", "nickname", "article_count", "description"]},
                "returned_articles": len(articles),
                "sample_titles": [a.get("title") for a in articles[: args.count] if isinstance(a, dict)],
                "continue_flag": resp.get("continue_flag") if isinstance(resp, dict) else None,
            }
        )
        if args.sleep > 0:
            time.sleep(args.sleep)
    write_json(Path(args.out), results)
    print(json.dumps({"sampled": len(results), "out": args.out}, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fetch complete WeChat article ranges and classify official albums.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("fetch-range", help="Fetch complete raw article metadata for a date range.")
    p.add_argument("--fakeid", default="", help="WeChat Official Account fakeid. If omitted, use --query.")
    p.add_argument("--query", default="", help="Account nickname/query to resolve via local wechat-download-api.")
    p.add_argument("--no-exact", action="store_true", help="Allow first search result instead of exact nickname match.")
    p.add_argument("--start", required=True, help="Inclusive start date/datetime in Asia/Shanghai, e.g. 2026-06-01.")
    p.add_argument("--end", required=True, help="Exclusive end date/datetime in Asia/Shanghai, e.g. 2026-07-01.")
    p.add_argument("--out", required=True, help="Output JSON path.")
    p.add_argument("--api-base", default=DEFAULT_API_BASE, help="Local wechat-download-api base URL.")
    p.add_argument("--credentials", default=DEFAULT_CREDENTIALS, help="Credentials JSON path; env WECHAT_TOKEN/WECHAT_COOKIE override.")
    p.add_argument("--begin", type=int, default=0, help="Initial publish-group offset.")
    p.add_argument("--count", type=int, default=20, help="Publish groups per page; WeChat may return more articles than this.")
    p.add_argument("--max-begin", type=int, default=2000, help="Safety cap for begin offset.")
    p.add_argument("--sleep", type=float, default=1.0, help="Delay between pages.")
    p.set_defaults(func=command_fetch_range)

    p = sub.add_parser("classify-albums", help="Classify fetched articles by official WeChat album fields.")
    p.add_argument("--articles", required=True, help="fetch-range JSON output or JSON list of raw articles.")
    p.add_argument("--out", required=True, help="Output album JSON path.")
    p.add_argument("--markdown", default="", help="Optional Markdown report path.")
    p.set_defaults(func=command_classify_albums)

    p = sub.add_parser("album-sample", help="Sample official appmsgalbum endpoint for album metadata verification.")
    p.add_argument("--albums", required=True, help="classify-albums JSON output.")
    p.add_argument("--fakeid", required=True, help="Account fakeid / __biz.")
    p.add_argument("--out", required=True, help="Output JSON path.")
    p.add_argument("--limit", type=int, default=3, help="How many albums to sample.")
    p.add_argument("--count", type=int, default=5, help="How many articles per album sample.")
    p.add_argument("--is-reverse", default="0", choices=["0", "1"], help="Official endpoint order flag.")
    p.add_argument("--sleep", type=float, default=0.5, help="Delay between album requests.")
    p.set_defaults(func=command_album_sample)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except UserError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
