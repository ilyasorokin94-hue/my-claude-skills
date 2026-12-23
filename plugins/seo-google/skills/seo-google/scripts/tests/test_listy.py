"""Листы скилла: ссылки ведут на файлы, размеры и версии согласованы."""
import json
import re
import unittest
from pathlib import Path

KOREN = Path(__file__).resolve().parents[2]
LISTY = sorted(KOREN.rglob("*.md"))


def tekst(p):
    return p.read_text(encoding="utf-8")


class Listy(unittest.TestCase):
    def test_ssylki_vedut_na_fayly(self):
        bitye = []
        for p in LISTY:
            for a in re.findall(r"\]\(([^)\s]+)\)", tekst(p)):
                if not re.match(r"[a-z]+:|#", a) and not (p.parent / a.split("#")[0]).exists():
                    bitye.append("%s: %s" % (p.relative_to(KOREN), a))
        self.assertEqual(bitye, [])

    def test_kody_kartochek_est_v_baze(self):
        est = {k for p in (KOREN / "baza-znaniy").glob("t[1-6]-*.md") for k in re.findall(r"(?m)^#+ (T[1-6]-\d\d)\.", tekst(p))}
        self.assertGreater(len(est), 150)
        net = ["%s: %s" % (p.relative_to(KOREN), k) for p in LISTY for k in set(re.findall(r"\bT[1-6]-\d\d\b", tekst(p))) - est]
        self.assertEqual(net, [])

    def test_skripty_nazvany_verno(self):
        # команда в листе должна существовать здесь или в соседних скиллах
        sosedi = {"gsc.py", "proverka_tz.py", "proverka_teksta.py", "put_sayta.py", "storozh.py", "sverka_stranic.py",
                  "sroki_zamerov.py", "zamer_paketa.py", "lint_otcheta.py"}
        est = {p.name for p in (KOREN / "scripts").glob("*.py")} | sosedi
        net = {"%s: %s" % (p.relative_to(KOREN), s) for p in LISTY for s in re.findall(r"\b[a-z_]+\.py\b", tekst(p)) if s not in est}
        self.assertEqual(net, set())

    def test_bez_dlinnyh_tire(self):
        self.assertEqual([str(p.relative_to(KOREN)) for p in LISTY if "\u2014" in tekst(p)], [])


class Karta(unittest.TestCase):
    def setUp(self):
        self.t = tekst(KOREN / "SKILL.md")

    def test_razmer(self):
        self.assertLessEqual(len(self.t.encode("utf-8")), 20000)
        opisanie = re.search(r"(?s)^description: \|\n(.*?)^---", self.t, re.M).group(1)
        self.assertLessEqual(len(re.sub(r"\s+", " ", opisanie).strip()), 1024)

    def test_versiya_odna(self):
        v = re.search(r"(?m)^Версия (\d+\.\d+\.\d+)(-\S+)? \((\d\d\.\d\d\.\d{4})\)", self.t)
        self.assertIsNotNone(v)
        self.assertIn("## %s%s (%s" % (v.group(1), v.group(2) or "", v.group(3)), tekst(KOREN / "CHANGELOG.md"))
        plugin = KOREN.parents[1] / ".claude-plugin" / "plugin.json"
        if plugin.exists():  # у установленной копии его рядом нет
            self.assertEqual(json.loads(tekst(plugin))["version"].split("-")[0], v.group(1))


if __name__ == "__main__":
    unittest.main()
