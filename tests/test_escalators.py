import unittest
from pathlib import Path

from escalators.build import page
from escalators.record import deployment

ROOT = Path(__file__).resolve().parents[1]


class EscalatorTests(unittest.TestCase):
    def test_page_is_current(self):
        self.assertEqual((ROOT / "escalators/index.html").read_text(encoding="utf-8"), page())

    def test_each_choice_changes_only_its_own_setting(self):
        names = ("check", "turns", "finish", "pause", "works")
        plain = deployment(dict.fromkeys(names, False), "new")["spec"]
        full = deployment(dict.fromkeys(names, True), "new")["spec"]
        self.assertEqual(plain["strategy"]["type"], "Recreate")
        self.assertEqual(full["strategy"]["rollingUpdate"], {"maxSurge": 1, "maxUnavailable": 0})
        for word in ("readinessProbe", "lifecycle"):
            self.assertNotIn(word, plain["template"]["spec"]["containers"][0])
            self.assertIn(word, full["template"]["spec"]["containers"][0])


if __name__ == "__main__":
    unittest.main()
