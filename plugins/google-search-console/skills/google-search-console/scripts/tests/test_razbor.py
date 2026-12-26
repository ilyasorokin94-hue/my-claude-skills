"""Проверка арифметики: сдвиг кликов, форма кривой, страницы внутри ответов. Без сети."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import razbor  # noqa: E402


def cifry(kliki, pokazy, ai_kliki=0, ai_pokazy=0):
    return {"vsego": (kliki, pokazy), "ai": (ai_kliki, ai_pokazy)}


class SdvigTests(unittest.TestCase):
    def test_stroki_vsegda_skladyvayutsya(self):
        sluchay = random.Random(7)
        for _ in range(3000):
            para = []
            for _ in range(2):
                pokazy = sluchay.choice([0, 5, 300, 20000]) + sluchay.randrange(1000)
                ai = sluchay.randrange(pokazy + 1)
                kliki = sluchay.randrange(min(pokazy, 900) + 1)
                para.append(cifry(kliki, pokazy, sluchay.randrange(min(kliki, ai) + 1), ai))
            rez = razbor.razlozhit(*para)
            self.assertEqual(sum(rez["stroki"].values()), rez["sdvig"], para)

    def test_pokazy_pereehali_v_otvety(self):
        # Показов столько же, половина ушла внутрь ответов, где кликают в десять раз реже.
        rez = razbor.razlozhit(cifry(500, 10000), cifry(275, 10000, 25, 5000))
        self.assertEqual(rez["kod"], "v_osnovnom_ai")
        self.assertEqual(rez["stroki"]["dolya_ai"], -225)
        self.assertEqual(rez["proverit"], ["dolya_ai"])

    def test_upal_spros_a_ne_otvety(self):
        rez = razbor.razlozhit(cifry(500, 10000, 20, 2000), cifry(250, 5000, 10, 1000))
        self.assertEqual(rez["kod"], "ne_ai")
        self.assertEqual(rez["stroki"]["pokazy"], -250)
        self.assertEqual(rez["proverit"], ["pokazy"])

    def test_shum_ne_obyasnyaem(self):
        rez = razbor.razlozhit(cifry(100, 5000), cifry(112, 5200))
        self.assertEqual((rez["kod"], rez["proverit"]), ("shum", []))

    def test_dve_sily_gasyat_drug_druga(self):
        rez = razbor.razlozhit(cifry(400, 10000), cifry(402, 20000))
        self.assertEqual(rez["kod"], "gasyat")
        self.assertIn("чаще", rez["vyvod"])
        self.assertIn("реже", rez["vyvod"])

    def test_malo_i_pusto(self):
        self.assertEqual(razbor.razlozhit(cifry(0, 0), cifry(0, 0))["kod"], "bez_izmeneniy")
        self.assertEqual(razbor.razlozhit(cifry(2, 100), cifry(40, 900))["kod"], "malo")
        self.assertEqual(razbor.razlozhit(cifry(90, 3000), cifry(0, 0))["kod"], "net_pokazov")

    def test_net_dannyh_ob_otvetah_govorim_pryamo(self):
        rez = razbor.razlozhit(cifry(500, 10000, 7, 70), cifry(200, 10000, 9, 90), ai_izvestno=False)
        self.assertIn("18.05.2026", rez["vyvod"])
        self.assertNotIn("вне ответов", rez["vyvod"])
        self.assertEqual(rez["stroki"]["dolya_ai"], 0)

    def test_shum_koridor(self):
        self.assertTrue(razbor.shum(100, 110)["eto_shum"])
        self.assertFalse(razbor.shum(100, 140)["eto_shum"])
        self.assertEqual(razbor.shum(50, 50)["koridor"], 20)


class StranicyTests(unittest.TestCase):
    def test_verdikty(self):
        for vsego, ai, kod in (((50, 1000), (0, 0), "net"), ((50, 1000), (1, 150), "malo"),
                               ((90, 3000), (0, 1000), "bez_klikov"), ((95, 3000), (5, 1000), "huzhe"),
                               ((120, 3000), (60, 1000), "luchshe"), ((90, 3000), (30, 1000), "rovno"),
                               ((2, 3000), (0, 1000), "ne_klikayut")):
            self.assertEqual(razbor.sud_stranicy(vsego, ai), kod, (vsego, ai))
            self.assertIn(kod, razbor.STRANICA)

    def test_skrytye_zaprosy(self):
        rez = razbor.skrytye({"/a": (10, 200), "/b": (4, 50)}, {"/a": (4, 150), "/b": (6, 70)})
        self.assertEqual(rez["/a"], {"kliki": 6, "pokazy": 50, "dolya_klikov": 60.0, "dolya_pokazov": 25.0})
        self.assertEqual(rez["/b"]["kliki"], 0)


class FormaTests(unittest.TestCase):
    def test_stupen(self):
        rez = razbor.forma([200, 195, 206, 199, 203, 198, 201, 197, 101, 99, 104, 97, 100, 102, 98, 103])
        self.assertEqual((rez["vid"], rez["mesto"], rez["kuda"], rez["procent"]), ("stupen", 8, "вниз", -50))

    def test_pologiy_hod(self):
        rez = razbor.forma([400 - 20 * n for n in range(16)])
        self.assertEqual((rez["vid"], rez["kuda"]), ("polog", "вниз"))

    def test_proval(self):
        rez = razbor.forma([200, 204, 197, 201, 199, 203, 60, 198, 202, 200, 196, 205])
        self.assertEqual((rez["vid"], rez["nedeli"]), ("proval", [6]))

    def test_rovno_i_malo(self):
        self.assertEqual(razbor.forma([50, 54, 47, 51, 49, 55, 46, 52, 50, 48])["vid"], "rovno")
        self.assertEqual(razbor.forma([10, 90, 10])["vid"], "malo")
        self.assertEqual(razbor.forma([0] * 12)["vid"], "malo")

    def test_u_kazhdogo_vida_est_tekst(self):
        self.assertEqual(set(razbor.FORMA), {"malo", "rovno", "stupen", "polog", "proval", "neyasno"})

    def test_chto_dvinulos(self):
        for do, posle, kod in (((50, 1000, 5.0), (20, 800, 9.0), "mesto_nizhe"),
                               ((50, 1000, 9.0), (90, 1200, 5.0), "mesto_vyshe"),
                               ((50, 1000, 5.0), (30, 1000, 5.2), "vydacha"),
                               ((50, 1000, 5.0), (25, 500, 5.1), "pokazy_nizhe"),
                               ((50, 1000, 5.0), (51, 1010, 5.1), "neyasno"),
                               ((50, 1000, 5.0), (0, 0, 0.0), "neyasno")):
            self.assertEqual(razbor.chto_dvinulos(do, posle), kod, (do, posle))
            self.assertIn(kod, razbor.PERELOM)


if __name__ == "__main__":
    unittest.main()
