"""keywords.toml 을 읽어 설정 객체로 바꾼다."""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from newsbot.cluster import EventRule

MODES = ("instant", "digest")
MATCHES = ("title", "title_or_desc")
_STOP_KEEP = re.compile(r"[^0-9a-z가-힣]")
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    digest_times: tuple[str, ...]
    instant_max_per_run: int
    digest_max_items: int
    cluster_threshold: float
    cluster_window_hours: int
    lookback_hours: int
    retention_days: int
    google_sleep_seconds: float
    exclude: tuple[str, ...]
    event_threshold: float = 0.25
    event_min_bigrams: int = 4
    cluster_stopwords: tuple[str, ...] = ()
    exclude_sources: tuple[str, ...] = ()


@dataclass(frozen=True)
class Group:
    id: str
    name: str
    mode: str
    match: str
    queries: tuple[str, ...]
    # 검색어 -> 제목+요약 안에 이 낱말 중 하나 이상이 있어야 한다
    require_any: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class Config:
    settings: Settings
    groups: tuple[Group, ...]

    def event_rule(self) -> EventRule:
        """같은 소식 2번 기준. 지울 낱말 = cluster_stopwords + 모든 검색어의 낱말."""
        words = list(self.settings.cluster_stopwords)
        for g in self.groups:
            for q in g.queries:
                words.extend(q.split())
        norm = {_STOP_KEEP.sub("", w.lower()) for w in words}
        ordered = tuple(sorted((w for w in norm if w), key=len, reverse=True))
        return EventRule(
            threshold=self.settings.event_threshold,
            min_bigrams=self.settings.event_min_bigrams,
            stopwords=ordered,
        )


def load_config(path: str | Path) -> Config:
    with Path(path).open("rb") as f:
        raw = tomllib.load(f)

    s = raw["settings"]
    settings = Settings(
        digest_times=tuple(s["digest_times"]),
        instant_max_per_run=int(s["instant_max_per_run"]),
        digest_max_items=int(s["digest_max_items"]),
        cluster_threshold=float(s["cluster_threshold"]),
        cluster_window_hours=int(s["cluster_window_hours"]),
        lookback_hours=int(s["lookback_hours"]),
        retention_days=int(s["retention_days"]),
        google_sleep_seconds=float(s["google_sleep_seconds"]),
        exclude=tuple(s["exclude"]),
        event_threshold=float(s.get("event_threshold", 0.25)),
        event_min_bigrams=int(s.get("event_min_bigrams", 4)),
        cluster_stopwords=tuple(s.get("cluster_stopwords", ())),
        exclude_sources=tuple(s.get("exclude_sources", ())),
    )
    for t in settings.digest_times:
        if not _HHMM.match(t):
            raise ConfigError(f"digest_times 형식 오류: {t}")

    groups: list[Group] = []
    seen: set[str] = set()
    for g in raw.get("groups", []):
        group = Group(
            id=g["id"],
            name=g["name"],
            mode=g["mode"],
            match=g["match"],
            queries=tuple(g["queries"]),
            require_any={k: tuple(v) for k, v in g.get("require_any", {}).items()},
        )
        if group.mode not in MODES:
            raise ConfigError(f"{group.id}: mode 는 {MODES} 중 하나")
        if group.match not in MATCHES:
            raise ConfigError(f"{group.id}: match 는 {MATCHES} 중 하나")
        if group.id in seen:
            raise ConfigError(f"group id 중복: {group.id}")
        seen.add(group.id)
        groups.append(group)

    if not groups:
        raise ConfigError("groups 가 없습니다")
    return Config(settings=settings, groups=tuple(groups))
