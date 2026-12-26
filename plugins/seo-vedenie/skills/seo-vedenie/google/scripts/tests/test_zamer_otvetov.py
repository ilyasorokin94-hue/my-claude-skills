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
           gorod="Казань", sposob="окно", fayl="", **eshche):
    r = {"дата": data, "система": sistema, "способ": sposob, "город": gorod, "устройство": "компьютер", "группа": gruppa,
         "вопрос": vopros, "проба": proba, "ответ": otvet, "текст": tekst, "файл": fayl, "источники": ist, **eshche}
    assert set(r) <= set(zo.POLYA), set(r) - set(zo.POLYA)
    return r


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
        self.assertIn("названа в ответе хотя бы раз: 0 из 1 вопросов", t)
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
        self.assertIn("Проб на вопрос от 1: общая доля годится, об одном отдельном вопросе судить рано", t)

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

    def test_varianty_imeni_cherez_chertu(self):
        ishodnik = Path(zo.__file__).read_text(encoding="utf-8")
        self.assertEqual(2, ishodnik.count('re.split(r"[,|]", args.nazvanie'))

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

    def test_vopros_s_imenem_pechataetsya_ves(self):
        # Ошибка может стоять в фразе без имени клиники: «Приём до 20:00».
        _, t = self.schet([stroka("Белая Лилия цены", gruppa="имя", ist="нет",
                                  tekst="Белая Лилия, руководитель Образец Т. Т., работает с 2008 года. Приём до 20:00. Это удобно.")])
        self.assertIn("Приём до 20:00", t)
        self.assertIn("Образец Т. Т., работает с 2008 года", t)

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
        self.assertIn("названа в ответе хотя бы раз: 1 из 1", t)
        self.assertIn("файл с ответом не открылся: net.txt", t)
        self.assertIn("не заполнено строк: 1", t)

    def test_ssylki_v_tekste(self):
        tekst = "Цены от 20 000 руб. [lilia.example](https://www.lilia.example/ceny/)\nПодробнее https://dentx.example/a."
        _, t = self.schet([stroka("Цена импланта", tekst=tekst)], "--nazvanie", "lilia")
        self.assertIn("названа в ответе хотя бы раз: 0 из 1", t)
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


    def test_malo_voprosov_sovet(self):
        _, t = self.schet([stroka("Вопрос %d" % i, ist="нет") for i in range(19)])
        self.assertIn("Вопросов с ответом 19: добавь разные вопросы до 30", t)
        _, t = self.schet([stroka("Вопрос %d" % i, ist="нет") for i in range(20)])
        self.assertNotIn("добавь разные вопросы", t)

    def test_glavnaya_dolya_sredi_nazvannyh(self):
        _, t = self.schet([stroka("Сколько стоит имплант", tekst="Обычно дорого.", ist="нет", **{"клиники": "нет"}),
                           stroka("Где поставить имплант", tekst="Белая Лилия и Дентекс.", ist="нет", **{"клиники": "Белая Лилия, «Дентекс»"}),
                           stroka("Лучшая стоматология", tekst="Дентекс.", ist="нет", **{"клиники": "Дентекс; Улыбка"}),
                           stroka("Болит зуб ночью", tekst="Идите к врачу.", ist="нет")])
        self.assertIn("Клиники вообще названы: 2 из 3 вопросов", t)
        self.assertIn("Главная доля, наша среди них: 1 из 2 вопросов", t)
        self.assertIn("вместо нас, в скольких вопросах: Дентекс 2, Улыбка 1", t)
        self.assertIn("Клиника названа в ответе хотя бы раз: 1 из 4 вопросов", t)

    def test_kliniki_bez_otveta_ne_schitayutsya(self):
        _, t = self.schet([stroka("Где лечить", tekst="Дентекс.", ist="нет", **{"клиники": "Дентекс"}),
                           stroka("Где удалить", otvet="нет", **{"клиники": "Дентекс"})])
        self.assertIn("в скольких вопросах: Дентекс 1", t)

    def test_ploshchadki_sistemy_otdelno(self):
        _, t = self.schet([stroka("Где лечить", ist="https://www.google.com/maps/x dentx.example/")])
        self.assertIn("чужие: dentx.example 1", t)
        self.assertIn("на площадки самой системы, карты и поиск: 1", t)

    def test_kliniki_ne_zapisany(self):
        _, t = self.schet([stroka("Цена импланта", tekst="Белая Лилия.", ist="нет")])
        self.assertIn("главную долю посчитать не из чего", t)
        self.assertNotIn("Главная доля", t)

    def test_kliniki_protivorechat_tekstu(self):
        _, t = self.schet([stroka("Цена импланта", tekst="Советуют Белую Лилию. Белая Лилия рядом.", ist="нет", **{"клиники": "нет"})])
        self.assertIn("проверь строк 1", t)

    def test_nazvana_po_spisku_bez_teksta(self):
        _, t = self.schet([stroka("Где лечить", ist="нет", **{"клиники": "Белая Лилия"}), stroka("Где удалить", ist="нет", **{"клиники": "нет"})])
        self.assertIn("Клиника названа в ответе хотя бы раз: 1 из 2 вопросов", t)

    def test_tri_sostoyaniya_v_otchet(self):
        _, t = self.schet([stroka("Один", tekst="Белая Лилия.", ist="lilia.example/a dentx.example/"),
                           stroka("Два", tekst="Цены разные.", ist="lilia.example/b https://www.google.com/maps/x"),
                           stroka("Три", tekst="Цены разные.", ist="dentx.example/ prodoctorov.ru/x"),
                           stroka("Четыре", tekst="Цены разные."), stroka("Пять", ist="lilia.example/c"),
                           stroka("Шесть", otvet="нет"), stroka("Белая Лилия", gruppa="имя", tekst="Белая Лилия.", ist="нет")])
        self.assertIn("| Google обзор · окно · Казань · компьютер | 5 | 1 | 1 | 1 | dentx.example 2, prodoctorov.ru 1 |", t)
        self.assertIn("Не проверено до конца вопросов: 2", t)
        for naz, cit, itog in (((1, 3), None, "названа"), ((0, 1), (1, 1), "только в источниках"), ((0, 1), (0, 1), "нет"),
                               ((0, 1), None, "не проверено"), (None, (1, 1), "не проверено"), (None, None, "не проверено")):
            self.assertEqual(zo.sostoyanie(naz, cit), itog)

    def test_tablicy_v_otchet_net_bez_imeni_ili_sayta(self):
        _, t = self.zapusk("schet", self.snimok([stroka("Цена", ist="lilia.example/")]), "--domen", "lilia.example")
        self.assertNotIn("В отчёт", t)

    def test_vneshnie_sayty(self):
        for a, itog in (("https://www.google.com/maps", True), ("https://maps.app.goo.gl/x", True), ("yandex.ru/maps", True),
                        ("https://ya.ru/", True), ("https://yandex-dent.example/", False), ("https://google.dentx.example/", True),
                        ("https://prodoctorov.ru/", False), ("https://www.youtube.com/watch", False)):
            self.assertEqual(zo.svoya_ploshchadka(a), itog, a)
        _, t = self.schet([stroka("Один", ist="https://dentx.example/a https://dentx.example/b https://google.com/x prodoctorov.ru/"),
                           stroka("Два", ist="нет"), stroka("Три", tekst="Цены разные.")])
        self.assertIn("Внешних сайтов в ответе в среднем: 1,0 (проб 2)", t)

    def test_model_poisk_i_kak_nazvana(self):
        _, t = self.schet([stroka("Один", tekst="Белая Лилия.", ist="нет", **{"модель": "а", "искала": "нет", "как названа": "с оговоркой"}),
                           stroka("Два", tekst="Белая Лилия.", ist="нет", **{"модель": "б", "искала": "да", "как названа": "посоветовали"})])
        self.assertIn("Разные модели в одном снимке: а, б", t)
        self.assertIn("Ответов без поиска в сети: 1", t)
        self.assertIn("Как назвали нашу, по пробам: с оговоркой 1, посоветовали 1", t)

    def test_staraya_tablica_chitaetsya(self):
        put = self.papka / "staraya.tsv"
        put.write_text("дата\tсистема\tвопрос\tответ\tтекст\tисточники\n"
                       "2026-12-01\tАлиса\tЦена импланта\tесть\tБелая Лилия.\tнет\n", encoding="utf-8")
        kod, t = self.zapusk("schet", put, *IMYA)
        self.assertEqual(kod, 0)
        self.assertIn("Клиника названа в ответе хотя бы раз: 1 из 1", t)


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

    def test_vneshnih_saytov_stalo_menshe(self):
        def ryad(n, data, **kw):
            return [stroka("Вопрос %d" % i, ist=" ".join("s%d.example/" % j for j in range(n)), data=data, **kw) for i in range(8)]
        _, t = self.para(ryad(9, "2026-11-01"), ryad(4, "2026-12-15"))
        self.assertIn("было 9,0, стало 4,0, убавилось у всех: поменялась система", t)
        _, t = self.para(ryad(4, "2026-11-01"), ryad(4, "2026-12-15"))
        self.assertIn("почти столько же", t)
        _, t = self.para(ryad(4, "2026-11-01"), ryad(6, "2026-12-15"))
        self.assertIn("прибавилось у всех", t)

    def test_model_smenilas(self):
        _, t = self.para(self.ryad(3, 0, "2026-11-01", **{"модель": "а"}), self.ryad(3, 0, "2026-12-15", **{"модель": "б"}))
        self.assertIn("Модель сменилась: было а, стало б", t)
        _, t = self.para(self.ryad(3, 0, "2026-11-01"), self.ryad(3, 0, "2026-12-15", **{"модель": "б"}))
        self.assertNotIn("Модель сменилась", t)

    def test_glavnaya_dolya_sravnivaetsya(self):
        do = [stroka("Вопрос %d" % i, tekst="Дентекс.", ist="нет", data="2026-11-01", **{"клиники": "Дентекс"}) for i in range(8)]
        posle = [stroka("Вопрос %d" % i, tekst="Белая Лилия.", ist="нет", data="2026-12-15", **{"клиники": "Белая Лилия"}) for i in range(8)]
        _, t = self.para(do, posle)
        self.assertIn("Названа среди названных клиник: появились в 8 вопросах, пропали в 0 из 8", t)
        _, t = self.para(self.ryad(3, 0, "2026-11-01"), self.ryad(3, 0, "2026-12-15"))
        self.assertNotIn("Названа среди названных", t)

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
        self.assertIn("проб 8", t)
        for f in ("повтор вопроса", "группа изменена на «имя»", "неизвестная группа «разное»", "нужно 20", "нет групп: услуга",
                  "об одном и том же: «Сколько стоит имплант?» и «Стоимость импланта»"):
            self.assertIn(f, t)
        self.assertEqual(self.zapusk("schet", self.papka / "s.tsv", *IMYA)[0], 2)
        self.assertEqual(self.plan(self.voprosy(("Цена", "цена")))[0], 2)

    def test_nezapolnennyy_shablon_ne_beret(self):
        kod, vyvod = self.plan(self.voprosy(("поставить имплант в {город}", "услуга и место")))
        self.assertEqual(kod, 2)
        self.assertIn("места для подстановки", vyvod)
        self.assertFalse((self.papka / "s.tsv").exists())

    def test_shablon_voprosov_podhodit(self):
        shablon = Path(__file__).resolve().parents[2] / "shablony" / "voprosy.tsv"
        tekst = shablon.read_text(encoding="utf-8")
        for chto, chem in (("{город}", "Казани"), ("{район}", "на Баумана"), ("{клиника}", "Белая Лилия")):
            tekst = tekst.replace(chto, chem)
        put = self.papka / "voprosy-iz-shablona.tsv"
        put.write_text(tekst, encoding="utf-8")
        kod, vyvod = self.plan(put)
        self.assertEqual(kod, 0)
        self.assertIn("проб 60", vyvod)
        self.assertNotIn("Проверь", vyvod)

    def test_potolok(self):
        v = self.voprosy(("Сколько стоит имплант?", "цена"))
        self.assertEqual(self.plan(v, "--cena", 10)[0], 3)
        self.assertEqual(self.plan(v, "--cena", 10, "--potolok", 19)[0], 3)
        self.assertFalse((self.papka / "s.tsv").exists())
        self.assertEqual(self.plan(v, "--cena", 10, "--potolok", 20)[0], 0)

    def test_povtory_huzhe_novyh_voprosov(self):
        kod, t = self.plan(self.voprosy(("Сколько стоит имплант?", "цена")), "--proby", 3)
        self.assertEqual(kod, 0)
        self.assertIn("проб 6", t)
        self.assertIn("новые вопросы уточняют долю лучше повторов", t)


if __name__ == "__main__":
    unittest.main()
