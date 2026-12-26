"""Тесты скриптов без модели (монитор, «робот увидел», суд пакета, сторож) без сети: python -m unittest discover -s scripts/tests

lib/tablicy, lib/priznaki, lib/zhurnal, lib/tz, дрейф sverka_stranic,
monitor_vnedreniya (сайт подменён), robot_uvidel, zamer_paketa, storozh.
Все данные вымышленные.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import monitor_vnedreniya  # noqa: E402
import robot_uvidel  # noqa: E402
import sroki_zamerov  # noqa: E402
import storozh  # noqa: E402
import sverka_stranic  # noqa: E402
import zamer_paketa  # noqa: E402
from lib import priznaki as pr  # noqa: E402
from lib import sertifikat  # noqa: E402
from lib import tablicy  # noqa: E402
from lib import tz as tz_lib  # noqa: E402
from lib import zhurnal  # noqa: E402

SAYT = "https://example.ru"


def tiho(func, *args, **kwargs):
    buf = io.StringIO()
    with redirect_stdout(buf):
        kod = func(*args, **kwargs)
    return kod, buf.getvalue()


class Baza(unittest.TestCase):
    """Временная база клиники: <koren>/seo/…"""

    def setUp(self):
        self.koren = Path(tempfile.mkdtemp())
        self.seo = self.koren / "seo"
        self.seo.mkdir()
        (self.seo / "profil.md").write_text("# Профиль\n- Домен и главное зеркало: %s\n" % SAYT, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.koren, ignore_errors=True)

    def zhurnal(self, tekst):
        put = self.seo / "zhurnal-pravok.md"
        put.write_text(tekst, encoding="utf-8")
        return put

    def prochitat(self):
        return (self.seo / "zhurnal-pravok.md").read_text(encoding="utf-8")


class Tablicy(unittest.TestCase):
    def test_klyuch_adresa(self):
        self.assertEqual(tablicy.klyuch_adresa("https://Example.ru/Services/A/"), "/services/a")
        self.assertEqual(tablicy.klyuch_adresa("/services/a"), "/services/a")
        self.assertEqual(tablicy.klyuch_adresa("example.ru/services/a/"), "/services/a")
        self.assertEqual(tablicy.klyuch_adresa("https://example.ru/"), "/")
        self.assertEqual(tablicy.klyuch_adresa(""), "")

    def test_polnyy_adres(self):
        self.assertEqual(tablicy.polnyy_adres("/a/", "example.ru"), "https://example.ru/a/")
        self.assertEqual(tablicy.polnyy_adres("https://x.ru/b/", SAYT), "https://x.ru/b/")

    def test_top5_po_pozicii_i_spiskom(self):
        papka = Path(tempfile.mkdtemp())
        try:
            (papka / "stranicy.tsv").write_text("url\tposition\n/a/\t3.4\n/b/\t7.2\n/c/\t5\n", encoding="utf-8")
            self.assertEqual(tablicy.top5(papka / "stranicy.tsv"), {"/a", "/c"})
            (papka / "spisok.txt").write_text("# топ-5\nhttps://example.ru/d/\n", encoding="utf-8")
            self.assertEqual(tablicy.top5(papka / "spisok.txt"), {"/d"})
            (papka / "stolbec.tsv").write_text("url\n/a/\n/b/\n", encoding="utf-8")  # один столбец с шапкой
            self.assertEqual(tablicy.adresa_iz_spiska(papka / "stolbec.tsv")[0], ["/a/", "/b/"])
        finally:
            shutil.rmtree(papka)


class Priznaki(unittest.TestCase):
    STRANICA = {"kod": 200, "itog_kod": 200, "title": "Брекеты в Городе: цена", "h1": "Брекеты",
                "canonical": "https://example.ru/brekety/",
                "_tekst": "Что входит в цену. Консультация ортодонта.", "_ssylki": ["https://example.ru/ceny/"]}

    def test_razbor(self):
        sp, osh = pr.razobrat("title «Брекеты в Городе: цена»; h1 содержит «Брекеты»; текст «Что входит; в цену»; "
                              "нет «Акция до»; ссылка /ceny/; canonical /brekety/; код 200")
        self.assertEqual(osh, [])
        self.assertEqual([p["vid"] for p in sp], ["title", "h1", "tekst", "net", "ssylka", "canonical", "kod"])
        self.assertEqual(sp[1]["rezhim"], "soderzhit")
        self.assertEqual(sp[2]["znachenie"], "Что входит; в цену")  # «;» в кавычках не делит
        self.assertEqual(pr.ozhidaemyy_title(sp), "Брекеты в Городе: цена")

    def test_neponyatnoe(self):
        sp, osh = pr.razobrat("title «А»; что-то словами")
        self.assertEqual(len(sp), 1)
        self.assertEqual(osh, ["что-то словами"])

    def test_proverka(self):
        sp, _ = pr.razobrat("title «брекеты в  городе: цена»; текст «Что входит»; нет «Акция»; ссылка /ceny/; код 200")
        itogi = pr.proverit(sp, self.STRANICA)
        self.assertTrue(all(x["ok"] is True for x in itogi), itogi)
        sp, osh = pr.razobrat("ссылка в тексте /ceny/; телефон ссылкой 8 (495) 000-00-01; показ в поиске разрешён")
        self.assertEqual(osh, [])
        s = {"kod": 200, "itog_kod": 200, "robots": "", "_ssylki": ["/ceny/"], "_ssylki_teksta": [], "_telefony": ["+74950000001"]}
        self.assertEqual([x["ok"] for x in pr.proverit(sp, s)], [False, True, True])      # ссылка только в меню
        s.update({"_ssylki_teksta": ["/ceny/"], "robots": "noindex, follow", "_telefony": []})
        self.assertEqual([x["ok"] for x in pr.proverit(sp, s)], [True, False, False])
        sp, _ = pr.razobrat("текст «Рассрочка»")
        self.assertIs(pr.proverit(sp, self.STRANICA)[0]["ok"], False)

    def test_zaglushka_ne_vnesennaya_pravka(self):
        """«Подождите» отвечает 200, и старого текста там нет: это не «внесено», а «не проверено»."""
        sp, _ = pr.razobrat("нет «Акция до 1 декабря»; код 200")
        for tekst in ("Подождите, проверяем ваш браузер", ""):
            self.assertEqual([x["ok"] for x in pr.proverit(sp, dict(self.STRANICA, _tekst=tekst))], [None, True])
        self.assertEqual([x["ok"] for x in pr.proverit(sp, dict(self.STRANICA, _tekst="слово " * 60))], [True, True])

    def test_neizvestno_ne_net(self):
        sp, _ = pr.razobrat("title «А»; текст «Б»; код 200")
        itogi = pr.proverit(sp, {"kod": 503, "itog_kod": 503})
        self.assertEqual([x["ok"] for x in itogi], [None, None, False])
        itogi = pr.proverit(sp[1:2], {"kod": 200, "itog_kod": 200, "title": "А"})
        self.assertIsNone(itogi[0]["ok"])  # текст не снят: неизвестно


class Zhurnal(unittest.TestCase):
    TEKST = ("# Журнал\n\n```\n### П-1 · /primer/ · пример в рамке\nВыложено:\n```\n\n"
             "### П-1 · /a/ · цены\nСтатус: в ТЗ с 2026-12-01\nВыложено:\nIndexNow:\nРобот увидел: 2026-12-05 Яндекс\n\n"
             "### П-2 · /b/ · вопросы\nСтатус: в ТЗ с 2026-12-01\n")

    def test_esli_pusto_i_ramka(self):
        t, chto = zhurnal.zapisat_pole(self.TEKST, "П-1", "Выложено", "2026-12-10")
        self.assertIn("### П-1 · /a/ · цены\nСтатус: в ТЗ с 2026-12-01\nВыложено: 2026-12-10\n", t)
        self.assertIn("```\n### П-1 · /primer/ · пример в рамке\nВыложено:\n```", t)  # пример не тронут
        t2, chto = zhurnal.zapisat_pole(t, "П-1", "Выложено", "2026-12-11")
        self.assertEqual(t2, t)
        self.assertIn("не трогаю", chto)

    def test_dopisat_i_novoe_pole(self):
        t, _ = zhurnal.zapisat_pole(self.TEKST, "П-1", "Робот увидел", "2026-12-08 Google", "dopisat")
        self.assertIn("Робот увидел: 2026-12-05 Яндекс; 2026-12-08 Google", t)
        t, _ = zhurnal.zapisat_pole(t, "П-2", "Выложено", "не позже 2026-12-14", "esli_pusto", ("Статус",))
        self.assertTrue(t.endswith("### П-2 · /b/ · вопросы\nСтатус: в ТЗ с 2026-12-01\nВыложено: не позже 2026-12-14\n"))
        t, chto = zhurnal.zapisat_pole(t, "П-9", "Выложено", "x")
        self.assertIn("блока нет", chto)

    def test_perevody_strok_windows(self):
        papka = Path(tempfile.mkdtemp())
        try:
            put = papka / "zhurnal-pravok.md"
            with open(put, "w", encoding="utf-8", newline="") as f:
                f.write(self.TEKST.replace("\n", "\r\n"))
            zhurnal.zapisat_fayl(put, [("П-2", "Статус", "выложена", "zamenit", ())])
            with open(put, encoding="utf-8", newline="") as f:
                t = f.read()
            self.assertIn("Статус: выложена\r\n", t)
            self.assertNotIn("\r\r", t)
            self.assertEqual(t.count("\r\n"), t.count("\n"))
        finally:
            shutil.rmtree(papka)


class Tz(unittest.TestCase):
    TZ = ("# ТЗ\n\n## Правка 1 (главная) · П-12 · /services/a/\nЧто: блок цен.\nБыло:\n> блока нет\n"
          "Должно стать:\n> Цена от 1 500 ₽\n> Рассрочка\nПризнаки: текст «Цена от 1 500 ₽»\n"
          "Отметка проекта: выложено 2026-12-10, как в ТЗ\n\n## Срочный ремонт\nЧто: вернуть форму.\n\n"
          "## После выкладки: IndexNow\n- https://example.ru/services/a/\n")

    def test_razbor(self):
        punkty = tz_lib.razobrat(self.TZ)
        self.assertEqual([p["vid"] for p in punkty], ["pravka", "remont", "indexnow"])
        p = punkty[0]
        self.assertEqual((p["pravka"], p["adres"], p["nomer_v_tz"]), ("П-12", "/services/a/", 1))
        self.assertEqual(p["polya"]["Должно стать"], "Цена от 1 500 ₽\nРассрочка")
        self.assertEqual(p["polya"]["Было"], "блока нет")
        self.assertIs(tz_lib.najti(punkty, nomer_v_tz=1), p)

    def test_punkt_po_ssylke(self):
        papka = Path(tempfile.mkdtemp())
        try:
            (papka / "razbory" / "2026-12-01").mkdir(parents=True)
            (papka / "razbory" / "2026-12-01" / "tz.md").write_text(self.TZ, encoding="utf-8")
            punkt, put = tz_lib.punkt_po_ssylke("razbory/2026-12-01/tz.md, правка 1 (главная)", papka, "П-99")
            self.assertEqual(punkt["pravka"], "П-12")
            self.assertTrue(put.exists())
        finally:
            shutil.rmtree(papka)


def stranica(url, title, h1="Заголовок", tekst="слово " * 200, kod=200, ceny=1, formy=1, ssylok=20):
    s = dict.fromkeys(sverka_stranic.POLYA, "")
    s.update({"url": url, "kod": kod, "itog_kod": kod, "itog_url": url, "title": title, "h1": h1,
              "h1_shtuk": 1 if h1 else 0, "description": "Описание", "canonical": url, "robots": "",
              "slov": len(tekst.split()), "ssylok": ssylok, "ceny": ceny, "formy": formy,
              "_tekst": tekst, "_ssylki": ["%s/ceny/" % SAYT]})
    return s


class Drejf(unittest.TestCase):
    def izm(self, staraya, novaya):
        st = {k: str(v) for k, v in staraya.items() if not k.startswith("_")}
        return {(x["uroven"], x["pole"].split(" ")[0] if x["pole"].startswith(("слов", "внутр")) else x["pole"])
                for x in sverka_stranic.drejf([novaya], {st["url"]: st})}

    def test_krasnoe_novoe(self):
        u = SAYT + "/a/"
        self.assertIn((sverka_stranic.KRASNOE, "H1 пропал"), self.izm(stranica(u, "Т"), stranica(u, "Т", h1="")))
        self.assertIn((sverka_stranic.KRASNOE, "цены пропали"), self.izm(stranica(u, "Т"), stranica(u, "Т", ceny=0)))
        self.assertIn((sverka_stranic.KRASNOE, "форма пропала"), self.izm(stranica(u, "Т"), stranica(u, "Т", formy=0)))

    def test_zheltoe_slova_i_ssylki(self):
        u = SAYT + "/a/"
        izm = self.izm(stranica(u, "Т"), stranica(u, "Т", tekst="слово " * 80, ssylok=10))
        self.assertIn((sverka_stranic.ZHELTOE, "слов"), izm)
        self.assertIn((sverka_stranic.ZHELTOE, "внутренних"), izm)
        self.assertEqual(self.izm(stranica(u, "Т"), stranica(u, "Т", tekst="слово " * 150, ssylok=16)), set())

    def test_stranica_ne_otvechaet_ne_daet_lozhnyh_propazh(self):
        u = SAYT + "/a/"
        izm = self.izm(stranica(u, "Т"), stranica(u, "", h1="", tekst="", kod=503, ceny=0, formy=0))
        self.assertIn((sverka_stranic.KRASNOE, "код ответа"), izm)
        self.assertNotIn((sverka_stranic.KRASNOE, "цены пропали"), izm)
        self.assertNotIn((sverka_stranic.KRASNOE, "H1 пропал"), izm)

    def test_razbor_cen_form_ssylok(self):
        s = sverka_stranic.razobrat_html(
            '<html><body><h1>Услуга</h1><p>Приём от 1 500 ₽, снимок 900 руб.</p><form></form>'
            '<a href="/ceny/">Цены</a><a href="https://www.example.ru/a/">А</a><a href="tel:+70000000000">т</a>'
            '<a href="https://drugoy.example/">чужой</a></body></html>')
        self.assertEqual((s["ceny"], s["formy"]), (2, 1))
        self.assertEqual(sverka_stranic.vnutrennie_ssylki(s["_ssylki"], SAYT + "/a/"),
                         [SAYT + "/ceny/", "https://www.example.ru/a/"])

    def test_podzagolovki_v_razbore(self):
        """h2 и h3 страницы, без меню, подвала и повторов; «section-header» не меню."""
        s = sverka_stranic.razobrat_html(
            '<html><body><nav><h3>Меню</h3></nav><div class="section-header"><h2>Цены <b>на 2026</b></h2></div>'
            '<h3>Кто лечит</h3><h2>Цены на  2026</h2><h2> </h2><h2>Да | нет</h2><footer><h3>Адрес</h3></footer></body></html>')
        self.assertEqual(s["podzagolovki"], "Цены на 2026 | Кто лечит | Да / нет")

    def test_propali_podzagolovki(self):
        """Переделали страницу и потеряли темы: жёлтое. Две мелочи, старая таблица и переписанный регистр молчат."""
        u = SAYT + "/a/"
        bylo = dict(stranica(u, "Т"), podzagolovki="Цены | Как проходит | Кто лечит | Вопросы | Отзывы | Адрес")

        def pole(podzagolovki, staraya=bylo):
            return [x for x in sverka_stranic.drejf([dict(stranica(u, "Т"), podzagolovki=podzagolovki)],
                                                    {u: {k: str(v) for k, v in staraya.items()}})
                    if x["pole"].startswith("пропали подзаголовки")]

        x = pole("цены | Почему мы | Адрес")
        self.assertEqual([(i["uroven"], i["pole"], i["bylo"]) for i in x],
                         [(sverka_stranic.ZHELTOE, "пропали подзаголовки, 4 из 6", "Как проходит; Кто лечит; Вопросы; Отзывы")])
        self.assertTrue(monitor_vnedreniya._soderzhanie(x[0]["pole"]))
        self.assertEqual(pole("Цены | Как проходит | Кто лечит | Вопросы"), [])
        self.assertEqual(pole("Другое", {k: v for k, v in bylo.items() if k != "podzagolovki"}), [])


def otvechaet(sayt):
    """Вымышленный сервер: {путь: (код, заголовок)} -> замена zaprosit. Чего нет в словаре, то отвечает как "*"."""
    def zaprosit(url, timeout):
        kod, chto = sayt.get("/" + url.split("/", 3)[-1], sayt["*"])
        if kod == 301:
            return kod, {"Location": chto}, b""
        telo = "<html><head><title>%s</title></head><body><h1>%s</h1><p>Приём 1 500 ₽</p></body></html>" % (chto, chto)
        return kod, {"Content-Type": "text/html; charset=utf-8"}, telo.encode("utf-8")
    return mock.patch.object(sverka_stranic, "zaprosit", zaprosit)


class Podlozhnye(unittest.TestCase):
    """Сервер отвечает 200 на любой адрес: страницы нет, а код хороший."""

    def pusk(self, sayt, puti):
        with otvechaet(sayt):
            stroki = [sverka_stranic.proverit(SAYT + x) for x in puti]
            return stroki, sverka_stranic.otmetit_podlozhnye(stroki)

    def test_pustyshka_pomechena_a_zhivaya_net(self):
        stroki, otvety = self.pusk({"/": (200, "Клиника"), "/a/": (200, "Имплантация"), "*": (200, "Страница не найдена")},
                                   ["/", "/a/", "/b/"])
        self.assertEqual([s["itog_kod"] for s in stroki], [200, 200, sverka_stranic.NET_STRANICY])
        self.assertEqual(stroki[2]["zamechaniya"], "страницы нет, а сервер ответил 200")
        self.assertEqual(otvety, {SAYT: "отвечает 200 «Страница не найдена»"})
        spisok, _ = pr.razobrat("код 200; title «Страница не найдена»")
        self.assertEqual([x["ok"] for x in pr.proverit(spisok, stroki[2])], [False, None])

    def test_vernyy_404(self):
        stroki, otvety = self.pusk({"/a/": (200, "Имплантация"), "*": (404, "Страница не найдена")}, ["/a/", "/b/"])
        self.assertEqual(([s["itog_kod"] for s in stroki], otvety), ([200, 404], {}))

    def test_obolochka_stranic_ne_teryaet(self):
        """Без скриптов все страницы на одно лицо, и главная тоже: говорим про 404, страницы не трогаем."""
        stroki, otvety = self.pusk({"*": (200, "Клиника")}, ["/a/", "/b/"])
        self.assertEqual(([s["itog_kod"] for s in stroki], list(otvety)), ([200, 200], [SAYT]))

    def test_perenos_na_glavnuyu(self):
        stroki, otvety = self.pusk({"/": (200, "Клиника"), "/a/": (200, "Имплантация"), "*": (301, SAYT + "/")}, ["/", "/a/"])
        self.assertEqual(([s["itog_kod"] for s in stroki], otvety), ([200, 200], {SAYT: "переносит на %s/" % SAYT}))

    def test_v_sverke(self):
        papka = Path(tempfile.mkdtemp())
        try:
            with otvechaet({"/": (200, "Клиника"), "/robots.txt": (404, ""), "/a/": (200, "Имплантация"), "*": (200, "Нет её")}):
                _, vyvod = tiho(sverka_stranic.main, [SAYT + "/a/", SAYT + "/b/", "--delay", "0", "--out", str(papka / "s.tsv")])
            self.assertIn("Страниц: 2. С ответом 200: 1.", vyvod)
            self.assertIn("Адрес, которого нет: %s отвечает 200 «Нет её». Верный ответ 404" % SAYT, vyvod)
            self.assertIn(sverka_stranic.NET_STRANICY, (papka / "s.tsv").read_text(encoding="utf-8"))
        finally:
            shutil.rmtree(papka)


ZHURNAL_MONITORA = """# Журнал

### ПК-1 · группа «услуга» · цены
Страницы пакета: /services/c/
Контрольные страницы: /k1/, /k2/, /k3/
Условие отката: клики пакета на треть ниже «до» при |z| ≥ 2
Тип и срок: контент

### П-1 · /services/a/ · новый title и цены
Статус: в ТЗ с 2026-12-01
Пакет: нет
Группа и поиск: «услуга а», Яндекс
Признаки: title «Новый заголовок»; текст «Цена от 1 500 ₽»; код 200
Выложено:
IndexNow:

### П-2 · /services/b/ · вопросы
Статус: в ТЗ с 2026-12-01
Пакет: нет
Группа и поиск: «услуга б», Яндекс
Выложено:

### П-3 · /services/c/ · цены
Статус: выложена
Пакет: ПК-1
Группа и поиск: «услуга», Яндекс
Выложено: 2026-12-01
Робот увидел: 2026-12-03 Яндекс
"""


class Monitor(Baza):
    def sayt(self, den):
        """Вымышленный сайт: 13.12 «до», 14.12 правка П-1 выложена, контрольная /k1/ сменила title, у /services/c/ пропал H1."""
        def proverit(url, timeout=20, robots_kesh=None):
            k = tablicy.klyuch_adresa(url)
            if den == 1:
                return stranica(url, "Старый " + k)
            if k == "/services/a":
                return stranica(url, "Новый заголовок", tekst="Цена от 1 500 ₽. " + "слово " * 200)
            if k == "/k1":
                return stranica(url, "Другой title")
            if k == "/services/c":
                return stranica(url, "Старый " + k, h1="")
            return stranica(url, "Старый " + k)
        return proverit

    def test_vylozheno_drejf_i_incidenty(self):
        self.zhurnal(ZHURNAL_MONITORA)
        argv = ["--baza", str(self.koren), "--bez-robots", "--delay", "0"]
        kod, vyvod = tiho(monitor_vnedreniya.main, argv + ["--segodnya", "2026-12-13"], proverit=self.sayt(1))
        self.assertEqual(kod, 0, vyvod)
        self.assertIn("прошлого снимка нет", vyvod)
        kod, vyvod = tiho(monitor_vnedreniya.main, argv + ["--segodnya", "2026-12-14", "--zapisat"], proverit=self.sayt(2))
        self.assertEqual(kod, 3, vyvod)
        papka = self.seo / "dannye" / "monitor"
        svodka = json.loads((papka / "2026-12-14.json").read_text(encoding="utf-8"))
        self.assertTrue(svodka["trevoga"])
        self.assertEqual([z["nomer"] for z in svodka["vylozheno"]], ["П-1"])
        self.assertEqual([z["nomer"] for z in svodka["bez_priznakov"]], ["П-2"])
        drejf = (papka / "2026-12-14.drejf.tsv").read_text(encoding="utf-8")
        self.assertRegex(drejf, r"инцидент\t%s/k1/\ttitle.*контрольная страница ПК-1" % SAYT)
        self.assertRegex(drejf, r"красное\t%s/services/c/\tH1 пропал" % SAYT)
        self.assertRegex(drejf, r"сведения\t%s/services/a/\ttitle.*по ТЗ: П-1" % SAYT)
        t = self.prochitat()
        self.assertIn("Выложено: не позже 2026-12-14 (monitor_vnedreniya.py: признаки совпали)\n"
                      "Кто поставил «Выложено»: monitor_vnedreniya.py 2026-12-14\nIndexNow:", t)
        self.assertIn("### П-1 · /services/a/ · новый title и цены\nСтатус: выложена\n", t)
        self.assertIn("### П-2 · /services/b/ · вопросы\nСтатус: в ТЗ с 2026-12-01\n", t)
        s = sroki_zamerov.sostoyanie(sroki_zamerov.razobrat(t)[0], date(2026, 12, 14))
        self.assertEqual(s["vylozheno"], date(2026, 12, 14))

    def test_priznaki_vernye_do_pravki(self):
        """«код 200» верен и у нетронутой страницы: это не «внесено частично». Что было верно, запоминает день задания."""
        self.zhurnal("".join("### П-%d · /p%d/ · правка\nСтатус: в ТЗ с 2026-12-10\nПризнаки: %s\nВыложено:\n\n" % x for x in (
            (1, 1, "текст «Новая цена»; код 200"), (2, 2, "текст «старое»; текст «Новая цена»"),
            (3, 3, "текст «старое»; код 200"), (4, 4, "текст «Новая цена»; нет «старое»"))))
        teksty = {}

        def proverit(url, timeout=20, robots_kesh=None):
            return stranica(url, "Т", tekst="старое " + teksty.get(tablicy.klyuch_adresa(url), "слово " * 200))

        def den(d):
            kod, vyvod = tiho(monitor_vnedreniya.main, ["--baza", str(self.koren), "--bez-robots", "--delay", "0",
                                                        "--segodnya", d, "--zapisat"], proverit=proverit)
            sv = json.loads((self.seo / "dannye" / "monitor" / (d + ".json")).read_text(encoding="utf-8"))
            return kod, vyvod, {k: [z["nomer"] for z in sv[k]] for k in ("vylozheno", "inache", "zhdut", "bez_priznakov")}
        kod, vyvod, itog = den("2026-12-10")  # день задания: на сайте ничего не меняли
        self.assertEqual((kod, itog), (0, {"vylozheno": [], "inache": [], "zhdut": ["П-1", "П-2", "П-4"],
                                           "bez_priznakov": ["П-3"]}), vyvod)
        self.assertIn("П-3 /p3/ | признаки сошлись, но они были верны уже в день задания", vyvod)
        teksty.update({"/p1": "Новая цена", "/p4": "Новая цена"})
        kod, vyvod, itog = den("2026-12-13")  # П-1 внесли, у П-4 забыли убрать старый текст
        self.assertEqual(itog, {"vylozheno": ["П-1"], "inache": ["П-4"], "zhdut": ["П-2"], "bez_priznakov": ["П-3"]}, vyvod)
        self.assertEqual(self.prochitat().count("Выложено: не позже 2026-12-13"), 1)

    def test_priznaki_bez_dnya_zadaniya(self):
        """В день задания не сверяли: один «код 200» всё равно не значит, что правку начали."""
        self.zhurnal("### П-1 · /a/ · правка\nСтатус: в ТЗ с 2026-12-01\n"
                     "Признаки: текст «Новая цена»; ссылка /ceny/; код 200\nВыложено:\n")
        kod, vyvod = tiho(monitor_vnedreniya.main, ["--baza", str(self.koren), "--bez-robots", "--delay", "0",
                                                    "--segodnya", "2026-12-14"], proverit=self.sayt(1))
        self.assertIn("Ждёт выкладки: П-1 /a/, в ТЗ 13 дн.", vyvod)
        self.assertNotIn("Внесено иначе или частично", vyvod)

    def test_zakrytaya_stranica_v_pervom_snimke(self):
        """Страница закрыта давно, сравнивать не с чем: говорим сразу, тревога один раз."""
        self.zhurnal("### П-1 · /a/ · открыть\nСтатус: в ТЗ с 2026-12-13\nПризнаки: показ в поиске разрешён\nВыложено:\n")

        def proverit(url, timeout=20, robots_kesh=None):
            s = stranica(url, "Т")
            s.update({"robots": "noindex", "zamechaniya": "нет canonical; запрет индексации"})
            return s
        argv = ["--baza", str(self.koren), "--bez-robots", "--delay", "0", "--segodnya"]
        for d, zhdem in (("2026-12-13", 3), ("2026-12-14", 0)):
            kod, vyvod = tiho(monitor_vnedreniya.main, argv + [d], proverit=proverit)
            self.assertEqual(kod, zhdem, vyvod)
            self.assertIn("Закрыто от поиска или не открывается: %s/a/ | запрет индексации | в ТЗ П-1" % SAYT, vyvod)
            self.assertIn("Ждёт выкладки: П-1", vyvod)

    def test_chuzhoy_canonical_v_pervom_snimke(self):
        """Страница отдаёт себя за другую: в поиске её нет, хотя открывается. Своя, со слэшем или без, молчит."""
        self.zhurnal("### П-1 · /a/ · правка\nСтатус: в ТЗ с 2026-12-13\nПризнаки: текст «Новое»\nВыложено:\n")
        for svoy, zhdem in (("https://chuzhoy.example/a/", 3), (SAYT + "/a", 0)):
            shutil.rmtree(self.seo / "dannye", ignore_errors=True)
            telo = ("<html><head><title>Т</title><link rel='canonical' href='%s'></head><body><h1>Х</h1>%s</body></html>"
                    % (svoy, "слово " * 80)).encode("utf-8")
            with mock.patch.object(sverka_stranic, "zaprosit",
                                   return_value=(200, {"Content-Type": "text/html; charset=utf-8"}, telo)):
                kod, vyvod = tiho(monitor_vnedreniya.main, ["--baza", str(self.koren), "--bez-robots", "--delay", "0",
                                                            "--segodnya", "2026-12-13"],
                                  proverit=lambda url, *_, **__: sverka_stranic.proverit(url))
            self.assertEqual(kod, zhdem, vyvod)
            self.assertEqual("canonical на другой адрес" in vyvod, zhdem == 3, vyvod)

    def test_stranica_stala_pustyshkoy(self):
        """Страница пропала, а сервер отвечает 200: красное, как при коде 404. Закрытых больше 15: сказано, сколько ещё."""
        (self.seo / "etalon-url.tsv").write_text("url\n/a/\n" + "".join("/n%d/\n" % i for i in range(17)), encoding="utf-8")
        a = mock.Mock(baza=str(self.koren), zhurnal=None, papka=None, etalon=None, sayt=SAYT, top5=None, max=150,
                      bez_robots=True, delay=0, timeout=5, zapisat=False)
        sayt = {"/": (200, "Клиника"), "/a/": (200, "Имплантация"), "*": (404, "Нет её")}
        sayt.update({"/n%d/" % i: (200, "Услуга %d" % i) for i in range(17)})
        vyshlo = []
        for den in ("2026-12-13", "2026-12-14"):
            a.segodnya = den
            with otvechaet(sayt):
                vyshlo.append(tiho(monitor_vnedreniya.zapusk, a, srok=lambda *x: None))
            sayt = {"/": (200, "Клиника"), "*": (200, "Нет её")}  # назавтра страницы пропали
        self.assertEqual(vyshlo[0][0], 0, vyshlo[0][1])
        self.assertNotIn("закрыто от поиска", vyshlo[0][1])
        kod, vyvod = vyshlo[1]
        self.assertEqual(kod, 3, vyvod)
        self.assertIn("[красное] %s/a/ | код ответа: «200» -> «200, но страницы нет»" % SAYT, vyvod)
        self.assertIn("Сейчас закрыто от поиска или не открывается: 18 из 18 страниц", vyvod)
        self.assertIn("… ещё 3, все в 2026-12-14.json", vyvod)
        self.assertIn("Адрес, которого нет: %s отвечает 200 «Нет её»" % SAYT, vyvod)

    def test_karta_sayta_ne_stranica(self):
        """Правка карты сайта: заголовков у файла нет, текст есть, признаки по нему проверяются."""
        telo = "<urlset><url><loc>%s/a/</loc></url></urlset>" % SAYT
        with mock.patch.object(sverka_stranic, "zaprosit", return_value=(
                200, {"Content-Type": "application/xml; charset=utf-8", "X-Robots-Tag": "noindex"}, telo.encode("utf-8"))):
            s = sverka_stranic.proverit(SAYT + "/sitemap.xml")
        self.assertEqual((s["itog_kod"], s["zamechaniya"]), (200, ""))
        spisok, oshibki = pr.razobrat("текст «/a/»; нет «/staraya/»")
        self.assertEqual(([x["ok"] for x in pr.proverit(spisok, s)], oshibki), ([True, True], []))

    def test_srok_sertifikata(self):
        """Истёк: красное, код 3 и тревога для сторожа. Осталось мало: жёлтое. Порядок: одна строка."""
        self.zhurnal(ZHURNAL_MONITORA)
        a = mock.Mock(baza=str(self.koren), zhurnal=None, papka=None, etalon=None, sayt=SAYT, top5=None, max=150,
                      bez_robots=True, delay=0, timeout=5, zapisat=False, segodnya="2026-12-13")
        den = date(2026, 12, 13)
        for do, kod_zhdem, slova in ((date(2027, 2, 1), 0, "Сертификат сайта действует до 2027-02-01, осталось 50 дн."),
                                     (date(2026, 12, 20), 0, "[жёлтое] сертификат сайта действует до 2026-12-20"),
                                     (date(2026, 12, 10), 3, "[красное] сертификат сайта истёк 2026-12-10")):
            def srok(sayt, segodnya):
                return sertifikat.ocenit("example.ru", date(2026, 11, 3), do, segodnya)
            kod, vyvod = tiho(monitor_vnedreniya.zapusk, a, self.sayt(1), srok)
            self.assertEqual(kod, kod_zhdem, vyvod)
            self.assertIn(slova, vyvod)
            self.assertNotIn("..", vyvod.split("Снимок:")[0])
            self.assertEqual(storozh.monitor(self.seo)[:2], (den, kod_zhdem == 3))
        # Сертификат на шесть дней: четыре дня до конца это ещё порядок.
        self.assertEqual(sertifikat.ocenit("a", date(2026, 12, 11), date(2026, 12, 17), den)["uroven"], "")
        self.assertEqual(sertifikat.hozyain("https://Клиника.рф/uslugi/"), "xn--80apagcdp.xn--p1ai")
        self.assertIsNone(sertifikat.srok(""))

    def test_zagolovok_bez_adresa(self):
        """«весь сайт», «sitemap.xml» и три адреса сразу: чужую страницу не проверяем и «Выложено» не ставим."""
        self.zhurnal("# Журнал\n" + "".join(
            "\n### П-%d · %s · правка\nСтатус: в ТЗ с 2026-12-01\nГруппа и поиск: «услуга», Яндекс\n"
            "Признаки: код 200\nВыложено:\n" % (i, z) for i, z in enumerate(
                ("весь сайт", "sitemap.xml", "/x/, /y/", "example.ru/c/"), start=1)))
        otkryvali = []

        def proverit(url, timeout=20, robots_kesh=None):
            otkryvali.append(url)
            return stranica(url, "Т")
        kod, vyvod = tiho(monitor_vnedreniya.main, ["--baza", str(self.koren), "--bez-robots", "--delay", "0",
                                                    "--segodnya", "2026-12-14", "--zapisat"], proverit=proverit)
        self.assertEqual((kod, otkryvali), (0, [SAYT + "/c/"]), vyvod)
        for nachalo in ("П-1 весь сайт", "П-2 sitemap.xml", "П-3 /x/, /y/"):
            self.assertIn("Не проверено: %s | в заголовке правки нет одного адреса страницы" % nachalo, vyvod)
        self.assertEqual(self.prochitat().count("Выложено: не позже 2026-12-14"), 1)  # только П-4

    def test_sayt_ne_otkryvaetsya(self):
        """Сбой сети не становится прошлым снимком, с которым сравнят сайт в следующий раз."""
        self.zhurnal(ZHURNAL_MONITORA)
        argv = ["--baza", str(self.koren), "--bez-robots", "--delay", "0", "--zapisat"]
        papka = self.seo / "dannye" / "monitor"
        tiho(monitor_vnedreniya.main, argv + ["--segodnya", "2026-12-13"], proverit=self.sayt(1))
        do = self.prochitat()

        def molchit(url, timeout=20, robots_kesh=None):
            return stranica(url, "", h1="", tekst="", kod="oshibka", ceny=0, formy=0, ssylok=0)
        kod, vyvod = tiho(monitor_vnedreniya.main, argv + ["--segodnya", "2026-12-14"], proverit=molchit)
        self.assertEqual(kod, 3, vyvod)
        self.assertIn("не открывается: без ответа 100% страниц", vyvod)
        self.assertEqual(sorted(f.name for f in papka.glob("2026-12-14*")), [])
        self.assertEqual(self.prochitat(), do)
        kod, vyvod = tiho(monitor_vnedreniya.main, argv + ["--segodnya", "2026-12-15"], proverit=self.sayt(1))
        self.assertEqual(kod, 0, vyvod)
        self.assertEqual(json.loads((papka / "2026-12-15.json").read_text(encoding="utf-8"))["proshlyy_snimok"],
                         "2026-12-13.tsv")

    def test_nichego_ne_otkryvali(self):
        """Ноль проверенных страниц это не «спокойно» и не снимок."""
        self.zhurnal("### П-1 · весь сайт · телефон\nСтатус: в ТЗ с 2026-12-01\nПризнаки: код 200\nВыложено:\n")
        argv = ["--baza", str(self.koren), "--bez-robots", "--delay", "0", "--segodnya", "2026-12-14", "--zapisat"]
        kod, vyvod = tiho(monitor_vnedreniya.main, argv, proverit=self.sayt(1))
        self.assertEqual(kod, 3, vyvod)
        self.assertIn("Ни одной страницы не открывали, снимка нет", vyvod)
        self.assertIn("Не проверено: П-1 весь сайт", vyvod)
        self.assertFalse((self.seo / "dannye" / "monitor").exists())
        self.zhurnal(ZHURNAL_MONITORA)
        (self.seo / "profil.md").write_text("# Профиль\n", encoding="utf-8")
        kod, vyvod = tiho(monitor_vnedreniya.main, argv, proverit=self.sayt(1))
        self.assertEqual(kod, 3, vyvod)
        self.assertIn("неизвестен адрес сайта", vyvod)
        self.assertFalse((self.seo / "dannye" / "monitor").exists())

    def test_nepolnyy_snimok_ne_osnova(self):
        papka = self.seo / "monitor"
        papka.mkdir()
        (papka / "2026-12-14.tsv").write_text("url\n", encoding="utf-8")
        (papka / "2026-12-14.json").write_text('{"obhod_nepolnyy": true}', encoding="utf-8")
        (papka / "2026-12-14.drejf.tsv").write_text("url\n", encoding="utf-8")
        den = date(2026, 12, 15)
        self.assertEqual(monitor_vnedreniya.proshlyy_snimok(papka, den).name, "2026-12-14.tsv")  # другого нет
        (papka / "2026-12-10.tsv").write_text("url\n", encoding="utf-8")
        self.assertEqual(monitor_vnedreniya.proshlyy_snimok(papka, den).name, "2026-12-10.tsv")
        self.assertIsNone(monitor_vnedreniya.proshlyy_snimok(papka, date(2026, 12, 10)))

    def test_otmetka_proekta_daet_datu(self):
        self.assertEqual(monitor_vnedreniya.znachenie_vylozheno("выложено 2026-12-10, как в ТЗ", date(2026, 12, 14)),
                         "2026-12-10 (отметка проекта, признаки совпали при сверке)")
        self.assertTrue(monitor_vnedreniya.znachenie_vylozheno("выложено 2026-12-20", date(2026, 12, 14))
                        .startswith("не позже 2026-12-14"))

    def test_priznaki_iz_tz(self):
        (self.seo / "razbory" / "2026-12-01").mkdir(parents=True)
        (self.seo / "razbory" / "2026-12-01" / "tz.md").write_text(
            "## Правка 1 · П-2 · /services/b/\nПризнаки: текст «Вопросы и ответы»\nОтметка проекта: выложено 2026-12-09\n",
            encoding="utf-8")
        p = sroki_zamerov.razobrat("### П-2 · /services/b/ · вопросы\nТЗ: razbory/2026-12-01/tz.md, правка 1\n")[0]
        self.assertEqual(monitor_vnedreniya.priznaki_pravki(p, self.seo),
                         ("текст «Вопросы и ответы»", "ТЗ", "выложено 2026-12-09"))


ZHURNAL_ROBOTA = """# Журнал

### П-1 · /services/a/ · новый title
Статус: выложена
Группа и поиск: «услуга а», Яндекс
Признаки: title «Новый заголовок страницы услуги»
Выложено: 2026-12-01
Переобход: 2026-12-01, заявка принята
Робот увидел:

### П-2 · /services/b/ · вопросы
Статус: выложена
Группа и поиск: «услуга б», Яндекс
Выложено: 2026-11-20
Робот увидел:

### П-3 · /services/c/ · цены
Статус: выложена
Группа и поиск: «услуга в», Яндекс и Google
Признаки: текст «Цена от 1 500 ₽»
Выложено: 2026-12-02
Робот увидел:
"""


class ImyaSayta(Baza):
    """Адрес сайта берём из профиля, но имя, которое только обсуждают, может быть чужим сайтом."""

    def test_nekuplennoe_imya_ne_adres(self):
        profil = self.seo / "profil.md"
        for skazano, zhdyom in (
                ("https://klinika.ru/", "https://klinika.ru/"),
                ("klinika.ru, основной; старый domen.ru ведёт сюда", "klinika.ru"),
                ("https://klinika.ru/, старого домена нет", "https://klinika.ru/"),
                ("нет, совет: novaya.рф", ""), ("пока нет. Предлагаем novaya.ru", ""),
                ("варианты: odin.ru, dva.ru", ""), ("novaya.ru, ещё не куплен", ""),
                ("novaya.ru (не оформлено)", ""), ("", "")):
            profil.write_text("## Сайт\n- Домен и главное зеркало: %s\n" % skazano, encoding="utf-8")
            self.assertEqual(monitor_vnedreniya.sayt_iz_profilya(self.seo), zhdyom, skazano)


class RobotUvidel(Baza):
    def test_title_v_poiske_i_zveno2(self):
        self.zhurnal(ZHURNAL_ROBOTA)
        insearch = self.seo / "insearch.tsv"
        insearch.write_text("url\ttitle\tlast_access\n"
                            "%s/services/a/\tНовый заголовок страницы услуги\t2026-12-05\n"
                            "%s/services/b/\tВопросы\t2026-11-10\n" % (SAYT, SAYT), encoding="utf-8")
        gsc = self.seo / "gsc.tsv"
        gsc.write_text("url\tverdict\tcoverageState\tlastCrawlTime\n"
                       "%s/services/c/\tPASS\tSubmitted and indexed\t2026-12-06T10:00:00Z\n" % SAYT, encoding="utf-8")
        kod, vyvod = tiho(robot_uvidel.main, ["--baza", str(self.koren), "--vebmaster", str(insearch), "--gsc", str(gsc),
                                              "--segodnya", "2026-12-14", "--zapisat"])
        self.assertEqual(kod, 3, vyvod)  # П-2: 24 дня без робота, звено 2
        self.assertIn("звено 2", vyvod)
        t = self.prochitat()
        self.assertIn("Робот увидел: 2026-12-05 Яндекс (robot_uvidel.py: title в поиске совпал", t)
        self.assertIn("2026-12-06 Google (robot_uvidel.py: проверка адреса Search Console", t)
        pravki = sroki_zamerov.razobrat(t)
        s1 = sroki_zamerov.sostoyanie(pravki[0], date(2026, 12, 14))
        self.assertEqual(s1["robot"], {"Яндекс": date(2026, 12, 5)})
        self.assertEqual(s1["robot_otkloneno"], [])
        s3 = sroki_zamerov.sostoyanie(pravki[2], date(2026, 12, 14))
        self.assertEqual(s3["robot"], {"Яндекс": None, "Google": date(2026, 12, 6)})

    def test_zagolovok_bez_adresa(self):
        """Дату главной страницы нельзя приписать правке «sitemap.xml»."""
        zh = self.zhurnal("### П-1 · sitemap.xml · новая карта\nСтатус: выложена\nГруппа и поиск: «услуга», Яндекс\n"
                          "Выложено: 2026-11-20\nРобот увидел:\n")
        do = zh.read_text(encoding="utf-8")
        insearch = self.seo / "insearch.tsv"
        insearch.write_text("url\ttitle\tlast_access\n%s/\tГлавная\t2026-12-05\n" % SAYT, encoding="utf-8")
        kod, vyvod = tiho(robot_uvidel.main, ["--baza", str(self.koren), "--vebmaster", str(insearch),
                                              "--segodnya", "2026-12-14", "--zapisat"])
        self.assertEqual(kod, 3, vyvod)
        self.assertIn("допиши карточку", vyvod)
        self.assertNotIn("звено 2", vyvod)
        self.assertEqual(self.prochitat(), do)

    def test_staraya_versiya_i_obhod(self):
        vyl = date(2026, 12, 1)
        svid = [{"data": date(2026, 12, 4), "vid": "poisk", "title": "Старый заголовок", "istochnik": "страницы в поиске"},
                {"data": date(2026, 12, 3), "vid": "obhod", "title": None, "kod": "200", "istochnik": "обход"}]
        r = robot_uvidel.reshit_yandex(vyl, "Новый заголовок страницы", svid)
        self.assertEqual(r["status"], robot_uvidel.STARAYA)
        r = robot_uvidel.reshit_yandex(vyl, None, svid[1:])
        self.assertEqual((r["status"], r["data"]), (robot_uvidel.UVIDEL, date(2026, 12, 3)))
        r = robot_uvidel.reshit_yandex(vyl, None, [dict(svid[1], kod="404")])
        self.assertEqual(r["status"], robot_uvidel.NE_VIDNO)
        self.assertIn("404", r["sposob"])
        r = robot_uvidel.reshit_yandex(vyl, None, [dict(svid[1], data=date(2026, 11, 20))])
        self.assertIn("после выкладки обхода нет", r["sposob"])

    def test_zapis_obhoda_prinimaetsya_srokami(self):
        znach = ("2026-12-03 Яндекс (robot_uvidel.py: обход после выкладки с ответом 200 (история обхода "
                 "Вебмастера), title в поиске ещё не сверен)")
        roboty, otkl = sroki_zamerov.roboty_iz(znach, ["Яндекс"], date(2026, 12, 1), date(2026, 12, 14))
        self.assertEqual((roboty, otkl), ({"Яндекс": date(2026, 12, 3)}, []))

    def test_obrezannyy_title(self):
        self.assertTrue(robot_uvidel.sovpadaet_title("Новый заголовок страницы услуги…", "Новый заголовок страницы услуги в Городе"))
        self.assertFalse(robot_uvidel.sovpadaet_title("Новый…", "Новый заголовок"))

    def test_search_api_tolko_s_klyuchom_i_limitom(self):
        self.zhurnal(ZHURNAL_ROBOTA)
        vyzovy = []

        def api(zapros, skilly, region=None):
            vyzovy.append(zapros)
            return [{"url": SAYT + "/services/c/", "title": "Цены", "snippet": "Приём: цена от 1 500 ₽ за визит"}]

        argv = ["--baza", str(self.koren), "--segodnya", "2026-12-14", "--search-api", "--limit", "1", "--json"]
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("YANDEX_AI_API_KEY", None)
            kod, vyvod = tiho(robot_uvidel.main, argv, search_api=api)
        self.assertEqual(vyzovy, [])
        self.assertIn("ключа YANDEX_AI_API_KEY", vyvod)
        with mock.patch.dict(os.environ, {"YANDEX_AI_API_KEY": "test"}):
            kod, vyvod = tiho(robot_uvidel.main, argv, search_api=api)
        self.assertEqual(len(vyzovy), 1)  # --limit 1
        itogi = json.loads(vyvod)["itogi"]
        po = {(z["nomer"], z["poiskovik"]): z for z in itogi}
        # вызов ушёл на первую правку без данных; П-1 ждёт title, в ответе заглушки его нет
        self.assertEqual(vyzovy[0], "url:%s/services/a/" % SAYT)
        self.assertNotEqual(po[("П-1", "Яндекс")]["status"], robot_uvidel.UVIDEL)

    def test_search_api_fragment(self):
        r = robot_uvidel.reshit_vydacha([{"url": SAYT + "/services/c/", "title": "Цены",
                                          "snippet": "Приём: цена от 1 500 ₽ за визит"}],
                                        "/services/c", None, ["Цена от 1 500 ₽"], date(2026, 12, 14))
        self.assertEqual((r["status"], r["data"]), (robot_uvidel.UVIDEL, date(2026, 12, 14)))


ZHURNAL_PAKETA = """# Журнал

### ПК-1 · группа «услуга» · цены
Гипотеза пакета: клики группы в Google +30–60 % к D+28
Страницы пакета: /p1/, /p2/
Контрольные страницы: /k1/, /k2/, /k3/
Условие отката: клики пакета на треть ниже «до» при |z| ≥ 2
Тип и срок: контент

### П-1 · /p1/ · цены
Статус: выложена
Пакет: ПК-1
Группа и поиск: «услуга», Google
Выложено: 2026-10-01
Робот увидел: 2026-10-03 Google

### П-2 · /p2/ · цены
Статус: выложена
Пакет: ПК-1
Группа и поиск: «услуга», Google
Выложено: 2026-10-01
Робот увидел: 2026-10-02 Google

### ПК-2 · группа «другая» · вопросы
Страницы пакета: /q1/
Контрольные страницы: /k1/, /k2/, /k3/
Тип и срок: контент

### П-3 · /q1/ · вопросы
Статус: выложена
Пакет: ПК-2
Группа и поиск: «другая», Google
Выложено: 2026-10-01
Робот увидел:
"""


def ryad_po_dnyam(put, s, po, kliki):
    """Дневной ряд «дата × страница»: kliki(дата, путь) -> клики; показы в 10 раз больше."""
    with open(put, "w", encoding="utf-8") as f:
        f.write("date\tpage\tclicks\timpressions\n")
        d = s
        while d <= po:
            for u in ("/p1/", "/p2/", "/q1/", "/k1/", "/k2/", "/k3/"):
                k = kliki(d, u)
                f.write("%s\t%s%s\t%d\t%d\n" % (d.isoformat(), SAYT, u, k, 10 * k))
            d += timedelta(days=1)


class ZamerPaketa(Baza):
    def zapusk(self, kliki, *dop, s=date(2026, 7, 1)):
        self.zhurnal(ZHURNAL_PAKETA)
        ryad = self.seo / "gsc-date-page.tsv"
        ryad_po_dnyam(ryad, s, date(2026, 11, 9), kliki)
        return tiho(zamer_paketa.main, ["--baza", str(self.koren), "--google", str(ryad), "--srok", "28",
                                        "--segodnya", "2026-11-10", "--json"] + list(dop))

    def test_rost_fayl_i_zapis(self):
        def kliki(d, u):
            if u in ("/p1/", "/p2/") and d >= date(2026, 10, 3):
                return 12
            return 5
        kod, vyvod = self.zapusk(kliki, "--zapisat")
        self.assertEqual(kod, 0, vyvod)
        pakety = {z["paket"]: z for z in json.loads(vyvod)["pakety"]}
        g = pakety["ПК-1"]["poiskoviki"]["Google"]
        self.assertEqual(g["kod"], "rost")
        self.assertEqual(g["okna"]["posle"], ["2026-10-03", "2026-10-30"])
        self.assertEqual(g["okna"]["do"], ["2026-09-03", "2026-09-30"])  # «до» кончается накануне выкладки
        self.assertEqual(g["summy"]["paket"]["do"]["kliki"], 280)
        self.assertEqual(g["summy"]["paket"]["posle"]["kliki"], 672)
        self.assertEqual(pakety["ПК-2"]["poiskoviki"]["Google"]["kod"], "zhdem_robota")
        self.assertTrue((self.seo / "zamery" / "PK-1_D28.json").exists())
        self.assertFalse((self.seo / "zamery" / "PK-2_D28.json").exists())
        t = self.prochitat()
        karta = sroki_zamerov.razobrat_vse(t)[1]["ПК-1"]
        d28 = karta["polya"]["D+28"]
        self.assertTrue(d28.startswith("2026-11-10 Google: клики пакета 280 → 672"), d28)
        self.assertIn("файл zamery/PK-1_D28.json", d28)
        otm = sroki_zamerov.otmetka_polya(d28, date(2026, 11, 10))
        self.assertEqual((otm["vid"], otm["fayl"]), ("снят", True))
        s = sroki_zamerov.sostoyanie(sroki_zamerov.razobrat(t)[0], date(2026, 11, 10))
        self.assertEqual(s["zamery"][28]["Google"], "снят")

    def test_padenie_daet_otkat(self):
        def kliki(d, u):
            if u in ("/p1/", "/p2/") and d >= date(2026, 10, 3):
                return 2
            return 8
        kod, vyvod = self.zapusk(kliki)
        g = {z["paket"]: z for z in json.loads(vyvod)["pakety"]}["ПК-1"]["poiskoviki"]["Google"]
        self.assertEqual(g["kod"], "padenie")
        self.assertTrue(g["otkat_po_umolchaniyu"])
        self.assertEqual(kod, 3)

    def test_ryad_ne_pokryvaet_okno(self):
        kod, vyvod = self.zapusk(lambda d, u: 5, s=date(2026, 9, 20))
        g = {z["paket"]: z for z in json.loads(vyvod)["pakety"]}["ПК-1"]["poiskoviki"]["Google"]
        self.assertEqual(g["kod"], "net_dannyh")
        self.assertIn("неизвестно, а не ноль", g["prichina"])
        self.assertFalse((self.seo / "zamery" / "PK-1_D28.json").exists())

    def test_propusk_mezhdu_vygruzkami_ne_nol(self):
        """Сайт открывают по запросу: между двумя выгрузками дни могли пропасть."""
        def kliki(d, u):
            return 12 if u in ("/p1/", "/p2/") and d >= date(2026, 10, 3) else 5
        self.zhurnal(ZHURNAL_PAKETA)
        celyy, arhiv, dogruzka = (self.seo / n for n in ("celyy.tsv", "arhiv.tsv", "dogruzka.tsv"))
        ryad_po_dnyam(celyy, date(2026, 7, 1), date(2026, 11, 9), kliki)
        stroki = celyy.read_text(encoding="utf-8").splitlines(keepends=True)
        arhiv.write_text("".join(s for s in stroki if not "2026-10-08" <= s[:10] <= "2026-10-20"), encoding="utf-8")
        dogruzka.write_text(stroki[0] + "".join(s for s in stroki[1:] if "2026-10-01" <= s[:10] <= "2026-10-25"
                                                and "/q1/" not in s), encoding="utf-8")

        def sud(*ryady):
            kod, vyvod = tiho(zamer_paketa.main, ["--baza", str(self.koren), "--google"] + [str(r) for r in ryady] +
                              ["--srok", "28", "--segodnya", "2026-11-10", "--json"])
            return {z["paket"]: z for z in json.loads(vyvod)["pakety"]}["ПК-1"]["poiskoviki"]["Google"]
        g = sud(arhiv)
        self.assertEqual(g["kod"], "net_dannyh")
        self.assertIn("в ряду нет дней 2026-10-08..2026-10-20 (страниц 5)", g["prichina"])
        g = sud(arhiv, dogruzka)
        self.assertEqual((g["kod"], g["summy"]), ("rost", sud(celyy)["summy"]))  # общие дни не сложились дважды
        self.assertTrue(any("второй раз не считаем" in z for z in g["zamechaniya"]), g["zamechaniya"])
        arhiv.write_text("".join(s for s in stroki if s[:10] != "2026-10-08"), encoding="utf-8")
        g = sud(arhiv)
        self.assertEqual(g["kod"], "rost")
        self.assertTrue(any("2026-10-08" in z for z in g["zamechaniya"]), g["zamechaniya"])

    def test_snyatuyu_pravku_ne_sudim(self):
        """Проект внёс половину: «снятая» правка не разбавляет суд и не держит его."""
        dopisat = """
### П-9 · /q2/ · цены
Статус: %s
Пакет: ПК-1
Группа и поиск: «услуга», Google
Выложено:
Итог: %s
"""
        self.zhurnal(ZHURNAL_PAKETA.replace("Страницы пакета: /p1/, /p2/", "Страницы пакета: /p1/, /p2/, /q2/") + dopisat % ("закрыта", "снята, проект не внёс"))
        ryad = self.seo / "r.tsv"
        ryad_po_dnyam(ryad, date(2026, 7, 1), date(2026, 11, 9), lambda d, u: 12 if u in ("/p1/", "/p2/") and d >= date(2026, 10, 3) else 5)
        argv = ["--baza", str(self.koren), "--google", str(ryad), "--srok", "28", "--segodnya", "2026-11-10", "--json"]
        for dop in ([], ["--paket", "ПК-1"]):
            pk1 = {z["paket"]: z for z in json.loads(tiho(zamer_paketa.main, argv + dop)[1])["pakety"]}["ПК-1"]
            self.assertEqual(pk1["poiskoviki"]["Google"]["kod"], "rost", dop)
            self.assertFalse([u for u in pk1["stranicy_paketa"] if "q2" in u], dop)
        self.zhurnal(ZHURNAL_PAKETA + dopisat % ("в ТЗ с 2026-09-20", ""))
        pk1 = {z["paket"]: z for z in json.loads(tiho(zamer_paketa.main, argv)[1])["pakety"]}["ПК-1"]
        self.assertIn("не выложены П-9", pk1["poiskoviki"]["Google"]["prichina"])

    def test_pravki_bez_paketa_i_bez_adresa(self):
        self.zhurnal(ZHURNAL_PAKETA + """
### П-4 · /z/ · цены
Статус: выложена
Группа и поиск: «третья», Google
Выложено: 2026-10-01

### П-5 · /y/ · ремонт формы
Статус: выложена
Пакет: нет
Выложено: 2026-10-01

### П-6 · весь сайт · телефон в шапке
Статус: выложена
Пакет: ПК-3
Группа и поиск: «третья», Google
Выложено: 2026-10-01
Робот увидел: 2026-10-02 Google
""")
        argv = ["--baza", str(self.koren), "--srok", "28", "--segodnya", "2026-11-10"]
        kod, vyvod = tiho(zamer_paketa.main, argv + ["--json", "--zapisat"])
        dannye = json.loads(vyvod)
        self.assertEqual([z["nomer"] for z in dannye["bez_paketa"]], ["П-4"])  # «Пакет: нет» это решение
        pk3 = {z["paket"]: z for z in dannye["pakety"]}["ПК-3"]
        self.assertEqual(pk3["stranicy_paketa"], [])  # не главная
        self.assertEqual(pk3["poiskoviki"]["Google"]["kod"], "net_dannyh")
        self.assertIn("нет ни одного адреса", pk3["poiskoviki"]["Google"]["prichina"])
        kod, vyvod = tiho(zamer_paketa.main, argv)
        self.assertEqual(kod, 0, vyvod)
        self.assertIn("поле «Пакет» пустое, их скрипт не судит: П-4 /z/.", vyvod)
        self.assertNotIn("не судит", tiho(zamer_paketa.main, argv + ["--paket", "ПК-1"])[1])

    def test_pravlennaya_kontrolnaya_vyhodit_iz_sravneniya(self):
        """Следующую услугу взяли, не дожидаясь суда: с дня выкладки её страница уже не мерило."""
        ryad = self.seo / "r.tsv"
        ryad_po_dnyam(ryad, date(2026, 7, 1), date(2026, 11, 9),
                      lambda d, u: 12 if u in ("/p1/", "/p2/") and d >= date(2026, 10, 3) else 5)
        for vylozheno, robot, kod, vyshli in (
                ("2026-10-20", "2026-10-22", "malo_dannyh", ["/k1"]),  # внутри окна «после»
                ("2026-08-25", "2026-09-10", "malo_dannyh", ["/k1"]),  # выложена раньше, робот увидел внутри «до»
                ("2026-11-05", "2026-11-07", "rost", None),  # после окон: сравнение честное
                ("2026-08-01", "2026-08-03", "rost", None)):  # задолго до окон
            self.zhurnal(ZHURNAL_PAKETA + """
### П-7 · /k1/ · цены
Статус: выложена
Пакет: ПК-4
Группа и поиск: «третья», Google
Выложено: %s
Робот увидел: %s Google
""" % (vylozheno, robot))
            _, vyvod = tiho(zamer_paketa.main, ["--baza", str(self.koren), "--google", str(ryad), "--srok", "28",
                                                "--segodnya", "2026-11-10", "--json", "--paket", "ПК-1"])
            g = json.loads(vyvod)["pakety"][0]["poiskoviki"]["Google"]
            self.assertEqual((g["kod"], g.get("vyshli_iz_kontrolya")), (kod, vyshli), vylozheno)
            self.assertEqual("из сравнения вышли" in " ".join(g["zamechaniya"]), bool(vyshli), vylozheno)

    def test_prazdniki_v_okne(self):
        """Правки декабря: на D+28 «рано судить» и срок закрыт, итог в феврале; падение не прячем."""
        zh = ZHURNAL_PAKETA.replace("2026-10-01", "2026-12-11").replace("2026-10-0", "2026-12-1")
        ryad = self.seo / "r.tsv"

        def sud(posle, srok, segodnya, *dop, zhurnal=zh):
            self.zhurnal(zhurnal)
            ryad_po_dnyam(ryad, date(2026, 7, 1), date(2027, 3, 1),
                          lambda d, u: posle if u in ("/p1/", "/p2/") and d >= date(2026, 12, 13) else 6)
            kod, vyvod = tiho(zamer_paketa.main, ["--baza", str(self.koren), "--google", str(ryad), "--srok", srok,
                                                  "--segodnya", segodnya, "--json", "--paket", "ПК-1"] + list(dop))
            return json.loads(vyvod)["pakety"][0]["poiskoviki"]["Google"]
        g = sud(14, "28", "2027-01-20", "--zapisat")
        self.assertEqual((g["kod"], g["itog_zhurnala"]), ("rano_sudit", "рано судить"))
        self.assertIn("новогодние праздники 31.12–08.01.2027; пока выходит «рост», судим на D+56, 2027-02-07", g["prichina"])
        d28 = sroki_zamerov.razobrat_vse(self.prochitat())[1]["ПК-1"]["polya"]["D+28"]
        self.assertIn(": рано судить, файл zamery/PK-1_D28.json", d28)
        s = sroki_zamerov.sostoyanie(sroki_zamerov.razobrat(self.prochitat())[0], date(2027, 1, 20))
        self.assertEqual((s["zamery"][28]["Google"], s["zakryta"]), ("снят", False))
        self.assertEqual(sud(2, "28", "2027-01-20")["kod"], "padenie")
        g = sud(14, "56", "2027-02-20")
        self.assertEqual(g["kod"], "rost")
        self.assertTrue(any("праздники" in z for z in g["zamechaniya"]), g["zamechaniya"])
        self.assertEqual(sud(14, "28", "2027-01-20", zhurnal=zh.replace("срок: контент", "срок: метаданные"))["kod"], "rost")

    def test_obnovlenie_poiskovika_i_sboy_v_okne(self):
        ryad, sob = self.seo / "r.tsv", self.seo / "sobytiya.csv"
        ryad_po_dnyam(ryad, date(2026, 5, 1), date(2027, 1, 1),
                      lambda d, u: 12 if u in ("/p1/", "/p2/") and d >= date(2026, 10, 3) else 5)
        for tip, srok, kod in (("апдейт", "28", "rano_sudit"), ("апдейт", "56", "ne_izmerimo"), ("сбой", "28", "ne_izmerimo")):
            self.zhurnal(ZHURNAL_PAKETA)
            sob.write_text("data_s,data_po,poiskovik,tip,kommentariy\n2026-10-10,2026-10-12,Google,%s,проба\n" % tip,
                           encoding="utf-8")
            _, vyvod = tiho(zamer_paketa.main, ["--baza", str(self.koren), "--google", str(ryad), "--srok", srok, "--segodnya",
                                                "2026-12-20", "--json", "--paket", "ПК-1", "--sobytiya", str(sob)])
            self.assertEqual(json.loads(vyvod)["pakety"][0]["poiskoviki"]["Google"]["kod"], kod, (tip, srok))

    def test_rano(self):
        self.zhurnal(ZHURNAL_PAKETA)
        ryad = self.seo / "r.tsv"
        ryad_po_dnyam(ryad, date(2026, 7, 1), date(2026, 11, 1), lambda d, u: 5)
        kod, vyvod = tiho(zamer_paketa.main, ["--baza", str(self.koren), "--google", str(ryad), "--srok", "28",
                                              "--segodnya", "2026-11-02", "--json"])
        g = {z["paket"]: z for z in json.loads(vyvod)["pakety"]}["ПК-1"]["poiskoviki"]["Google"]
        self.assertEqual(g["kod"], "rano")


class Storozh(Baza):
    def test_chto_nakopilos(self):
        self.zhurnal(ZHURNAL_ROBOTA + """
### П-4 · /services/d/ · блок
Статус: в ТЗ с 2026-11-20
Группа и поиск: «услуга г», Яндекс
Выложено:

### П-5 · /services/e/ · цены
Статус: выложена
Группа и поиск: «услуга д», Яндекс
Выложено: 2026-10-01
Робот увидел: 2026-10-02 Яндекс
Тип и срок: метаданные
""")
        (self.seo / "razbory" / "2026-11-20").mkdir(parents=True)
        (self.seo / "uroki-vhodyashchie.md").write_text(
            "# Уроки\n\n### У-2011-1: что-то про цены\nДорожка: знание\nЧто увидел: …\nИтог:\n\n"
            "### У-0112-1: закрытый\nДорожка: маршрут\nИтог: принято 05.12.2026\n\n"
            "### У-1012-1: про порядок шагов\nДорожка: маршрут\nИтог:\n", encoding="utf-8")
        mon = self.seo / "dannye" / "monitor"
        mon.mkdir(parents=True)
        (mon / "2026-12-10.tsv").write_text("url\n", encoding="utf-8")
        (mon / "2026-12-10.json").write_text('{"trevoga": true}', encoding="utf-8")
        r = storozh.proverit_kliniku({"klinika": "Клиника-пример", "baza": self.koren, "etap": "ведение"}, date(2026, 12, 14))
        vidy = [p["vid"] for p in r["nakopilos"]]
        self.assertEqual(vidy, ["красное", "замер", "замер", "робот", "выкладка", "карточки", "уроки"], r["nakopilos"])
        self.assertTrue(r["zhdyot_proekta"])
        tekst = storozh.tekst([r], date(2026, 12, 14))
        self.assertIn("накопилось дел: 7.", tekst)
        self.assertIn("Клиника-пример (ждёт проекта):", tekst)
        self.assertIn("в ТЗ и не выложено, до 24 дн., правок 1: П-4 /services/d/", tekst)
        self.assertIn("уроков без итога 2, старшему 24 дн.: запрос «собери уроки»; «ок» руководителя ждут У-1012-1", tekst)
        # давно не открывали: это сведения, а не дело
        self.assertIn("(последний разбор 2026-11-20, 24 дн. назад)", tekst)
        self.assertIn("(снимок сайта от 2026-12-10, 4 дн. назад)", tekst)

    def test_podoshlo_po_sroku(self):
        """Повторяющиеся дела видны сведением, а не делом, и только если их уже делали."""
        segodnya = date(2026, 12, 14)
        self.assertEqual(storozh.podoshlo(self.seo, segodnya), [])
        (self.seo / "otchety").mkdir()
        (self.seo / "otchety" / "2026-11-01.md").write_text("# Отчёт\n", encoding="utf-8")
        otv = self.seo / "google" / "snimki-otvetov"
        otv.mkdir(parents=True)
        (otv / "2026-12-01.tsv").write_text("x\n", encoding="utf-8")
        for den, tekst in (("2026-05-10", "# Разбор\n"), ("2026-08-20", "# Пересмотр\n\n## Итог квартала\n")):
            (self.seo / "razbory" / den).mkdir(parents=True)
            (self.seo / "razbory" / den / "otchet.md").write_text(tekst, encoding="utf-8")
        (self.seo / "dannye" / "2026-05").mkdir(parents=True)
        (self.seo / "dannye" / "2026-05" / "yadro.tsv").write_text("фраза\n", encoding="utf-8")
        (self.seo / "snimki.csv").write_text(
            "data;ya_dolya_10;g_dolya_10\n2026-08-20;31;18\n2026-12-10;;\n", encoding="utf-8")
        (self.seo / "stati.tsv").write_text("адрес\tтема\tдата\n/a/\tа\t2026-11-30\n", encoding="utf-8")
        r = storozh.podoshlo(self.seo, segodnya)
        self.assertEqual([(x["delo"], x["dney"]) for x in r],
                         [("цифры спроса", 227), ("доля спроса", 116), ("пересмотр плана", 116), ("отчёт клинике", 43)])
        polnyy = storozh.proverit_kliniku({"klinika": "x", "baza": self.koren, "etap": ""}, segodnya)
        self.assertEqual(polnyy["nakopilos"], [])
        self.assertIn("отчёт клинике (43 дн. назад, запрос «отчёт клинике»)", storozh.tekst([polnyy], segodnya))
        pauza = storozh.proverit_kliniku({"klinika": "x", "baza": self.koren, "etap": "пауза"}, segodnya)
        self.assertEqual(pauza["podoshlo"], [])

    def test_novaya_statya_i_pervyy_otchet_ot_vykladki(self):
        """Статьи и отчёт это постоянная работа: первый срок идёт от первой выкладки, дальше от последней статьи."""
        self.zhurnal("""# Журнал правок

### П-1 · /services/a/ · цены
Статус: выложена
Пакет: ПК-1
Выложено: 2026-10-10
Тип и срок: контент (D+28, D+56)

### П-2 · /blog/b/ · новая статья
Статус: выложена
Пакет: нет
Выложено: %s
Тип и срок: статья (D+28, D+90, D+180)
""" % "")
        dela = lambda den: {x["delo"]: x["data"] for x in storozh.podoshlo(self.seo, den)}
        self.assertEqual(dela(date(2026, 11, 8)), {})
        self.assertEqual(dela(date(2026, 11, 9)), {"отчёт клинике": "2026-10-10", "новая статья": "2026-10-10"})
        put = self.seo / "zhurnal-pravok.md"
        put.write_text(put.read_text(encoding="utf-8").replace("Выложено: \n", "Выложено: 2026-11-05\n"), encoding="utf-8")
        self.assertEqual(dela(date(2026, 11, 9)), {"отчёт клинике": "2026-10-10"})
        self.assertEqual(dela(date(2026, 12, 5))["новая статья"], "2026-11-05")

    def test_peresmotra_ne_bylo_srok_ot_pervogo_razbora(self):
        for den in ("2026-08-01", "2026-11-20"):
            (self.seo / "razbory" / den).mkdir(parents=True)
        r = storozh.podoshlo(self.seo, date(2026, 12, 14))
        self.assertEqual([(x["delo"], x["data"]) for x in r], [("пересмотр плана", "2026-08-01")])

    def test_zakon_sveren_i_oplata_domena(self):
        segodnya = date(2026, 12, 14)
        profil = self.seo / "profil.md"
        profil.write_text(
            "# Профиль\n- Домен: где зарегистрирован, на кого оформлен, до какого числа оплачен: регистратор, "
            "проверено 01.12.2026, до 05.01.2027\n"
            "- Хостинг или конструктор: где, на кого оформлен, до какого числа оплачен: 2027-09-01\n"
            "- Закон сверен: 2026-08-15, вопросы юристу ниже\n", encoding="utf-8")
        self.assertEqual([x["delo"] for x in storozh.podoshlo(self.seo, segodnya)], ["сверка закона"])
        dela = storozh.oplata(self.seo, segodnya)
        self.assertEqual([d["tekst"] for d in dela],
                         ["домен: оплачен до 2027-01-05, осталось 22 дн.: напомнить клинике"])
        self.assertIn("срок прошёл 9 дн. назад", storozh.oplata(self.seo, date(2027, 1, 14))[0]["tekst"])
        # пустой бланк ничего не выдумывает
        blank = (Path(storozh.__file__).resolve().parent.parent / "shablony" / "profil-seo.md").read_text(encoding="utf-8")
        profil.write_text(blank, encoding="utf-8")
        self.assertEqual(storozh.oplata(self.seo, segodnya), [])
        self.assertEqual(storozh.podoshlo(self.seo, segodnya), [])

    def test_kartochki_s_probelami(self):
        """Правки, которых скрипты не видят, сторож называет, а в «робот» и «звено 2» не ставит."""
        zapolneno = "Группа и поиск: «услуга», Яндекс\nПакет: нет\nЦифра «до»: 10 показов\n"
        self.zhurnal("""# Журнал

### П-1 · весь сайт · телефон
Статус: выложена
%sВыложено: 2026-11-01

### П-2 · /a/, /b/ · цены
Статус: выложена
%sВыложено: 2026-11-01

### П-3 · /c/ · цены
Статус: выложена
Запрос и цифра «до»: «услуга», 10 показов
Выложено: 2026-12-10

### П-4 · sitemap.xml · новая карта
Статус: выложена, без замера
Выложено: 2026-11-01

### П-5 · /d/ · цены
Статус: выложена
%sВыложено: 2026-12-10

### П-6 · /e/ · идея
Статус: предложена
""" % ((zapolneno,) * 3))
        r = storozh.proverit_kliniku({"klinika": "x", "baza": self.koren, "etap": ""}, date(2026, 12, 14))
        dela = {p["vid"]: p["tekst"] for p in r["nakopilos"]}
        self.assertEqual(list(dela), ["карточки"], dela)
        self.assertIn("с пробелами 3,", dela["карточки"])
        self.assertIn("П-1: адрес страницы в заголовок или «без замера» в статус; "
                      "П-2: один адрес в заголовок, остальные в «Страницы пакета»; П-3: поле «Пакет» (", dela["карточки"])

    def test_zamer_paketa_sozrel_tselikom(self):
        """Срок пакета считаем от страницы, которую робот увидел последней, и ещё 3 дня на догрузку кабинетов."""
        self.zhurnal(ZHURNAL_PAKETA)

        def zamery(den):
            r = storozh.proverit_kliniku({"klinika": "x", "baza": self.koren, "etap": ""}, den)
            return [p["tekst"] for p in r["nakopilos"] if p["vid"] == "замер" and "D+28 Google" in p["tekst"] and "ПК-1" in p["tekst"]]
        srok = max(d for p in sroki_zamerov.razobrat(self.prochitat())
                   for n, pk, d in sroki_zamerov.sostoyanie(p, date(2027, 1, 1))["pora_po"]
                   if p.get("paket") == "ПК-1" and (n, pk) == (28, "Google"))
        self.assertEqual(zamery(srok + timedelta(days=2)), [])
        stroki = zamery(srok + timedelta(days=3))
        self.assertEqual(len(stroki), 1, stroki)
        self.assertRegex(stroki[0], r"можно снять: ПК-1 \(П-1 /p1/, П-2 /p2/\) с %s" % (srok + timedelta(days=3)).isoformat())
        self.assertFalse(any("ПК-2" in s for s in zamery(date(2027, 1, 1))))  # робот страницу не видел: пакет не созрел

    def test_baza_bez_seo(self):
        pustaya = Path(tempfile.mkdtemp())
        try:
            kod, vyvod = tiho(storozh.main, ["--baza", str(pustaya), "--segodnya", "2026-12-14"])
            self.assertEqual(kod, 3)
            self.assertIn("нет папки seo/", vyvod)
            self.assertIn("начни со знакомства", vyvod)
        finally:
            shutil.rmtree(pustaya)

    def test_spisok_i_kod_vozvrata(self):
        (self.seo / "razbory" / "2026-12-12").mkdir(parents=True)
        spisok = self.koren / "spisok-klinik.md"
        spisok.write_text("| № | Клиника | Как называют | База | Домен | Этап | Проект клиники |\n"
                          "|---|---|---|---|---|---|---|\n"
                          "| 1 | Пример | пример, образец | . | example.ru | ведение | сайт |\n", encoding="utf-8")
        kliniki = storozh.spisok_klinik(spisok)
        self.assertEqual((kliniki[0]["klinika"], kliniki[0]["etap"]), ("Пример", "ведение"))
        kod, vyvod = tiho(storozh.main, ["--spisok", str(spisok), "--segodnya", "2027-03-14"])
        self.assertEqual(kod, 0, vyvod)  # три месяца не открывали, а дел не накопилось
        self.assertIn("ничего не накопилось", vyvod)
        self.assertIn("последний разбор 2026-12-12, 92 дн. назад", vyvod)
        self.assertIn("снимка сайта ещё нет", vyvod)


if __name__ == "__main__":
    unittest.main()
