import unittest
from pathlib import Path

from newsbot.config import ConfigError, load_config

ROOT = Path(__file__).resolve().parent.parent


class ConfigTest(unittest.TestCase):
    def test_real_keywords_file(self):
        cfg = load_config(ROOT / "keywords.toml")
        self.assertEqual(cfg.settings.digest_times, ("08:30", "17:30"))
        self.assertEqual(cfg.settings.instant_max_per_run, 8)
        self.assertEqual([g.id for g in cfg.groups], ["competitor", "core", "market", "policy", "safety"])
        self.assertEqual(cfg.groups[0].mode, "instant")
        self.assertEqual(cfg.groups[2].mode, "digest")
        self.assertEqual(cfg.groups[1].require_any["BaaS"], ("배터리",))
        self.assertEqual(cfg.groups[0].require_any["피트인"], ("전기차", "배터리", "충전", "중고차"))

    def test_bad_mode_rejected(self):
        import tempfile

        text = (ROOT / "keywords.toml").read_text(encoding="utf-8").replace('mode = "digest"', 'mode = "weekly"', 1)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "k.toml"
            p.write_text(text, encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(p)


if __name__ == "__main__":
    unittest.main()
