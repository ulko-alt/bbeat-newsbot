"""Slack 메시지 만들기와 웹훅 전송. 웹훅 URL 은 어떤 메시지에도 넣지 않는다."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Callable, Iterable, Optional

from newsbot.state import KST, parse_dt

WEBHOOK_TIMEOUT_SECONDS = 15
MAX_RETRIES = 3
RETRY_CAP_SECONDS = 30.0


class SlackError(RuntimeError):
    pass


def escape(text: str | None) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _url(url: str) -> str:
    return url.replace("|", "%7C").replace(">", "%3E")


def _link(url: str, title: str) -> str:
    return f"<{_url(url)}|{escape(title)}>"


def outlet_count(story: dict) -> int:
    return max(len(story.get("outlets") or []), 1)


def rank_key(story: dict) -> tuple[int, datetime]:
    """같은 소식을 많이 다룬 순, 그다음 최신 순."""
    return outlet_count(story), parse_dt(story["published"])


def _kst_hm(iso: str) -> str:
    return parse_dt(iso).astimezone(KST).strftime("%H:%M")


def format_instant(story: dict, group_name: str) -> str:
    head = f"*[{escape(group_name)}]* {_link(story['url'], story['title'])}"
    meta = [escape(story.get("press") or ""), _kst_hm(story["published"])]
    n = outlet_count(story)
    if n > 1:
        meta.append(f"같은 소식 {n}곳")
    return head + "\n" + " · ".join(part for part in meta if part)


def _digest_bullet(story: dict) -> str:
    line = f"• {_link(story['url'], story['title'])}"
    press = escape(story.get("press") or "")
    if press:
        line += f" — {press}"
    n = outlet_count(story)
    if n > 1:
        line += f" · 외 {n - 1}곳"
    return line


def format_digest(
    stories: list[dict],
    groups: Iterable,  # Group 객체(.id, .name) 들, 설정 파일 순서
    slot_dt: datetime,
    max_items: int,
    prefix: str = "",
) -> str:
    local = slot_dt.astimezone(KST)
    part = "오전" if local.hour < 12 else "오후"
    total = len(stories)
    header = f"{prefix}*{local.month}월 {local.day}일 {part} 뉴스 · {total}건*"

    order = [(g.id, g.name) for g in groups]
    known = {gid for gid, _ in order}
    for story in stories:  # 설정에 없는 그룹(설정 변경 후 남은 것)은 뒤에 붙인다
        if story["group"] not in known:
            known.add(story["group"])
            order.append((story["group"], story["group"]))

    buckets: dict[str, list[dict]] = {}
    for story in stories:
        buckets.setdefault(story["group"], []).append(story)

    blocks: list[str] = []
    shown = 0
    for gid, name in order:
        items = buckets.get(gid)
        if not items:
            continue
        items = sorted(items, key=rank_key, reverse=True)
        rows: list[str] = []
        for story in items:
            if shown >= max_items:
                break
            rows.append(_digest_bullet(story))
            shown += 1
        if rows:
            blocks.append("\n".join([f"*{escape(name)}* {len(items)}"] + rows))

    body = "\n\n".join(blocks)
    if total > shown:
        body += f"\n외 {total - shown}건은 줄였습니다"
    return f"{header}\n\n{body}"


def _retry_wait(err: urllib.error.HTTPError, attempt: int) -> float:
    raw = err.headers.get("Retry-After") if getattr(err, "headers", None) else None
    try:
        wait = float(raw) if raw else 2.0 * attempt
    except ValueError:
        wait = 2.0 * attempt
    return min(max(wait, 0.0), RETRY_CAP_SECONDS)


def post_webhook(
    text: str,
    unfurl: bool,
    webhook_url: str,
    *,
    opener: Optional[Callable] = None,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    body = json.dumps(
        {"text": text, "unfurl_links": unfurl, "unfurl_media": unfurl},
        ensure_ascii=False,
    ).encode("utf-8")
    open_fn = opener or urllib.request.urlopen
    attempt = 0
    while True:
        req = urllib.request.Request(
            webhook_url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        try:
            with open_fn(req, timeout=WEBHOOK_TIMEOUT_SECONDS) as resp:
                status = resp.status
            if 200 <= status < 300:
                return
            raise SlackError(f"Slack 응답 이상 (HTTP {status})")
        except urllib.error.HTTPError as e:
            if (e.code == 429 or e.code >= 500) and attempt < MAX_RETRIES:
                attempt += 1
                sleep(_retry_wait(e, attempt))
                continue
            raise SlackError(f"Slack 전송 실패 (HTTP {e.code})") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if attempt < MAX_RETRIES:
                attempt += 1
                sleep(2.0 * attempt)
                continue
            raise SlackError(f"Slack 전송 실패 ({type(e).__name__})") from None
