"""Тесты lib/zamer.py без сети: python -m unittest discover -s scripts/tests"""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib import zamer  # noqa: E402


def okno(kliki_do=None, kliki_posle=None, pokazy_do=None, pokazy_posle=None):
    do, posle = {}, {}
    if kliki_do is not None:
        do["kliki"], posle["kliki"] = kliki_do, kliki_posle
    if pokazy_do is not None:
        do["pokazy"], posle["pokazy"] = pokazy_do, pokazy_posle
    return {"do": do, "posle": posle}


class Shum(unittest.TestCase):
    def test_vnutri_koridora(self):
        r = zamer.shum(25, 35)
        self.assertEqual(r["kod"], "shum")
        self.assertEqual(r["koridor"], 15.5)
        self.assertEqual(r["z"], 1.29)

    def test_za_koridorom(self):
        self.assertEqual(zamer.shum(100, 140)["kod"], "rost")
        self.assertEqual(zamer.shum(140, 100)["kod"], "padenie")

    def test_granica_z_2(self):
        self.assertEqual(zamer.shum(32, 50)["kod"], "shum")   # z = 1,99
        self.assertEqual(zamer.shum(32, 52)["kod"], "rost")   # z = 2,18

    def test_koridor_dvuh_periodov_shire_odnogo(self):
        # Правило 1.x «±2√N» для 100 кликов давало 20; для двух периодов по 100 коридор 2√200.
        self.assertAlmostEqual(zamer.shum(100, 100)["koridor"], 28.3)
        self.assertEqual(zamer.shum(100, 125)["kod"], "shum")  # сдвиг +25 больше 20, но шум

    def test_malo_i_neizvestno(self):
        self.assertEqual(zamer.shum(3, 5)["kod"], "ne_izmerimo")
        r = zamer.shum(None, 5)
        self.assertEqual(r["kod"], "net_dannyh")
        self.assertIsNone(r["delta"])  # неизвестно не ноль
        with self.assertRaises(ValueError):
            zamer.shum(-1, 5)


class RaznostRaznostey(unittest.TestCase):
    def test_did_rost(self):
        r = zamer.did(60, 95, 300, 310)
        self.assertEqual(r["kod"], "rost")
        self.assertAlmostEqual(r["did"], 95 / 60 - 310 / 300, places=3)
        self.assertEqual(r["ozhidanie"], 62.0)

    def test_did_kontrol_ros_tak_zhe(self):
        self.assertEqual(zamer.did(60, 90, 300, 450)["kod"], "shum")

    def test_did_nol_v_baze(self):
        self.assertEqual(zamer.did(0, 10, 300, 310)["kod"], "ne_izmerimo")
        self.assertEqual(zamer.did(None, 10, 300, 310)["kod"], "net_dannyh")

    def test_sud_malo_kontrolnyh(self):
        r = zamer.sud_paketa(okno(60, 95), okno(300, 310), kontrol_stranic=2)
        self.assertEqual(r["kod"], "malo_dannyh")
        self.assertIn("не измеримо", r["itog_zhurnala"])

    def test_sud_malo_klikov_sudim_po_pokazam(self):
        r = zamer.sud_paketa(okno(20, 30, 900, 1300), okno(50, 52, 3000, 3100), kontrol_stranic=3)
        self.assertEqual(r["metrika"], "pokazy")
        self.assertEqual(r["kod"], "rost")

    def test_sud_malo_dannyh(self):
        r = zamer.sud_paketa(okno(20, 30, 300, 400), okno(50, 52, 3000, 3100), kontrol_stranic=4)
        self.assertEqual(r["kod"], "malo_dannyh")

    def test_sud_sobytie_i_placebo(self):
        r = zamer.sud_paketa(okno(60, 95), okno(300, 310), 4, sobytiya=["апдейт 2026-12-10"])
        self.assertEqual(r["kod"], "ne_izmerimo")
        placebo = {"paket": okno(40, 70), "kontrol": okno(300, 300)}
        r = zamer.sud_paketa(okno(60, 95), okno(300, 310), 4, placebo=placebo)
        self.assertEqual(r["kod"], "ne_izmerimo")
        self.assertIn("плацебо", r["prichina"])
        placebo = {"paket": okno(58, 60), "kontrol": okno(290, 300)}
        r = zamer.sud_paketa(okno(60, 95), okno(300, 310), 4, placebo=placebo)
        self.assertEqual(r["kod"], "rost")

    def test_sud_shum_paketa(self):
        r = zamer.sud_paketa(okno(100, 125), okno(300, 280), 4)
        self.assertEqual(r["kod"], "shum")

    def test_slovo_pomoglo_trebuet_sta_perehodov_v_okne(self):
        r = zamer.sud_paketa(okno(40, 75), okno(300, 310), 4)
        self.assertEqual(r["kod"], "rost")
        malo = [z for z in r["zamechaniya"] if "для слова «помогло» мало людей" in z]
        self.assertEqual(len(malo), 1, r["zamechaniya"])
        self.assertIn("сейчас 40 и 75", malo[0])
        r = zamer.sud_paketa(okno(20, 30, 900, 1300), okno(50, 52, 3000, 3100), 3)
        self.assertTrue(any("сейчас 20 и 30" in z for z in r["zamechaniya"]), r["zamechaniya"])
        r = zamer.sud_paketa(okno(100, 150), okno(300, 310), 4)
        self.assertEqual(r["kod"], "rost")
        self.assertFalse(any("помогло" in z for z in r["zamechaniya"]), r["zamechaniya"])

    def test_sud_poziciya_tolko_spravka(self):
        p = okno(60, 95)
        k = okno(300, 310)
        p["do"]["poziciya"], p["posle"]["poziciya"] = 12.0, 8.0
        k["do"]["poziciya"], k["posle"]["poziciya"] = 10.0, 10.0
        r = zamer.sud_paketa(p, k, 4)
        self.assertEqual(r["poziciya_did"], -4.0)


class OknaISroki(unittest.TestCase):
    def test_okna_ravnye_s_dnyami_nedeli(self):
        o = zamer.okna(date(2026, 12, 5), 28, vylozheno=date(2026, 12, 1))
        self.assertEqual(o["posle"], (date(2026, 12, 5), date(2027, 1, 1)))
        self.assertEqual(o["do"], (date(2026, 11, 3), date(2026, 11, 30)))

        def dni_nedeli(s, po):
            return sorted((s + timedelta(days=i)).weekday() for i in range((po - s).days + 1))
        self.assertEqual(dni_nedeli(*o["do"]), dni_nedeli(*o["posle"]))
        with self.assertRaises(ValueError):
            zamer.okna(date(2026, 12, 5), 30)

    def test_placebo(self):
        o = zamer.okna(date(2026, 12, 5), 28, vylozheno=date(2026, 12, 1))
        p = zamer.okno_placebo(o)
        self.assertEqual(p["posle"], o["do"])
        self.assertEqual(p["do"], (date(2026, 10, 6), date(2026, 11, 2)))

    def test_sroki_po_tipu(self):
        self.assertEqual(zamer.sroki_po_tipu("ссылки")[0], (14, 28, 56, 90))
        self.assertEqual(zamer.sroki_po_tipu("перелинковка из статей")[0], (14, 28, 56, 90))
        self.assertEqual(zamer.sroki_po_tipu("метаданные: title")[0], (14, 28))
        self.assertEqual(zamer.sroki_po_tipu("контент")[0], (14, 28, 56))
        self.assertEqual(zamer.sroki_po_tipu("")[0], (14, 28, 56))
        self.assertEqual(zamer.sroki_po_tipu("контент, D+28 и D+56")[0], (14, 28, 56))
        self.assertEqual(zamer.sroki_po_tipu("контент и ссылки")[0], (14, 28, 56, 90))
        self.assertEqual(zamer.sroki_po_tipu("статья"), ((28, 90, 180), "статья"))
        self.assertEqual(zamer.sroki_po_tipu("Статья (D+28, D+90)")[0], (28, 90))
        self.assertEqual(zamer.sroki_po_tipu("ссылки из статьи")[0], (14, 28, 56, 90))
        self.assertEqual(sorted(zamer.sroki(date(2026, 1, 1), "статья").values())[-1], date(2026, 6, 30))

    def test_sroki_ot_robota(self):
        r = date(2026, 12, 5)
        d = zamer.sroki(r, "ссылки")
        self.assertEqual(d[14], date(2026, 12, 19))
        self.assertEqual(d[90], r + timedelta(days=90))
        self.assertEqual(zamer.sroki(None), {})  # без робота сроков нет

    def test_otkryta_s(self):
        v = date(2026, 12, 1)
        self.assertEqual(zamer.otkryta_s(v, {"Яндекс": date(2026, 12, 4)})["data"], date(2027, 1, 1))
        self.assertEqual(zamer.otkryta_s(v, {"Яндекс": date(2026, 12, 4), "Google": None})["data"], date(2027, 1, 12))
        pozdno = zamer.otkryta_s(v, {"Яндекс": date(2026, 12, 30)})
        self.assertEqual(pozdno["data"], date(2027, 1, 12))
        self.assertTrue(pozdno["do_suda"])

    def test_brend(self):
        self.assertTrue(zamer.brend("Клиника Ёлка цены", ["елка", "elka"]))
        self.assertFalse(zamer.brend("имплантация зубов", r"елк|elka"))


class Komandy(unittest.TestCase):
    def zapusk(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            kod = zamer.main(list(argv))
        return kod, buf.getvalue()

    def test_shum_json(self):
        kod, vyvod = self.zapusk("shum", "25", "35", "--json")
        self.assertEqual(kod, 0)
        self.assertEqual(json.loads(vyvod)["vyvod"], "не отличить от шума")

    def test_sud_i_sroki(self):
        kod, vyvod = self.zapusk("sud", "--paket-kliki", "60", "95", "--kontrol-kliki", "300", "310",
                                 "--kontrol-stranic", "4")
        self.assertIn("Итог: рост", vyvod)
        kod, vyvod = self.zapusk("sroki", "--robot", "2026-12-05", "--tip", "ссылки", "--json")
        self.assertEqual(json.loads(vyvod)["sroki"]["D+90"], "2027-03-05")


if __name__ == "__main__":
    unittest.main()
