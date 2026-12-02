import unittest
from pathlib import Path

from newsbot.cluster import find_similar, similarity
from newsbot.config import load_config
from newsbot.filters import normalize_title

ROOT = Path(__file__).resolve().parent.parent
THRESHOLD = load_config(ROOT / "keywords.toml").settings.cluster_threshold

SAME_STORY = [
    "정부, 전기차·핵심부품 생산세액공제…배터리 구독제 도입",
    "정부, 전기차·핵심부품 생산세액공제…배터리 구독제 도입 추진",
    "[종합] 정부, 전기차·핵심부품 생산세액공제…배터리 구독제 도입",
    "정부 전기차 핵심부품 생산세액공제 배터리 구독제 도입",
]
SEPARATE = [
    "현대엔지니어링, 그룹 통합 충전사업 ‘E-pit’ 출범",
    "LG엔솔, 2조 전기차 배터리 투자 연기",
    "전기차 화재 진압 로봇 개발한 한기대 학생들, 대회 대상",
]


def group_titles(titles, threshold):
    stories = []
    for t in titles:
        norm = normalize_title(t)
        hit = find_similar(norm, stories, threshold)
        if hit is None:
            stories.append({"titles_norm": [norm], "titles": [t]})
        else:
            hit["titles_norm"].append(norm)
            hit["titles"].append(t)
    return stories


class ClusterTest(unittest.TestCase):
    def test_same_event_forms_one_story(self):
        stories = group_titles(SAME_STORY, THRESHOLD)
        self.assertEqual(len(stories), 1, stories)
        self.assertEqual(len(stories[0]["titles"]), 4)

    def test_different_events_stay_separate(self):
        stories = group_titles(SAME_STORY[:1] + SEPARATE, THRESHOLD)
        self.assertEqual(len(stories), 1 + len(SEPARATE), [s["titles"] for s in stories])

    def test_similarity_bounds(self):
        self.assertEqual(similarity("", "abc"), 0.0)
        self.assertEqual(similarity("배터리구독", "배터리구독"), 1.0)

    def test_threshold_used_is_the_configured_one(self):
        self.assertEqual(THRESHOLD, 0.35)


if __name__ == "__main__":
    unittest.main()


# 26-12-02 실측: 정부 배터리 구독·리스제 발표를 언론사마다 다르게 쓴 제목
EVENT_VARIANTS = [
    "국산 전기차 배터리 리스 2년간 허용…핵심부품도 생산세액공제",
    "세액공제 신설, 자율주행 확대, 배터리 리스제 도입…정부, 전기차 지원 총력",
    "전기차 부품도 세액공제…배터리 리스제로 가격 40% 낮춘다",
    "세액공제·배터리구독 날개단 K전기차 가격 낮춰 중국산 잡을까",
    "中 저가 전기차 공세에 맞불…정부, 국산차 생산공제·배터리 리스 추진",
    "정부, K전기차 경쟁력 회복 총력…세액공제·배터리 리스·자율주행 규제 완화",
    "전기차 배터리 '구독'해서 탄다…내년 1월 국산 2000대 시범 도입",
    "5000만 원 전기차 3000만 원에 산다…배터리는 월 10만 원대 구독",
]
# 같은 낱말(현대차·배터리·리스·화재)을 쓰지만 다른 사건
DISTINCT_EVENTS = [
    "현대차, 배터리 구독 서비스 확대…구독 차량 매매도 지원한다",
    "전기차 배터리 리스 도입…자동차보험 제도도 손질",
    "현대차, 중고 전기차 배터리 인증 프로그램 출시",
    "기아, 전기차 배터리 구독 상품 출시 검토",
    "SK온, 배터리 리스 전용 법인 설립",
    "EV6 배터리 화재로 리콜 3만대",
    "전기차 화재 진압 로봇 개발한 한기대 학생들, 대회 대상",
    "LG엔솔, 2조 전기차 배터리 투자 연기",
    "토요타, 미국산 배터리로 전기차 현지 생산...내년부터 하이랜더에 탑재",
]


def group_with_rule(titles):
    cfg = load_config(ROOT / "keywords.toml")
    rule = cfg.event_rule()
    stories = []
    for t in titles:
        norm = normalize_title(t)
        hit = find_similar(norm, stories, cfg.settings.cluster_threshold, rule)
        if hit is None:
            stories.append({"titles_norm": [norm], "titles": [t]})
        else:
            hit["titles_norm"].append(norm)
            hit["titles"].append(t)
    return stories


class EventRuleTest(unittest.TestCase):
    def test_reworded_same_event_collapses(self):
        # 26-12-02 실측 8건 → 4묶음 (event_threshold 0.25). 0.18 로 낮춰야 3묶음인데
        # 다른 사건 사이 최고 점수가 0.143 이라 여유를 남기려고 0.25 를 쓴다.
        stories = group_with_rule(EVENT_VARIANTS)
        self.assertLessEqual(len(stories), 4, [s["titles"] for s in stories])

    def test_distinct_events_stay_apart(self):
        stories = group_with_rule(DISTINCT_EVENTS)
        self.assertEqual(len(stories), len(DISTINCT_EVENTS), [s["titles"] for s in stories if len(s["titles"]) > 1])

    def test_distinct_events_do_not_join_the_big_event(self):
        stories = group_with_rule(EVENT_VARIANTS + DISTINCT_EVENTS)
        for s in stories:
            mixed = [t for t in s["titles"] if t in DISTINCT_EVENTS]
            if mixed:
                self.assertEqual(s["titles"], mixed, f"다른 사건이 섞임: {s['titles']}")

    def test_stopwords_include_query_tokens(self):
        rule = load_config(ROOT / "keywords.toml").event_rule()
        for word in ("배터리", "구독", "리스", "전기차", "현대차", "baas"):
            self.assertIn(word, rule.stopwords)
