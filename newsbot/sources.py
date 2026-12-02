"""뉴스 가져오기(네이버 검색 API · 구글 뉴스 RSS) 와 순수 파서."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Mapping

from newsbot.filters import clean_text, clean_title
from newsbot.press import press_from_url

# 26-12 검색 API 는 네이버 개발자센터에서 NAVER API HUB(네이버 클라우드)로 옮겨 갔다.
# 문서 https://api.ncloud-docs.com/docs/naver-api-hub-search-news (하루 25,000회 · 한시 무료)
NAVER_ENDPOINT = "https://naverapihub.apigw.ntruss.com/search/v1/news"
GOOGLE_ENDPOINT = "https://news.google.com/rss/search"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
TIMEOUT_SECONDS = 15
RETRIES = 1  # 5xx 또는 시간 초과면 한 번 더


class SourceError(RuntimeError):
    """메시지에는 URL·키를 넣지 않는다."""


class HttpError(SourceError):
    def __init__(self, code: int) -> None:
        super().__init__(f"HTTP {code}")
        self.code = code


class GoogleRateLimited(SourceError):
    pass


@dataclass(frozen=True)
class Article:
    title: str
    description: str
    url: str
    press: str
    published: datetime  # aware, UTC
    source: str  # "naver" | "google"
    query: str = ""
    group_id: str = ""


@dataclass(frozen=True)
class NaverKeys:
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)


def naver_keys_from_env(env: Mapping[str, str]) -> NaverKeys | None:
    client_id = (env.get("NAVER_CLIENT_ID") or "").strip()
    secret = (env.get("NAVER_CLIENT_SECRET") or "").strip()
    if not client_id or not secret:
        return None
    return NaverKeys(client_id=client_id, client_secret=secret)


def _parse_pubdate(value: str) -> datetime:
    dt = parsedate_to_datetime(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_naver_json(data: dict, query: str = "", group_id: str = "") -> list[Article]:
    articles: list[Article] = []
    for item in data.get("items") or []:
        try:
            title = clean_title(item.get("title", ""))
            description = clean_text(item.get("description", ""))
            url = (item.get("originallink") or item.get("link") or "").strip()
            published = _parse_pubdate(item["pubDate"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if not title or not url:
            continue
        articles.append(
            Article(
                title=title,
                description=description,
                url=url,
                press=press_from_url(url),
                published=published,
                source="naver",
                query=query,
                group_id=group_id,
            )
        )
    return articles


def parse_google_rss(data: bytes, query: str = "", group_id: str = "") -> list[Article]:
    root = ET.fromstring(data)
    articles: list[Article] = []
    for item in root.iter("item"):
        raw_title = item.findtext("title") or ""
        link = (item.findtext("link") or "").strip()
        pubdate = (item.findtext("pubDate") or "").strip()
        src = item.find("source")
        press = clean_text(src.text) if src is not None and src.text else ""

        title = clean_title(raw_title)
        if press and title.endswith(f" - {press}"):
            title = title[: -len(f" - {press}")].rstrip()
        elif not press and " - " in title:
            title, press = (part.strip() for part in title.rsplit(" - ", 1))

        if not title or not link or not pubdate:
            continue
        try:
            published = _parse_pubdate(pubdate)
        except (TypeError, ValueError):
            continue
        articles.append(
            Article(
                title=title,
                description="",
                url=link,
                press=press,
                published=published,
                source="google",
                query=query,
                group_id=group_id,
            )
        )
    return articles


def _http_get(url: str, headers: dict[str, str]) -> bytes:
    for attempt in range(RETRIES + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code >= 500 and attempt < RETRIES:
                time.sleep(1.0)
                continue
            raise HttpError(e.code) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if attempt < RETRIES:
                time.sleep(1.0)
                continue
            raise SourceError(f"네트워크 오류 ({type(e).__name__})") from None
    raise SourceError("재시도 후에도 실패")


def fetch_naver(query: str, keys: NaverKeys) -> list[Article]:
    params = urllib.parse.urlencode({"query": query, "display": 100, "sort": "date", "format": "json"})
    headers = {
        "X-NCP-APIGW-API-KEY-ID": keys.client_id,
        "X-NCP-APIGW-API-KEY": keys.client_secret,
        "User-Agent": USER_AGENT,
    }
    raw = _http_get(f"{NAVER_ENDPOINT}?{params}", headers)
    try:
        data = json.loads(raw)
    except ValueError:
        raise SourceError("네이버 응답이 JSON 이 아님") from None
    return parse_naver_json(data, query=query)


def fetch_google(query: str) -> list[Article]:
    params = urllib.parse.urlencode(
        {"q": f"{query} when:1d", "hl": "ko", "gl": "KR", "ceid": "KR:ko"}
    )
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "ko-KR,ko;q=0.9"}
    try:
        raw = _http_get(f"{GOOGLE_ENDPOINT}?{params}", headers)
    except HttpError as e:
        if e.code == 429:
            raise GoogleRateLimited("HTTP 429") from None
        raise
    try:
        return parse_google_rss(raw, query=query)
    except ET.ParseError:
        raise SourceError("구글 RSS XML 파싱 실패") from None
