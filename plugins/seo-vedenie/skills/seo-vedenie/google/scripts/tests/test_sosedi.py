"""Соседний скилл находится и в установленной папке, и в репозитории."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import sosedi  # noqa: E402

GSC = "google-search-console"


def skill(put):
    (put / "scripts").mkdir(parents=True)
    (put / "SKILL.md").write_text("---\nname: %s\n---\n" % GSC, encoding="utf-8")
    (put / "scripts" / "sobytiya.py").write_text("SPISOK = 'est'\n", encoding="utf-8")


class Sosedi(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.k = Path(self.t.name)

    def test_ustanovlennye_ryadom(self):
        skill(self.k / "skills" / GSC)
        nash = self.k / "skills" / "seo-vedenie" / "google"
        self.assertEqual(sosedi.papka(GSC, nash), self.k / "skills" / GSC)
        self.assertEqual(sosedi.modul(GSC, "sobytiya", nash).SPISOK, "est")

    def test_v_repozitorii(self):
        skill(self.k / "plugins" / GSC / "skills" / GSC)
        nash = self.k / "plugins" / "seo-vedenie" / "skills" / "seo-vedenie" / "google"
        self.assertEqual(sosedi.papka(GSC, nash), self.k / "plugins" / GSC / "skills" / GSC)

    def test_net_soseda(self):
        nash = self.k / "a" / "b" / "c" / "seo-vedenie" / "google"
        self.assertIsNone(sosedi.papka(GSC, nash))
        self.assertIsNone(sosedi.modul(GSC, "sobytiya", nash))


if __name__ == "__main__":
    unittest.main()
