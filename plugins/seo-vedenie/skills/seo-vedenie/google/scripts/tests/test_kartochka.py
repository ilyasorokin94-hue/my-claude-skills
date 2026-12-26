"""База знаний цела, а инструмент карточек раскрывает каждый источник."""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kartochka as k  # noqa: E402


def pusk(*argumenty):
    stroki = []
    return k.main(list(argumenty), vyvod=stroki.append), "\n".join(stroki)


class Baza(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vse, cls.ist, cls.vid = k.karty(), k.istochniki(), k.video()

    def test_kartochki_polnye(self):
        self.assertGreater(len(self.vse), 170)
        for n, (_, telo) in self.vse.items():
            for pole in ("- Яндекс: ", "- Сила: ", "- Откуда: "):
                self.assertEqual(telo.count("\n" + pole), 1, "%s: поле «%s»" % (n, pole))
            self.assertRegex(telo, r"\n- (Проверка|В ТЗ|Делаем|Замер): ", n)
            self.assertLess(k.prioritet(telo), 5, n)

    def test_kazhdyy_istochnik_raskryvaetsya(self):
        for n, (_, telo) in self.vse.items():
            for kod in k.kody(telo):
                self.assertIn(kod, self.ist, n)
            for vid, _ in k.ssylki(telo):
                self.assertIn(vid, self.vid, n)
            self.assertNotIn("НЕТ ТАК", "\n".join(k.raskryt(telo)), n)

    def test_u_kartochki_est_otkuda(self):
        pusto = [n for n, (_, t) in self.vse.items() if not k.kody(t) and not k.ssylki(t) and "http" not in t]
        self.assertLess(len(pusto), 12, "карточки без единого источника: %s" % pusto)

    def test_ssylki_mezhdu_kartochkami(self):
        for f in sorted(k.BAZA.glob("*.md")):
            for n in set(re.findall(r"\bT[1-6]-\d\d\b", f.read_text(encoding="utf-8"))):
                self.assertIn(n, self.vse, f.name)

    def test_znaniya_shagov_est_v_baze(self):
        for e in json.loads(k.PUT.read_text(encoding="utf-8"))["etapy"]:
            for s in e["shagi"]:
                for n in s.get("znaniya") or []:
                    self.assertIn(n, self.vse, s["kod"])


class Zapros(unittest.TestCase):
    def test_kartochka_so_ssylkami(self):
        kod, t = pusk("T1-01")
        self.assertEqual(kod, 0)
        self.assertIn("https://youtu.be/QK5g-ZmSGTA?t=1686", t)
        self.assertNotIn("youtu.be", pusk("T1-01", "--korotko")[1])

    def test_nomer_kak_ugodno(self):
        self.assertEqual([k.nomer(x) for x in ("T4-06", "т4-6", "Т4-06", "4-6")], ["T4-06"] * 3 + [None])
        self.assertEqual([k.kod_zapisi(x) for x in ("01 24", "01 №24", "05 d2", "закон B1", "В1", "разбор 07")],
                         ["01 №24", "01 №24", "05 D2", "закон B1", "закон B1", "разбор 07"])

    def test_poisk(self):
        kod, t = pusk("--slovo", "цена врач")
        self.assertEqual(kod, 0)
        self.assertRegex(t, r"T\d-\d\d  приоритет 1  ")
        self.assertEqual(pusk("--slovo", "квантовый")[0], 2)

    def test_shag_i_spisok(self):
        kod, t = pusk("--shag", "5.4", "--korotko")
        self.assertEqual((kod, "### T2-16." in t), (0, True))
        self.assertEqual(pusk("--shag", "9.9")[0], 2)
        list_t6 = (Path(__file__).resolve().parents[2] / "baza-znaniy" / "t6-agent.md").read_text(encoding="utf-8")
        self.assertEqual(len(pusk("--spisok", "T6")[1].splitlines()),
                         len(re.findall(r"(?m)^### T6-", list_t6)))

    def test_net_v_baze(self):
        kod, t = pusk("T9-99", "01 999")
        self.assertEqual((kod, t.count("Нет в базе")), (2, 2))


if __name__ == "__main__":
    unittest.main()
