import unittest
from datetime import datetime, timezone

from newsbot.press import press_from_url
from newsbot.sources import parse_google_rss, parse_naver_json

NAVER_FIXTURE = {
    "items": [
        {
            "title": '<b>배터리</b> 구독 &quot;시범&quot; 시작',
            "originallink": "https://www.hankyung.com/article/123",
            "link": "https://n.news.naver.com/mnews/article/015/0000",
            "description": "전기차 &amp; <b>배터리</b> 구독",
            "pubDate": "Tue, 02 Dec 2026 08:30:00 +0900",
        },
        {
            "title": "네이버 기사 제목",
            "originallink": "",
            "link": "https://n.news.naver.com/mnews/article/001/0001",
            "description": "설명",
            "pubDate": "Tue, 02 Dec 2026 07:00:00 +0900",
        },
        {"title": "날짜 없음", "link": "https://x.example/1"},
    ]
}

GOOGLE_FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>news</title>
<item>
<title>전기차 배터리 구독 확대 - 연합뉴스</title>
<link>https://news.google.com/rss/articles/ABC</link>
<pubDate>Tue, 02 Dec 2026 00:05:00 GMT</pubDate>
<source url="https://www.yna.co.kr">연합뉴스</source>
</item>
<item>
<title>BaaS &amp; 리스 업계 동향 - 한국경제</title>
<link>https://news.google.com/rss/articles/DEF</link>
<pubDate>Tue, 02 Dec 2026 01:00:00 GMT</pubDate>
<source url="https://www.hankyung.com">한국경제</source>
</item>
</channel></rss>
""".encode("utf-8")


class NaverParseTest(unittest.TestCase):
    def test_title_url_press_time_and_markup(self):
        arts = parse_naver_json(NAVER_FIXTURE, query="배터리 구독")
        self.assertEqual(len(arts), 2)  # 날짜 없는 항목은 버린다
        a = arts[0]
        self.assertEqual(a.title, '배터리 구독 "시범" 시작')
        self.assertEqual(a.description, "전기차 & 배터리 구독")
        self.assertEqual(a.url, "https://www.hankyung.com/article/123")
        self.assertEqual(a.press, "한국경제")
        self.assertEqual(a.published, datetime(2026, 12, 1, 23, 30, tzinfo=timezone.utc))
        self.assertEqual(a.source, "naver")
        self.assertEqual(a.query, "배터리 구독")

    def test_empty_originallink_falls_back_to_link(self):
        a = parse_naver_json(NAVER_FIXTURE)[1]
        self.assertEqual(a.url, "https://n.news.naver.com/mnews/article/001/0001")
        self.assertEqual(a.press, "네이버뉴스")

    def test_unmapped_original_link_uses_registered_domain_as_press(self):
        url = "https://news.example.com/battery/1"
        item = {"title": "배터리 구독 안내", "originallink": url, "pubDate": "Wed, 02 Dec 2026 00:05:00 GMT"}
        article, = parse_naver_json({"items": [item]})
        self.assertEqual(article.press, "example.com")


class GoogleParseTest(unittest.TestCase):
    def test_redirect_kept_and_unnamed_source_stays_blank(self):
        link = "https://news.google.com/rss/articles/EXAMPLE"
        rss = f"""<rss><channel><item>
            <title>배터리 구독 안내</title>
            <link>{link}</link>
            <pubDate>Wed, 02 Dec 2026 00:05:00 GMT</pubDate>
            <source url="https://news.example.com"/>
        </item></channel></rss>"""
        article, = parse_google_rss(rss.encode("utf-8"))
        self.assertEqual(article.url, link)
        self.assertEqual(article.press, "")

    def test_suffix_removed_press_from_source_and_utc_time(self):
        arts = parse_google_rss(GOOGLE_FIXTURE)
        a = arts[0]
        self.assertEqual(a.title, "전기차 배터리 구독 확대")
        self.assertEqual(a.press, "연합뉴스")
        self.assertEqual(a.description, "")
        self.assertEqual(a.published, datetime(2026, 12, 2, 0, 5, tzinfo=timezone.utc))
        self.assertEqual(a.source, "google")

    def test_entities_unescaped_in_title(self):
        a = parse_google_rss(GOOGLE_FIXTURE)[1]
        self.assertEqual(a.title, "BaaS & 리스 업계 동향")
        self.assertEqual(a.press, "한국경제")


class PressTest(unittest.TestCase):
    def test_mapping(self):
        self.assertEqual(press_from_url("https://biz.chosun.com/a"), "조선비즈")
        self.assertEqual(press_from_url("https://www.chosun.com/x"), "조선일보")
        self.assertEqual(press_from_url("https://m.hankyung.com/x"), "한국경제")
        self.assertEqual(press_from_url("https://n.news.naver.com/x"), "네이버뉴스")

    def test_unknown_domain_registered_part(self):
        self.assertEqual(press_from_url("https://news.example.co.kr/x"), "example.co.kr")
        self.assertEqual(press_from_url("https://www.example.com/x"), "example.com")


if __name__ == "__main__":
    unittest.main()
