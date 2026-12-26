"""Каждое правило проверки отчёта: ловит плохую строку и не трогает хорошую."""
import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import proverka_otcheta as p  # noqa: E402

HOROSHIY = """# Google и ответы нейросетей: lilia.example

Дата: 2027-02-20
Период: 21.01.2027–17.02.2027 против 24.12.2026–20.01.2027
Город: Казань, телефон
Откуда цифры: Search Console до 17.02, снимки ответов 18.02, счётчик Метрики

## Вывод

Сайт на третьем этапе: страницы услуг. Мешает то, что на странице имплантации нет цен. Следующий шаг один: цены с составом.

## Цифры

Помехи периода: базовое обновление, январь 2027 (12.01.2027–26.01.2027), попало в оба периода.

| Показатель | Было | Стало | Как читать |
|---|---|---|---|
| Переходы без имени на услуги и цены | 120 | 131 | внутри разброса |
| Переходы по имени клиники | 300 | 410 | рост, предварительно: рядом обновление |
| Записи с этих страниц | 9 | 11 | внутри разброса |

## Ответы нейросетей

Снимок 18.02.2027: вопросов 30, проб 1, окно браузера, Казань, телефон.

| Система | Ответов | Названа | Только в источниках | Нет |
|---|---|---|---|---|
| Google | 21 | 2 | 3 | 16 |
| Алиса | 30 | 1 | 4 | 25 |

В Google нас назвали в 2 из 21 ответа, в Алисе в 1 из 30.

## Что нашли

| № | Страница | Что не так | Доказательство |
|---|---|---|---|
| 1 | /implantaciya/ | цена только картинкой | снимок страницы 18.02 |

## Что делаем

| № | Страница | Действие | Почему | Как проверим | Когда судим | Яндекс | Кто |
|---|---|---|---|---|---|---|---|
| 1 | /implantaciya/ | поставить таблицу цен текстом | люди спрашивают цену, ответа на странице нет | переходы и доля ответов | 2027-04-20 | поможет: цены и там нужны текстом | менеджер |
| 2 | /ceny/ | дать ссылки на страницы услуг | на страницу не ведёт ни одной ссылки | ссылки стоят на странице | 2027-02-27 | поможет | менеджер |

## Не делаем и почему

- llms.txt: Google его не читает, рост от него не доказан.

## Не проверено

- Скорость на телефоне: доступа к отчёту нет.
"""


class Kalendar:
    """Календарь на два события, чтобы тесты не зависели от настоящего списка."""

    @staticmethod
    def kuda_popalo(sob, do, posle, segodnya):
        s, po = date.fromisoformat(sob["s"]), date.fromisoformat(sob["po"])
        v = [imya for imya, x in (("попало в первый период", do), ("попало во второй период", posle)) if x and s <= x[1] and po >= x[0]]
        return "попало в оба периода" if len(v) == 2 else v[0] if v else None


SOBYTIYA = [{"vid": "obnovlenie", "s": "2027-01-12", "po": "2027-01-26", "tekst": "базовое обновление, январь 2027"},
            {"vid": "sboy", "s": "2027-02-01", "po": "2027-02-03", "kasaetsya": ["ai"], "tekst": "недосчитаны показы в ответах"}]
KAL = (Kalendar, SOBYTIYA)


def kody(tekst, **kw):
    return {n["pravilo"] for n in p.proverit(tekst, **kw)}


def zamena(bylo, stalo):
    assert HOROSHIY.count(bylo) >= 1, bylo
    return HOROSHIY.replace(bylo, stalo, 1)


class Horoshiy(unittest.TestCase):
    def test_chisto(self):
        self.assertEqual(p.proverit(HOROSHIY, kalendar=KAL), [])

    def test_shablon_ne_schitaetsya_otchetom(self):
        put = Path(p.__file__).resolve().parents[2] / "shablony" / "otchet.md"
        self.assertIn("П-01", kody(put.read_text(encoding="utf-8")))


class Shapka(unittest.TestCase):
    def test_net_goroda_daty_perioda(self):
        for bylo in ("Город: Казань, телефон\n", "Дата: 2027-02-20\n", "Период: 21.01.2027–17.02.2027 против 24.12.2026–20.01.2027\n"):
            self.assertIn("П-01", kody(zamena(bylo, "")), bylo)

    def test_raznaya_dlina(self):
        n = [x for x in p.proverit(zamena("24.12.2026–20.01.2027", "01.01.2027–20.01.2027")) if x["pravilo"] == "П-01"]
        self.assertIn("28 и 20 дней", n[0]["chto"])

    def test_bez_dostupa_mozhno_bez_dat(self):
        t = zamena("Период: 21.01.2027–17.02.2027 против 24.12.2026–20.01.2027", "Период: цифр Google нет, доступ не открыт")
        t = re.sub(r"\| Показатель.*?\n\n", "Цифр нет, доступ не открыт.\n\n", t, flags=re.S)
        self.assertNotIn("П-01", kody(t))
        self.assertIn("П-01", kody(t.replace("Цифр нет, доступ не открыт.", "Переходы 120 → 200.")))


class Pomehi(unittest.TestCase):
    def test_obnovlenie_ne_nazvano(self):
        t = zamena("Помехи периода: базовое обновление, январь 2027 (12.01.2027–26.01.2027), попало в оба периода.", "Помехи периода: нет.")
        n = [x for x in p.proverit(t, kalendar=KAL) if x["pravilo"] == "П-02"]
        self.assertEqual(n[0]["uroven"], p.STOP)
        self.assertIn("январь 2027", n[0]["chto"])

    def test_sboy_ii_vazhen_tolko_s_otchetom_ii(self):
        self.assertNotIn("П-02", kody(HOROSHIY, kalendar=KAL))
        t = zamena("| Записи с этих", "| Показы в ответах ИИ Google | 500 | 510 | внутри разброса |\n| Записи с этих")
        self.assertIn("П-02", kody(t, kalendar=KAL))

    def test_bez_kalendarya_preduprezhdenie(self):
        n = [x for x in p.proverit(HOROSHIY, kalendar=None) if x["pravilo"] == "П-02"]
        self.assertEqual(n[0]["uroven"], p.VNIMANIE)

    def test_nastoyashchiy_kalendar_chitaetsya(self):
        if p.sosedi.papka("google-search-console") is None:
            self.skipTest("скилл google-search-console рядом не установлен")
        kal = p.kalendar_google()
        self.assertIsNotNone(kal)
        t = zamena("21.01.2027–17.02.2027 против 24.12.2026–20.01.2027", "25.11.2026–22.12.2026 против 28.10.2026–24.11.2026")
        n = [x for x in p.proverit(t, kalendar=kal) if x["pravilo"] == "П-02"]
        self.assertIn("декабрь 2026", n[0]["chto"])


class Chisla(unittest.TestCase):
    def stroka(self, s):
        return kody(zamena("Сайт на третьем этапе", s + "\n\nСайт на третьем этапе"), kalendar=KAL)

    def test_procent_bez_bazy(self):
        self.assertIn("П-03", self.stroka("Доля мобильных 40 %."))
        self.assertNotIn("П-03", self.stroka("С телефона 40 из 100 переходов, 40 %."))
        self.assertNotIn("П-03", self.stroka("Каталогам достаётся 3 % ссылок (T4-05)."))
        self.assertNotIn("П-03", self.stroka("Скидка 10 % стоит на странице без срока."))
        self.assertNotIn("П-03", self.stroka("На странице написано «гарантия 100 %», опоры нет."))

    def test_plus_sto_procentov_iz_dvuh(self):
        self.assertIn("П-03", self.stroka("Переходы на цены 2 → 4, это +100 %."))
        self.assertIn("П-03", self.stroka("Нас назвали в 3 из 8 ответов, 38 %."))

    def test_rost_vnutri_razbrosa(self):
        self.assertIn("П-04", self.stroka("Переходы выросли: 59 → 64."))
        self.assertIn("П-04", self.stroka("Показы упали с 1 000 до 960."))
        self.assertNotIn("П-04", self.stroka("Переходы 59 → 64, внутри разброса."))
        self.assertNotIn("П-04", self.stroka("Переходы выросли, предварительно: 59 → 164."))
        self.assertNotIn("П-04", self.stroka("Среднее место изменилось 9 → 8, больше показов по хвосту."))

    def test_tablica_i_spryatannoe_padenie(self):
        self.assertIn("П-04", kody(zamena("| 120 | 131 | внутри разброса |", "| 120 | 131 | рост |")))
        self.assertIn("П-04", kody(zamena("| 120 | 131 | внутри разброса |", "| 220 | 131 | внутри разброса |")))

    def test_srednyaya_poziciya(self):
        self.assertIn("П-09", self.stroka("Средняя позиция выросла с 14 до 11."))

    def test_rost_vo_vremya_obnovleniya(self):
        t = zamena("рост, предварительно: рядом обновление", "рост")
        self.assertIn("П-14", kody(t, kalendar=KAL))
        self.assertNotIn("П-14", kody(t, kalendar=(Kalendar, SOBYTIYA[1:])))


class Provereno(unittest.TestCase):
    def test_razdel_obyazatelen(self):
        self.assertIn("П-05", kody(HOROSHIY.split("## Не проверено")[0]))
        self.assertIn("П-05", kody(HOROSHIY.split("- Скорость на телефоне")[0]))

    def test_spryatali_neproverennoe(self):
        t = zamena("- Скорость на телефоне: доступа к отчёту нет.", "- Всё проверено.")
        self.assertNotIn("П-05", kody(t))
        self.assertIn("П-05", kody(t.replace("снимок страницы 18.02 |", "страницу не удалось открыть |")))

    def test_vse_horosho_bez_chisla(self):
        self.assertIn("П-05", kody(zamena("Сайт на третьем", "Технических ошибок нет. Сайт на третьем")))
        self.assertNotIn("П-05", kody(zamena("Сайт на третьем", "Проверено 40 страниц, ошибок нет. Сайт на третьем")))
        self.assertIn("П-05", kody("Всё в порядке, технических проблем нет.", korotko=True))


class Neyroseti(unittest.TestCase):
    def test_net_chisla_voprosov_i_prob(self):
        self.assertIn("П-06", kody(zamena("вопросов 30, проб 1, ", "")))
        self.assertIn("П-06", kody(zamena("Снимок 18.02.2027: ", "Снимок: ")))

    def test_ne_snimali(self):
        t = re.sub(r"Снимок 18\.02.*?(?=## Что нашли)", "Не снимали: список вопросов ждёт сотрудника.\n\n", HOROSHIY, flags=re.S)
        self.assertNotIn("П-06", kody(t))
        self.assertIn("П-06", kody(t.replace("Не снимали: список вопросов ждёт сотрудника.", "В ChatGPT нас нигде нет.")))

    def test_nol_bez_zamera(self):
        self.assertIn("П-06", kody(zamena("Сайт на третьем", "Доля в ответах Алисы 0 %. Сайт на третьем")))
        self.assertNotIn("П-06", kody(zamena("Сайт на третьем", "В Алисе нас назвали в 0 из 30 ответов. Сайт на третьем")))

    def test_sistemy_smeshany(self):
        self.assertIn("П-06", kody(zamena("В Google нас назвали в 2 из 21 ответа, в Алисе в 1 из 30.", "В Google и Алисе нас назвали в 3 из 51 ответа.")))

    def test_okno_i_api(self):
        self.assertIn("П-06", kody(zamena("Сайт на третьем", "По окну и API вместе ChatGPT назвал нас в 5 из 60 ответов. Сайт на третьем")))

    def test_net_razdela(self):
        self.assertIn("П-06", kody(re.sub(r"## Ответы нейросетей.*?(?=## Что нашли)", "", HOROSHIY, flags=re.S)))


class Obeshchaniya(unittest.TestCase):
    PLOHO = ("Гарантируем рост переходов.", "Выведем страницу имплантации в топ-3.", "Через две недели увидим рост переходов.",
             "После правки клиника попадёт в ответы ChatGPT.", "Переходы вырастут на 30 штук.", "Эффект будет через 10 дней.", "Гарантированно выйдем в первые места.")
    HOROSHO = ("Рост не обещаем, обещаем замер через два месяца.", "Место в ответе никто не гарантирует.",
               "Если цены появятся, страница может попасть в ответы.", "Через две недели проверим, что страница в индексе.",
               "О результате раньше четырёх недель судить нельзя.")

    def test_ploho(self):
        for s in self.PLOHO:
            self.assertIn("П-07", kody(zamena("Сайт на третьем", s + " Сайт на третьем")), s)
            self.assertIn("П-07", kody(s, korotko=True), s)

    def test_horosho(self):
        for s in self.HOROSHO:
            self.assertNotIn("П-07", kody(zamena("Сайт на третьем", s + " Сайт на третьем")), s)

    def test_srok_v_plane(self):
        self.assertIn("П-07", kody(zamena("| 2027-04-20 |", "| 2027-03-01 |")))
        self.assertIn("П-07", kody(zamena("| 2027-04-20 |", "| D+14 |")))


class Mify(unittest.TestCase):
    def test_rost_ot_mifa(self):
        self.assertIn("П-08", kody(zamena("Сайт на третьем", "Переходы выросли благодаря llms.txt. Сайт на третьем")))
        self.assertIn("П-08", kody(zamena("Сайт на третьем", "Рост дала разметка FAQPage, она сработала. Сайт на третьем")))
        self.assertNotIn("П-08", kody(zamena("Сайт на третьем", "Рост дали не разметка и не llms.txt: это миф. Сайт на третьем")))

    def test_mif_v_plane(self):
        self.assertIn("П-08", kody(zamena("поставить таблицу цен текстом", "добавить файл llms.txt")))
        self.assertIn("П-08", kody(zamena("поставить таблицу цен текстом", "увеличить объём текста до 8000 знаков")))


class Plan(unittest.TestCase):
    def test_pustye_yacheyki(self):
        self.assertIn("П-12", kody(zamena("| поможет: цены и там нужны текстом |", "| |")))
        self.assertIn("П-12", kody(zamena("| 1 | /implantaciya/ | поставить", "| 1 | имплантация | поставить")))

    def test_net_stolbca_i_razdela(self):
        n = [x for x in p.proverit(HOROSHIY.replace("| Яндекс |", "| Прочее |")) if x["pravilo"] == "П-12"]
        self.assertIn("Яндекс", n[0]["chto"])
        self.assertIn("П-12", kody(re.sub(r"## Что делаем.*?(?=## Не делаем)", "", HOROSHIY, flags=re.S)))

    def test_bolshe_semi(self):
        s = next(x for x in HOROSHIY.splitlines() if x.startswith("| 2 | /ceny/"))
        n = [x for x in p.proverit(HOROSHIY.replace(s, "\n".join([s] * 7)), kalendar=KAL)]
        self.assertEqual({(x["pravilo"], x["uroven"]) for x in n}, {("П-12", p.VNIMANIE)})

    def test_srochnyy_remont_sverh_scheta(self):
        stroka = next(x for x in HOROSHIY.split("\n") if x.startswith("| 1 | /implantaciya/"))
        semya = [stroka.replace("| 1 |", "| %d |" % i, 1) for i in range(1, 8)]
        for nomer in ("П-1, ремонт", "Р1"):
            t = HOROSHIY.replace(stroka, "\n".join([stroka.replace("| 1 |", "| %s |" % nomer, 1)] + semya))
            self.assertNotIn("П-12", kody(t), nomer)


class Istochniki(unittest.TestCase):
    def test_google_govorit(self):
        self.assertIn("П-13", kody(zamena("Сайт на третьем", "Google говорит, что цены важны. Сайт на третьем")))
        self.assertNotIn("П-13", kody(zamena("Сайт на третьем", "Google пишет об этом прямо: https://support.google.com/x. Сайт на третьем")))
        self.assertNotIn("П-13", kody(zamena("Сайт на третьем", "Google считает переходы по-своему. Сайт на третьем")))

    def test_podpis_stolbca(self):
        self.assertIn("П-11", kody(zamena("| Показатель | Было |", "| | Было |")))

    def test_sverka_s_vygruzkoy(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "perf.tsv").write_text("page\tclicks\n/a\t120\n/b\t131.0\n/c\t300\n/d\t410\n/e\t11\n/f\t21\n/g\t16\n/h\t30\n/i\t25\n",
                                           encoding="utf-8")
            dannye, faylov = p.chisla_dannyh([d])
        self.assertEqual(faylov, 1)
        self.assertNotIn("П-10", kody(HOROSHIY, dannye=dannye, kalendar=KAL))
        self.assertIn("П-10", kody(zamena("| 300 | 410 |", "| 305 | 410 |"), dannye=dannye))

    def test_zayavki_bez_istochnika(self):
        self.assertIn("П-10", kody(zamena(", счётчик Метрики", "")))


class Zapusk(unittest.TestCase):
    def zapusk(self, tekst, *klyuchi):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d, "otchet.md")
            f.write_text(tekst, encoding="utf-8")
            vyvod = io.StringIO()
            with contextlib.redirect_stdout(vyvod):
                kod = p.main([str(f), *klyuchi])
        return kod, vyvod.getvalue()

    def test_kody_vozvrata(self):
        self.assertEqual(self.zapusk("Гарантируем рост.", "--korotko")[0], 3)
        self.assertEqual(self.zapusk("Цены на странице имплантации готовы, проверили сегодня.", "--korotko")[0], 0)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(p.main(["/net/takogo.md"]), 2)

    def test_json(self):
        kod, v = self.zapusk("Гарантируем рост.", "--korotko", "--json")
        self.assertEqual(json.loads(v)["stop"], 1)

    def test_kod_v_ogradke_ne_chitaetsya(self):
        self.assertEqual(self.zapusk("Готово.\n```\nГарантируем рост 100 %\n```\n", "--korotko")[0], 0)

    def test_vse_pravila_opisany(self):
        ishodnik = Path(p.__file__).read_text(encoding="utf-8")
        for k in range(1, 15):
            self.assertRegex(ishodnik, r"\n  П-%02d (?:стоп|внимание)" % k)


if __name__ == "__main__":
    unittest.main()
