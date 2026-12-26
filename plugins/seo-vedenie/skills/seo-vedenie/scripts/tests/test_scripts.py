"""Тесты без сети: python -m unittest discover -s scripts/tests"""
import json
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sroki_zamerov  # noqa: E402
import sverka_stranic  # noqa: E402

HTML = """<!doctype html><html><head>
<meta charset="utf-8">
<title>  Брекеты в Городе
 от 100 руб </title>
<meta name="Description" content="Ставим брекеты. Консультация ортодонта.">
<meta name="robots" content="index, follow">
<link rel="canonical" href="/services/brekety/">
<script>var title = "<h1>не считать</h1>";</script>
</head><body>
<h1>Брекеты <span>в Городе</span></h1>
<style>.a{color:red}</style>
<p>Три слова тут.</p>
</body></html>"""

ZHURNAL = """# Журнал правок

```
### П-99 · /shablon/ · пример в рамке не считается
Выложено: 2026-01-01
```

### ПК-1 · страницы группы «услуга» · цена и состав
Гипотеза пакета: цена числом и «что входит» поднимут группу «услуга» в Яндексе
Контрольные страницы: /services/x/, /services/y/, /services/z/
Условие отката: Яндекс, клики группы на D+28 на треть ниже базы при |z| ≥ 2
Тип и срок: контент

### П-1 · /services/a/ · цены на странице
Статус: выложена
Пакет: ПК-1
Группа и поиск: «услуга», Яндекс
Выложено: 2026-12-01 (отметка проекта)
Робот увидел: 2026-12-01 Яндекс
D+14: 2026-12-15, робот был, всё на месте (dannye/2026-12/sverka-15.tsv)
D+28:
D+56:
Итог:

### П-2 · /services/b/ · новый заголовок
Статус: в ТЗ с 2026-12-01
Выложено:
Итог:

### П-3 · /services/c/ · ссылки из прайса
Статус: закрыта
Выложено: не позже 2026-10-01
D+14: снят
D+28: снят
D+56: снят
Итог: сбылось

### П-4 · /services/d/ · блок рассрочки
Статус: выложена
Пакет: ПК-2
Выложено: 2026-12-01
Робот увидел:
Итог:

### П-5 · /services/e/ · вопросы
Статус: выложена
Выложено: 2026-12-01
Робот увидел: 2026-12-04 Яндекс; 2026-12-09 Google
Итог:

### П-6 · /services/f/ · гарантия
Статус: выложена
Группа и поиск: «гарантия», Яндекс
Выложено: 2026-12-01
Робот увидел: 2026-12-30 Яндекс
Итог:

### П-7 · /services/g/ · ссылки из статей
Статус: выложена
Группа и поиск: «услуга г», Яндекс
Тип и срок: перелинковка
Выложено: 2026-12-01
Робот увидел: 2026-12-03
D+14: 2026-12-17: позиция 12 -> 11, показы 140 -> 150
D+28: 2026-12-31
Итог:

### П-8 · /services/h/ · переписан текст
Статус: выложена
Группа и поиск: «услуга х», Яндекс и Google
Выложено: 2026-12-01
Робот увидел: частично, на 2026-12-10 заголовок старый; 2026-12-05 Google (просканирована, но не проиндексирована)
Итог:

### П-9 · весь сайт · до скилла
Статус: выложена, замера не было
Выложено: июль 2026
Итог:

### П-10 · /services/k/ · правка без даты выкладки
Статус: выложена
Пакет: вне ПК-1
Выложено: на прошлой неделе
Итог:
"""


class Sverka(unittest.TestCase):
    def test_razbor_html(self):
        s = sverka_stranic.razobrat_html(HTML)
        self.assertEqual(s["title"], "Брекеты в Городе от 100 руб")
        self.assertEqual(s["description"], "Ставим брекеты. Консультация ортодонта.")
        self.assertEqual(s["h1_shtuk"], 1)
        self.assertEqual(s["h1"], "Брекеты в Городе")
        self.assertEqual(s["canonical"], "/services/brekety/")
        self.assertIn("index, follow", s["robots"])
        self.assertEqual(s["slov"], 6)  # H1 (3 слова) + абзац (3 слова), без script и style

    def test_normalizaciya_kirillicy(self):
        url = sverka_stranic.normalizovat("пример.рф/услуги/")
        self.assertTrue(url.startswith("https://xn--"))
        self.assertIn("%D1%83", url)

    def test_zamechaniya(self):
        s = dict.fromkeys(sverka_stranic.POLYA, "")
        s.update(sverka_stranic.razobrat_html("<html><body><h1>А</h1><h1>Б</h1></body></html>"))
        s.update({"itog_url": "https://example.ru/", "redirektov": 0, "kod": 200})
        z = sverka_stranic.zamechaniya(s, 200)
        self.assertIn("нет title", z)
        self.assertIn("нет description", z)
        self.assertIn("H1: 2", z)
        self.assertIn("нет canonical", z)

    def test_adres_s_oshibkoy_ne_ronyaet_sverku(self):
        self.assertEqual(sverka_stranic.vnutrennie_ssylki(["http://[adres]/", "http://tel:+7900", "skype:x?call", "/ceny/"], "https://k.ru/"),
                         ["https://k.ru/ceny/"])
        for a in ("http://[adres]/", "http://k.ru:+7/"):
            self.assertEqual(sverka_stranic.adres("https://k.ru/", a), a)

    def test_noindex_i_chuzhoy_canonical(self):
        s = dict.fromkeys(sverka_stranic.POLYA, "")
        s.update(sverka_stranic.razobrat_html(
            '<html><head><title>Т</title><meta name="description" content="О">'
            '<meta name="robots" content="noindex"><link rel="canonical" href="https://example.ru/drugaya/">'
            "</head><body><h1>А</h1></body></html>"))
        s.update({"itog_url": "https://example.ru/eta/", "redirektov": 0, "kod": 200})
        z = sverka_stranic.zamechaniya(s, 200)
        self.assertIn("запрет индексации", z)
        self.assertIn("canonical на другой адрес", z)

    def test_sravnenie(self):
        starye = {"https://a/": {"url": "https://a/", "kod": "200", "title": "Было"},
                  "https://b/": {"url": "https://b/", "kod": "200", "title": "Б"}}
        novye = [{"url": "https://a/", "kod": 200, "title": "Стало"},
                 {"url": "https://c/", "kod": 200, "title": "В"}]
        izm = "\n".join(sverka_stranic.sravnit(novye, starye))
        self.assertIn("новый адрес: https://c/", izm)
        self.assertIn("адрес пропал из списка: https://b/", izm)
        self.assertIn("«Было» -> «Стало»", izm)


class Sroki(unittest.TestCase):
    """Сроки 2.0: отсчёт только от «робот увидел», план отдельно от снятого."""

    def setUp(self):
        self.pravki = sroki_zamerov.razobrat(ZHURNAL)
        self.po_nomeru = {p["nomer"]: p for p in self.pravki}

    def s(self, nomer, segodnya):
        return sroki_zamerov.sostoyanie(self.po_nomeru[nomer], segodnya)

    def test_razbor_i_kartochka_paketa(self):
        self.assertEqual([p["nomer"] for p in self.pravki], ["П-%d" % i for i in range(1, 11)])
        p1 = self.po_nomeru["П-1"]
        self.assertEqual(p1["polya"]["Статус"], "выложена")
        self.assertEqual(p1["paket"], "ПК-1")
        self.assertEqual(sroki_zamerov.pole(p1, "Тип и срок"), "контент")  # из карточки пакета
        self.assertIn("/services/x/", sroki_zamerov.pole(p1, "Контрольные страницы"))
        self.assertIsNone(self.po_nomeru["П-10"]["paket"])  # «вне ПК-1» не пакет

    def test_adres_v_zagolovke(self):
        for zagolovok, adres in (("/a/ · цены", "/a/"), ("https://example.ru/a/ · цены", "https://example.ru/a/"),
                                 ("example.ru/a/ · цены", "https://example.ru/a/"), ("главная / · цены", "/"),
                                 ("sitemap.xml · карта", ""), ("весь сайт · телефон", ""), ("/uslugi/* · цены", ""),
                                 ("example.ru и drugoy.example · зеркало", ""), ("/a/, /b/ · цены", "")):
            self.assertEqual(sroki_zamerov.adres_zagolovka(zagolovok), adres, zagolovok)
        self.assertEqual(sroki_zamerov.adresa_zagolovka("/a/, /b/ и /a/ · цены"), ["/a/", "/b/"])

    def test_staroe_imya_polya(self):
        p = sroki_zamerov.razobrat("### П-1 · /a/ · цены\nСтатус: выложена\nЗапрос и цифра «до»: «услуга», 14-е место\n"
                                   "Выложено: 2026-12-01\n")[0]
        self.assertEqual(p["polya"]["Цифра «до»"], "«услуга», 14-е место")
        s = sroki_zamerov.sostoyanie(p, date(2026, 12, 14))
        self.assertEqual(sroki_zamerov.probely_kartochki(p, s), ["поле «Пакет»"])

    def test_sroki_ot_robota(self):
        s = self.s("П-1", date(2026, 12, 30))
        self.assertEqual(s["poiskoviki"], ["Яндекс"])
        self.assertEqual(s["nachalo"], date(2026, 12, 1))
        self.assertEqual(s["dni"], (14, 28, 56))
        self.assertEqual(s["zamery"][14]["Яндекс"], "снят")
        self.assertTrue(s["zamery"][28]["Яндекс"].startswith("пора"))
        self.assertTrue(s["zamery"][56]["Яндекс"].startswith("через 27"))
        self.assertEqual(s["pora"], [28])
        self.assertEqual(s["otkryta_s"], date(2026, 12, 29))

    def test_zhdet_vykladki(self):
        s = self.s("П-2", date(2026, 12, 15))
        self.assertIsNone(s["vylozheno"])
        self.assertEqual(s["zhdet_dney"], 14)
        self.assertFalse(s["zakryta"])

    def test_zakrytaya(self):
        s = self.s("П-3", date(2026, 12, 15))
        self.assertTrue(s["zakryta"])
        self.assertEqual(s["vylozheno"], date(2026, 10, 1))
        self.assertEqual(s["pora"], [])

    def test_bez_robota_zhdem_a_ne_schitaem_ot_vykladki(self):
        s = self.s("П-4", date(2026, 12, 15))
        self.assertFalse(s["robot_vidyel"])
        self.assertIsNone(s["nachalo"])
        self.assertEqual(s["zhdem_robota"], {"Яндекс": 14, "Google": 14})
        self.assertTrue(s["zveno2"])
        self.assertEqual(s["zamery"][14]["Яндекс"], "ждём робота")
        self.assertEqual(s["pora"], [])
        self.assertEqual(s["otkryta_s"], date(2027, 1, 12))  # выкладка + 42 дня

    def test_d14_ne_sdvigaetsya_na_28_den(self):
        # 1.x считал D+14 от min(робот, выкладка + 14): без робота это 28-й день.
        s = self.s("П-5", date(2026, 12, 18))
        self.assertEqual(s["zamery"][14]["Яндекс"], "пора (срок 2026-12-18)")
        self.assertTrue(s["zamery"][14]["Google"].startswith("через 5 дн. (2026-12-23)"))
        self.assertEqual(s["pora_po"], [(14, "Яндекс", date(2026, 12, 18))])

    def test_dva_poiskovika_stranica_otkryta_po_pozdnemu(self):
        s = self.s("П-5", date(2026, 12, 15))
        self.assertEqual(s["robot"], {"Яндекс": date(2026, 12, 4), "Google": date(2026, 12, 9)})
        self.assertEqual(s["nachalo"], date(2026, 12, 9))
        self.assertEqual(s["otkryta_s"], date(2027, 1, 6))

    def test_pozdniy_robot_ne_derzhit_dolshe_42_dney(self):
        s = self.s("П-6", date(2027, 1, 5))
        self.assertEqual(s["nachalo"], date(2026, 12, 30))  # отсчёт от робота, без сдвига
        self.assertEqual(s["otkryta_s"], date(2027, 1, 12))
        self.assertTrue(s["do_suda"])  # страница откроется раньше D+28

    def test_robot_v_budushchem_ne_prinyat(self):
        s = self.s("П-6", date(2026, 12, 20))
        self.assertIsNone(s["robot"]["Яндекс"])
        self.assertTrue(s["robot_otkloneno"])

    def test_plan_v_pole_ne_zamer_i_ssylki_d90(self):
        s = self.s("П-7", date(2026, 12, 20))
        self.assertEqual(s["dni"], (14, 28, 56, 90))
        self.assertEqual(s["plan_v_pole"], [28])
        self.assertEqual(s["zamery"][28]["Яндекс"], "через 11 дн. (2026-12-31)")
        self.assertEqual(s["zamery"][14]["Яндекс"], "снят без файла")
        self.assertEqual(s["bez_fayla"], [14])
        s = self.s("П-7", date(2027, 1, 2))
        self.assertIn(28, s["pora"])  # план в поле не закрывает замер

    def test_ogovorki_v_robote_ne_nachinayut_otschet(self):
        s = self.s("П-8", date(2026, 12, 15))
        self.assertEqual(s["robot"], {"Яндекс": None, "Google": None})
        self.assertEqual(len(s["robot_otkloneno"]), 2)

    def test_bez_zamera_i_data_ne_raspoznana(self):
        s = self.s("П-9", date(2026, 12, 15))
        self.assertTrue(s["bez_zamera"])
        self.assertFalse(s["vylozheno_neizvestno"])
        s = self.s("П-10", date(2026, 12, 15))
        self.assertTrue(s["vylozheno_neizvestno"])

    def test_otmetka_polya(self):
        seg = date(2026, 12, 20)
        self.assertIsNone(sroki_zamerov.otmetka_polya("", seg))
        self.assertEqual(sroki_zamerov.otmetka_polya("2026-12-21", seg)["vid"], "план")
        self.assertEqual(sroki_zamerov.otmetka_polya("план 2026-12-01", seg)["vid"], "план")
        self.assertEqual(sroki_zamerov.otmetka_polya("2027-01-05 позиция 3", seg)["vid"], "план")
        o = sroki_zamerov.otmetka_polya("2026-12-07 позиция 2 (было 5), seo/dannye/2026-12/x.tsv", seg)
        self.assertEqual(o["vid"], "снят")
        self.assertTrue(o["fayl"] and o["cifry"])
        o = sroki_zamerov.otmetka_polya("2026-12-10 Яндекс: позиция 4", seg)
        self.assertEqual(o["poiskoviki"], ["Яндекс"])

    def test_robot_cherez_zapyatuyu(self):
        roboty, otkl = sroki_zamerov.roboty_iz("Яндекс 2026-12-04, Google 2026-12-09", ["Яндекс", "Google"],
                                               date(2026, 12, 1), date(2026, 12, 20))
        self.assertEqual(roboty, {"Яндекс": date(2026, 12, 4), "Google": date(2026, 12, 9)})
        self.assertEqual(otkl, [])

    def test_vyvod(self):
        import io
        import tempfile
        from contextlib import redirect_stdout
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
            f.write(ZHURNAL)
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                sroki_zamerov.main([f.name, "--segodnya", "2026-12-20"])
            vyvod = buf.getvalue()
            self.assertIn("Страницы на замере", vyvod)
            self.assertIn("/services/d/ | открыта с 2027-01-12", vyvod)
            self.assertIn("/services/a/ | открыта с 2026-12-29", vyvod)
            self.assertNotIn("/services/c/ | открыта", vyvod)  # закрытая правка страницу не держит
            self.assertIn("Ждём робота", vyvod)
            self.assertIn("ждут выкладки", vyvod)
            self.assertIn("В поле D+N план", vyvod)
            self.assertIn("не принята", vyvod)
            self.assertIn("ПК-1 | правок 1", vyvod)
            self.assertIn("контрольных: 3", vyvod)
            buf = io.StringIO()
            with redirect_stdout(buf):
                sroki_zamerov.main([f.name, "--segodnya", "2026-12-20", "--json"])
            data = json.loads(buf.getvalue())
            self.assertEqual(len(data["pravki"]), 10)
            self.assertEqual(data["pakety"][0]["kontrol"], 3)
        finally:
            Path(f.name).unlink()


if __name__ == "__main__":
    unittest.main()
