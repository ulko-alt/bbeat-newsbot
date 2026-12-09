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

    def test_stock_terms_in_matching_battery_headlines(self):
        market = GROUPS["market"]
        for word in ("수혜주", "테마주", "투자의견", "장비주", "소재주", "대장주", "株", "종목"):
            with self.subTest(word=word):
                stock = art(f"전기차 배터리 {word} 동향")
                self.assertFalse(keep_article(stock, market, "전기차 배터리", CFG.settings, NOW))


class MatchTest(unittest.TestCase):
    def test_title_only_match(self):
        core = GROUPS["core"]
        self.assertTrue(matches_group(art("현대캐피탈, 배터리 구독 출시"), core, "배터리 구독"))
        self.assertFalse(matches_group(art("구독 서비스 출시", "배터리 구독"), core, "배터리 구독"))

    def test_title_or_description_match(self):
        from dataclasses import replace

        loose = replace(GROUPS["competitor"], match="title_or_desc")
        b = art("현대차, 구독 서비스 출시", "현대차 배터리 구독 확대")
        self.assertTrue(matches_group(b, loose, "현대차 배터리 구독"))
        self.assertFalse(matches_group(art("구독 서비스 출시", "오늘 소식"), loose, "현대차 배터리 구독"))

    def test_competitor_needs_name_in_title(self):
        # 26-12-02 네이버 요약에만 현대차가 나오는 정부 발표 기사가 [경쟁사]로 잡히던 것
        comp = GROUPS["competitor"]
        policy = art("국산 전기차 점유율 50% 붕괴…생산세액공제·배터리 구독으로 반전", "현대차 배터리 구독 상품도 확대")
        self.assertFalse(matches_group(policy, comp, "현대차 배터리 구독"))
        own = art("현대차, 배터리 구독 서비스 확대…구독 차량 매매도 지원", "")
        self.assertTrue(matches_group(own, comp, "현대차 배터리 구독"))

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


class NoiseFix261208Test(unittest.TestCase):
    """26-12-08 #news 점검에서 나온 잡음."""

    def test_battery_rental_needs_ev_context(self):
        core = GROUPS["core"]
        travel = art("일본 삿포로 자유여행 보조배터리 대여 챠지스팟…사용법·가격", "")
        self.assertFalse(keep_article(travel, core, "배터리 대여", CFG.settings, NOW))
        ev = art("전기차 배터리 대여로 차값 40% 낮춘다", "")
        self.assertTrue(keep_article(ev, core, "배터리 대여", CFG.settings, NOW))

    def test_related_stock_word_excluded(self):
        market = GROUPS["market"]
        stock = art("전기차 순환경제 확대 기대감… 폐배터리 관련주 옥석 가리기 사용후 배터리", "")
        self.assertFalse(keep_article(stock, market, "사용후 배터리", CFG.settings, NOW))

    def test_blocked_sources_by_press_and_url(self):
        from dataclasses import replace

        market = GROUPS["market"]
        base = art("전기차 배터리 시장 2035년 전망", "")
        self.assertTrue(keep_article(base, market, "전기차 배터리", CFG.settings, NOW))
        for press, url in [
            ("IndexBox", base.url),
            ("Vietnam.vn", base.url),
            ("Simply Wall St", base.url),
            ("Dosya Haber", base.url),
            ("شبكة", base.url),
            ("Naver Blog", base.url),
            ("Investing.com", base.url),
            ("테스트", "https://example.com/feed/tradingview/1"),
            ("테스트", "https://example.com/feed/tistory.com/1"),
            ("테스트", "https://example.com/feed/brunch.co.kr/1"),
            ("테스트", "https://blog.naver.com/someone/123"),
        ]:
            with self.subTest(press=press, url=url):
                blocked = replace(base, press=press, url=url)
                self.assertFalse(keep_article(blocked, market, "전기차 배터리", CFG.settings, NOW))

    def test_emoji_removed_from_title(self):
        from newsbot.filters import clean_title

        self.assertEqual(
            clean_title("전기차 배터리 구독제: 초기 비용 최대 40% 저렴해져요 ⚡🚗"),
            "전기차 배터리 구독제: 초기 비용 최대 40% 저렴해져요",
        )
        self.assertEqual(clean_title("K배터리 점유율 25%↓…中 57%"), "K배터리 점유율 25%↓…中 57%")
