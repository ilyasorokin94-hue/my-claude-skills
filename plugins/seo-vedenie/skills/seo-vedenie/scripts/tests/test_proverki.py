"""Тесты гейтов и линтеров без сети: python -m unittest discover -s scripts/tests

proverka_tz, proverka_teksta, lint_otcheta, alice_sov. Данные вымышленные.
"""
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import alice_sov  # noqa: E402
import lint_otcheta  # noqa: E402
import proverka_teksta  # noqa: E402
import proverka_tz  # noqa: E402
from lib import tz as lib_tz  # noqa: E402


def tiho(func, *args, **kwargs):
    buf = io.StringIO()
    with redirect_stdout(buf):
        kod = func(*args, **kwargs)
    return kod, buf.getvalue()


class Papka(unittest.TestCase):
    def setUp(self):
        self.koren = Path(tempfile.mkdtemp())
        self.seo = self.koren / "seo"
        (self.seo / "razbory" / "2026-12-14").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.koren, ignore_errors=True)


class ProverkaTeksta(unittest.TestCase):
    FAKTY = "uslugi:\n  konsultaciya: {cena: 1500, istochnik: прайс от 01.12.2026}\n  besplatno: первичная консультация бесплатно\n"

    def urovni(self, tekst, rezhim="tz", fakty=None):
        return [(n["uroven"], n["pravilo"]) for n in proverka_teksta.proverit_kuski([(1, tekst)], rezhim, fakty)]

    def test_zakon(self):
        u = self.urovni("Лучшая клиника города, гарантия результата, лечение без боли.")
        self.assertEqual([x[0] for x in u if x[1].startswith("закон")], [proverka_teksta.BLOK] * 3)
        u = self.urovni("Лучшая клиника города.", rezhim="sayt")
        self.assertEqual(u[0][0], proverka_teksta.FLAG_YURISTU)

    def test_navsegda_i_nomer_odin(self):
        def zakon(tekst, fakty=None):
            return [x[0] for x in self.urovni(tekst, fakty=fakty) if x[1].startswith("закон")]
        for plokho in ("Пожизненная гарантия на импланты.", "Имплант ставим на всю жизнь.", "Решим проблему раз и навсегда.",
                       "Вы навсегда забудете о кариесе.", "Стоматология № 1 в городе.", "Мы клиника №1."):
            self.assertIn(proverka_teksta.BLOK, zakon(plokho), plokho)
        for nomer in ("Временный абатмент, система № 1.", "Приём ведём в кабинете № 1.", "Поликлиника № 1 рядом с остановкой.",
                      "Разрушенный зуб потерян навсегда.", "Подробнее в таблице № 1."):
            self.assertEqual(zakon(nomer), [], nomer)
        self.assertEqual(zakon("Пожизненная гарантия производителя на имплант.",
                               "usloviya:\n  garantii: пожизненная гарантия производителя на имплант\n"),
                         [proverka_teksta.MOZHNO, proverka_teksta.MOZHNO])   # «гарантия» и «пожизненная»: обе с листа фактов

    def test_podtverzhdeno_faktami(self):
        u = self.urovni("Консультация бесплатно.", fakty=self.FAKTY)
        self.assertEqual([x[0] for x in u], [proverka_teksta.MOZHNO])
        u = self.urovni("Консультация бесплатно.", fakty="konsultaciya: 1500\n")
        self.assertEqual([x[0] for x in u], [proverka_teksta.BLOK])

    def test_chisla_iz_faktov(self):
        self.assertEqual(self.urovni("Консультация от 1 500 ₽.", fakty=self.FAKTY), [])
        u = self.urovni("Консультация от 2 000 ₽, стаж 15 лет.", fakty=self.FAKTY)
        self.assertEqual(sum(1 for x in u if x[1].startswith("число")), 2)
        u = self.urovni("Консультация от 2 000 ₽.")
        self.assertEqual(u[0][0], proverka_teksta.FLAG)  # файла фактов нет: не сверено
        self.assertEqual(self.urovni("Акция до 1 марта, данные на 2026 год.", fakty=self.FAKTY), [])

    def test_diapazony_i_tysyachi(self):
        fakty = "klinika:\n  gorod: Город\n  chasy: 9:00-18:00\nprays:\n  - {usluga: мост, cena: 40000}\n  - {usluga: лунка, srok: 2-4 дня}\n"
        def chisla(tekst):
            return [p.split("«")[1].split("»")[0] for _, p in self.urovni(tekst, fakty=fakty) if p.startswith("число")]
        self.assertEqual(chisla("Мост от 40 тысяч ₽, лунка заживает 2–4 дня. Работаем до 18 часов."), [])
        self.assertEqual(chisla("Имплант приживается 4-6 месяцев."), ["6"])       # 4 есть в листе, 6 нет
        self.assertEqual(chisla("Мост 27 900-35 000 ₽, 3–5 приёмов."), ["27 900", "35 000", "3", "5"])
        self.assertEqual(chisla("В 2025–2026 годах, 2-3 марта, 8-800-200-30-40, с 01.12-15.12, 9:00-18:00."), [])

    def test_cena_v_lyubom_vide(self):
        """Неверную цену ловим жирной, в таблице, без «₽» и со знаком-кодом; верную в тех же видах пропускаем."""
        fakty = "prays:\n  - {usluga: имплант, cena: 29 900 ₽}\n  - {usluga: кость, cena_ot: 25 000, cena_do: 40 000}\n  - {usluga: снимок, cena: 500}\n"
        def chisla(tekst):
            kuski = list(enumerate(tekst.split("\n"), 1))
            return [n["pravilo"].split("«")[1].split("»")[0] for n in proverka_teksta.proverit_kuski(kuski, "chernovik", fakty)
                    if n["pravilo"].startswith("число")]
        for vid in ("от **%s** ₽", "Цена: %s", "<b>%s</b>&nbsp;&#8381;", "%s\u00a0р.", "Имплант, %s", "Стоимость имплантации %s",
                    "| Услуга | Цена, ₽ |\n|---|---|\n| Имплант | %s |"):
            self.assertEqual(chisla(vid % "39 900"), ["39 900"], vid)
            self.assertEqual(chisla(vid % "29 900"), [], vid)
        self.assertEqual(chisla("| Услуга | Цена | Срок, мес. |\n|---|---|---|\n| Снимок | 900 | 7 |"), ["900", "7"])
        self.assertEqual(chisla("Цена импланта: 39900. Имплант 39900р"), ["39900", "39900"])
        self.assertEqual(chisla("Кость от 25 до 40 тысяч рублей, имплант 29,9 тыс. ₽, кость 25–40 тыс. ₽"), [])
        self.assertEqual(chisla("Имплант 39,9 тыс. ₽, снимок 500 тысяч ₽"), ["39,9", "500"])
        self.assertEqual(chisla("Цены 2026. Звоните 8 800 555 35 35, +7 000 555 01 14"), [])

    def test_stroka_s_dvoetochiem_eto_tekst_a_ne_pole(self):
        """«Цена импланта: 99 000 ₽» внутри «Должно стать» раньше обрывала проверку."""
        tekst = ("## П-1 · /a/\nБыло:\nЦена: 1\n\nДолжно стать:\nИмпланты в клинике\nH1: Импланты\nЦена импланта: 99 000 ₽\n"
                 "Работа стоит 88 000 ₽\nГде: первый экран\nСрок: 28 дней\n")
        self.assertEqual([i for i, _ in proverka_teksta.kuski_dlya_proverki(tekst)], [6, 7, 8, 9])
        polya = lib_tz.razobrat(tekst)[0]["polya"]
        self.assertEqual(polya["Было"], "Цена: 1")
        self.assertIn("Цена импланта: 99 000 ₽\nРабота стоит", polya["Должно стать"])
        self.assertEqual(polya["Где"], "первый экран")
        self.assertEqual(proverka_teksta.POLYA_TZ, lib_tz.POLYA)
        blank = (Path(__file__).resolve().parents[2] / "shablony" / "tz.md").read_text(encoding="utf-8")
        polya_blanka = set(re.findall(r"^([А-ЯЁ][а-яё «»]{1,40}):", blank.split("## П-N (главная)")[1].split("## После выкладки")[0], re.M))
        self.assertGreater(len(polya_blanka), 12)
        self.assertEqual(polya_blanka - lib_tz.POLYA, set())

    def test_plejsholdery_i_utochnit(self):
        self.assertEqual(self.urovni("Цена [цена] в {город}")[0][0], proverka_teksta.BLOK)
        self.assertEqual(self.urovni("Стаж [уточнить]")[0][0], proverka_teksta.BLOK)

    def test_zaprety_i_voprosy_ne_fakty(self):
        fakty = ('usloviya:\n  posle_lecheniya: "гарантия 1 год на коронку, договор"   # в брифе было 20 лет\n'
                 'chego_ne_delaem: ["бесплатный снимок", "приём детей до 14 лет"]\n'
                 'chego_ne_govorim:\n  - "пожизненная гарантия"\n  - "100 %", лучшие (закон о рекламе)\n'
                 'voprosy:\n  - vopros: "Рассрочка на 12 месяцев верна?"\n    otvet: ""\n'
                 '  - vopros: "Сколько служит винир?"\n    otvet: "от 7 лет"\n')
        def stop(tekst):
            return [p for u, p in self.urovni(tekst, fakty=fakty) if u == proverka_teksta.BLOK]
        self.assertEqual(stop("Гарантия 1 год. Детей до 14 лет не принимаем. Винир служит от 7 лет."), [])
        self.assertIn("клиника так не говорит: «пожизненная гарантия»", stop("Даём пожизненную гарантию"))
        self.assertIn("клиника так не говорит: «100 %»", stop("Приживается 100% имплантов"))
        self.assertTrue(any("12" in p for p in stop("Рассрочка до 12 месяцев")))      # вопрос клинике не факт
        self.assertTrue(any("20" in p for p in stop("Стаж 20 лет")))                  # комментарий не факт
        self.assertTrue(any("бесплатно" in p for p in stop("Бесплатный снимок")))     # чего не делаем, не условие
        self.assertEqual(stop("Стоимость моста"), [])
        self.assertEqual(self.urovni("Стаж [уточнить]", rezhim="chernovik"), [])

    def test_utochnit_s_voprosom(self):
        vopros = "Приём длится [уточнить: 40 или 60 минут, гарантия?]."
        self.assertEqual(self.urovni(vopros, rezhim="chernovik", fakty=self.FAKTY), [])   # число и слово внутри вопроса
        self.assertEqual([u for u, _ in self.urovni(vopros, fakty=self.FAKTY)], [proverka_teksta.BLOK])
        self.assertEqual(self.urovni("- [ ] Снимок до лечения", rezhim="chernovik"), [])  # галочка не заглушка

    def test_anketa_ne_tekst(self):
        def propuski(tekst):
            kuski = proverka_teksta.kuski_dlya_proverki(tekst)
            return [n["pravilo"] for n in proverka_teksta.proverit_propuski(tekst, kuski)]
        mesto = "Приёмов [уточнить: сколько].\n"
        self.assertEqual(propuski(mesto * 5), [])
        self.assertEqual(propuski(mesto * 6), ["«[уточнить]» 6 шт.: это анкета, а не текст"])
        pravka = "## П-%d · /a%d/\n\nДолжно стать:\n\n" + mesto * 4 + "\nГде правим: страница\n\n"
        self.assertEqual(propuski(pravka % (1, 1) + pravka % (2, 2)), [])     # в ТЗ у каждой правки счёт свой

    def test_medicina_tolko_s_dokumentom(self):
        def chisla(istochnik):
            fakty = ('klinika:\n  gorod: Город\nmedicina:\n  - fakt: "Имплант приживается 2-4 месяца на нижней челюсти,\n'
                     '      4-6 месяцев на верхней"\n    istochnik: %s\n    god: 2024\n    vrach: ""\n' % istochnik)
            return [p for _, p in self.urovni("Приживается 4-6 месяцев, у нас 9 приёмов.", fakty=fakty) if "число" in p]
        s_dokumentom = chisla('"Рекомендации СтАР, раздел 3, https://e-stomatology.ru/director/protokols/"')
        self.assertEqual(len(s_dokumentom), 1, s_dokumentom)       # 9 нет нигде
        self.assertGreater(len(chisla('""')), 1)                    # документа нет, значит и числа нет

    def test_v_fayle_stati_proveryaem_statyu(self):
        fayl = ("# Статья\n\n## 2. Вопросы врачу\n\n| 7 | [вопрос] | лучший способ |\n\n## 3. Верх статьи: шесть строк\n\n"
                "Лечение без боли.\n\n## 4. Тело\n\nОбычный текст.\n\n## 5. Откуда каждый факт\n\n| [ответ врача] |\n\n"
                "## 6. Перед выходом\n\n- [ ] нет слова «лучший»;\n")
        kuski = proverka_teksta.kuski_dlya_proverki(fayl)
        naydeno = proverka_teksta.proverit_kuski(kuski, "chernovik", None)
        self.assertEqual([n["stroka"] for n in naydeno], [9])
        self.assertEqual(len(proverka_teksta.kuski_dlya_proverki("## 3. Верх статьи\n\nтекст")), 3)   # не по бланку: весь файл

    def test_povtory_tolko_flag(self):
        obychnyy = ("Врач осматривает полость рта и назначает снимок. " * 5 + "План лечения обсуждаем до начала работ. " * 5
                    + "Имплантацию проводит хирург, коронку ставит ортопед. " * 5) * 3
        self.assertEqual(proverka_teksta.povtory(obychnyy, "Город"), [])
        chasto = "Имплантация зубов в Городе недорого, имплантация зубов быстро. " * 40
        naydeno = proverka_teksta.proverit_povtory([(1, chasto)], 'klinika:\n  gorod: "Город"\n')
        self.assertEqual({n["uroven"] for n in naydeno}, {proverka_teksta.FLAG})
        self.assertIn("город «Город»", " ".join(n["pravilo"] for n in naydeno))
        self.assertIn("имплантация", " ".join(n["pravilo"] for n in naydeno))
        self.assertEqual(proverka_teksta.povtory("имплантация " * 50), [])  # короткий текст не судим

    def test_latinskie_bukvy_v_russkom_slove(self):
        u = self.urovni("Имплaнтация зубов: консультация хирурга.")  # «a» латинская
        self.assertEqual([x[0] for x in u], [proverka_teksta.BLOK])
        self.assertIn("латинские буквы", u[0][1])
        self.assertEqual(self.urovni("Лечим элайнерами Invisalign, снимок 3D-томографа, pH-баланс."), [])
        self.assertEqual(self.urovni("Ставим импланты Straumannовской линейки."), [])  # бренд с русским хвостом
        n = proverka_teksta.proverit_meta("title", "Cтоматология в Городе", "tz")  # «C» латинская
        self.assertTrue(any("латинские буквы" in x["pravilo"] for x in n))

    def test_meta(self):
        n = proverka_teksta.proverit_meta("title", "⭐ Брекеты " + "очень " * 15, "tz", ["брекет", "город"])
        pravila = " ".join(x["pravilo"] for x in n)
        self.assertIn("длиннее 70", pravila)
        self.assertIn("эмодзи", pravila)
        self.assertIn("без маркера группы: город", pravila)


ZHURNAL = """# Журнал

### ПК-1 · группа «услуга» · цены
Страницы пакета: /services/a/, /services/b/
Контрольные страницы: /k1/, /k2/, /k3/
Условие отката: клики пакета на треть ниже «до» при |z| ≥ 2
Тип и срок: контент

### П-1 · /services/a/ · цены
Статус: в ТЗ с 2026-12-14
Пакет: ПК-1
Группа и поиск: «услуга», Яндекс
Цифра «до»: 240 показов и 2 клика за 28 дней (Вебмастер)
Признаки: текст «Цена от 1 500 ₽»; код 200

### П-2 · /services/b/ · title
Статус: в ТЗ с 2026-12-14
Пакет: ПК-1
Группа и поиск: «услуга», Яндекс
Цифра «до»: 100 показов, 1 клик за 28 дней (Вебмастер)
Признаки: title «Услуга в Городе: цены»

### П-3 · /services/c/ · вопросы
Статус: выложена
Пакет: нет
Группа и поиск: «другая услуга», Яндекс
Выложено: 2026-12-01
Робот увидел: 2026-12-05 Яндекс
Тип и срок: контент
Условие отката: страница выпала из индекса
Контрольные страницы: /k4/, /k5/, /k6/

### П-5 · /services/e/ · вопросы
Статус: в ТЗ с 2026-12-14
Пакет: нет
Группа и поиск: «другая услуга», Яндекс
Цифра «до»: 50 показов за 28 дней (Вебмастер)
Тип и срок: контент
Условие отката: страница выпала из индекса
Контрольные страницы: /k7/, /k8/, /k9/
"""

TZ = """# ТЗ на правки сайта от 2026-12-14

## Правка 1 (главная) · П-1 · /services/a/
Что: блок цен под первым экраном.
Было:
> блока нет
Должно стать:
> Консультация от 1 500 ₽.
Где: после блока «Об услуге».

## Правка 2 · П-2 · /services/b/
Что: новый title страницы.
Должно стать:
> title: Услуга в Городе: цены
Где: в коде, title.

## Правка 3 · П-5 · /services/e/
Что: вопросы и ответы.
Должно стать:
> Лучшая клиника, лечение без боли. Противопоказания: острое воспаление.
Признаки: текст «Вопросы»

## Правка 4 · П-6 · /services/c/
Что: canonical на основную страницу.
Где: в head.
Признаки: canonical /services/osnovnaya/
Условие отката: страница выпала из индекса
Контрольные страницы: /a/, /b/

## Срочный ремонт (сверх правок, если есть)
Что: вернуть форму записи на /k1/.
Признаки: текст «Записаться»
"""


def novyy_vid(tz):
    """То же задание с одним номером на правку: «## П-1 (главная) · /адрес/»."""
    return re.sub(r"(?m)^## Правка \d+( \(главная\))? · (П-\d+)", r"## \2\1", tz)


class ProverkaTz(Papka):
    def test_fakty_ryadom(self):
        """Лист фактов рядом с журналом берётся сам: цена не из листа видна без ключа --fakty."""
        _, bez = self.zapusk()
        (self.seo / "fakty-kliniki.yaml").write_text("konsultaciya: 900\n", encoding="utf-8")
        _, s_faktami = self.zapusk()
        self.assertIn("файла фактов нет", bez["П-1"]["текст"][1])
        self.assertNotIn("файла фактов нет", s_faktami["П-1"]["текст"][1])
        self.assertNotEqual(s_faktami["П-1"]["текст"][0], proverka_tz.PROHODIT)

    def zapusk(self, *dop, tz=TZ, zhurnal=ZHURNAL):
        (self.seo / "zhurnal-pravok.md").write_text(zhurnal, encoding="utf-8")
        put = self.seo / "razbory" / "2026-12-14" / "tz.md"
        put.write_text(tz, encoding="utf-8")
        kod, vyvod = tiho(proverka_tz.main, [str(put), "--json"] + list(dop))
        dannye = json.loads(vyvod)
        return kod, {r["punkt"].split(" · ")[1] if " · " in r["punkt"] else "ремонт":
                     {g["geyt"]: (g["uroven"], g["dokaz"]) for g in r["geyty"]} for r in dannye["punkty"]}

    def test_geyty(self):
        fakty = self.seo / "fakty.yaml"
        fakty.write_text("konsultaciya: 1500\n", encoding="utf-8")
        top5 = self.seo / "top5.tsv"
        top5.write_text("url\tposition\n/services/b/\t3.1\n", encoding="utf-8")
        kod, g = self.zapusk("--top5", str(top5), "--fakty", str(fakty))
        self.assertEqual(kod, 3)
        p1 = g["П-1"]
        self.assertTrue(all(u in (proverka_tz.PROHODIT, proverka_tz.NE_PRIMENIMO) for u, _ in p1.values()), p1)
        self.assertEqual(p1["контрольные страницы"], (proverka_tz.PROHODIT, "3 адресов"))  # из карточки ПК-1
        self.assertEqual(g["П-2"]["топ-5"][0], proverka_tz.NE_PROHODIT)  # title на странице топ-5
        self.assertEqual(g["П-2"]["окна"][0], proverka_tz.PROHODIT)  # тот же пакет: не пересечение
        p5 = g["П-5"]
        self.assertEqual(p5["текст"][0], proverka_tz.NE_PROHODIT)
        self.assertEqual(p5["вычитал врач"][0], proverka_tz.FLAG)
        self.assertEqual(p5["окна"][0], proverka_tz.NE_PROHODIT)  # группа «другая услуга» в открытом окне П-3
        self.assertIn("П-3", p5["окна"][1])
        p6 = g["П-6"]
        self.assertEqual(p6["правка в журнале"][0], proverka_tz.NE_PROHODIT)
        self.assertEqual(p6["директивы"][0], proverka_tz.NE_PROHODIT)
        self.assertEqual(p6["контрольные страницы"][0], proverka_tz.FLAG)  # 2 адреса из 3
        self.assertIn("П-3 на замере до 2027-01-02", p6["окна"][1])
        rem = g["ремонт"]
        self.assertEqual(rem["условие отката"][0], proverka_tz.NE_PRIMENIMO)
        self.assertEqual(rem["правка в журнале"][0], proverka_tz.FLAG)

    def test_odin_nomer_v_zagolovke(self):
        """Заголовок «## П-1 (главная) · /адрес/» проверяется так же, как прежний «Правка 1 · П-1»."""
        tz = novyy_vid(TZ)
        self.assertIn("## П-1 (главная) · /services/a/", tz)
        self.assertNotIn("## Правка", tz)
        punkty = {p["pravka"]: p for p in lib_tz.razobrat(tz)}
        self.assertEqual((punkty["П-1"]["vid"], punkty["П-1"]["adres"]), ("pravka", "/services/a/"))
        self.assertEqual((punkty["П-5"]["vid"], punkty["П-5"]["adres"]), ("pravka", "/services/e/"))

        def itogi(tekst):
            (self.seo / "zhurnal-pravok.md").write_text(ZHURNAL, encoding="utf-8")
            put = self.seo / "razbory" / "2026-12-14" / "tz.md"
            put.write_text(tekst, encoding="utf-8")
            kod, vyvod = tiho(proverka_tz.main, [str(put), "--json"])
            return kod, [[(g["geyt"], g["uroven"]) for g in r["geyty"]] for r in json.loads(vyvod)["punkty"]]

        self.assertEqual(itogi(tz), itogi(TZ))

    def test_bez_top5_flag_i_direktiva_s_otmetkoy(self):
        tz = ("# ТЗ\n\n## Правка 1 · П-1 · /services/a/\nЧто: noindex на страницу печати.\nГде: meta robots.\n"
              "Признаки: код 200\nСправка: https://yandex.ru/support/webmaster/ (раздел о noindex)\n"
              "Прогон: эталонные страницы, ни одна не задета\nОтметка человека: руководитель, 2026-12-14\n")
        kod, g = self.zapusk(tz=tz)
        self.assertEqual(g["П-1"]["директивы"][0], proverka_tz.PROHODIT)
        self.assertEqual(g["П-1"]["топ-5"][0], proverka_tz.FLAG)
        self.assertEqual(kod, 0)

    def test_direktivy_dlya_google_tozhe_pod_predohranitelem(self):
        """Запрет цитаты, переадресация и робот обучения ИИ меняют показ сайта так же, как noindex."""
        shablon = "# ТЗ\n\n## Правка 1 · П-1 · /services/a/\nЧто: %s\nГде: шаблон услуг.\nПризнаки: код 200\n"
        for chto in ("убрать data-nosnippet у блока цен.", "поставить max-snippet на статьи.",
                     "постоянная переадресация со старого адреса.", "закрыть сайт для Google-Extended."):
            _, g = self.zapusk(tz=shablon % chto)
            self.assertEqual(g["П-1"]["директивы"][0], proverka_tz.NE_PROHODIT, chto)
        _, g = self.zapusk(tz=shablon % "добавить блок цен ниже первого экрана.")
        self.assertEqual(g["П-1"]["директивы"][0], proverka_tz.NE_PRIMENIMO)

    def test_kontrolnuyu_stranicu_mozhno_vzyat_v_rabotu(self):
        """Подошла очередь страницы, с которой сравнивают открытый пакет: флаг с подсказкой, а не запрет."""
        zhurnal = ZHURNAL + """
### П-7 · /k1/ · цены
Статус: в ТЗ с 2026-12-14
Пакет: нет
Группа и поиск: «третья услуга», Яндекс
Цифра «до»: 50 показов за 28 дней (Вебмастер)
Признаки: код 200
Тип и срок: контент
Условие отката: страница выпала из индекса
Контрольные страницы: /k7/, /k8/, /k9/
"""
        tz = "# ТЗ\n\n## П-7 (главная) · /k1/\nЧто: добавить блок цен ниже первого экрана.\n"
        _, g = self.zapusk(tz=tz, zhurnal=zhurnal)
        p7 = g["/k1/"]
        self.assertEqual(p7["контроль"][0], proverka_tz.FLAG)
        self.assertIn("ПК-1", p7["контроль"][1])
        self.assertEqual(p7["окна"][0], proverka_tz.PROHODIT)
        self.assertFalse([k for k, (u, _) in p7.items() if u == proverka_tz.NE_PROHODIT], p7)

    def test_ni_odnoy_pravki_ne_raspoznano(self):
        """Файл без заголовков «## Правка N» не проверен, а не «всё проходит»."""
        for tz in ("# ТЗ\n\nСделать цены на странице услуги.\n", "# ТЗ\n\n### 1. Цены\nЧто: блок цен.\n"):
            kod, g = self.zapusk(tz=tz)
            self.assertEqual((kod, g), (3, {}))
        put = self.seo / "razbory" / "2026-12-14" / "tz.md"
        kod, vyvod = tiho(proverka_tz.main, [str(put)])
        self.assertEqual(kod, 3)
        self.assertIn("ТЗ не проверено", vyvod)

    def test_adres_stranicy(self):
        tz = ("# ТЗ\n\n## Правка 1 · П-9 · двенадцать страниц\nЧто: цены.\nПризнаки: код 200\n\n"
              "## Срочный ремонт · sitemap.xml\nЧто: вернуть карту сайта.\nПризнаки: код 200\n")
        kod, g = self.zapusk(tz=tz)
        self.assertEqual(kod, 3)
        self.assertEqual(g["П-9"]["адрес страницы"][0], proverka_tz.NE_PROHODIT)
        self.assertEqual(g["sitemap.xml"]["адрес страницы"][0], proverka_tz.NE_PRIMENIMO)

    def test_net_priznakov(self):
        tz = "# ТЗ\n\n## Правка 1 · П-5 · /services/e/\nЧто: вопросы.\nКак проверить: на странице есть вопросы.\n"
        kod, g = self.zapusk(tz=tz)
        self.assertEqual(g["П-5"]["признаки приёмки"][0], proverka_tz.NE_PROHODIT)
        self.assertIn("Как проверить", g["П-5"]["признаки приёмки"][1])
        self.assertEqual(kod, 3)


OTCHET = """# SEO, клиника-пример: разбор 2026-12-14

Дата: 14.12.2026
Период: 13.11.2026–10.12.2026 (28 дней) против 16.10.2026–12.11.2026. Прошлый отчёт: нет.
Город: Казань
Откуда цифры: Вебмастер, Метрика, Search Console до 10.12; обход сайта 13.12.
Путь сайта: этап 5 «Страницы услуг и цены», следующий шаг: образец страницы услуги, держит клиника. Скилл 3.0.0.

## Вывод
Страницы услуг показывают, но не открывают: в заголовках нет цен. Следующий шаг один: цены на двух страницах.

## Как поднять позиции
4 правки в списке, 2 можно сейчас, в работу взято 2 (пакет ПК-1), ожидаемый прирост 6–10 кликов в месяц.

| № | Страница | Прогноз, кликов в месяц (сила) |
|---|---|---|
| 1 | /a/ | +6–10 (грубо) |

## Что делаем

| № | Страница | Действие | Почему | Как проверим | Когда судим | Яндекс и Google | Кто |
|---|---|---|---|---|---|---|---|
| 1 | /a/ | поставить таблицу цен текстом | люди спрашивают цену, ответа на странице нет | переходы без имени против контрольных страниц | 25.01.2027 | одна правка для обоих | менеджер |

## Цель клиники
Цель из профиля.

## Цифры
Помехи периода: нет.

Небрендовые клики 300 → 400, рост за коридором шума. Спрос на группу 1 200 в месяц по Вордстату.

## Ответы нейросетей
Не снимали: список вопросов ждёт сотрудника.

## Что нашли

| № | Страница | Что не так | Доказательство |
|---|---|---|---|
| 1 | /a/ | цена только картинкой | снимок страницы 13.12 |

## Не делаем и почему
- llms.txt: рост от него не доказан.

## Что прочитано
Вебмастер целиком; Метрика: раздел metrika-poisk не загружен.

## Не проверено
- Скорость на телефоне: ключа к отчёту нет.

## Проверки
Пройдены О-02, О-06, О-07; не применимы О-25.

## Как улучшить скилл
Нового для скилла нет, потому что разбор без новых данных.
"""


KLINIKE = """# Сайт в поиске: клиника «Пример», декабрь 2026

Период: 28.11.2026–25.12.2026 (28 дней) против 31.10.2026–27.11.2026. Начали работу: 01.09.2026.
От вас нужно: врачу проверить два текста до 20.01.2027.

## Коротко

Из поиска на страницы услуг и цен пришли 212 человек, которые искали услугу, а не имя клиники. В прошлый раз их было 148, в начале работы 96. Записались 14 человек, в прошлый раз 9: разница небольшая, судим по следующему месяцу. Главное, что сделали: на пяти страницах появились цены и врачи.

## Цифры

| Что считаем | Когда начали | Прошлый период | Сейчас | Что это значит | Откуда |
|---|---|---|---|---|---|
| Люди, которые искали услугу и пришли на страницы услуг и цен, Яндекс | 71 | 110 | 160 | растёт | Вебмастер, 26.12.2026 |
| То же, Google | 25 | 38 | 52 | в пределах обычного разброса | Search Console, 26.12.2026 |
| Пришли из поиска и дошли до формы, номера или мессенджера | 11 | 19 | 26 | нажатие на номер ещё не звонок | Метрика, 26.12.2026 |
| Заявки с сайта, из них ответили в тот же день, из них записались | 10, 7, 6 | 15, 13, 9 | 19, 18, 14 | мало данных, смотрим дальше | клиника, 26.12.2026 |
| Услуг на первой странице поиска, из скольких; из них в первой тройке | 3 из 14; 0 | 5 из 14; 1 | 6 из 14; 2 | растёт | Вебмастер, 26.12.2026 |
| Сколько запросов в месяц приходится на эти услуги, из скольких | 930 из 3 000 | 1 200 из 3 000 | 1 470 из 3 000 | растёт | карта запросов, 26.12.2026 |

## Что сделали

- На странице имплантации появились цены и врачи: site.ru/implantaciya.
- Открыли поиску страницу детского приёма, раньше она была закрыта.

## Что это дало

- Страница имплантации выложена 20.11.2026: пришли 64 человека, в прошлый раз 30. На остальных страницах почти без изменений.
- Детский приём выложен 15.12.2026, смотрим после 12.01.2027.

## Что дальше

- Лечение каналов: допишем цены по зубам и ответы врача, люди спрашивают об этом чаще всего.

## Что нужно от вас

- Врачу проверить два текста до 20.01.2027.

## Чего пока не знаем

- Звонки с карточки в Картах сюда не входят.
"""


class LintOtcheta(Papka):
    def nahodki(self, tekst, dannye=None, manifest=None):
        put = self.seo / "razbory" / "2026-12-14" / "otchet.md"
        return [(n["uroven"], n["oshibka"], n["pravilo"]) for n in lint_otcheta.proverit(tekst, put, dannye, manifest)]

    def test_chistyy_otchet(self):
        self.assertEqual([n for n in self.nahodki(OTCHET) if n[0] == lint_otcheta.NARUSHENIE], [])

    def test_narusheniya(self):
        plohoy = OTCHET.replace("16.10.2026–12.11.2026", "15.10.2026–13.11.2026") \
            .replace("6–10 кликов", "40 кликов") \
            .replace("300 → 400, рост за коридором шума", "120 → 150, выросли") \
            .replace("по Вордстату", "") \
            .replace("Пройдены О-02, О-06, О-07; не применимы О-25.", "Всё пройдено.") \
            + "\nРост дала микроразметка. Гарантируем позиции. Доля в Алисе 0 %.\n"
        oshibki = {n[1] for n in self.nahodki(plohoy) if n[0] == lint_otcheta.NARUSHENIE}
        self.assertTrue({"О-06", "О-02", "О-22", "О-26", "О-07"} <= oshibki, oshibki)
        pravila = " ".join(n[2] for n in self.nahodki(plohoy))
        self.assertIn("периоды разной длины: 28 и 30 дней", pravila)
        self.assertIn("120 → 150", pravila)
        self.assertIn("обещание «Гарантируем»", pravila)

    def test_ne_rost_esli_skazano_shum(self):
        t = OTCHET.replace("300 → 400, рост за коридором шума", "120 → 150: не отличить от шума")
        self.assertEqual([n for n in self.nahodki(t) if n[0] == lint_otcheta.NARUSHENIE], [])

    def test_razdely(self):
        t = OTCHET.replace("## Проверки", "## Прочее").replace("## Цель клиники", "## Цели")
        pravila = [n[2] for n in self.nahodki(t) if n[0] == lint_otcheta.NARUSHENIE]
        self.assertIn("нет раздела «Цель клиники»", pravila)
        self.assertTrue(any(p.startswith("нет раздела «Проверки»") for p in pravila))
        t = OTCHET.replace("Период: 13.11.2026–10.12.2026 (28 дней) против 16.10.2026–12.11.2026. Прошлый отчёт: нет.\n", "")
        self.assertTrue(any("Период:" in n[2] for n in self.nahodki(t)))

    def test_tablica_prognoz_i_shum(self):
        t = OTCHET.replace("| 1 | /a/ | +6–10 (грубо) |", "| 1 | /a/ | +15 |") + (
            "\n| Показатель | Было | Стало | Изменение | Шум или сигнал |\n|---|---|---|---|---|\n"
            "| Клики | 120 → 150 | | +30 | сигнал |\n")
        pravila = " ".join(n[2] for n in self.nahodki(t) if n[0] == lint_otcheta.NARUSHENIE)
        self.assertIn("прогноз в таблице одной цифрой «+15»", pravila)
        self.assertIn("«сигнал» при 120 → 150", pravila)

    def test_chisla_i_manifest(self):
        dannye = {"300", "400"}
        n = self.nahodki(OTCHET.replace("300 → 400", "300 → 450"), dannye=dannye)
        self.assertTrue(any(x[0] == lint_otcheta.FLAG and "не найдено в выгрузках" in x[2] for x in n), n)
        manifest = {"razdely": [{"razdel": "metrika-poisk", "status": "ne_zagruzheny", "status_tekst": "не загружены"}]}
        self.assertEqual([x for x in self.nahodki(OTCHET, manifest=manifest) if x[1] == "О-07"], [])
        tikho = OTCHET.replace("Метрика: раздел metrika-poisk не загружен.", "Метрика прочитана.")
        self.assertTrue(any(x[0] == lint_otcheta.NARUSHENIE and x[1] == "О-07"
                            for x in self.nahodki(tikho, manifest=manifest)))

    @staticmethod
    def s_pomehami(tekst):
        """Пример с названными помехами: рядом может лежать настоящий календарь обновлений Google, и он растёт."""
        koren, imya = Path(__file__).resolve().parents[2], "google-search-console"
        spiski = [p / "scripts" / "sobytiya.json" for p in [koren.parent / imya] + [q / imya / "skills" / imya for q in list(koren.parents)[:4]]]
        spisok = next((p for p in spiski if p.is_file()), None)
        if not spisok:
            return tekst
        sob = json.loads(spisok.read_text(encoding="utf-8"))["sobytiya"]
        daty = ", ".join("%s.%s" % (s["s"][8:10], s["s"][5:7]) for s in sob)
        return tekst.replace("Помехи периода: нет.", "Помехи периода: события %s." % daty)

    def test_cli(self):
        put = self.seo / "razbory" / "2026-12-14" / "otchet.md"
        put.write_text(self.s_pomehami(OTCHET), encoding="utf-8")
        kod, vyvod = tiho(lint_otcheta.main, [str(put), "--bez-sverki"])
        self.assertEqual(kod, 0, vyvod)
        put.write_text(OTCHET.replace("6–10 кликов", "40 кликов"), encoding="utf-8")
        kod, vyvod = tiho(lint_otcheta.main, [str(put), "--bez-sverki"])
        self.assertEqual(kod, 3, vyvod)

    def test_odna_komanda_dve_proverki(self):
        """Ошибку в части Google и ответов нейросетей ловит та же команда."""
        put = self.seo / "razbory" / "2026-12-14" / "otchet.md"
        put.write_text(self.s_pomehami(OTCHET).replace("Не снимали: список вопросов ждёт сотрудника.", "Клиники нет нигде, 0 %."),
                       encoding="utf-8")
        kod, vyvod = tiho(lint_otcheta.main, [str(put), "--bez-sverki"])
        self.assertEqual(kod, 3, vyvod)
        self.assertIn("П-06", vyvod)
        self.assertNotIn("[стоп] П-02", vyvod)
        kod, vyvod = tiho(lint_otcheta.main, [str(put), "--bez-sverki", "--bez-struktury"])
        self.assertEqual(kod, 0, vyvod)

    def test_korotkiy_otvet(self):
        put = self.seo / "razbory" / "2026-12-14" / "korotko.md"
        put.write_text("Мы на пятом этапе. Переходов на услуги 400 против 300 месяцем раньше.\n", encoding="utf-8")
        self.assertEqual(tiho(lint_otcheta.main, [str(put), "--korotko"])[0], 0)
        put.write_text("Гарантируем первое место через неделю.\n", encoding="utf-8")
        kod, vyvod = tiho(lint_otcheta.main, [str(put), "--korotko"])
        self.assertEqual(kod, 3, vyvod)
        self.assertIn("П-07", vyvod)
        put.write_text("Меняем цены на странице имплантации. Ждём от задания 20–40 кликов в месяц.\n", encoding="utf-8")
        kod, vyvod = tiho(lint_otcheta.main, [str(put), "--korotko"])
        self.assertEqual(kod, 3, vyvod)
        self.assertIn("прогноз", vyvod)
        put.write_text("CTR вырос. ПК-3 на D+28 подтвердился, дальше 5.4.\n", encoding="utf-8")
        kod, vyvod = tiho(lint_otcheta.main, [str(put), "--korotko"])
        self.assertEqual((kod, vyvod.count("[флаг]")), (0, 4), vyvod)   # термин и номера это подсказка, а не запрет
        put.write_text("Ждём робота с 12 декабря, за 28 дней пришло 400 переходов, CTR (доля нажатий) подрос.\n", encoding="utf-8")
        kod, vyvod = tiho(lint_otcheta.main, [str(put), "--korotko"])
        self.assertEqual((kod, vyvod.count("[флаг]")), (0, 0), vyvod)
        put.write_text("Меняем начало страницы имплантации. " * 45 + "\n", encoding="utf-8")   # одна строка, но на 1 600 знаков
        kod, vyvod = tiho(lint_otcheta.main, [str(put), "--korotko"])
        self.assertEqual((kod, vyvod.count("[флаг]")), (0, 1), vyvod)
        self.assertIn("при пределе 1500", vyvod)

    def test_korotkiy_otvet_s_vygruzkami(self):
        """Ключ --dannye у короткого ответа работает, а не пропадает молча."""
        put = self.seo / "razbory" / "2026-12-14" / "korotko.md"
        put.write_text("Переходов на услуги 412, месяцем раньше 300 переходов.\n", encoding="utf-8")
        vygruzka = self.seo / "proba.csv"
        vygruzka.write_text("stranica;kliki\n/a/;300\n", encoding="utf-8")
        def vyvod(*klyuchi):
            return tiho(lint_otcheta.main, [str(put)] + list(klyuchi))[1]
        self.assertNotIn("выгрузках", vyvod("--korotko"))
        for vid in ("--korotko", "--klinike"):
            t = vyvod(vid, "--dannye", str(vygruzka))
            self.assertIn("412", t.split("не найдено в выгрузках")[0][-40:], t)
            self.assertEqual(t.count("не найдено в выгрузках"), 1, t)
        self.assertIn("числа не сверены", vyvod("--korotko", "--dannye", str(self.seo / "net-takoy")))

    def test_sprosili_eto_ne_spros(self):
        put = self.seo / "zapis.md"
        for stroka, zhdyom in (("Клинику спросили 05.12.2026, ответа ждём.", 0), ("Опросили 12 пациентов.", 0),
                               ("Спрос на виниры 300 в месяц.", 3), ("Частота фразы 300.", 3), ("Спрос на виниры 300 в месяц, Вордстат.", 0)):
            put.write_text("# Записка\n\n" + stroka + "\n", encoding="utf-8")
            kod, vyvod = tiho(lint_otcheta.main, [str(put), "--bez-struktury"])
            self.assertEqual(kod, zhdyom, stroka + "\n" + vyvod)
        put.write_text("Цены на странице сверены ([отчёт](https://primer.example/%s)).\n" % ("a" * 1600), encoding="utf-8")
        self.assertEqual(tiho(lint_otcheta.main, [str(put), "--korotko"])[1].count("[флаг]"), 0)

    def otchet_klinike(self, tekst):
        put = self.seo / "otchety" / "2026-12-28.md"
        put.parent.mkdir(parents=True, exist_ok=True)
        put.write_text(tekst, encoding="utf-8")
        return tiho(lint_otcheta.main, [str(put), "--klinike"])

    def test_otchet_klinike_prohodit(self):
        kod, vyvod = self.otchet_klinike(KLINIKE)
        self.assertEqual(kod, 0, vyvod)

    def test_otchet_klinike_ostanavlivaet(self):
        """Нет начала работы, раздела, есть прогноз, соседи и внутренние слова: отчёт клинике не уходит."""
        for bylo, stalo, zhdem in (
                ("| Когда начали |", "| Было |", "Когда начали"),
                ("## Чего пока не знаем", "## Разное", "Чего пока не знаем"),
                ("Главное, что сделали:", "Ожидаем прирост 40–60 кликов.", "прогноз"),
                ("Главное, что сделали:", "У конкурентов хуже.", "соседей"),
                ("Главное, что сделали:", "Скилл прошёл гейты.", "внутреннее слово"),
                ("| Пришли из поиска и дошли до формы, номера или мессенджера | 11 | 19 | 26 | нажатие на номер ещё не звонок |",
                 "| Звонки из поиска | 11 | 19 | 26 | растёт |", "а не звонок"),
                (" против 31.10.2026–27.11.2026", "", "Период")):
            kod, vyvod = self.otchet_klinike(KLINIKE.replace(bylo, stalo))
            self.assertEqual(kod, 3, stalo)
            self.assertIn(zhdem, vyvod)

    def test_blank_kliniki_soderzhit_razdely(self):
        blank = (Path(lint_otcheta.__file__).resolve().parents[1] / "shablony" / "otchet-klinike.md").read_text(encoding="utf-8")
        for r in lint_otcheta.RAZDELY_KLINIKE:
            self.assertIn("\n## %s\n" % r, blank)

    def test_nezapolnennyy_blank_klinike_ne_uhodit(self):
        """Поставили только период: учебные цифры и подсказки в скобках до клиники не доходят."""
        blank = (Path(lint_otcheta.__file__).resolve().parents[1] / "shablony" / "otchet-klinike.md").read_text(encoding="utf-8")
        tekst = blank.split("```")[1].replace(
            "Период: ДД.ММ.ГГГГ–ДД.ММ.ГГГГ (28 дней) против ДД.ММ.ГГГГ–ДД.ММ.ГГГГ. Начали работу: ДД.ММ.ГГГГ.",
            "Период: 28.11.2026–25.12.2026 (28 дней) против 31.10.2026–27.11.2026. Начали работу: 01.09.2026.")
        self.assertIn("28.11.2026", tekst)
        kod, vyvod = self.otchet_klinike(tekst.replace("ДД.ММ", "26.12"))
        self.assertEqual(kod, 3)
        self.assertIn("строка бланка не заполнена: «[9, 6, 4]»", vyvod)
        self.assertEqual(self.otchet_klinike(KLINIKE.replace("site.ru/implantaciya", "[имплантация](https://site.ru/implantaciya)"))[0], 0)

    def test_vyvod_pered_spiskom_pravok(self):
        """«Вывод» перед «Как поднять позиции» законен, любой другой раздел нет."""
        self.assertFalse([n for n in self.nahodki(OTCHET) if "не сразу после" in n[2]])
        t = OTCHET.replace("## Вывод", "## Погода")
        self.assertTrue([n for n in self.nahodki(t) if "не сразу после" in n[2]])

    def test_shablon_soderzhit_vse_razdely(self):
        shablon = (Path(lint_otcheta.__file__).resolve().parents[1] / "shablony" / "otchet.md").read_text(encoding="utf-8")
        for r in ("Вывод", "Как поднять позиции", "Что делаем", "Цель клиники", "Цифры", "Ответы нейросетей", "Что нашли",
                  "Не делаем и почему", "Что прочитано", "Не проверено", "Проверки", "Как улучшить скилл"):
            self.assertIn("\n## %s\n" % r, shablon)


def html_alice(doli, nachalo=date(2026, 9, 21), alert=None):
    sov = []
    d = nachalo
    for x in doli:
        sov.append({"dateFrom": d.isoformat(), "dateTo": (d + timedelta(days=6)).isoformat(), "sharePercent": x})
        d += timedelta(days=7)
    init = {"userIsAuth": True, "alice": {"sov": sov, "alertType": alert,
                                          "queries": {"GENERAL": [{"url": "https://drugoy.example/"}],
                                                      "EXAMPLES": {"hasOwnExamples": [], "noOwnExamples": []}}}}
    return "<html><script>window._initData = %s;</script></html>" % json.dumps(init)


class AliceSov(Papka):
    def zapusk(self, imya, tekst, snyato, *dop):
        put = self.koren / imya
        put.write_text(tekst, encoding="utf-8")
        return tiho(alice_sov.main, [str(put), "--baza", str(self.koren), "--sposob", "страница сохранена браузером",
                                     "--snyato", snyato, "--json"] + list(dop))

    def test_sdvig_dva_razbora_podryad(self):
        kod, vyvod = self.zapusk("a.html", html_alice([0.10] * 7 + [0.20] * 5), "2026-12-14")
        self.assertEqual(kod, 0)
        itog = json.loads(vyvod)["itog"]
        self.assertAlmostEqual(itog["srednee_4"], 0.20)
        self.assertAlmostEqual(itog["sdvig_pp"], 7.5)
        self.assertAlmostEqual(itog["sdvig_pp_proshlyy"], 7.5)
        self.assertTrue(itog["vyvod"].startswith("сдвиг вверх"))
        papka = self.seo / "dannye" / "alice"
        self.assertTrue((papka / "2026-12-14.json").exists())
        self.assertNotIn("<html", (papka / "2026-12-14.json").read_text(encoding="utf-8"))
        manifest = json.loads((papka / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["razdely"][0]["status"], "ok")

    def test_odna_nedelya_ne_vyvod(self):
        kod, vyvod = self.zapusk("a.html", html_alice([0.19, 0.49, 0.19, 0.45, 0.20, 0.47, 0.21, 0.44, 0.18, 0.48]),
                                 "2026-12-14")
        self.assertTrue(json.loads(vyvod)["itog"]["vyvod"].startswith("сдвиг не подтверждён"))

    def test_nedostatochno_dannyh_ne_nol(self):
        kod, vyvod = self.zapusk("a.html", html_alice([None, None], alert="NOT_ENOUGH_DATA"), "2026-12-14")
        self.assertEqual(kod, 3)
        itog = json.loads(vyvod)["itog"]
        self.assertEqual(itog["s_dolej"], 0)
        self.assertIn("не снято", itog["vyvod"])
        stroki = (self.seo / "dannye" / "alice" / "sov-istoriya.tsv").read_text(encoding="utf-8").splitlines()
        self.assertIn("\t\tнедостаточно данных\t", stroki[1])  # пустая доля, а не 0
        manifest = json.loads((self.seo / "dannye" / "alice" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["razdely"][0]["status"], "pusto")

    def test_istoriya_propuski_i_pereschet(self):
        self.zapusk("a.html", html_alice([0.10, 0.12]), "2026-10-05")
        tsv = "date_from\tdate_to\tshare\tshare_pct\n2026-09-28\t2026-10-04\t0.1500\t15.00%\n" \
              "2026-10-19\t2026-10-25\t0.1100\t11.00%\n"
        kod, vyvod = self.zapusk("sov.tsv", tsv, "2026-10-26")
        d = json.loads(vyvod)
        self.assertEqual([n["status"] for n in d["nedeli"]], ["ок", "ок", "не снято", "не снято", "ок"])
        self.assertEqual(d["itog"]["peresschet"], [["2026-09-28", 0.12, 0.15]])
        stroki = (self.seo / "dannye" / "alice" / "sov-istoriya.tsv").read_text(encoding="utf-8")
        self.assertIn("0.1200 (снято 2026-10-05)", stroki)

    def test_csv_v_procentah(self):
        tochki = alice_sov.iz_tablicy("Неделя;Доля, %\n01.12.2026;12,5\n08.12.2026;7\n")
        self.assertEqual([round(t["share"], 3) for t in tochki], [0.125, 0.07])
        self.assertEqual(tochki[0]["date_to"], date(2026, 12, 7))

    def test_sposob_obyazatelen(self):
        put = self.koren / "a.html"
        put.write_text(html_alice([0.1]), encoding="utf-8")
        with self.assertRaises(SystemExit):
            with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
                alice_sov.main([str(put), "--baza", str(self.koren)])


if __name__ == "__main__":
    unittest.main()
