"""같은 소식 찾기.

두 기준 중 하나만 맞아도 같은 소식이다.
1. 제목 전체의 두 글자 조각(bigram) Jaccard 가 cluster_threshold 이상 (거의 같은 제목)
2. 검색어 낱말·흔한 낱말을 지운 나머지 조각이 짧은 쪽 제목 기준으로 event_threshold 이상 겹침
   (같은 발표를 언론사마다 다르게 쓴 제목. 26-12-02 실측 30건 → 10묶음, 다른 사건 오결합 0)
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EventRule:
    threshold: float
    min_bigrams: int  # 남은 조각이 이보다 적은 제목에는 2번 기준을 쓰지 않는다
    stopwords: tuple[str, ...]  # 정리한 제목에서 지울 낱말, 긴 것부터


def bigrams(norm: str) -> frozenset[str]:
    if not norm:
        return frozenset()
    if len(norm) == 1:
        return frozenset({norm})
    return frozenset(norm[i : i + 2] for i in range(len(norm) - 1))


def similarity(a_norm: str, b_norm: str) -> float:
    a = bigrams(a_norm)
    b = bigrams(b_norm)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def salient(norm: str, stopwords: tuple[str, ...]) -> str:
    for word in stopwords:
        norm = norm.replace(word, "")
    return norm


def event_similarity(a_norm: str, b_norm: str, rule: EventRule) -> float:
    a = bigrams(salient(a_norm, rule.stopwords))
    b = bigrams(salient(b_norm, rule.stopwords))
    small = min(len(a), len(b))
    if small < rule.min_bigrams:
        return 0.0
    return len(a & b) / small


def match_score(a_norm: str, b_norm: str, threshold: float, rule: EventRule | None) -> float | None:
    """같은 소식이면 점수, 아니면 None."""
    score = similarity(a_norm, b_norm)
    if score >= threshold:
        return score
    if rule is not None:
        event = event_similarity(a_norm, b_norm, rule)
        if event >= rule.threshold:
            return event
    return None


def find_similar(
    norm: str,
    stories: list[dict],
    threshold: float,
    rule: EventRule | None = None,
) -> dict | None:
    """기존 소식 중 제목 하나라도 같은 소식으로 판정되는 것 가운데 점수가 가장 높은 소식."""
    best: dict | None = None
    best_score = 0.0
    for story in stories:
        for other in story.get("titles_norm") or []:
            score = match_score(norm, other, threshold, rule)
            if score is not None and score > best_score:
                best, best_score = story, score
    return best
