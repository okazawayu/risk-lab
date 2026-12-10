"""公的機関のRSSから新着を取得し、Gemini APIで要約・タグ付けして data/news.json を更新する。

標準ライブラリだけで動作する。環境変数:
  GEMINI_API_KEY  必須（GitHub Actions の Secrets に登録）
  GEMINI_MODEL    任意（既定: gemini-3.5-flash-lite）
  MAX_NEW_ITEMS   任意（1回の実行で要約する最大件数、既定: 20）
  MAX_PER_SOURCE  任意（1回の実行で1つの取得元から要約する最大件数、既定: 5）
  DRY_RUN=1       Gemini を呼ばずにRSS取得だけ確認する
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NEWS_PATH = ROOT / "data" / "news.json"
UNITS_PATH = ROOT / "data" / "units.json"
FEEDS_PATH = Path(__file__).resolve().parent / "feeds.json"

JST = timezone(timedelta(hours=9))
UA = "Mozilla/5.0 (compatible; risk-lab-news/1.0; personal learning app)"
KEEP_DAYS = 120          # news.json に残す期間
LOOKBACK_DAYS = 45       # これより古い記事は新規要約しない（更新頻度の低い取得元のため長めに設定）
MAX_ITEMS_KEPT = 400

NS = {
    "rss1": "http://purl.org/rss/1.0/",
    "dc": "http://purl.org/dc/elements/1.1/",
    "atom": "http://www.w3.org/2005/Atom",
}


def http_get(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read()


def parse_date(text: str | None) -> datetime | None:
    if not text:
        return None
    text = text.strip().replace(" JST", " +0900")
    try:
        d = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=JST)
    return d


def strip_tags(s: str | None) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def parse_feed(xml_bytes: bytes, source: str) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    items: list[dict] = []

    def add(title, link, date, desc):
        if title and link:
            items.append({
                "source": source,
                "title": strip_tags(title),
                "url": link.strip(),
                "published_dt": parse_date(date),
                "description": strip_tags(desc)[:1200],
            })

    # RSS 2.0
    for it in root.iter("item"):
        add(it.findtext("title"), it.findtext("link"), it.findtext("pubDate") or it.findtext("{%s}date" % NS["dc"]), it.findtext("description"))
    # RSS 1.0 (RDF)
    for it in root.iter("{%s}item" % NS["rss1"]):
        add(it.findtext("{%s}title" % NS["rss1"]), it.findtext("{%s}link" % NS["rss1"]),
            it.findtext("{%s}date" % NS["dc"]), it.findtext("{%s}description" % NS["rss1"]))
    # Atom
    for it in root.iter("{%s}entry" % NS["atom"]):
        link_el = it.find("{%s}link" % NS["atom"])
        link = link_el.get("href") if link_el is not None else None
        add(it.findtext("{%s}title" % NS["atom"]), link,
            it.findtext("{%s}updated" % NS["atom"]) or it.findtext("{%s}published" % NS["atom"]),
            it.findtext("{%s}summary" % NS["atom"]) or it.findtext("{%s}content" % NS["atom"]))
    return items


def decode_html(raw: bytes) -> str:
    m = re.search(rb'charset=["\']?([A-Za-z0-9_\-]+)', raw[:2000])
    encs = ([m.group(1).decode("ascii", "ignore")] if m else []) + ["utf-8", "shift_jis", "euc_jp"]
    for enc in encs:
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="ignore")


def page_text(url: str, limit: int = 4000) -> str:
    """記事本文の先頭部分を取得する（失敗しても処理は続ける）。"""
    if url.lower().endswith(".pdf"):
        return ""
    try:
        text = decode_html(http_get(url, timeout=20))
    except Exception:
        return ""
    text = re.sub(r"(?is)<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", text)
    return strip_tags(text)[:limit]


# ---------- RSSのないサイト：新着一覧ページから「日付つきのリンク」を読み取る ----------
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}
DATE_PATTERNS = [
    (re.compile(r"令和\s*(\d{1,2}|元)\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"),
     lambda m: (2018 + (1 if m[1] == "元" else int(m[1])), int(m[2]), int(m[3]))),
    (re.compile(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"), lambda m: (int(m[1]), int(m[2]), int(m[3]))),
    (re.compile(r"(20\d{2})[./-](\d{1,2})[./-](\d{1,2})"), lambda m: (int(m[1]), int(m[2]), int(m[3]))),
    (re.compile(r"\b([A-Z][a-z]+)\s+(\d{1,2}),\s*(20\d{2})"),
     lambda m: (int(m[3]), MONTHS.get(m[1].lower(), 0), int(m[2]))),
    (re.compile(r"\b(\d{1,2})\s+([A-Z][a-z]+)\s+(20\d{2})"),
     lambda m: (int(m[3]), MONTHS.get(m[2].lower(), 0), int(m[1]))),
]
ANCHOR_RE = re.compile(r'(?is)<a\b[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>')


def find_dates(text: str) -> list[tuple[int, datetime]]:
    """文中の日付を (位置, 日時) で返す。明日以降の日付（締切日など）は除外する。"""
    limit = datetime.now(JST) + timedelta(days=1)
    found = []
    for pat, conv in DATE_PATTERNS:
        for m in pat.finditer(text):
            try:
                y, mo, d = conv(m)
                dt = datetime(y, mo, d, 12, 0, tzinfo=JST)
            except (ValueError, TypeError):
                continue
            if dt <= limit:
                found.append((m.start(), dt))
    return sorted(found, key=lambda x: x[0])


def find_date(text: str) -> datetime | None:
    dates = find_dates(text)
    return dates[0][1] if dates else None


def parse_html_list(html_text: str, base_url: str, source: str, href_pattern: str | None, date_position: str = "before") -> list[dict]:
    """リンクの直前（同じ行・項目内）にある日付を、そのリンクの公開日とみなす。"""
    import unicodedata
    from urllib.parse import urljoin

    body = re.sub(r"(?is)<(script|style|header|footer|nav)[^>]*>.*?</\1>", " ", html_text)
    body = unicodedata.normalize("NFKC", body)
    pat = re.compile(href_pattern) if href_pattern else None
    items, seen_urls, last_end = [], set(), 0
    for m in ANCHOR_RE.finditer(body):
        href, inner = m.group(1).strip(), strip_tags(m.group(2))
        url = urljoin(base_url, href)
        if len(inner) < 8 or url in seen_urls or not url.startswith("http"):
            last_end = m.end()
            continue
        if pat and not pat.search(url):
            last_end = m.end()
            continue
        # 優先1：リンク文字列そのものに含まれる日付
        # 優先2：直前のリンクの終わりからこのリンクまでの間で、最もリンクに近い日付
        # 優先3：リンクの直後150文字以内で最初の日付
        before = strip_tags(body[max(last_end, m.start() - 400):m.start()])
        after = strip_tags(body[m.end():m.end() + (500 if date_position == "after" else 150)])
        last_end = m.end()
        d = find_date(inner)
        if not d and date_position == "after":
            d = find_date(after)
        elif not d:
            b = find_dates(before)
            d = b[-1][1] if b else find_date(after)
        if not d:
            continue
        seen_urls.add(url)
        items.append({"source": source, "title": inner[:200], "url": url, "published_dt": d, "description": ""})
    return items


def urljoin_(base: str, ref: str) -> str:
    from urllib.parse import urljoin
    return urljoin(base, ref)


def parse_csv_list(raw: bytes, base_url: str, source: str, debug: bool = False) -> list[dict]:
    """列の構成が不明なCSVから、日付・URL・タイトル（最も長い文字列）を推定して読む。"""
    import csv
    import io
    import unicodedata
    text = unicodedata.normalize("NFKC", decode_html(raw).lstrip("\ufeff"))
    rows = list(csv.reader(io.StringIO(text)))
    if debug:
        for r in rows[:3]:
            print(f"    [debug] CSV行: {r}")
    items = []
    for r in rows:
        cells = [c.strip() for c in r if c and c.strip()]
        d = next((find_date(c) for c in cells if find_date(c)), None)
        link = next((c for c in cells if re.match(r"^(https?://|/)\S+$", c)), None)
        texts = [c for c in cells if c != link and not find_date(c) and not re.match(r"^\S+\.(html?|pdf)$", c)]
        if not (d and link and texts):
            continue
        items.append({"source": source, "title": strip_tags(max(texts, key=len))[:200],
                      "url": urljoin_(base_url, link), "published_dt": d, "description": ""})
    return items


def fetch_source(feed: dict, debug: bool = False) -> list[dict]:
    url = feed["url"].replace("{year}", str(datetime.now(JST).year))
    raw = http_get(url)
    if feed.get("type") == "csv":
        return parse_csv_list(raw, url, feed["source"], debug)
    if feed.get("type") == "html":
        text = decode_html(raw)
        items = parse_html_list(text, url, feed["source"], feed.get("href_pattern"), feed.get("date_position", "before"))
        if debug and len(items) < 3:
            pat = re.compile(feed["href_pattern"]) if feed.get("href_pattern") else None
            for m in ANCHOR_RE.finditer(text):
                if pat and pat.search(m.group(1)) or (pat and pat.search(url.split("/")[2] + m.group(1))):
                    print("    [debug] 周辺HTML:", re.sub(r"\s+", " ", text[max(0, m.start() - 500):m.end() + 300])[:900])
                    break
            for ref in sorted(set(re.findall(r'(?:src|href)=["\']([^"\']+\.(?:js|json))', text) + re.findall(r'["\'](/[^"\']*(?:json|api)[^"\']*)["\']', text))):
                print(f"    [debug] 参照: {ref}")
            anchors = ANCHOR_RE.findall(text)
            print(f"    [debug] {len(raw)} bytes, リンク {len(anchors)} 個")
            for href, inner in anchors[:40]:
                print(f"    [debug] {strip_tags(inner)[:40]!r} -> {href[:100]}")
            print("    [debug] 本文:", strip_tags(re.sub(r'(?is)<(script|style)[^>]*>.*?</\1>', ' ', text))[:800])
        return items
    return parse_feed(raw, feed["source"])


KINDS = {"policy", "threat", "vulnerability", "other"}


def guess_kind(title: str) -> str:
    """Gemini が kind を返さなかった場合の簡易判定。"""
    if re.search(r"脆弱性|セキュリティ更新|Weekly Report|アップデート", title):
        return "vulnerability"
    return "other"


def select_balanced(candidates: list[dict], now: datetime, max_total: int, max_per_source: int) -> list[dict]:
    """取得元ごとに新しい順で最大 max_per_source 件ずつ、取得元を交互に選ぶ。"""
    by_source: dict[str, list[dict]] = {}
    for c in sorted(candidates, key=lambda x: x["published_dt"] or now, reverse=True):
        by_source.setdefault(c["source"], []).append(c)
    queues = [q[:max_per_source] for q in by_source.values()]
    selected: list[dict] = []
    while len(selected) < max_total and any(queues):
        for q in queues:
            if q and len(selected) < max_total:
                selected.append(q.pop(0))
    return selected


def item_id(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def build_prompt(item: dict, body: str, catalog: str) -> str:
    return f"""あなたはサイバーセキュリティ・ITガバナンス領域のリスクコンサルタントの学習を支援する編集者です。
次の公的機関の発表を読み、JSONだけを返してください。

# 判定基準
relevant: サイバーセキュリティ、ITガバナンス、IT-BCP・事業継続、インシデント対応、情報管理、関連する法令・規制・ガイドラインに関係する場合は true。
採用募集、人事、会議の開催案内だけ、無関係な金融行政などは false。

kind: 発表の種類を次から1つ選ぶ。
- "policy": 法令・制度・ガイドライン・政策・行政処分・報告書・統計・調査結果
- "threat": 攻撃キャンペーン・被害事例・脅威動向の注意喚起（特定製品の脆弱性ではないもの）
- "vulnerability": 特定の製品・ソフトウェアの脆弱性情報やセキュリティ更新の案内（月例の更新プログラム、週報の脆弱性一覧を含む）
- "other": 上記以外

# 出力形式（relevant が false の場合は他の項目を空にする）
{{
  "relevant": true,
  "kind": "policy",
  "title_ja": "タイトルが日本語でない場合のみ日本語訳。日本語なら空文字",
  "summary": ["要点1", "要点2", "要点3"],
  "insight": "どの業界のクライアントに、どの管理策・論点で影響するかを1〜2文で",
  "tags": ["関連する単元ID（下の一覧から最大3つ。該当なしなら領域ID gov/bcp/ir のいずれか）"]
}}

# ルール
- 要約は発表に書かれている事実だけで書く。推測や発表にない数字・日付を加えない。
- 1つの要点は60字以内の日本語。
- tags は一覧にあるIDだけを使う。

# 単元一覧
{catalog}

# 発表
発表元: {item['source']}
タイトル: {item['title']}
URL: {item['url']}
RSSの説明: {item['description']}
本文の抜粋: {body}
"""


def call_gemini(prompt: str, api_key: str, model: str) -> dict:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=90) as res:
                data = json.loads(res.read())
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 503) and attempt < 2:
                time.sleep(30 * (attempt + 1))
                continue
            raise RuntimeError(f"Gemini API error {e.code}: {e.read()[:300]!r}") from e
    raise RuntimeError("Gemini API: retries exhausted")


def main() -> int:
    api_key = os.environ.get("GEMINI_API_KEY", "")
    model = os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite"
    max_new = int(os.environ.get("MAX_NEW_ITEMS") or 20)
    max_per_source = int(os.environ.get("MAX_PER_SOURCE") or 5)
    dry_run = os.environ.get("DRY_RUN") == "1"
    if not api_key and not dry_run:
        print("GEMINI_API_KEY が設定されていません", file=sys.stderr)
        return 1

    units = json.loads(UNITS_PATH.read_text(encoding="utf-8"))
    valid_tags = {u["id"] for u in units["units"]} | {d["id"] for d in units["domains"]}
    catalog = "\n".join(f"- {u['id']}: {u['title']}" for u in units["units"])

    news = json.loads(NEWS_PATH.read_text(encoding="utf-8")) if NEWS_PATH.exists() else {"items": [], "seen": []}
    existing = {n["id"]: n for n in news.get("items", [])}
    for n in existing.values():  # 種類のない古いデータを補完
        n.setdefault("kind", guess_kind(n.get("title", "")))
    seen = set(news.get("seen", [])) | set(existing)

    now = datetime.now(JST)
    candidates: list[dict] = []
    for feed in json.loads(FEEDS_PATH.read_text(encoding="utf-8")):
        try:
            parsed = fetch_source(feed, debug=dry_run)
            print(f"[feed] {feed['source']}: {len(parsed)} items")
            if dry_run:
                for it in sorted(parsed, key=lambda x: x["published_dt"] or now, reverse=True)[:5]:
                    d = it["published_dt"].date().isoformat() if it["published_dt"] else "日付なし"
                    print(f"    {d} {it['title'][:60]} <{it['url']}>")
        except Exception as e:  # 1つの取得元が失敗しても他は続ける
            print(f"[feed] {feed['source']}: 取得失敗 {e}")
            continue
        for it in parsed:
            iid = item_id(it["url"])
            if iid in seen:
                continue
            d = it["published_dt"]
            if d and d < now - timedelta(days=LOOKBACK_DAYS):
                continue  # 古い記事は処理済みにせず、単に対象外とする
            it["id"] = iid
            candidates.append(it)

    selected = select_balanced(candidates, now, max_new, max_per_source)
    print(f"[new] {len(candidates)} 件のうち {len(selected)} 件を要約（上限 合計{max_new}件・取得元ごと{max_per_source}件）")
    if dry_run:
        for c in selected:
            print(" -", c["source"], c["title"])
        return 0

    added = 0
    for it in selected:
        body = page_text(it["url"])
        try:
            result = call_gemini(build_prompt(it, body, catalog), api_key, model)
        except Exception as e:
            print(f"[gemini] 失敗: {it['title']} {e}", file=sys.stderr)
            continue  # seen に入れず、次回再試行する
        seen.add(it["id"])
        if not result.get("relevant"):
            continue
        tags = [t for t in result.get("tags", []) if t in valid_tags][:3]
        existing[it["id"]] = {
            "id": it["id"],
            "source": it["source"],
            "title": it["title"],
            "title_ja": str(result.get("title_ja") or "")[:200],
            "url": it["url"],
            "published": (it["published_dt"] or now).isoformat(),
            "summary": [str(s)[:120] for s in result.get("summary", [])][:3],
            "insight": str(result.get("insight", ""))[:300],
            "kind": result.get("kind") if result.get("kind") in KINDS else guess_kind(it["title"]),
            "tags": tags or ["gov"],
        }
        added += 1
        time.sleep(5)  # 無料枠のRPM上限（15回/分）を超えないよう間隔を空ける

    cutoff = (now - timedelta(days=KEEP_DAYS)).isoformat()
    items = sorted((n for n in existing.values() if n["published"] >= cutoff), key=lambda n: n["published"], reverse=True)[:MAX_ITEMS_KEPT]
    out = {"updated": now.isoformat(), "model": model, "items": items, "seen": sorted(seen)[-3000:]}
    NEWS_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[done] 追加 {added} 件 / 保持 {len(items)} 件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
