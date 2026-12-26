"""Проверка журнала событий Google. Лента взята по образцу настоящей, сети нет."""
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sobytiya  # noqa: E402

D = date.fromisoformat
LENTA = [
    {"external_desc": "December 2026 core update", "service_name": "Ranking", "begin": "2026-11-24T10:00:00+00:00",
     "end": "2026-12-18T20:00:00+00:00", "updates": [
         {"when": "2026-12-18T20:00:00+00:00", "text": "The rollout was complete as of December 18, 2026."},
         {"when": "2026-12-02T17:00:00+00:00", "text": "Released the December 2026 core update. The rollout may take "
                                                       "up to 3 weeks."},
         {"when": "2026-11-24T10:00:00+00:00", "text": "Preannounced the December 2026 core update."}]},
    {"external_desc": "January 2027 core update", "service_name": "Ranking", "begin": "2026-12-16T10:00:00+00:00",
     "updates": [{"when": "2026-12-16T10:00:00+00:00", "text": "Preannounced the January 2027 core update."}]},
    {"external_desc": "February 2026 Discover update", "service_name": "Ranking", "begin": "2026-02-05T10:00:00+00:00",
     "end": "2026-02-27T10:00:00+00:00", "updates": [
         {"when": "2026-02-05T10:00:00+00:00", "text": "Released the February 2026 Discover update"}]},
    {"external_desc": "Some users see errors", "service_name": "Serving", "begin": "2026-02-25T10:00:00+00:00",
     "end": "2026-02-25T14:00:00+00:00", "updates": []},
]


class LentaTests(unittest.TestCase):
    def test_nachalo_po_vypusku_a_ne_po_anonsu(self):
        po_imeni = {s["tekst"]: s for s in sobytiya.iz_lenty(LENTA)}
        dekabr = po_imeni["базовое обновление, декабрь 2026"]
        self.assertEqual((dekabr["vid"], dekabr["s"], dekabr["po"]), ("obnovlenie", "2026-12-02", "2026-12-18"))
        yanvar = po_imeni["базовое обновление, январь 2027"]
        self.assertEqual((yanvar["vid"], yanvar["po"]), ("anons", None))
        self.assertEqual(po_imeni["обновление рекомендаций Discover, февраль 2026"]["kasaetsya"], ["discover"])
        self.assertEqual(po_imeni["сбой показа выдачи"]["vid"], "sboy")

    def test_bez_seti_rabotaet_po_spisku(self):
        def net(_):
            raise OSError("нет сети")
        sob, svezhest = sobytiya.vse(tempfile.mkdtemp(), net)
        self.assertGreater(len(sob), 10)
        self.assertIn("лента Google недоступна", svezhest)

    def test_kesh_na_sutki_i_bez_dvoynikov(self):
        kesh, vyzovy = tempfile.mkdtemp(), []

        def lenta(adres):
            vyzovy.append(adres)
            return LENTA
        for _ in range(2):
            sob, _ = sobytiya.vse(kesh, lenta)
        self.assertEqual(vyzovy, [sobytiya.LENTA])
        imena = [s["tekst"] for s in sob if s["vid"] == "obnovlenie"]
        self.assertEqual(len(imena), len(set(imena)))
        sobytiya.vse(kesh, lenta, teper=time.time() + 2 * sobytiya.SUTKI)
        self.assertEqual(len(vyzovy), 2)

    def test_staryy_spisok_prosit_sverit(self):
        _, svezhest = sobytiya.vse(tempfile.mkdtemp(), None, teper=time.mktime((2027, 6, 1, 12, 0, 0, 0, 0, 0)))
        self.assertIn("сверьте заново", svezhest)

    def test_spisok_zapolnen_verno(self):
        with open(sobytiya.SPISOK, encoding="utf-8") as fh:
            zhurnal = json.load(fh)
        for s in zhurnal["sobytiya"]:
            self.assertIn(s["vid"], sobytiya._PORYADOK, s)
            self.assertLessEqual(sobytiya.den(s["s"]), sobytiya.den(s["po"] or s["s"]), s)
            self.assertLessEqual(set(s.get("kasaetsya", [])), {"pokazy", "kliki", "ai", "brend", "ctr", "discover"}, s)


class PreduprezhdeniyaTests(unittest.TestCase):
    def setUp(self):
        self.sob, _ = sobytiya.vse(tempfile.mkdtemp())

    def spros(self, do, posle, nuzhno, strana=None):
        return "\n".join(sobytiya.preduprezhdeniya(self.sob, do and tuple(map(D, do)), tuple(map(D, posle)),
                                                   nuzhno, strana, segodnya=D("2026-12-22")))

    def test_obnovlenie_popalo_vo_vtoroy_period(self):
        tekst = self.spros(("2026-10-20", "2026-11-09"), ("2026-11-10", "2026-11-30"), {"ctr"})
        self.assertIn("базовое обновление, ноябрь 2026 (10.11.2026–24.11.2026), попало во второй период", tekst)
        self.assertNotIn("декабрь", tekst)

    def test_peremena_vydachi_tolko_dlya_svoey_strany(self):
        do, posle = ("2026-06-04", "2026-07-01"), ("2026-07-02", "2026-07-29")
        self.assertIn("в России включились", self.spros(do, posle, {"ctr"}, "rus"))
        self.assertNotIn("в России включились", self.spros(do, posle, {"ctr"}, "kaz"))

    def test_posle_peremeny_sravnivat_mozhno(self):
        self.assertNotIn("в России включились",
                         self.spros(("2026-07-05", "2026-07-18"), ("2026-07-19", "2026-08-01"), {"ctr"}))

    def test_iskazhennye_pokazy(self):
        do, posle = ("2026-04-01", "2026-04-14"), ("2026-04-15", "2026-05-01")
        self.assertIn("искажены", self.spros(do, posle, {"pokazy"}))
        self.assertNotIn("искажены", self.spros(do, posle, {"brend"}))

    def test_skachok_perehodov_viden_tolko_v_perehodah(self):
        do, posle = ("2026-10-03", "2026-10-30"), ("2026-10-31", "2026-11-27")
        self.assertIn("подскочили в разы", self.spros(do, posle, {"kliki"}))
        self.assertNotIn("подскочили в разы", self.spros(do, posle, {"ai"}))

    def test_chistoe_okno(self):
        sob, do, posle = sobytiya.chistoe_okno(self.sob, D("2026-12-22"))
        self.assertEqual(sob["tekst"], "базовое обновление, декабрь 2026")
        self.assertEqual(do, (D("2026-11-25"), D("2026-12-01")))
        self.assertEqual(posle, (D("2026-12-19"), D("2026-12-25")))

    def test_ryadom(self):
        nedelya = (D("2026-11-30"), D("2026-12-06"))
        imena = [s["tekst"] for s in sobytiya.ryadom(self.sob, {"ctr"}, *nedelya)]
        self.assertEqual(imena, ["базовое обновление, декабрь 2026"])
        imena = [s["tekst"] for s in sobytiya.ryadom(self.sob, {"ctr"}, *nedelya, zapas=7)]
        self.assertIn("базовое обновление, ноябрь 2026", imena)


if __name__ == "__main__":
    unittest.main()
