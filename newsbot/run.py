"""뉴스봇 진입점.

    python3 -m newsbot.run --mode normal|dry-run|seed|test [--state PATH] [--config PATH]

normal    수집 -> 필터 -> 군집 -> 즉시 메시지 발송 -> 정기 시간이면 묶음 발송
dry-run   같은 계산을 하되 발송도, 상태 파일 쓰기도 하지 않고 결과를 출력
seed      수집 결과를 모두 본 것으로 표시하고 아무것도 보내지 않음
test      상태를 무시하고 시험 메시지 두 개를 보냄 (SLACK_WEBHOOK_URL 필요)
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Mapping, Optional

from newsbot.cluster import find_similar
from newsbot.config import Config, Group, Settings, load_config
from newsbot.filters import keep_article, normalize_title
from newsbot.slack import SlackError, format_digest, format_instant, post_webhook, rank_key
from newsbot.sources import (
    Article,
    GoogleRateLimited,
    NaverKeys,
    SourceError,
    fetch_google,
    fetch_naver,
    naver_keys_from_env,
)
from newsbot.state import (
    KST,
    StateStore,
    due_slot,
    empty_state,
    load_state,
    mark_slot_sent,
    parse_dt,
    prune_state,
    slot_key,
)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "keywords.toml"
DEFAULT_STATE = ROOT / "state" / "seen.json"
NAVER_SLEEP_SECONDS = 0.2
# 26-12-08 Actions 서버 네트워크가 막혀 요청마다 15초 제한·재시도로 10분 제한에 걸려 취소된 일
FETCH_BUDGET_SECONDS = 240  # 수집에 쓰는 시간 한도. 넘으면 남은 검색어는 건너뛰고 모은 것으로 게시한다
NAVER_FAIL_LIMIT = 3  # 네이버가 연달아 이만큼 실패하면 이번 실행에서는 더 부르지 않는다
TITLES_CAP = 10
TEST_PREFIX = "[시험] "
TEST_DIGEST_SIZE = 5

Fetch = Callable[[Group, str], list[Article]]
Send = Callable[[str, bool], None]


def url_id(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()


class RealFetcher:
    """실제 네이버·구글 호출. 구글이 429 를 주면 이번 실행에서는 더 부르지 않는다."""

    def __init__(
        self,
        settings: Settings,
        naver: Optional[NaverKeys],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._naver = naver
        self._naver_calls = 0
        self._naver_fails = 0
        self._google_calls = 0
        self._google_blocked = False
        self._clock = clock
        self._started = clock()
        self._over_budget = False
        if naver is None:
            print("::warning::NAVER keys missing, Google only")

    def __call__(self, group: Group, query: str) -> list[Article]:
        found: list[Article] = []
        if self._clock() - self._started > FETCH_BUDGET_SECONDS:
            if not self._over_budget:
                self._over_budget = True
                print(f"::warning::수집 시간 {FETCH_BUDGET_SECONDS}초를 넘어 남은 검색어는 건너뜀 ({group.id}/{query}부터)")
            return found
        if self._naver is not None:
            if self._naver_calls:
                time.sleep(NAVER_SLEEP_SECONDS)
            self._naver_calls += 1
            try:
                found += fetch_naver(query, self._naver)
                self._naver_fails = 0
            except SourceError as e:
                self._naver_fails += 1
                print(f"warning: 네이버 {group.id}/{query} 실패 ({e})")
                if self._naver_fails >= NAVER_FAIL_LIMIT:
                    self._naver = None
                    print(f"::warning::네이버가 {NAVER_FAIL_LIMIT}번 연달아 실패해 이번 실행은 네이버 호출을 멈춤")
        if not self._google_blocked:
            if self._google_calls:
                time.sleep(self._settings.google_sleep_seconds)
            self._google_calls += 1
            try:
                found += fetch_google(query)
            except GoogleRateLimited:
                self._google_blocked = True
                print("::warning::Google 429 응답, 이번 실행은 구글 호출을 멈춤")
            except SourceError as e:
                print(f"warning: 구글 {group.id}/{query} 실패 ({e})")
        return found


@dataclass
class IngestResult:
    new_stories: list[dict]
    stats: dict[str, dict[str, int]]


def _use_article(story: dict, art: Article) -> None:
    story["title"] = art.title
    story["url"] = art.url
    story["press"] = art.press
    story["source"] = art.source
    story["published"] = art.published.isoformat()


def _merge_into(story: dict, art: Article, norm: str, modes: dict[str, str]) -> bool:
    """기사를 기존 소식에 붙인다. 소식이 묶음 그룹에서 즉시 그룹으로 올라갔으면 True."""
    if art.press and art.press not in story["outlets"]:
        story["outlets"].append(art.press)
    if norm not in story["titles_norm"] and len(story["titles_norm"]) < TITLES_CAP:
        story["titles_norm"].append(norm)
    if story["status"] not in ("new", "queued"):
        return False  # 이미 보냈거나 seed 한 소식은 그대로 둔다
    # 묶음 그룹 소식에 즉시 그룹 기사가 붙으면 소식을 그 즉시 그룹으로 올린다.
    # 예: 「전기차 배터리」(묶음)로 먼저 잡힌 정부 발표에 「배터리 리스」(즉시) 기사가 붙는 경우.
    # 즉시 그룹끼리는 바꾸지 않는다 (정부 발표에 현대차 언급 기사가 붙어도 경쟁사로 바뀌지 않게).
    if modes.get(story["group"]) == "digest" and modes.get(art.group_id) == "instant":
        story["group"] = art.group_id
        if not (story["source"] == "naver" and art.source == "google"):
            _use_article(story, art)  # 제목과 링크는 늘 같은 기사에서 가져온다
        return True
    # 아직 안 보낸 소식이면 구글 주소 대신 네이버 주소를 쓴다
    if story["source"] == "google" and art.source == "naver":
        _use_article(story, art)
    return False


def ingest(
    state: dict,
    cfg: Config,
    now: datetime,
    fetch: Fetch,
    log: Callable[[str], None] = print,
) -> IngestResult:
    s = cfg.settings
    stats = {g.id: {"fetched": 0, "kept": 0, "new": 0} for g in cfg.groups}

    # 1) 가져오기 · 필터. 같은 주소는 설정 파일에서 먼저 나온 그룹이 가져간다.
    by_url: dict[str, Article] = {}
    for g in cfg.groups:
        for q in g.queries:
            try:
                arts = fetch(g, q)
            except Exception as e:  # 한 검색어 실패가 전체를 멈추지 않게
                log(f"warning: {g.id}/{q} 수집 실패 ({type(e).__name__})")
                continue
            for a in arts:
                stats[g.id]["fetched"] += 1
                if a.url in by_url or not keep_article(a, g, q, s, now):
                    continue
                by_url[a.url] = replace(a, group_id=g.id, query=q)
                stats[g.id]["kept"] += 1

    # 2) 발행 순서대로 군집에 넣는다
    new_stories: list[dict] = []
    seen = state["seen_urls"]
    now_iso = now.isoformat()
    window_start = now - timedelta(hours=s.cluster_window_hours)
    rule = cfg.event_rule()
    modes = {g.id: g.mode for g in cfg.groups}
    for art in sorted(by_url.values(), key=lambda x: x.published):
        uid = url_id(art.url)
        if uid in seen:
            continue
        seen[uid] = now_iso
        norm = normalize_title(art.title)
        recent = [st for st in state["stories"] if parse_dt(st["first_seen"]) >= window_start]
        hit = find_similar(norm, recent, s.cluster_threshold, rule)
        if hit is not None:
            if _merge_into(hit, art, norm, modes) and hit["status"] == "queued":
                # 이전 실행에서 대기열에 있던 소식이 즉시 그룹으로 올라갔으면 이번에 다시 판정한다
                hit["status"] = "new"
                if hit not in new_stories:
                    new_stories.append(hit)
            continue
        story = {
            "id": uid,
            "group": art.group_id,
            "title": art.title,
            "url": art.url,
            "press": art.press,
            "published": art.published.isoformat(),
            "first_seen": now_iso,
            "status": "new",
            "posted_at": None,
            "outlets": [art.press] if art.press else [],
            "titles_norm": [norm],
            "source": art.source,
        }
        state["stories"].append(story)
        new_stories.append(story)
        stats[art.group_id]["new"] += 1
    return IngestResult(new_stories=new_stories, stats=stats)


@dataclass
class CycleReport:
    stats: dict[str, dict[str, int]] = field(default_factory=dict)
    sent: list[tuple[str, bool]] = field(default_factory=list)  # (텍스트, unfurl)
    overflow: list[str] = field(default_factory=list)  # 즉시 발송 한도를 넘어 대기열로 간 제목
    new_stories: list[dict] = field(default_factory=list)
    digest_slot: Optional[datetime] = None
    digest_queue_size: int = 0


def run_cycle(
    cfg: Config,
    state: dict,
    now: datetime,
    fetch: Fetch,
    send: Send,
    save: Callable[[], None],
    log: Callable[[str], None] = print,
) -> CycleReport:
    s = cfg.settings
    groups = {g.id: g for g in cfg.groups}
    report = CycleReport()

    prune_state(state, now, s.retention_days)
    res = ingest(state, cfg, now, fetch, log)
    report.stats = res.stats
    report.new_stories = res.new_stories

    instants: list[dict] = []
    for st in res.new_stories:
        if groups[st["group"]].mode == "instant":
            instants.append(st)
        else:
            st["status"] = "queued"
    # 설정 파일에서 먼저 나온 그룹(경쟁사)부터, 그다음 보도한 곳이 많은 순
    order = {g.id: i for i, g in enumerate(cfg.groups)}
    instants.sort(key=lambda st: (-order[st["group"]], *rank_key(st)), reverse=True)
    to_post = instants[: s.instant_max_per_run]
    overflow = instants[s.instant_max_per_run :]
    for st in overflow:
        st["status"] = "queued"
    report.overflow = [st["title"] for st in overflow]

    try:
        for st in to_post:
            text = format_instant(st, groups[st["group"]].name)
            send(text, True)
            report.sent.append((text, True))
            st["status"] = "posted"
            st["posted_at"] = now.isoformat()
            save()

        slot = due_slot(now.astimezone(KST), s.digest_times, state["digest_sent"])
        report.digest_slot = slot
        if slot is not None:
            queue = [st for st in state["stories"] if st["status"] == "queued"]
            report.digest_queue_size = len(queue)
            if queue:
                text = format_digest(queue, cfg.groups, slot, s.digest_max_items)
                send(text, False)
                report.sent.append((text, False))
            for st in queue:
                st["status"] = "digested"
            mark_slot_sent(state, slot)
            save()
    except Exception:
        # 보내지 못한 소식은 다음 정기 발송으로 넘긴다
        for st in state["stories"]:
            if st["status"] == "new":
                st["status"] = "queued"
        save()
        raise
    return report


def run_seed(
    cfg: Config,
    state: dict,
    now: datetime,
    fetch: Fetch,
    log: Callable[[str], None] = print,
) -> IngestResult:
    prune_state(state, now, cfg.settings.retention_days)
    res = ingest(state, cfg, now, fetch, log)
    for st in res.new_stories:
        st["status"] = "seeded"
    slot = due_slot(now.astimezone(KST), cfg.settings.digest_times, state["digest_sent"])
    if slot is not None:
        mark_slot_sent(state, slot)
    return res


def run_test(
    cfg: Config,
    now: datetime,
    fetch: Fetch,
    send: Send,
    log: Callable[[str], None] = print,
) -> None:
    groups = {g.id: g for g in cfg.groups}
    res = ingest(empty_state(), cfg, now, fetch, log)
    stories = res.new_stories
    if not stories:
        # 기사가 없어도 웹후크 연결은 확인할 수 있게 한 줄은 보낸다
        send(TEST_PREFIX + "#news 연결 확인. 지금은 가져온 기사가 없어 기사 없이 보냅니다.", False)
        print("시험: 수집된 소식이 없어 연결 확인 메시지만 보냈습니다")
        return
    pool = [st for st in stories if groups[st["group"]].mode == "instant"] or stories
    best = max(pool, key=rank_key)
    send(TEST_PREFIX + format_instant(best, groups[best["group"]].name), True)

    digests = sorted(
        (st for st in stories if groups[st["group"]].mode == "digest"),
        key=rank_key,
        reverse=True,
    )[:TEST_DIGEST_SIZE]
    if digests:
        text = format_digest(
            digests, cfg.groups, now, cfg.settings.digest_max_items, prefix=TEST_PREFIX
        )
        send(text, False)


def _print_cycle(cfg: Config, report: CycleReport, now: datetime, mode: str) -> None:
    fetched = sum(v["fetched"] for v in report.stats.values())
    kept = sum(v["kept"] for v in report.stats.values())
    new = sum(v["new"] for v in report.stats.values())
    instant_n = sum(1 for _, u in report.sent if u)
    digest_n = len(report.sent) - instant_n
    print(
        f"[{mode}] {now.astimezone(KST):%Y-%m-%d %H:%M} KST · "
        f"가져옴 {fetched} · 통과 {kept} · 새 소식 {new} · "
        f"즉시 발송 {instant_n} · 묶음 발송 {digest_n}"
    )


def _print_dry_run(cfg: Config, report: CycleReport, now: datetime) -> None:
    _print_cycle(cfg, report, now, "dry-run")
    print("그룹별 가져옴 / 통과 / 새 소식")
    for g in cfg.groups:
        v = report.stats.get(g.id, {})
        print(f"  {g.name} [{g.mode}]: {v.get('fetched', 0)} / {v.get('kept', 0)} / {v.get('new', 0)}")
    big = sorted(report.new_stories, key=lambda st: len(st["titles_norm"]), reverse=True)[:5]
    big = [st for st in big if len(st["titles_norm"]) > 1]
    if big:
        print("크게 묶인 소식 (구성 제목, 정리한 꼴, 최대 10개)")
        for st in big:
            print(f"  [{st['group']}] {st['title']} · 언론사 {len(st['outlets'])}곳")
            for t in st["titles_norm"]:
                print(f"      - {t}")
    instant_texts = [t for t, unfurl in report.sent if unfurl]
    print(f"즉시 발송 예정 {len(instant_texts)}건")
    for text in instant_texts:
        print("----- 즉시 메시지 -----")
        print(text)
    if report.overflow:
        print(f"즉시 한도를 넘어 대기열로 갈 소식 {len(report.overflow)}건")
        for title in report.overflow:
            print(f"  - {title}")
    if report.digest_slot is None:
        print("정기 발송: 지금 도래한 슬롯 없음 (이미 보냈거나 아직 이른 시간)")
    elif report.digest_queue_size == 0:
        print(f"정기 발송 {slot_key(report.digest_slot)} 도래, 대기열이 비어 아무것도 보내지 않음")
    else:
        print(f"정기 발송 {slot_key(report.digest_slot)} 도래, 대기열 {report.digest_queue_size}건")
        for text, unfurl in report.sent:
            if not unfurl:
                print("----- 묶음 메시지 -----")
                print(text)


def _parse_args(argv: Optional[list[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Slack 뉴스봇")
    parser.add_argument("--mode", required=True, choices=["normal", "dry-run", "seed", "test"])
    parser.add_argument("--state", default=str(DEFAULT_STATE))
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    return parser.parse_args(argv)


def main(
    argv: Optional[list[str]] = None,
    *,
    env: Optional[Mapping[str, str]] = None,
    fetch: Optional[Fetch] = None,
    send: Optional[Send] = None,
    now: Optional[datetime] = None,
) -> int:
    args = _parse_args(argv)
    env = dict(os.environ) if env is None else dict(env)
    now = now or datetime.now(timezone.utc)
    cfg = load_config(args.config)
    webhook = (env.get("SLACK_WEBHOOK_URL") or "").strip()

    if args.mode in ("normal", "test") and send is None:
        if not webhook:
            print("error: SLACK_WEBHOOK_URL 환경변수가 없어 보낼 수 없습니다", file=sys.stderr)
            return 1

        def send(text: str, unfurl: bool) -> None:
            post_webhook(text, unfurl, webhook)

    if fetch is None:
        fetch = RealFetcher(cfg.settings, naver_keys_from_env(env))

    try:
        if args.mode == "test":
            assert send is not None
            run_test(cfg, now, fetch, send)
            return 0

        state_path = Path(args.state)
        state = load_state(state_path)

        if args.mode == "dry-run":
            # 저장 함수를 빈 함수로 바꿔 넘긴다. send 는 쓰지 않고 report 에 모은다.
            report = run_cycle(cfg, state, now, fetch, lambda t, u: None, lambda: None)
            _print_dry_run(cfg, report, now)
            return 0

        store = StateStore(state_path, state)  # 불러온 내용 기준으로 바뀌었는지 판단
        if args.mode == "seed":
            res = run_seed(cfg, state, now, fetch)
            store.save(state, now)
            total = sum(v["fetched"] for v in res.stats.values())
            print(f"seed: 가져옴 {total} · 본 것으로 표시 {len(res.new_stories)}건 · 발송 없음")
            return 0

        assert send is not None
        report = run_cycle(cfg, state, now, fetch, send, lambda: store.save(state, now))
        store.save(state, now)
        _print_cycle(cfg, report, now, "normal")
        return 0
    except (SlackError, SourceError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
