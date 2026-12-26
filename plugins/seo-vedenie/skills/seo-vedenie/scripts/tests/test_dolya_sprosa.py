"""Доля спроса по карте: разбор клеток, счёт по темам, сравнение с прошлым замером."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

KOREN = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KOREN / "scripts"))
import dolya_sprosa as ds  # noqa: E402

SEGODNYA = date(2026, 12, 26)
SHAPKA = """# Карта

## Группа → адрес

| Группа | Главный запрос и примеры | Спрос в регионе, ход | Решение | Адрес |
|---|---|---|---|---|
| Имплантация | имплантация зубов | 1 200, растёт | есть | /implantaciya/ |
| Брекеты | брекеты цена | 900 / ровный | есть | /brekety/ |
| Кариес | лечение кариеса | 600 | нужна | |
| Детский приём | детский стоматолог | 300 | позже | |
| Дёшево | вставить зуб дёшево | 500 | не берём: не наш пациент | |
| Седация | лечение во сне | | есть | /sedaciya/ |

## Выдача по группе

| Группа | Дата | Место Яндекс / Google | Какой адрес показан |
|---|---|---|---|
"""


def karta(*stroki):
    return SHAPKA + "\n".join("| %s | %s | %s | |" % s for s in stroki) + "\n\n## Очередь\n"


POLNAYA = karta(("Имплантация", "2026-12-20", "7,4 / 14"), ("брекеты", "2026-12-21", "2 / нет"),
                ("Кариес", "2026-12-21", "нет / 9"), ("Детский приём", "2026-12-22", "12 / 8"))


class Kletki(unittest.TestCase):
    def test_spros(self):
        for kletka, zhdem in (("1 200, растёт", 1200), ("1\u00a0200", 1200), ("≈ 300", 300), ("50", 50),
                              ("0, ровный", 0), ("", None), ("[число, растёт / ровный / падает]", None),
                              ("12 345 / падает", 12345)):
            self.assertEqual(ds.spros_iz(kletka), zhdem, kletka)

    def test_mesto(self):
        for kletka, zhdem in (("7", 7), ("7,4", 7.4), ("нет", ds.NET), ("не найден", ds.NET), ("> 50", ds.NET),
                              ("50+", ds.NET), ("ниже 30", ds.NET), ("", None), ("-", None), ("?", None),
                              ("не смотрели", None), ("не снято", None), ("[место]", None)):
            self.assertEqual(ds.mesto_iz(kletka), zhdem, kletka)


class Schet(unittest.TestCase):
    def itog(self, tekst):
        gruppy, zamech = ds.prochitat_kartu(tekst)
        return ds.poschitat(gruppy, SEGODNYA), zamech

    def test_doli_i_chto_vhodit(self):
        itog, zamech = self.itog(POLNAYA)
        # «не берём» и тема без спроса не в счёте, «позже» и «нужна» в счёте.
        self.assertEqual((itog["grupp"], itog["spros"]), (4, 3000))
        self.assertEqual(itog["bez_sprosa"], ["Седация"])
        ya, go = itog["poiskoviki"]["yandex"], itog["poiskoviki"]["google"]
        self.assertEqual((ya["pervaya_grupp"], round(ya["pervaya_dolya"], 2)), (2, 0.7))
        self.assertEqual((go["pervaya_grupp"], round(go["pervaya_dolya"], 2)), (2, 0.3))
        self.assertEqual(ya["korziny"]["1-3"]["grupp"], 1)
        self.assertEqual(ya["korziny"]["dalshe"]["grupp"], 1)
        self.assertEqual(itog["v_oboih"]["grupp"], 0)
        self.assertEqual((itog["rano"], zamech), ([], []))

    def test_ne_snyatoe_ne_schitaem_propavshim(self):
        itog, _ = self.itog(karta(("Имплантация", "2026-12-20", "7 / ")))
        ya, go = itog["poiskoviki"]["yandex"], itog["poiskoviki"]["google"]
        self.assertEqual(ya["pervaya_dolya"], 1.0)
        self.assertEqual(len(ya["ne_snyato"]), 3)
        self.assertIsNone(go["pervaya_dolya"])
        self.assertTrue(any("40 %" in r for r in itog["rano"]), itog["rano"])
        self.assertTrue(any("ни одного места" in r for r in itog["rano"]), itog["rano"])

    def test_mesto_bez_daty_i_bez_vtorogo_znacheniya(self):
        itog, zamech = self.itog(karta(("Имплантация", "", "7 / 14"), ("Брекеты", "2026-12-21", "2")))
        self.assertEqual(itog["poiskoviki"]["yandex"]["snyato_grupp"], 0)
        self.assertEqual(len(zamech), 2)

    def test_deystvuet_poslednyaya_data(self):
        gruppy, _ = ds.prochitat_kartu(karta(("Имплантация", "2026-12-20", "7 / 14"),
                                             ("Имплантация", "2026-09-20", "30 / 40")))
        self.assertEqual((gruppy[0]["yandex"], gruppy[0]["data"]), (7, "2026-12-20"))

    def test_raznoe_vremya_i_staryy_zamer(self):
        itog, _ = self.itog(POLNAYA.replace("2026-12-20", "2026-11-20"))
        self.assertTrue(any("в разное время" in r for r in itog["rano"]))
        itog, _ = self.itog(POLNAYA.replace("2026-12-2", "2026-10-2"))
        self.assertTrue(any("старый" in r for r in itog["rano"]))


class Sravnenie(unittest.TestCase):
    def test_tolko_obshchie_i_ves_segodnyashniy(self):
        gruppy, _ = ds.prochitat_kartu(POLNAYA)
        bylo = {"имплантация": {"yandex": 11.0, "google": None}, "брекеты": {"yandex": 3.0, "google": 8.0},
                "ушедшая тема": {"yandex": 1.0, "google": 1.0}}
        s = ds.sravnit(gruppy, bylo)
        self.assertEqual(s["yandex"]["obshchih"], 2)
        self.assertEqual((round(s["yandex"]["bylo"], 2), s["yandex"]["stalo"]), (0.43, 1.0))
        self.assertEqual([x["gruppa"] for x in s["yandex"]["voshli"]], ["Имплантация"])
        self.assertFalse(s["yandex"]["voshli"][0]["u_granicy"])
        self.assertEqual([x["gruppa"] for x in s["google"]["vyshli"]], ["Брекеты"])

    def test_sdvig_u_granicy_pomechen(self):
        gruppy, _ = ds.prochitat_kartu(POLNAYA)
        s = ds.sravnit(gruppy, {"имплантация": {"yandex": 10.0, "google": 9.0},
                                "детский прием": {"yandex": 9.9, "google": 10.8}})
        self.assertTrue(s["yandex"]["vyshli"][0]["u_granicy"])
        self.assertTrue(s["google"]["voshli"][0]["u_granicy"])


class Zapusk(unittest.TestCase):
    def setUp(self):
        self.papka = tempfile.TemporaryDirectory()
        self.addCleanup(self.papka.cleanup)
        self.karta = Path(self.papka.name) / "karta-zaprosov.md"
        self.karta.write_text(POLNAYA, encoding="utf-8")

    def zapusk(self, *argi):
        vyhod, oshibki = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(vyhod), contextlib.redirect_stderr(oshibki):
            kod = ds.main([str(self.karta), "--segodnya", "2026-12-26", *argi])
        return kod, vyhod.getvalue(), oshibki.getvalue()

    def test_krug_sohranit_i_sravnit(self):
        fayl = Path(self.papka.name) / "dannye" / "2026-12" / "mesta.tsv"
        kod, tekst, _ = self.zapusk("--sohranit", str(fayl))
        self.assertEqual(kod, 0)
        self.assertIn("в Яндексе по 2 (70 % спроса), в Google по 2 (30 % спроса)", tekst)
        self.assertIn("4;2;2;70;30", tekst)
        kod, tekst, _ = self.zapusk("--sravnit", str(fayl), "--json")
        otvet = json.loads(tekst)
        self.assertEqual(otvet["sravnenie"]["yandex"]["bylo"], otvet["sravnenie"]["yandex"]["stalo"])
        self.assertEqual(otvet["sravnenie"]["google"]["voshli"], [])

    def test_chuzhoy_zamer_ne_zatiraem(self):
        fayl = Path(self.papka.name) / "mesta.tsv"
        fayl.write_text("другое\n", encoding="utf-8")
        kod, _, oshibki = self.zapusk("--sohranit", str(fayl))
        self.assertEqual((kod, fayl.read_text(encoding="utf-8")), (2, "другое\n"))
        self.assertIn("уже есть", oshibki)

    def test_rano_kliente(self):
        self.karta.write_text(karta(("Имплантация", "2026-12-20", "7 / 14")), encoding="utf-8")
        kod, tekst, _ = self.zapusk()
        self.assertEqual(kod, 3)
        self.assertIn("Клинике показывать рано", tekst)
        self.assertNotIn("Для отчёта клинике", tekst)

    def test_karta_starogo_obrazca(self):
        """Карта первой версии: группы есть, но таблица без названия. Скрипт говорит, что с ней делать."""
        staraya = "# Карта запросов\n\n| Группа | Страница | Спрос | Яндекс |\n|---|---|---|---|\n| Виниры | /viniry/ | 120 | 7 |\n"
        with self.assertRaisesRegex(ds.OshibkaKarty, "Карта старого образца"):
            ds.prochitat_kartu(staraya)
        with self.assertRaises(ds.OshibkaKarty) as e:
            ds.prochitat_kartu("# Заметки\n\nНи одной таблицы.\n")
        self.assertNotIn("старого образца", str(e.exception))

    def test_blank_karty_podhodit(self):
        """Скрипт и бланк знают одни и те же таблицы и столбцы."""
        blank = (KOREN / "shablony" / "karta-zaprosov.md").read_text(encoding="utf-8")
        gruppy = "| Имплантация | | | 100, ровный | есть | /a/ | | | |"
        vydacha = "| Имплантация | 2026-12-20 | 5 / 6 | | | | | |"
        stroki, vnutri = [], None
        for s in blank.splitlines():
            if s.startswith("## "):
                vnutri = s
            if vnutri and s.startswith("| |") and vnutri.startswith("## Группа"):
                s = gruppy
            elif vnutri and s.startswith("| |") and vnutri.startswith("## Выдача"):
                s = vydacha
            stroki.append(s)
        self.karta.write_text("\n".join(stroki), encoding="utf-8")
        kod, tekst, oshibki = self.zapusk()
        self.assertEqual(kod, 0, tekst + oshibki)
        self.assertIn("| **первая страница** | 1 | **100 %** | 1 | **100 %** |", tekst)

    def test_pustoy_blank_govorit_pochemu(self):
        self.karta.write_text((KOREN / "shablony" / "karta-zaprosov.md").read_text(encoding="utf-8"), encoding="utf-8")
        kod, _, oshibki = self.zapusk()
        self.assertEqual(kod, 2)
        self.assertIn("нет ни одной группы", oshibki)


if __name__ == "__main__":
    unittest.main()
