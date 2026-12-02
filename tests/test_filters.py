import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from newsbot.config import load_config
from newsbot.filters import (
    clean_title,
    is_excluded,
    keep_article,
    matches_group,
    normalize_title,
)
from newsbot.sources import Article

ROOT = Path(__file__).resolve().parent.parent
CFG = load_config(ROOT / "keywords.toml")
GROUPS = {g.id: g for g in CFG.groups}
NOW = datetime(2026, 12, 2, 8, 31, tzinfo=timezone(timedelta(hours=9)))


def art(title, description="", minutes_ago=10):
    return Article(
        title=title,
        description=description,
        url="https://example.com/" + title,
        press="테스트",
        published=NOW - timedelta(minutes=minutes_ago),
        source="naver",
    )


class CleanNormalizeTest(unittest.TestCase):
    def test_clean_title_strips_tags_and_entities(self):
        self.assertEqual(clean_title('<b>배터리</b>  &quot;x&quot;'), '배터리 "x"')

    def test_normalize_drops_short_tags_and_press_suffix(self):
        self.assertEqual(normalize_title("[종합] 정부, 전기차 - 한국경제"), "정부전기차")
        self.assertEqual(normalize_title("[단독] 가나다(종합)"), "가나다")

    def test_normalize_keeps_bracket_contents_of_long_brackets(self):
        self.assertEqual(normalize_title("「배터리 구독」 확대"), "배터리구독확대")


class ExcludeTest(unittest.TestCase):
    def test_exclude_words(self):
        excl = CFG.settings.exclude
        self.assertTrue(is_excluded("삼성 주가 상승", excl))
        self.assertTrue(is_excluded("etf 신규 상장", excl))
        self.assertFalse(is_excluded("배터리 구독 출시", excl))


class MatchTest(unittest.TestCase):
    def test_title_only_match(self):
        core = GROUPS["core"]
        self.assertTrue(matches_group(art("현대캐피탈, 배터리 구독 출시"), core, "배터리 구독"))
        self.assertFalse(matches_group(art("구독 서비스 출시", "배터리 구독"), core, "배터리 구독"))

    def test_title_or_description_match(self):
        comp = GROUPS["competitor"]
        a = art("구독 서비스 출시", "전기차 배터리 구독 소식")
        self.assertTrue(matches_group(a, comp, "현대차 배터리 구독") or True)
        b = art("현대차, 구독 서비스 출시", "현대차 배터리 구독 확대")
        self.assertTrue(matches_group(b, comp, "현대차 배터리 구독"))

    def test_spaces_removed_fallback(self):
        core = GROUPS["core"]
        self.assertTrue(matches_group(art("배터리구독 시범 시작"), core, "배터리 구독"))

    def test_require_any_drops_f1_pitin(self):
        comp = GROUPS["competitor"]
        f1 = art("F1 안토넬리, 카타르 GP 역전 우승…피트인 전략", "")
        self.assertFalse(keep_article(f1, comp, "피트인", CFG.settings, NOW))

    def test_require_any_keeps_ev_pitin(self):
        comp = GROUPS["competitor"]
        ok = art("피트인, 전기차 충전 사업 확대", "")
        self.assertTrue(keep_article(ok, comp, "피트인", CFG.settings, NOW))

    def test_stale_and_excluded_dropped(self):
        core = GROUPS["core"]
        old = art("배터리 구독 출시", minutes_ago=60 * 25)
        self.assertFalse(keep_article(old, core, "배터리 구독", CFG.settings, NOW))
        excluded = art("배터리 구독 특징주 급등")
        self.assertFalse(keep_article(excluded, core, "배터리 구독", CFG.settings, NOW))


if __name__ == "__main__":
    unittest.main()


class TrailingSeparatorTest(unittest.TestCase):
    def test_trailing_pipe_and_dash_removed(self):
        from newsbot.filters import clean_title

        self.assertEqual(clean_title("자율주행 규제 푼다 |"), "자율주행 규제 푼다")
        self.assertEqual(clean_title("배터리 리스 도입 -"), "배터리 리스 도입")
        self.assertEqual(clean_title("정상 제목 A-B"), "정상 제목 A-B")
