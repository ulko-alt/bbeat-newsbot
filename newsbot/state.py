"""state/seen.json 읽기·쓰기, 오래된 항목 정리, 정기 발송 슬롯 계산."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9), "KST")
STATE_VERSION = 1
KEEPALIVE_DAYS = 30  # GitHub 은 저장소 60일 무활동이면 예약 실행을 끈다
DIGEST_KEEP = 10


class StateError(RuntimeError):
    pass


def parse_dt(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def empty_state() -> dict:
    return {
        "version": STATE_VERSION,
        "saved_at": None,
        "seen_urls": {},
        "stories": [],
        "digest_sent": [],
    }


def _dump(state: dict) -> str:
    return json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def _content(state: dict) -> str:
    return _dump({k: v for k, v in state.items() if k != "saved_at"})


def load_state(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        return empty_state()
    data = json.loads(p.read_text(encoding="utf-8"))
    if data.get("version") != STATE_VERSION:
        raise StateError(f"state 버전이 다릅니다: {data.get('version')}")
    for key, value in empty_state().items():
        data.setdefault(key, value)
    return data


def write_state(path: str | Path, state: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(_dump(state), encoding="utf-8")
    os.replace(tmp, p)


def _keepalive_due(state: dict, now: datetime) -> bool:
    saved = state.get("saved_at")
    if not saved:
        return True
    return now - parse_dt(saved) > timedelta(days=KEEPALIVE_DAYS)


class StateStore:
    """불러온 내용과 비교해 바뀌었을 때만 쓴다.

    saved_at 은 내용이 바뀐 저장에서만 갱신된다. 예외로 30일 넘게 갱신이 없으면
    내용이 같아도 한 번 쓴다(공개 저장소 예약 실행 중지 방지용 커밋).
    """

    def __init__(self, path: str | Path, loaded: dict) -> None:
        self.path = Path(path)
        self._baseline = _content(loaded)

    def save(self, state: dict, now: datetime) -> bool:
        changed = _content(state) != self._baseline
        if not changed and not _keepalive_due(state, now):
            return False
        state["saved_at"] = now.isoformat()
        write_state(self.path, state)
        self._baseline = _content(state)
        return True


def prune_state(state: dict, now: datetime, retention_days: int) -> dict:
    cutoff = now - timedelta(days=retention_days)
    state["seen_urls"] = {
        h: t for h, t in state["seen_urls"].items() if parse_dt(t) >= cutoff
    }
    state["stories"] = [
        s for s in state["stories"] if parse_dt(s["first_seen"]) >= cutoff
    ]
    return state


def slot_key(slot: datetime) -> str:
    return slot.astimezone(KST).strftime("%Y-%m-%dT%H:%M")


def _hhmm(text: str) -> tuple[int, int]:
    hh, mm = text.split(":")
    return int(hh), int(mm)


def due_slot(
    now_kst: datetime,
    digest_times: tuple[str, ...] | list[str],
    digest_sent: list[str],
) -> datetime | None:
    """지금 이전의 가장 늦은 정기 슬롯을 돌려준다. 이미 보냈으면 None."""
    now = now_kst.astimezone(KST)
    candidates: list[datetime] = []
    for offset in (0, -1):
        day = (now + timedelta(days=offset)).date()
        for hh, mm in (_hhmm(t) for t in digest_times):
            slot = datetime(day.year, day.month, day.day, hh, mm, tzinfo=KST)
            if slot <= now:
                candidates.append(slot)
    if not candidates:
        return None
    latest = max(candidates)
    return None if slot_key(latest) in set(digest_sent) else latest


def mark_slot_sent(state: dict, slot: datetime) -> None:
    key = slot_key(slot)
    sent = [k for k in state["digest_sent"] if k != key] + [key]
    state["digest_sent"] = sent[-DIGEST_KEEP:]
