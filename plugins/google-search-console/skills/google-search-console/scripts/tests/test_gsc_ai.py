"""Команды ai, why, trend, events и добавки perf на поддельном Google. Без сети."""
import io
import re
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gsc  # noqa: E402
import sobytiya  # noqa: E402

SAYT = "https://example.ru"
POLYA = {"page": "page", "query": "query", "country": "country", "device": "device", "date": "date",
         "brandedClassification": "brand"}


class Google:
    """Считает строки, как Search Analytics: части ответов нейросетей входят в общие цифры."""

    def __init__(self, dosch=None, brend=True):
        self.stroki, self.zaprosy, self.dosch, self.brend = [], [], dosch, brend

    def pokazy(self, s, po, page="/", query="имплантация", kliki=0, pokazy=0, mesto=5.0, ai=False, brand="NON_BRANDED"):
        """kliki и pokazy за каждый день срока."""
        d, konec = date.fromisoformat(s), date.fromisoformat(po)
        while d <= konec:
            self.stroki.append({"date": d.isoformat(), "page": SAYT + page, "query": query, "country": "rus",
                                "device": "MOBILE", "clicks": kliki, "impressions": pokazy, "position": mesto,
                                "ai": ai, "brand": brand})
            d += timedelta(days=1)
        return self

    def __call__(self, method, url, body=None, scope=None):
        self.zaprosy.append(body)
        dims = body.get("dimensions") or []
        filtry = [f for g in body.get("dimensionFilterGroups", []) for f in g["filters"]]
        ispolzuet = set(dims) | {f["dimension"] for f in filtry}
        ai = body.get("scope") == "generativeAi"
        if ai and (ispolzuet & {"query", "searchAppearance", "brandedClassification"}
                   or body["type"] not in ("web", "webMultimodal", "discover")):
            raise gsc.GscHttpError(400, "scope generativeAi does not support this request")
        if "brandedClassification" in dims and not self.brend:
            raise gsc.GscHttpError(400, "brandedClassification is not available")
        svod = {}
        for r in self.stroki:
            if not body["startDate"] <= r["date"] <= body["endDate"] or (ai and not r["ai"]):
                continue
            if self.dosch and body["dataState"] == "final" and r["date"] > self.dosch:
                continue
            if "query" in ispolzuet and r["query"] is None:
                continue
            if any((r[POLYA[f["dimension"]]].lower() != f["expression"].lower()) if f["operator"] == "equals"
                   else not re.search(f["expression"], r[POLYA[f["dimension"]]], re.I) if f["operator"] == "includingRegex"
                   else f["expression"] not in r[POLYA[f["dimension"]]] for f in filtry):
                continue
            c = svod.setdefault(tuple(r[POLYA[d]] for d in dims), [0, 0, 0.0])
            c[0] += r["clicks"]
            c[1] += r["impressions"]
            c[2] += r["position"] * r["impressions"]
        rows = [{**({"keys": list(k)} if k else {}), "clicks": c, "impressions": i, "ctr": c / i,
                 **({} if ai else {"position": p / i})} for k, (c, i, p) in svod.items() if i]
        otvet = {"rows": rows} if rows else {}
        if self.dosch and body["dataState"] == "all" and dims == ["date"]:
            otvet["metadata"] = {"firstIncompleteDate":
                                 (date.fromisoformat(self.dosch) + timedelta(days=1)).isoformat()}
        return otvet


def zapusk(google, *argv):
    """Код ответа, экран и ошибки команды. События берём из файла, без ленты."""
    ekran, oshibki, kesh = io.StringIO(), io.StringIO(), tempfile.mkdtemp()
    with mock.patch.object(gsc, "gsc", side_effect=google), mock.patch.object(gsc, "CACHE_DIR", kesh), \
            mock.patch.object(gsc, "resolve_site", return_value="sc-domain:example.ru"), \
            mock.patch.object(gsc, "load_events", side_effect=lambda: sobytiya.vse(kesh)), \
            redirect_stdout(ekran), redirect_stderr(oshibki):
        kod = gsc.main(list(argv))
    return kod, ekran.getvalue(), oshibki.getvalue()


class AiTests(unittest.TestCase):
    srok = ["--start", "2026-09-01", "--end", "2026-09-07"]

    def google(self):
        g = Google()
        g.pokazy("2026-09-01", "2026-09-07", "/uslugi/implantaciya/", kliki=10, pokazy=200)
        g.pokazy("2026-09-01", "2026-09-07", "/uslugi/implantaciya/", kliki=0, pokazy=100, ai=True)
        g.pokazy("2026-09-01", "2026-09-07", "/uslugi/vinirny/", kliki=1, pokazy=50)
        g.pokazy("2026-09-01", "2026-09-07", "/uslugi/implantaciya/#cena", kliki=0, pokazy=30, ai=True)
        return g

    def test_po_stranicam(self):
        kod, ekran, _ = zapusk(self.google(), "ai", "--site", "example.ru", *self.srok)
        self.assertEqual(kod, 0)
        self.assertIn("Внутри ответов нейросетей: показы 910 (34.2% всех), клики 0", ekran)
        self.assertIn("в ответах показывают, но не кликают", ekran)
        self.assertIn("Без строк с якорем (#раздел): 1", ekran)
        self.assertNotIn("#cena", ekran.replace("(#раздел)", ""))

    def test_po_razdelam_i_sravnenie(self):
        g = self.google().pokazy("2026-08-25", "2026-08-31", "/uslugi/implantaciya/", kliki=1, pokazy=20, ai=True)
        g.pokazy("2026-08-25", "2026-08-31", "/blog/bolit-zub/", kliki=0, pokazy=10, ai=True)
        kod, ekran, _ = zapusk(g, "ai", "--site", "example.ru", "--by", "section", "--compare", *self.srok)
        self.assertEqual(kod, 0)
        stroki = {s.split()[0]: s for s in ekran.splitlines() if s.startswith("/")}
        self.assertTrue(stroki["/uslugi/"].rstrip().endswith("560"), stroki)
        self.assertTrue(stroki["/blog/"].rstrip().endswith("-70"), stroki)

    def test_pusto_eto_ne_oshibka(self):
        g = Google().pokazy("2026-09-01", "2026-09-07", kliki=1, pokazy=50)
        kod, ekran, _ = zapusk(g, "ai", "--site", "example.ru", *self.srok)
        self.assertEqual(kod, 0)
        self.assertIn("Это не ошибка доступа", ekran)

    def test_granicy_dannyh(self):
        kod, ekran, _ = zapusk(self.google(), "ai", "--site", "example.ru", "--start", "2026-05-01", "--end", "2026-09-07")
        self.assertIn("Начало сдвинуто на 18.05.2026", ekran)
        kod, _, oshibka = zapusk(self.google(), "ai", "--site", "example.ru", "--start", "2026-03-01", "--end", "2026-03-07")
        self.assertEqual(kod, 2)
        self.assertIn("начинаются 18.05.2026", oshibka)
        kod, _, oshibka = zapusk(self.google(), "ai", "--site", "example.ru", "--compare",
                                 "--start", "2026-05-20", "--end", "2026-06-10")
        self.assertEqual(kod, 2)
        self.assertIn("уменьшите --days", oshibka)

    def test_zapreschennoe_ne_sprashivaem(self):
        g = self.google()
        kod, _, oshibka = zapusk(g, "ai", "--site", "example.ru", "--query-contains", "цена", *self.srok)
        self.assertEqual(kod, 2)
        self.assertIn("не отдаёт: query", oshibka)
        self.assertFalse([z for z in g.zaprosy if z.get("scope")])


class WhyTests(unittest.TestCase):
    srok = ["--start", "2026-09-29", "--end", "2026-10-12"]

    def test_pokazy_ushli_v_otvety(self):
        g = Google().pokazy("2026-09-15", "2026-09-28", "/a/", kliki=50, pokazy=1000)
        g.pokazy("2026-09-29", "2026-10-12", "/a/", kliki=25, pokazy=500)
        g.pokazy("2026-09-29", "2026-10-12", "/a/", kliki=2, pokazy=500, ai=True)
        kod, ekran, _ = zapusk(g, "why", "--site", "example.ru", *self.srok)
        self.assertEqual(kod, 0)
        self.assertIn("ВЫВОД: В основном это ответы нейросети", ekran)
        self.assertIn("Оговорка:", ekran)
        self.assertIn("обновление против спама, сентябрь 2026", ekran)
        self.assertRegex(ekran, r"/a/\s+700\s+378\s+-322\s+14000\s+14000\s+сдвиг")

    def test_shum_bez_prichin(self):
        g = Google().pokazy("2026-09-15", "2026-10-12", "/a/", kliki=2, pokazy=100)
        g.pokazy("2026-09-29", "2026-09-29", "/a/", kliki=3, pokazy=100)
        _, ekran, _ = zapusk(g, "why", "--site", "example.ru", *self.srok)
        self.assertIn("внутри случайного разброса", ekran)
        self.assertNotIn("Проверить:", ekran)
        self.assertNotIn("Из чего сложилось", ekran)

    def test_do_nachala_dannyh_i_s_filtrom_zaprosa(self):
        g = Google().pokazy("2026-05-01", "2026-05-14", "/a/", kliki=50, pokazy=1000)
        g.pokazy("2026-05-15", "2026-05-28", "/a/", kliki=20, pokazy=1000)
        _, ekran, _ = zapusk(g, "why", "--site", "example.ru", "--start", "2026-05-15", "--end", "2026-05-28")
        self.assertIn("Доли ответов нейросети нет: прошлый отрезок начинается раньше 18.05.2026", ekran)
        self.assertNotIn("внутри ответов нейросети\n", ekran)
        g.pokazy("2026-09-15", "2026-10-12", "/a/", kliki=5, pokazy=100)
        g.zaprosy.clear()
        kod, ekran, _ = zapusk(g, "why", "--site", "example.ru", "--query-contains", "имплант", *self.srok)
        self.assertEqual(kod, 0)
        self.assertIn("с фильтром по запросу", ekran)
        self.assertFalse([z for z in g.zaprosy if z.get("scope")])

    def test_vypavshaya_stranica_ne_pryachetsya_v_summe(self):
        """Страница пропала ещё в прошлом отрезке: сумма ровная, а вывод «причину не ищем» неверен."""
        g = Google().pokazy("2026-07-20", "2026-10-12", "/a/", kliki=12, pokazy=500)
        g.pokazy("2026-07-20", "2026-09-10", "/viniry/", kliki=1, pokazy=10)
        _, ekran, _ = zapusk(g, "why", "--site", "example.ru", *self.srok)
        self.assertIn("ВЫПАЛИ ИЗ ПОКАЗОВ", ekran)
        self.assertRegex(ekran, r"/viniry/: раньше показов 530, переходов 53, последний показ 10\.09\.2026")
        self.assertNotIn("Причину не ищем", ekran)

    def test_ne_kratno_nedele(self):
        g = Google().pokazy("2026-09-01", "2026-10-12", "/a/", kliki=5, pokazy=100)
        _, ekran, _ = zapusk(g, "why", "--site", "example.ru", "--start", "2026-10-01", "--end", "2026-10-10")
        self.assertIn("не кратен неделе", ekran)


class OknaTests(unittest.TestCase):
    """Отрезки рядом, страницы по типам, запросы с именем вычтены."""

    def test_glavnaya_cifra(self):
        g = Google().pokazy("2026-08-01", "2026-08-10", "/uslugi/a/", kliki=5, pokazy=100, query="имплант цена")
        g.pokazy("2026-08-01", "2026-08-10", "/uslugi/a/", kliki=2, pokazy=10, query="ромашка имплант")
        g.pokazy("2026-08-01", "2026-08-10", "/uslugi/a/", kliki=1, pokazy=10, query=None)
        g.pokazy("2026-09-01", "2026-09-10", "/uslugi/a/", kliki=1, pokazy=100, query="имплант цена")
        g.pokazy("2026-09-01", "2026-09-10", "/ceny/", kliki=1, pokazy=100, query="имплант цена")
        g.pokazy("2026-09-01", "2026-09-10", "/blog/a/", kliki=3, pokazy=100, query="болит зуб")
        put = os.path.join(tempfile.mkdtemp(), "tipy.tsv")
        with open(put, "w", encoding="utf-8") as fh:
            fh.write("/uslugi/*\tуслуги и цены\n/ceny/\tуслуги и цены\n")
        kod, ekran, _ = zapusk(g, "okna", "--site", "example.ru", "--tipy", put, "--brand", "ромашк",
                               "--okno", "2026-08-01:2026-08-10", "--okno", "2026-09-01:2026-09-10")
        self.assertEqual(kod, 0)
        self.assertRegex(ekran, r"услуги и цены\s+60\s+1100\s+20\s+2000")
        self.assertRegex(ekran, r"остальное\s+0\s+0\s+30\s+1000")
        self.assertIn("услуги и цены: 60 → 20, больше обычного разброса", ekran)
        self.assertIn("Переходов по имени (видимые запросы): 20 → 0", ekran)
        self.assertNotIn("имя, скорее всего, не вычтено", ekran)

    def test_imya_ne_nashlos_ni_razu(self):
        """Опечатка в выражении имени: главная цифра с именем внутри не выдаётся за чистую."""
        g = Google().pokazy("2026-08-01", "2026-08-10", "/uslugi/a/", kliki=5, pokazy=100, query="ромашка имплант")
        g.pokazy("2026-09-01", "2026-09-10", "/uslugi/a/", kliki=5, pokazy=100, query="ромашка имплант")
        kod, ekran, _ = zapusk(g, "okna", "--site", "example.ru", "--brand", "ромшк",
                               "--okno", "2026-08-01:2026-08-10", "--okno", "2026-09-01:2026-09-10")
        self.assertEqual(kod, 0)
        self.assertIn("имя, скорее всего, не вычтено", ekran)
        self.assertIn("--brand 'ромшк'", ekran)

    def test_raznaya_dlina_i_oshibki(self):
        g = Google().pokazy("2026-08-01", "2026-09-10", "/a/", kliki=5, pokazy=100)
        _, ekran, _ = zapusk(g, "okna", "--site", "example.ru", "--okno", "2026-08-01:2026-08-10", "--okno", "2026-09-01:2026-09-05")
        self.assertIn("сравнивать нельзя", ekran)
        kod, _, oshibka = zapusk(g, "okna", "--site", "example.ru", "--okno", "август")
        self.assertEqual(kod, 2)

    def test_tochnyy_adres_glavnee_zvezdochki(self):
        tipy = [("/uslugi/*", "услуги"), ("/uslugi/", "список"), ("/uslugi/deti/*", "дети")]
        self.assertEqual([gsc.tip_adresa(SAYT + x, tipy) for x in ("/uslugi/", "/uslugi/a/", "/uslugi/deti/b/", "/")],
                         ["список", "услуги", "дети", "остальное"])


class TrendTests(unittest.TestCase):
    def test_stupen_ryadom_s_obnovleniem(self):
        g = Google().pokazy("2026-08-31", "2026-11-15", kliki=40, pokazy=1000, mesto=5.0)
        g.pokazy("2026-11-16", "2026-12-20", kliki=16, pokazy=800, mesto=11.0)
        kod, ekran, _ = zapusk(g, "trend", "--site", "example.ru", "--end", "2026-12-20")
        self.assertEqual(kod, 0)
        self.assertIn("ФОРМА: ступень", ekran)
        self.assertIn("280 → 112, это -60%", ekran)
        self.assertIn("Перелом на неделе с 16.11.2026. Рядом у Google: базовое обновление, ноябрь 2026", ekran)
        self.assertIn("Что двинулось: место стало ниже", ekran)

    def test_stupen_bez_obnovleniya(self):
        g = Google().pokazy("2026-04-27", "2026-07-26", kliki=40, pokazy=1000)
        g.pokazy("2026-07-27", "2026-08-16", kliki=10, pokazy=250)
        _, ekran, _ = zapusk(g, "trend", "--site", "example.ru", "--end", "2026-08-16", "--country", "rus")
        self.assertIn("Перелом на неделе с 27.07.2026. Обновлений Google рядом нет", ekran)
        self.assertIn("показов меньше: спрос, сезон или выпавшие страницы", ekran)

    def test_iskazhennoe_mesto_ne_obyasnyaem(self):
        g = Google().pokazy("2026-01-05", "2026-03-01", kliki=40, pokazy=1000, mesto=5.0)
        g.pokazy("2026-03-02", "2026-04-26", kliki=10, pokazy=900, mesto=15.0)
        _, ekran, _ = zapusk(g, "trend", "--site", "example.ru", "--end", "2026-04-26")
        self.assertIn("причину по ним не называем", ekran)
        self.assertNotIn("Что двинулось", ekran)

    def test_malo_nedel(self):
        kod, _, oshibka = zapusk(Google(), "trend", "--site", "example.ru", "--weeks", "4")
        self.assertEqual(kod, 2)
        self.assertIn("не меньше 8 недель", oshibka)


class EventsTests(unittest.TestCase):
    def test_spisok_i_chistoe_okno(self):
        class Den(date):
            @classmethod
            def today(cls):
                return cls(2026, 12, 30)
        with mock.patch.object(gsc, "date", Den):
            kod, ekran, _ = zapusk(Google(), "events", "--days", "60")
        self.assertEqual(kod, 0)
        self.assertIn("базовое обновление, декабрь 2026", ekran)
        self.assertNotIn("август", ekran)
        self.assertIn("сравнивать 25.11.2026–01.12.2026 с 19.12.2026–25.12.2026", ekran)


class PerfTests(unittest.TestCase):
    srok = ["--start", "2026-09-01", "--end", "2026-09-07"]

    def google(self, **k):
        g = Google(**k)
        g.pokazy("2026-09-01", "2026-09-07", "/", "клиника ромашка", kliki=5, pokazy=10, brand="BRANDED")
        g.pokazy("2026-09-01", "2026-09-07", "/uslugi/", "имплантация цена", kliki=1, pokazy=40)
        return g.pokazy("2026-09-01", "2026-09-07", "/uslugi/", None, kliki=3, pokazy=60)

    def test_brend_po_google_i_zapasnoy_put(self):
        _, ekran, _ = zapusk(self.google(), "perf", "--site", "example.ru", "--google-brand", *self.srok)
        self.assertIn("с названием сайта клики 35, показы 70; без названия клики 28, показы 700", ekran)
        kod, ekran, _ = zapusk(self.google(brend=False), "perf", "--site", "example.ru", "--brand", "ромашк", *self.srok)
        self.assertEqual(kod, 0)
        self.assertIn("Верим --brand", ekran)
        self.assertIn("Бренд: клики 35", ekran)

    def test_skrytye_zaprosy_po_stranicam(self):
        _, ekran, _ = zapusk(self.google(), "perf", "--site", "example.ru", "--dims", "page", "--hidden", *self.srok)
        self.assertIn("Запрос скрыт: 21 кликов из 63", ekran)
        self.assertRegex(ekran, r"/uslugi/\s+28\s+700\s+4\.0\s+5\.0\s+21\s+60\.0")
        kod, _, oshibka = zapusk(self.google(), "perf", "--site", "example.ru", "--hidden", *self.srok)
        self.assertEqual(kod, 2)
        self.assertIn("--dims page", oshibka)

    def test_posledniy_doschitannyy_den(self):
        _, ekran, _ = zapusk(self.google(dosch="2026-09-05"), "perf", "--site", "example.ru", "--fresh", *self.srok)
        self.assertIn("Последний досчитанный день: 05.09.2026", ekran)

    def test_sravnenie_govorit_pro_shum(self):
        g = self.google().pokazy("2026-08-25", "2026-08-31", "/", kliki=9, pokazy=110)
        _, ekran, _ = zapusk(g, "perf", "--site", "example.ru", "--compare", *self.srok)
        self.assertIn("Сдвиг кликов +0, случайный разброс ±22.4: это шум", ekran)

    def test_quickwins_staryy_period(self):
        g = Google().pokazy("2026-04-01", "2026-06-20", mesto=9.0, kliki=1, pokazy=20)
        _, ekran, _ = zapusk(g, "quickwins", "--site", "example.ru", "--start", "2026-04-01", "--end", "2026-06-20")
        self.assertIn("До 27.04.2026 Google записывал показы и место с искажением", ekran)

    def test_pustoy_hvost_ne_padenie(self):
        konec = date.today() - timedelta(days=6)              # Google задержался на три дня
        g = Google().pokazy((konec - timedelta(days=90)).isoformat(), konec.isoformat(), "/", kliki=10, pokazy=100)
        for komanda in (["perf", "--compare", "--days", "7"], ["why", "--days", "7"], ["trend", "--weeks", "8"]):
            _, ekran, _ = zapusk(g, komanda[0], "--site", "example.ru", *komanda[1:])
            self.assertIn("период сдвинут", ekran, komanda)
        _, ekran, _ = zapusk(g, "perf", "--site", "example.ru", "--compare", "--days", "7")
        self.assertIn("Сдвиг кликов +0", ekran)
        _, ekran, _ = zapusk(g, "perf", "--site", "example.ru", "--compare", "--days", "7",
                             "--end", (date.today() - timedelta(days=3)).isoformat())
        self.assertIn("сдвигу не верить", ekran)

    def test_obryv_dannyh(self):
        g = Google().pokazy("2026-04-01", "2026-06-20", kliki=1, pokazy=20)
        _, ekran, _ = zapusk(g, "perf", "--site", "example.ru", "--compare")
        self.assertIn("ни одного показа", ekran)


if __name__ == "__main__":
    unittest.main()
