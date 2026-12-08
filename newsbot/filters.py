"""제목 정리, 제외어, 검색어 일치, 최신성 필터."""
from __future__ import annotations

import html
import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from newsbot.config import Group, Settings
    from newsbot.sources import Article

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
# 짧은 꼬리표([단독], (종합), 【속보】)는 통째로 지운다
_TAG_GROUP_RE = re.compile(r"\[[^\[\]]{1,6}\]|\([^()]{1,6}\)|【[^【】]{1,6}】")
# 끝에 붙은 " - 언론사" 꼬리
_PRESS_SUFFIX_RE = re.compile(r"\s+[-|]\s+[^-|]{1,20}$")
_KEEP_RE = re.compile(r"[^0-9a-z가-힣ㄱ-ㆎ]")


def clean_text(text: str | None) -> str:
    """태그 제거 -> HTML 엔티티 복원 -> 공백 정리."""
    text = _TAG_RE.sub("", text or "")
    text = html.unescape(text)
    return _WS_RE.sub(" ", text).strip()


_TRAILING_SEP_RE = re.compile(r"\s*[|\-–—:]+\s*$")
# 이모지(그림 문자·결합 문자). 슬랙이 :zap: 같은 꼴로 바꿔 제목이 지저분해진다
_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+")


def clean_title(text: str | None) -> str:
    """clean_text + 끝에 남은 구분 기호(「… 푼다 |」) 제거."""
    text = _WS_RE.sub(" ", _EMOJI_RE.sub("", clean_text(text))).strip()
    return _TRAILING_SEP_RE.sub("", text)


def normalize_title(title: str) -> str:
    """군집 비교용 문자열: 꼬리표·언론사 꼬리 제거, 소문자, 글자·숫자만."""
    s = clean_text(title)
    s = _TAG_GROUP_RE.sub(" ", s)
    s = _PRESS_SUFFIX_RE.sub("", s)
    return _KEEP_RE.sub("", s.lower())


def is_excluded(title: str, exclude: tuple[str, ...] | list[str]) -> bool:
    low = title.lower()
    return any(word and word.lower() in low for word in exclude)


def _tokens(query: str) -> list[str]:
    return [t for t in query.lower().split() if t]


def query_matches(query: str, haystack: str) -> bool:
    """검색어의 낱말이 모두 들어 있거나, 공백을 뺀 검색어가 들어 있으면 일치."""
    tokens = _tokens(query)
    if not tokens:
        return False
    hay = haystack.lower()
    if all(t in hay for t in tokens):
        return True
    return "".join(tokens) in re.sub(r"\s+", "", hay)


def matches_group(article: "Article", group: "Group", query: str) -> bool:
    if group.match == "title":
        haystack = article.title
    else:
        haystack = f"{article.title} {article.description}"
    if not query_matches(query, haystack):
        return False
    required = group.require_any.get(query)
    if required:
        full = f"{article.title} {article.description}".lower()
        if not any(word.lower() in full for word in required):
            return False
    return True


def is_fresh(article: "Article", now: datetime, lookback_hours: int) -> bool:
    return article.published >= now - timedelta(hours=lookback_hours)


def is_blocked_source(article: "Article", blocked: tuple[str, ...] | list[str]) -> bool:
    """언론사 이름이나 기사 주소에 빼는 출처 글자가 들어 있으면 True."""
    hay = f"{article.press} {article.url}".lower()
    return any(word and word.lower() in hay for word in blocked)


def keep_article(
    article: "Article",
    group: "Group",
    query: str,
    settings: "Settings",
    now: datetime,
) -> bool:
    return (
        is_fresh(article, now, settings.lookback_hours)
        and not is_excluded(article.title, settings.exclude)
        and not is_blocked_source(article, settings.exclude_sources)
        and matches_group(article, group, query)
    )
