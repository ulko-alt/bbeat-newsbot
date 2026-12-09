import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from newsbot.run import main
from newsbot.sources import Article
from newsbot.state import KST, empty_state, write_state

ROOT = Path(__file__).resolve().parent.parent
KEYWORDS = (ROOT / "keywords.toml").read_text(encoding="utf-8")
NOW = datetime(2026, 12, 2, 8, 31, tzinfo=KST)
ENV = {"SLACK_WEBHOOK_URL": "https://hooks.example.invalid/x"}

# (그룹, 검색어) -> 기사 목록. 제목끼리는 서로 다른 사건으로 갈라지게 골랐다.
CORE_Q = "배터리 구독"
MARKET_Q = "전기차 배터리"


def art(title, press, minutes_ago, url):
    return Article(
        title=title,
        description="",
        url=url,
        press=press,
        published=NOW - timedelta(minutes=minutes_ago),
        source="naver",
    )


DATA = {
    ("core", CORE_Q): [
        art("현대캐피탈, 배터리 구독 상품 출시", "머니투데이", 10, "https://a.example/1"),
        art("카카오모빌리티 배터리 구독 시장 진출", "전자신문", 20, "https://b.example/2"),
        art("SK온 배터리 구독 파일럿 시작", "한국경제", 5, "https://c.example/3"),
    ],
    ("market", MARKET_Q): [
        art("중고 전기차 배터리 잔존가치 평가 기준 공개", "이데일리", 30, "https://d.example/4"),
        art("전기차 배터리 SOH 측정 장비 도입", "전기신문", 40, "https://e.example/5"),
    ],
}


def fetch(group, query):
    return list(DATA.get((group.id, query), []))


class Recorder:
    def __init__(self):
        self.sent = []

    def __call__(self, text, unfurl):
        self.sent.append((text, unfurl))


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.state_path = base / "seen.json"
        self.cfg_path = base / "keywords.toml"
        # 즉시 발송 한도를 2로 낮춘 설정 파일을 쓴다
        self.cfg_path.write_text(
            KEYWORDS.replace("instant_max_per_run = 8", "instant_max_per_run = 2"),
            encoding="utf-8",
        )

    def tearDown(self):
        self._tmp.cleanup()

    def _state_with_digest_sent(self, keys):
        state = empty_state()
        state["digest_sent"] = list(keys)
        write_state(self.state_path, state)

    def _run(self, mode, now, send):
        argv = ["--mode", mode, "--state", str(self.state_path), "--config", str(self.cfg_path)]
        return main(argv, env=ENV, fetch=fetch, send=send, now=now)

    def _load(self):
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def test_normal_cap_queue_digest_and_idempotence(self):
        # 08:30 슬롯은 이미 보낸 것으로 둔다 -> 첫 실행은 묶음 발송 없이 즉시 발송만
        self._state_with_digest_sent(["2026-12-02T08:30"])
        rec = Recorder()

        # 실행 A: 즉시 3건 중 2건 발송, 1건은 대기열, 시장·중고 2건은 대기열
        self.assertEqual(self._run("normal", NOW, rec), 0)
        instants = [t for t, u in rec.sent if u]
        digests = [t for t, u in rec.sent if not u]
        self.assertEqual(len(instants), 2)
        self.assertEqual(digests, [])
        self.assertTrue(all(u for _, u in rec.sent if u))
        statuses = sorted(s["status"] for s in self._load()["stories"])
        self.assertEqual(statuses, ["posted", "posted", "queued", "queued", "queued"])
        self.assertIsNotNone(self._load()["saved_at"])

        # 실행 B: 같은 기사, 같은 시각 근처 -> 아무것도 보내지 않음
        rec2 = Recorder()
        self.assertEqual(self._run("normal", NOW + timedelta(minutes=10), rec2), 0)
        self.assertEqual(rec2.sent, [])

        # 실행 C: 17:30 슬롯이 도래 -> 묶음 한 건, 대기열 비움
        evening = datetime(2026, 12, 2, 17, 31, tzinfo=KST)
        rec3 = Recorder()
        self.assertEqual(self._run("normal", evening, rec3), 0)
        self.assertEqual(len(rec3.sent), 1)
        text, unfurl = rec3.sent[0]
        self.assertFalse(unfurl)
        self.assertIn("*12월 2일 오후 뉴스 · 3건*", text)
        self.assertIn("*사업 직결* 1", text)
        self.assertIn("*시장·중고* 2", text)
        state = self._load()
        self.assertEqual(sorted({s["status"] for s in state["stories"]}), ["digested", "posted"])
        self.assertIn("2026-12-02T17:30", state["digest_sent"])

        # 실행 D: 다시 돌려도 묶음은 한 번만
        rec4 = Recorder()
        self.assertEqual(self._run("normal", evening + timedelta(minutes=30), rec4), 0)
        self.assertEqual(rec4.sent, [])

    def test_dry_run_leaves_state_byte_identical_and_never_posts(self):
        self._state_with_digest_sent([])
        before = self.state_path.read_bytes()
        rec = Recorder()
        with patch("newsbot.state.write_state", wraps=write_state) as write:
            self.assertEqual(self._run("dry-run", NOW, rec), 0)
        write.assert_not_called()
        self.assertEqual(rec.sent, [])
        self.assertEqual(self.state_path.read_bytes(), before)

    def test_dry_run_does_not_create_missing_state_or_send(self):
        rec = Recorder()
        self.assertEqual(self._run("dry-run", NOW, rec), 0)
        self.assertEqual(rec.sent, [])
        self.assertFalse(self.state_path.exists())

    def test_seed_then_normal_posts_nothing(self):
        # 상태 파일이 없는 상태에서 시드
        self.assertFalse(self.state_path.exists())

    def test_test_mode_without_articles_still_checks_connection(self):
        rec = Recorder()
        argv = ["--mode", "test", "--state", str(self.state_path), "--config", str(self.cfg_path)]
        self.assertEqual(main(argv, env=ENV, fetch=lambda g, q: [], send=rec, now=NOW), 0)
        self.assertEqual(len(rec.sent), 1)
        self.assertTrue(rec.sent[0][0].startswith("[시험] #news 연결 확인"))
        self.assertFalse(self.state_path.exists())
        rec = Recorder()
        self.assertEqual(self._run("seed", NOW, rec), 0)
        self.assertEqual(rec.sent, [])
        self.assertTrue(all(s["status"] == "seeded" for s in self._load()["stories"]))
        self.assertIn("2026-12-02T08:30", self._load()["digest_sent"])

        rec2 = Recorder()
        self.assertEqual(self._run("normal", NOW, rec2), 0)
        self.assertEqual(rec2.sent, [])

    def test_sending_modes_without_webhook_stop_without_posting(self):
        for mode in ("normal", "test"):
            with self.subTest(mode=mode), patch("newsbot.run.post_webhook") as post:
                argv = ["--mode", mode, "--state", str(self.state_path), "--config", str(self.cfg_path)]
                result = main(argv, env={}, fetch=fetch, send=None, now=NOW)
                post.assert_not_called()
                self.assertEqual(result, 1)
                self.assertFalse(self.state_path.exists())

    def test_test_mode_sends_two_prefixed_messages_and_no_state(self):
        rec = Recorder()
        self.assertEqual(self._run("test", NOW, rec), 0)
        self.assertEqual(len(rec.sent), 2)
        (instant, unfurl1), (digest, unfurl2) = rec.sent
        self.assertTrue(instant.startswith("[시험] *[사업 직결]*"))
        self.assertTrue(unfurl1)
        self.assertTrue(digest.startswith("[시험] *"))
        self.assertFalse(unfurl2)
        self.assertFalse(self.state_path.exists())


class GroupUpgradeTest(unittest.TestCase):
    """묶음 그룹으로 먼저 잡힌 소식에 즉시 그룹 기사가 붙으면 즉시 게시로 올라간다."""

    EARLY = Article(
        title="전기차 핵심부품 생산세액공제…배터리 업계 우대",
        description="",
        url="https://m.example/early",
        press="이데일리",
        published=NOW - timedelta(minutes=50),
        source="naver",
    )
    LATE = Article(
        title="전기차 핵심부품 생산세액공제…배터리 리스제 도입",
        description="",
        url="https://c.example/late",
        press="한겨레",
        published=NOW - timedelta(minutes=5),
        source="naver",
    )

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.state_path = Path(self._tmp.name) / "seen.json"
        state = empty_state()
        # 이번 시각의 정기 발송은 이미 보낸 것으로 둔다 (즉시 게시만 본다)
        state["digest_sent"] = ["2026-12-02T08:30"]
        write_state(self.state_path, state)

    def tearDown(self):
        self._tmp.cleanup()

    def _main(self, data, now, rec):
        return main(
            ["--mode", "normal", "--state", str(self.state_path), "--config", str(ROOT / "keywords.toml")],
            env=ENV,
            fetch=lambda g, q: list(data.get((g.id, q), [])),
            send=rec,
            now=now,
        )

    def test_same_run_upgrade_posts_instantly_with_core_headline(self):
        data = {("market", "전기차 배터리"): [self.EARLY], ("core", "배터리 리스"): [self.LATE]}
        rec = Recorder()
        self.assertEqual(self._main(data, NOW, rec), 0)
        self.assertEqual(len(rec.sent), 1, rec.sent)
        text, unfurl = rec.sent[0]
        self.assertTrue(unfurl)
        self.assertIn("*[사업 직결]*", text)
        self.assertIn("배터리 리스제 도입", text)
        self.assertIn("같은 소식 2곳", text)
        self.assertIn("한겨레 · 08:26", text)  # 시각도 바뀐 대표 기사의 것
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual([s["status"] for s in state["stories"]], ["posted"])
        self.assertEqual(state["stories"][0]["group"], "core")

    def test_queued_story_from_earlier_run_is_upgraded_and_posted(self):
        rec = Recorder()
        self._main({("market", "전기차 배터리"): [self.EARLY]}, NOW, rec)
        self.assertEqual(rec.sent, [])  # 묶음 대기열로만 간다
        later = NOW + timedelta(minutes=30)
        late = Article(**{**self.LATE.__dict__, "published": later - timedelta(minutes=2)})
        rec2 = Recorder()
        self._main({("core", "배터리 리스"): [late]}, later, rec2)
        self.assertEqual(len(rec2.sent), 1, rec2.sent)
        self.assertIn("*[사업 직결]*", rec2.sent[0][0])


class InstantGroupOrderTest(unittest.TestCase):
    """즉시 그룹끼리는 표시를 바꾸지 않고, 경쟁사 소식은 한도 안에서 먼저 나간다."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.state_path = base / "seen.json"
        self.cfg_path = base / "keywords.toml"
        self.cfg_path.write_text(
            KEYWORDS.replace("instant_max_per_run = 8", "instant_max_per_run = 1"), encoding="utf-8"
        )
        state = empty_state()
        state["digest_sent"] = ["2026-12-02T08:30"]
        write_state(self.state_path, state)

    def tearDown(self):
        self._tmp.cleanup()

    def _main(self, data, rec):
        return main(
            ["--mode", "normal", "--state", str(self.state_path), "--config", str(self.cfg_path)],
            env=ENV,
            fetch=lambda g, q: list(data.get((g.id, q), [])),
            send=rec,
            now=NOW,
        )

    def test_competitor_mention_does_not_relabel_core_story(self):
        core = art("전기차 핵심부품 생산세액공제…배터리 리스제 도입", "한겨레", 30, "https://c.example/1")
        comp = art("전기차 핵심부품 생산세액공제…배터리 리스제 도입에 현대차 숨통", "리드경제", 5, "https://h.example/2")
        rec = Recorder()
        self._main({("core", "배터리 리스"): [core], ("competitor", "현대차 배터리 리스"): [comp]}, rec)
        self.assertEqual(len(rec.sent), 1, rec.sent)
        self.assertIn("*[사업 직결]*", rec.sent[0][0])
        self.assertIn("같은 소식 2곳", rec.sent[0][0])

    def test_competitor_story_goes_first_under_cap(self):
        big = [
            art("정부 배터리 리스제 도입 발표", p, i, f"https://c.example/{i}")
            for i, p in enumerate(["한겨레", "KBS", "뉴시스"], start=1)
        ]
        comp = art("SK온 배터리 진단 스타트업 배터와이에 투자", "전자신문", 40, "https://e.example/9")
        rec = Recorder()
        self._main({("core", "배터리 리스"): big, ("competitor", "배터와이"): [comp]}, rec)
        self.assertEqual(len(rec.sent), 1, rec.sent)
        self.assertIn("*[경쟁사]*", rec.sent[0][0])


class RealFetcherGuardTest(unittest.TestCase):
    """26-12-08 수집 단계에서 10분 제한에 걸려 취소된 실행 대비."""

    def _fetcher(self, clock):
        from newsbot.config import load_config
        from newsbot.run import RealFetcher
        from newsbot.sources import NaverKeys

        cfg = load_config(ROOT / "keywords.toml")
        return RealFetcher(cfg.settings, NaverKeys("id", "secret"), clock=clock), cfg

    def test_budget_stops_fetching(self):
        from unittest import mock

        now = [0.0]
        fetcher, cfg = self._fetcher(lambda: now[0])
        group = cfg.groups[0]
        with mock.patch("newsbot.run.fetch_naver", return_value=[]) as naver, \
                mock.patch("newsbot.run.fetch_google", return_value=[]) as google, \
                mock.patch("newsbot.run.time.sleep"):
            fetcher(group, "q1")
            now[0] = 10_000.0  # 한도를 넘김
            self.assertEqual(fetcher(group, "q2"), [])
            self.assertEqual(naver.call_count, 1)
            self.assertEqual(google.call_count, 1)

    def test_naver_disabled_after_consecutive_failures(self):
        from unittest import mock

        from newsbot.sources import SourceError

        fetcher, cfg = self._fetcher(lambda: 0.0)
        group = cfg.groups[0]
        with mock.patch("newsbot.run.fetch_naver", side_effect=SourceError("timeout")) as naver, \
                mock.patch("newsbot.run.fetch_google", return_value=[]), \
                mock.patch("newsbot.run.time.sleep"):
            for q in ["a", "b", "c", "d", "e"]:
                fetcher(group, q)
            self.assertEqual(naver.call_count, 3)

if __name__ == "__main__":
    unittest.main()
