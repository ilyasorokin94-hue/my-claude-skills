"""Листы базы по Google: ссылки ведут на файлы, карточки и скрипты существуют."""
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
        # команда в листе должна существовать здесь, в общих скриптах или в скилле google-search-console
        est = {p.name for papka in (KOREN / "scripts", KOREN.parent / "scripts") for p in papka.glob("*.py")} | {"gsc.py"}
        net = {"%s: %s" % (p.relative_to(KOREN), s) for p in LISTY for s in re.findall(r"\b[a-z_]+\.py\b", tekst(p)) if s not in est}
        self.assertEqual(net, set())

    def test_bez_dlinnyh_tire(self):
        self.assertEqual([str(p.relative_to(KOREN)) for p in LISTY if "\u2014" in tekst(p)], [])


if __name__ == "__main__":
    unittest.main()
