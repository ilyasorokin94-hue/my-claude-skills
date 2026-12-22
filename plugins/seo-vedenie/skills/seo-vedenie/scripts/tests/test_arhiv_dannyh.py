"""Тесты arhiv_dannyh.py без сети: python -m unittest discover -s scripts/tests"""
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import arhiv_dannyh as ad  # noqa: E402


def ryad(put, s, dney, izmeneniya=None):
    """Дневной ряд: показы дня = 100 + номер дня от 01.11.2026, одинаковые в любой выгрузке."""
    with open(put, "w", encoding="utf-8") as f:
        f.write("date\tshows\tclicks\tavg_position\n")
        for i in range(dney):
            d = s + timedelta(days=i)
            pokazy = (izmeneniya or {}).get(d, 100 + (d - date(2026, 11, 1)).days)
            f.write("%s\t%d\t5\t8.5\n" % (d.isoformat(), pokazy))


class Papka(unittest.TestCase):
    def setUp(self):
        self.koren = Path(tempfile.mkdtemp())
        self.dannye = self.koren / "seo" / "dannye"
        self.papka = self.dannye / "2026-12" / "api-14"
        (self.papka / "log").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.koren, ignore_errors=True)

    def zapusk(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            kod = ad.main(list(argv))
        return kod, buf.getvalue()

    def manifest(self, papka=None):
        with open((papka or self.papka) / "manifest.json", encoding="utf-8") as f:
            return {r["razdel"]: r for r in json.load(f)["razdely"]}


class Status(Papka):
    def test_pustoy_i_net_fayla(self):
        (self.papka / "pusto.tsv").write_text("date\tshows\n", encoding="utf-8")
        (self.papka / "bom.csv").write_text('﻿"Source","Sessions"\n', encoding="utf-8")
        self.assertEqual(ad.ocenit_fayl(self.papka / "pusto.tsv")["status"], "pusto")
        self.assertEqual(ad.ocenit_fayl(self.papka / "bom.csv")["status"], "pusto")
        self.assertEqual(ad.ocenit_fayl(self.papka / "net.tsv")["status"], "net_fayla")

    def test_ryad_zastyl(self):
        ryad(self.papka / "r.tsv", date(2026, 11, 1), 20)  # данные по 20.11
        r = ad.ocenit_fayl(self.papka / "r.tsv", date(2026, 11, 1), date(2026, 12, 11))
        self.assertEqual(r["status"], "nepolno")
        self.assertEqual(r["poslednyaya_data"], "2026-11-20")
        r = ad.ocenit_fayl(self.papka / "r.tsv", date(2026, 11, 1), date(2026, 11, 22))
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["strok"], 20)

    def test_not_loaded_dostup_oshibka(self):
        (self.papka / "pusto.tsv").write_text("date\tshows\n", encoding="utf-8")
        r = ad.opredelit_status(self.papka / "pusto.tsv", "", 0, "NOT_LOADED", None, None, "tablica")
        self.assertEqual(r["status"], "ne_zagruzheny")
        r = ad.opredelit_status(None, "SQI: 0\n", 0, "NOT_LOADED", None, None, "tekst")
        self.assertEqual(r["status"], "ne_zagruzheny")  # нули сводки не данные
        r = ad.opredelit_status(None, "Error: HTTP 403 — ACCESS_DENIED", 1, "", None, None, "tablica")
        self.assertEqual(r["status"], "net_dostupa")
        r = ad.opredelit_status(self.papka / "net.tsv", "Error: curl failed for https://x", 1, "", None, None, "tablica")
        self.assertEqual(r["status"], "oshibka")
        (self.papka / "svodka.txt").write_text("Error: no host matching 'x' in cache.\n", encoding="utf-8")
        r = ad.opredelit_status(self.papka / "svodka.txt", "Error: no host matching 'x' in cache.", 1, "", None, None, "tekst")
        self.assertEqual(r["status"], "oshibka")
        ryad(self.papka / "r.tsv", date(2026, 11, 1), 3)
        r = ad.opredelit_status(self.papka / "r.tsv", "", 0, "NOT_LOADED", None, None, "tablica")
        self.assertEqual(r["status"], "ok")
        self.assertIn("NOT_LOADED", r["prichina"])

    def test_zapis_i_proverka(self):
        ryad(self.papka / "r.tsv", date(2026, 11, 1), 28)
        kod, vyvod = self.zapusk("zapis", "--papka", str(self.papka), "--razdel", "yandex-ryad",
                                 "--istochnik", "Вебмастер API", "--fayl", "r.tsv", "--s", "2026-11-01", "--po", "2026-11-28", "--kod", "0")
        self.assertIn("ок", vyvod)
        self.assertEqual(self.zapusk("proverit", "--papka", str(self.papka))[0], 0)
        (self.papka / "log" / "g.txt").write_text("Ошибка: Ресурса для example.ru нет среди доступных\n", encoding="utf-8")
        self.zapusk("zapis", "--papka", str(self.papka), "--razdel", "google", "--istochnik", "Search Console",
                    "--fayl", "-", "--log", "log/g.txt", "--kod", "2")
        m = self.manifest()
        self.assertEqual(m["google"]["status"], "net_dostupa")
        self.assertEqual(m["yandex-ryad"]["strok"], 28)
        kod, vyvod = self.zapusk("proverit", "--papka", str(self.papka))
        self.assertEqual(kod, 3)
        self.assertIn("| google | Search Console |", vyvod)
        self.assertIn("не писать нулём", vyvod)
        # повторная запись раздела заменяет прошлую, а не дублирует
        self.zapusk("zapis", "--papka", str(self.papka), "--razdel", "google", "--istochnik", "Search Console",
                    "--fayl", "-", "--status", "propushcheno", "--prichina", "ключа нет")
        self.assertEqual(self.manifest()["google"]["status_tekst"], "пропущено")

    def test_bez_manifesta(self):
        self.assertEqual(self.zapusk("proverit", "--papka", str(self.papka))[0], 3)

    def test_sverka_s_itogom_kabineta(self):
        """Так нашлась ошибка «один день вместо 14»: страницы сверяем с показами всего сайта за те же дни."""
        def razdel(imya, tekst):
            (self.papka / (imya + ".tsv")).write_text(tekst, encoding="utf-8")
            self.zapusk("zapis", "--papka", str(self.papka), "--razdel", imya, "--istochnik", "Вебмастер API",
                        "--fayl", imya + ".tsv", "--kod", "0")

        def proverit():
            return self.zapusk("proverit", "--papka", str(self.papka))
        dni = [(date(2026, 11, 4) + timedelta(days=i)).isoformat() for i in range(14)]
        razdel("yandex-stranicy-po-dnyam", "date\ttext\timpressions\tclicks\n" + "".join(
            "%s\t/a/\t30\t2\n%s\t/b/\t10\t\n" % (d, d) for d in dni))
        kod, vyvod = proverit()
        self.assertEqual(kod, 0, vyvod)
        self.assertIn("не с чем сверить, нет раздела yandex-zaprosy-po-dnyam", vyvod)
        ryad(self.papka / "x.tsv", date(2026, 10, 1), 50, {date(2026, 10, 1) + timedelta(days=i): 40 for i in range(50)})
        razdel("yandex-zaprosy-po-dnyam", (self.papka / "x.tsv").read_text(encoding="utf-8"))
        kod, vyvod = proverit()
        self.assertEqual(kod, 0, vyvod)
        self.assertIn("показы по страницам 560, весь сайт за те же дни 560 (дней 14, 2026-11-04..2026-11-17): 100%, сходится", vyvod)
        razdel("yandex-stranicy-14dn", "text\timpressions\tclicks\n/a/\t30\t2\n/b/\t10\t0\n")  # суммы за один день
        kod, vyvod = proverit()
        self.assertEqual(kod, 3)
        self.assertIn("таблица сумм 40, а по дням за тот же срок 560, РАСХОДИТСЯ", vyvod)
        self.assertIn("Выводов по страницам и запросам Яндекса нет", vyvod)
        razdel("yandex-stranicy-14dn", "text\timpressions\tclicks\n/a/\t420\t28\n/b/\t140\t0\n")
        self.assertEqual(proverit()[0], 0)
        razdel("yandex-stranicy-po-dnyam", "date\ttext\timpressions\tclicks\n" + "".join("%s\t/a/\t9\t2\n" % d for d in dni))
        self.assertIn("22%", proverit()[1])
        self.assertEqual(proverit()[0], 3)


class Arhiv(Papka):
    def test_skleyka_ryada_i_perepis_zadnim_chislom(self):
        ryad(self.papka / "r.tsv", date(2026, 11, 1), 28)
        self.zapusk("zapis", "--papka", str(self.papka), "--razdel", "yandex-ryad", "--istochnik", "Вебмастер API",
                    "--fayl", "r.tsv", "--s", "2026-11-01", "--po", "2026-11-28", "--kod", "0")
        kod, _ = self.zapusk("arhiv", "--papka", str(self.papka))
        self.assertEqual(kod, 0)
        vtoraya = self.dannye / "2026-12" / "api-28"
        vtoraya.mkdir(parents=True)
        ryad(vtoraya / "r.tsv", date(2026, 11, 15), 28, {date(2026, 11, 26): 200})
        self.zapusk("zapis", "--papka", str(vtoraya), "--razdel", "yandex-ryad", "--istochnik", "Вебмастер API",
                    "--fayl", "r.tsv", "--s", "2026-11-15", "--po", "2026-12-12", "--kod", "0")
        kod, vyvod = self.zapusk("arhiv", "--papka", str(vtoraya))
        self.assertEqual(kod, 3)
        self.assertIn("2026-11-26 shows: 125 -> 200", vyvod)
        stroki = (self.dannye / "arhiv" / "yandex-ryad.tsv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(stroki), 1 + 42)  # 01.11..12.12 одним рядом
        self.assertIn("2026-11-26\t200", "\n".join(stroki))  # свежая версия дня главнее
        m = self.manifest(self.dannye / "arhiv")
        self.assertEqual(m["yandex-ryad"]["poslednyaya_data"], "2026-12-12")
        self.assertEqual(len(m["yandex-ryad"]["fayly"]), 2)

    def test_stranicy_po_dnyam_kopyatsya_i_propusk_viden(self):
        """Строки по дням из query_analytics.sh: пустые ячейки не плодят дублей, дыра между разборами названа."""
        shapka = "date\ttext\timpressions\tclicks\tctr\tposition\tdemand\n"
        for papka, s in (("api-01", date(2026, 11, 1)), ("api-10", date(2026, 11, 10)), ("api-30", date(2026, 11, 28))):
            p = self.dannye / "2026-11" / papka
            p.mkdir(parents=True)
            with open(p / "s.tsv", "w", encoding="utf-8") as f:
                f.write(shapka)
                for i in range(14):
                    d = (s + timedelta(days=i)).isoformat()
                    f.write("%s\t/a/\t40\t2\t5.00\t7.10\t300\n%s\t/b/\t0\t0\t\t\t\n" % (d, d))
            self.zapusk("zapis", "--papka", str(p), "--razdel", "yandex-stranicy-po-dnyam", "--istochnik", "Вебмастер API",
                        "--fayl", "s.tsv", "--kod", "0")
            kod, vyvod = self.zapusk("arhiv", "--papka", str(p))
            self.assertEqual(kod, 0, vyvod)
        self.assertIn("нет дней 2026-11-24..2026-11-27", vyvod)
        zag, stroki = ad.prochitat_tablicu(self.dannye / "arhiv" / "yandex-stranicy-po-dnyam.tsv")
        self.assertEqual(len(stroki), 2 * (23 + 14))
        self.assertEqual(self.manifest(self.dannye / "arhiv")["yandex-stranicy-po-dnyam"]["propuski"],
                         ["2026-11-24..2026-11-27"])

    def test_snimok_bez_daty_kopiey(self):
        (self.papka / "z.tsv").write_text("text\timpressions\nзапрос\t2.0\n", encoding="utf-8")
        self.zapusk("zapis", "--papka", str(self.papka), "--razdel", "yandex-zaprosy-14dn", "--istochnik", "Вебмастер API",
                    "--fayl", "z.tsv", "--period-tekst", "последние 14 дней", "--kod", "0")
        self.zapusk("arhiv", "--papka", str(self.papka))
        kod, vyvod = self.zapusk("arhiv", "--papka", str(self.papka))
        self.assertIn("уже в архиве", vyvod)
        snimki = list((self.dannye / "arhiv" / "yandex-zaprosy-14dn").iterdir())
        self.assertEqual(len(snimki), 1)

    def test_neudachnye_razdely_ne_v_arhiv(self):
        (self.papka / "pusto.tsv").write_text("date\tshows\n", encoding="utf-8")
        self.zapusk("zapis", "--papka", str(self.papka), "--razdel", "pusto", "--istochnik", "x", "--fayl", "pusto.tsv", "--kod", "0")
        self.zapusk("arhiv", "--papka", str(self.papka))
        self.assertFalse((self.dannye / "arhiv" / "pusto").exists())
        self.assertFalse((self.dannye / "arhiv" / "pusto.tsv").exists())


if __name__ == "__main__":
    unittest.main()
