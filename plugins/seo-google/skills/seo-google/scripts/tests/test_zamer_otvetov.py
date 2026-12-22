"""Замер ответов нейросетей: без сети, на придуманной клинике."""
import csv
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import zamer_otvetov as zo  # noqa: E402
from lib.statistika import sluchayno, wilson  # noqa: E402

IMYA = ["--nazvanie", "Белая Лилия,Belaya Liliya", "--domen", "lilia.example"]


def stroka(vopros, otvet="есть", tekst="", ist="", proba=1, gruppa="цена", sistema="Google обзор", data="2026-12-01",
           gorod="Казань", sposob="окно", fayl=""):
    return dict(zip(zo.POLYA, (data, sistema, sposob, gorod, "компьютер", gruppa, vopros, proba, otvet, tekst, fayl, ist, "")))


class Osnova(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.papka = Path(self._tmp.name)

    def snimok(self, stroki, imya="a.tsv"):
        put = self.papka / imya
        zo.zapisat(put, zo.POLYA, stroki)
        return str(put)

    def zapusk(self, *argi):
        vyvod = []
        kod = zo.main([str(a) for a in argi], vyvod=vyvod.append, segodnya=date(2026, 12, 23))
        return kod, "\n".join(vyvod)

    def schet(self, stroki, *eshche):
        return self.zapusk("schet", self.snimok(stroki), *IMYA, *eshche)


class Statistika(unittest.TestCase):
    def test_wilson(self):
        niz, verh = wilson(0, 154)
        self.assertEqual(niz, 0)
        self.assertAlmostEqual(verh, 0.0243, places=3)
        niz, verh = wilson(10, 20)
        self.assertAlmostEqual(niz, 0.299, places=2)
        self.assertAlmostEqual(verh, 0.701, places=2)
        self.assertEqual(wilson(0, 0), (0.0, 1.0))

    def test_peremeny(self):
        self.assertEqual(sluchayno(0, 0), 1)
        self.assertEqual(sluchayno(3, 3), 1)
        self.assertGreater(sluchayno(5, 0), 0.05)
        self.assertLess(sluchayno(6, 0), 0.05)
        self.assertEqual(sluchayno(9, 2), sluchayno(2, 9))


class Schet(Osnova):
    def test_net_otveta_uhodit_iz_znamenatelya(self):
        kod, t = self.schet([stroka("Сколько стоит имплант?", tekst="Цены разные.", ist="https://lilia.example/impl/"),
                             stroka("Стоматология рядом", otvet="нет")])
        self.assertEqual(kod, 0)
        self.assertIn("Вопросов без названия клиники: 2, ответ нейросети есть в 1", t)
        self.assertIn("Сайт клиники в источниках хотя бы раз: 1 из 1 вопросов", t)

    def test_pustaya_kletka_ne_ravna_net(self):
        _, t = self.schet([stroka("Сколько стоит имплант?", tekst="Цены разные."), stroka("Цена коронки", ist="нет")])
        self.assertIn("в источниках хотя бы раз: 0 из 1 вопросов", t)
        self.assertIn("названа в тексте хотя бы раз: 0 из 1 вопросов", t)
        self.assertEqual(t.count("не проверено вопросов: 1"), 2)

    def test_malo_voprosov_bez_procentov(self):
        stroki = [stroka("Вопрос %d" % i, ist="https://lilia.example/" if i < 3 else "нет") for i in range(9)]
        _, t = self.schet(stroki)
        self.assertIn("3 из 9 вопросов;", t)
        self.assertNotIn("%", t)
        _, t = self.schet(stroki + [stroka("Вопрос 9", ist="нет")])
        self.assertIn("3 из 10 вопросов, 30 % (коридор", t)

    def test_vopros_s_imenem_otdelno(self):
        _, t = self.schet([stroka("Цена импланта", tekst="В городе есть клиники.", ist="нет"),
                           stroka("Белая Лилия отзывы", gruppa="имя", tekst="Белая Лилия работает.", ist="https://lilia.example/")])
        self.assertIn("в источниках хотя бы раз: 0 из 1", t)
        self.assertIn("узнали 1 из 1 вопросов, сайт в источниках 1 из 1", t)

    def test_neskolko_prob_eto_odin_vopros(self):
        _, t = self.schet([stroka("Цена импланта", ist=i, proba=n) for n, i in enumerate(("нет", "lilia.example/a", "нет"), 1)])
        self.assertIn("хотя бы раз: 1 из 1 вопросов; проб 1 из 3", t)
        self.assertNotIn("Проб на вопрос от", t)
        _, t = self.schet([stroka("Цена импланта", ist="нет")])
        self.assertIn("Проб на вопрос от 1", t)

    def test_razrezy_ne_smeshivayutsya(self):
        _, t = self.schet([stroka("Цена импланта", ist="lilia.example/"), stroka("Цена импланта", ist="нет", sposob="API"),
                           stroka("Цена импланта", ist="нет", gorod="Уфа")])
        for r in ("Google обзор · окно · Казань", "Google обзор · API · Казань", "Google обзор · окно · Уфа"):
            self.assertIn(r, t)
        self.assertNotIn("из 2 вопросов", t)

    def test_domen_tselikom(self):
        nashi = ["lilia.example"]
        for a, itog in (("https://www.lilia.example/x", True), ("spb.lilia.example", True), ("https://ne-lilia.example/", False),
                        ("https://lilia.example.ru/", False), ("https://other.example/?u=lilia.example", False)):
            self.assertEqual(zo.nash(a, nashi), itog, a)

    def test_imya_tselym_slovom(self):
        imya = zo.shablon_imeni(["Белая Лилия", "ДентЛайф"])
        est = lambda t: bool(imya.search(zo._gladko(t)))  # noqa: E731
        self.assertTrue(est("Клиника «Белая Лилия» принимает"))
        self.assertTrue(est("**белая-лилия**"))
        self.assertFalse(est("Белая лилиями украшена"))
        self.assertFalse(est("ДентЛайфСтайл"))

    def test_frazy_dlya_sverki(self):
        _, t = self.schet([stroka("Цена импланта", ist="нет", tekst="Белая Лилия: имплант от 25 000 руб., +7 (843) 200-00-00."),
                           stroka("Кто лечит детей", ist="нет", tekst="Сведений много. Не нашёл данных о клинике Белая Лилия.")])
        self.assertRegex(t, r"сверь: 25 ?000.*843")
        self.assertIn("[ничего не знает]", t)

    def test_kogo_berut_i_sosed(self):
        _, t = self.schet([stroka("Цена импланта", ist="https://dentx.example/uslugi/ https://prodoctorov.ru/kazan/"),
                           stroka("Цена коронки", ist="https://dentx.example/ceny/ https://lilia.example/koronki/")],
                          "--sosed", "dentx.example")
        self.assertIn("Сосед dentx.example в источниках: 2 из 2", t)
        self.assertIn("dentx.example 2, prodoctorov.ru 1", t)
        self.assertIn("наша https://lilia.example/koronki/: 1", t)
        self.assertIn("каталог 1", t)

    def test_tekst_iz_fayla(self):
        (self.papka / "o.txt").write_text("Советуют клинику Белая Лилия.", encoding="utf-8")
        _, t = self.schet([stroka("Цена импланта", otvet="", fayl="o.txt"), stroka("Цена коронки", otvet="", fayl="net.txt")])
        self.assertIn("названа в тексте хотя бы раз: 1 из 1", t)
        self.assertIn("файл с ответом не открылся: net.txt", t)
        self.assertIn("не заполнено строк: 1", t)

    def test_ssylki_v_tekste(self):
        tekst = "Цены от 20 000 руб. [lilia.example](https://www.lilia.example/ceny/)\nПодробнее https://dentx.example/a."
        _, t = self.schet([stroka("Цена импланта", tekst=tekst)], "--nazvanie", "lilia")
        self.assertIn("названа в тексте хотя бы раз: 0 из 1", t)
        self.assertIn("в источниках хотя бы раз: 1 из 1", t)
        self.assertIn("взяты ссылки из текста ответа: строк 1", t)
        self.assertEqual(zo.razdelit("Есть [Белая Лилия](https://lilia.example/) и другие"),
                         ("Есть Белая Лилия и другие", ["https://lilia.example/"]))

    def test_sokrashchenie_ne_konec_frazy(self):
        _, t = self.schet([stroka("Цена", ist="нет", tekst="Белая Лилия берёт 20–40 тыс. руб. за имплант. Другие дороже.")])
        self.assertIn("20–40 тыс. руб. за имплант.", t)
        self.assertNotIn("Другие дороже", t)

    def test_nechego_schitat(self):
        self.assertEqual(self.schet([stroka("Цена импланта", otvet="")])[0], 2)
        self.assertEqual(self.zapusk("schet", self.snimok([stroka("Цена")]))[0], 2)
        self.assertEqual(self.zapusk("schet", self.papka / "net.tsv", *IMYA)[0], 2)

    def test_tablica(self):
        put = self.papka / "svod.tsv"
        self.schet([stroka("Цена импланта", ist="lilia.example/")], "--vyhod", put)
        with open(put, encoding="utf-8-sig") as f:
            r = list(csv.DictReader(f, delimiter="\t"))
        self.assertEqual((r[0]["да"], r[0]["вопросов"]), ("1", "1"))


class Sravnenie(Osnova):
    def para(self, do, posle, *eshche):
        return self.zapusk("sravni", self.snimok(do, "a.tsv"), self.snimok(posle, "b.tsv"), *IMYA, *eshche)

    @staticmethod
    def ryad(n, nashih, data, prob=1, **kw):
        return [stroka("Вопрос %d" % i, ist="https://lilia.example/" if i < nashih else "https://dentx.example/", data=data,
                       proba=p, **kw) for i in range(n) for p in range(1, prob + 1)]

    def test_shest_peremen(self):
        kod, t = self.para(self.ryad(20, 0, "2026-11-01"), self.ryad(20, 6, "2026-12-15"))
        self.assertEqual(kod, 0)
        self.assertIn("Сайт в источниках: появились в 6 вопросах, пропали в 0 из 20. Вывод: больше случайного", t)
        self.assertIn("dentx.example +0 −6", t)

    def test_pyat_peremen_malo(self):
        _, t = self.para(self.ryad(20, 0, "2026-11-01"), self.ryad(20, 5, "2026-12-15"))
        self.assertIn("может быть случайностью", t)
        self.assertIn("ничего не доказывают", t)

    def test_srok(self):
        _, t = self.para(self.ryad(3, 0, "2026-12-01"), self.ryad(3, 0, "2026-12-04"))
        self.assertIn("3 дн.: рано", t)
        _, t = self.para(self.ryad(3, 0, "2026-12-01"), self.ryad(3, 0, "2026-12-15"))
        self.assertIn("для правок на сайте рано", t)
        _, t = self.para(self.ryad(3, 0, ""), self.ryad(3, 0, "2026-12-15"))
        self.assertIn("срок между снимками не проверен", t)

    def test_chislo_prob_uravneno(self):
        posle = [stroka("Цена импланта", ist=i, proba=n, data="2026-12-20") for n, i in enumerate(("нет", "нет", "lilia.example/"), 1)]
        _, t = self.para([stroka("Цена импланта", ist="нет", data="2026-11-01")], posle)
        self.assertIn("лишних убрано 2", t)
        self.assertIn("появились в 0 вопросах", t)

    def test_istochniki_zapisany_po_raznomu(self):
        _, t = self.para([stroka("Цена импланта", ist="https://lilia.example/", tekst="Цены разные.", data="2026-11-01")],
                         [stroka("Цена импланта", tekst="Цены https://dentx.example/", data="2026-12-15")])
        self.assertIn("не сравниваю: вопросов 1", t)
        self.assertIn("Сайт в источниках: не проверено", t)
        self.assertNotIn("Соседи", t)
        self.assertIn("Клиника названа: появились в 0 вопросах, пропали в 0 из 1", t)

    def test_novye_voprosy_ne_vhodyat(self):
        _, t = self.para(self.ryad(3, 0, "2026-11-01"), self.ryad(4, 4, "2026-12-15"))
        self.assertIn("Список вопросов менялся: различий 1", t)
        self.assertIn("появились в 3 вопросах, пропали в 0 из 3", t)

    def test_raznye_goroda_ne_sravnivayutsya(self):
        kod, t = self.para(self.ryad(3, 0, "2026-11-01"), self.ryad(3, 3, "2026-12-15", gorod="Уфа"))
        self.assertEqual(kod, 2)
        self.assertEqual(t.count("Только в одном снимке"), 2)


class Plan(Osnova):
    def voprosy(self, *pary):
        put = self.papka / "v.tsv"
        put.write_text("вопрос\tгруппа\n" + "".join("%s\t%s\n" % p for p in pary), encoding="utf-8")
        return put

    def plan(self, put, *eshche):
        return self.zapusk("plan", put, "--sistemy", "Google обзор,Алиса", "--gorod", "Казань", "--nazvanie", "Белая Лилия",
                           "--vyhod", self.papka / "s.tsv", *eshche)

    def test_tablica_i_zamechaniya(self):
        kod, t = self.plan(self.voprosy(("Сколько стоит имплант?", "цена"), ("Стоимость импланта", "цена"),
                                        ("сколько стоит имплант", "цена"), ("Белая Лилия цены", "цена"), ("Болит зуб", "разное")))
        self.assertEqual(kod, 0)
        self.assertIn("проб 24", t)
        for f in ("повтор вопроса", "группа изменена на «имя»", "неизвестная группа «разное»", "нужно 20", "нет групп: услуга",
                  "об одном и том же: «Сколько стоит имплант?» и «Стоимость импланта»"):
            self.assertIn(f, t)
        self.assertEqual(self.zapusk("schet", self.papka / "s.tsv", *IMYA)[0], 2)
        self.assertEqual(self.plan(self.voprosy(("Цена", "цена")))[0], 2)

    def test_potolok(self):
        v = self.voprosy(("Сколько стоит имплант?", "цена"))
        self.assertEqual(self.plan(v, "--cena", 10)[0], 3)
        self.assertEqual(self.plan(v, "--cena", 10, "--potolok", 59)[0], 3)
        self.assertFalse((self.papka / "s.tsv").exists())
        self.assertEqual(self.plan(v, "--cena", 10, "--potolok", 60)[0], 0)


if __name__ == "__main__":
    unittest.main()
