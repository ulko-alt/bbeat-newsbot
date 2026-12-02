import io
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone

from newsbot.config import Group
from newsbot.slack import SlackError, escape, format_digest, format_instant, post_webhook

KST = timezone(timedelta(hours=9))


class FakeResp:
    def __init__(self, status=200):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class EscapeTest(unittest.TestCase):
    def test_escape_and_url_replacements(self):
        self.assertEqual(escape("A & B <x> >y"), "A &amp; B &lt;x&gt; &gt;y")
        story = {
            "title": "A & B <속보>",
            "url": "https://ex.com/a|b>c",
            "press": "한겨레",
            "published": "2026-12-01T23:30:00+00:00",
            "outlets": ["한겨레", "KBS", "MBC"],
        }
        text = format_instant(story, "사업 직결")
        self.assertEqual(
            text,
            "*[사업 직결]* <https://ex.com/a%7Cb%3Ec|A &amp; B &lt;속보&gt;>\n"
            "한겨레 · 08:30 · 같은 소식 3곳",
        )

    def test_instant_omits_count_when_single(self):
        story = {
            "title": "제목",
            "url": "https://ex.com/1",
            "press": "KBS",
            "published": "2026-12-01T23:05:00+00:00",
            "outlets": ["KBS"],
        }
        self.assertEqual(
            format_instant(story, "경쟁사"),
            "*[경쟁사]* <https://ex.com/1|제목>\nKBS · 08:05",
        )


class DigestTest(unittest.TestCase):
    def test_digest_exact_format(self):
        groups = [Group("market", "시장·중고", "digest", "title", ()), Group("policy", "규제·정책", "digest", "title", ())]
        stories = [
            {"group": "market", "title": "A", "url": "https://u/a", "press": "한국경제",
             "published": "2026-12-02T06:00:00+00:00", "outlets": ["한국경제", "매일경제", "이데일리"]},
            {"group": "policy", "title": "B", "url": "https://u/b", "press": "KBS",
             "published": "2026-12-02T05:00:00+00:00", "outlets": ["KBS"]},
        ]
        slot = datetime(2026, 12, 2, 17, 30, tzinfo=KST)
        text = format_digest(stories, groups, slot, 25)
        self.assertEqual(
            text,
            "*12월 2일 오후 뉴스 · 2건*\n\n"
            "*시장·중고* 1\n"
            "• <https://u/a|A> — 한국경제 · 외 2곳\n\n"
            "*규제·정책* 1\n"
            "• <https://u/b|B> — KBS",
        )

    def test_digest_truncates_and_reports_rest(self):
        groups = [Group("market", "시장·중고", "digest", "title", ())]
        stories = [
            {"group": "market", "title": f"t{i}", "url": f"https://u/{i}", "press": "KBS",
             "published": f"2026-12-02T0{i % 9}:00:00+00:00", "outlets": ["KBS"]}
            for i in range(5)
        ]
        slot = datetime(2026, 12, 2, 8, 30, tzinfo=KST)
        text = format_digest(stories, groups, slot, 3)
        self.assertIn("*12월 2일 오전 뉴스 · 5건*", text)
        self.assertTrue(text.endswith("외 2건은 줄였습니다"))
        self.assertEqual(text.count("• "), 3)


class WebhookTest(unittest.TestCase):
    URL = "https://hooks.slack.com/services/T000/B000/SECRETVALUE"

    def test_retries_on_429_then_succeeds(self):
        calls = []
        sleeps = []

        def opener(req, timeout):
            calls.append(req)
            if len(calls) == 1:
                raise urllib.error.HTTPError(self.URL, 429, "Too Many", None, io.BytesIO(b""))
            return FakeResp(200)

        post_webhook("hi", True, self.URL, opener=opener, sleep=sleeps.append)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(sleeps), 1)

    def test_error_message_does_not_leak_url(self):
        def opener(req, timeout):
            raise urllib.error.HTTPError(self.URL, 400, "Bad", None, io.BytesIO(b""))

        with self.assertRaises(SlackError) as cm:
            post_webhook("hi", False, self.URL, opener=opener, sleep=lambda s: None)
        self.assertNotIn("hooks.slack.com", str(cm.exception))
        self.assertNotIn("SECRETVALUE", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
