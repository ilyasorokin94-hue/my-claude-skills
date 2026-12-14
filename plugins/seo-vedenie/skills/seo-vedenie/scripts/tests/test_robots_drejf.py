"""Тесты robots.txt и дрейфа сверки без сети: python -m unittest discover -s scripts/tests"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sverka_stranic  # noqa: E402
from lib import robots  # noqa: E402

ROBOTS = """# пример
User-agent: *
Disallow: /admin/
Disallow: /*?sort=
Allow: /admin/ceny/
Clean-param: utm_source /

User-agent: Yandex
Disallow: /poisk/
Disallow:

User-agent: Googlebot
User-agent: Googlebot-Image
Disallow: /services/b/
Disallow: /*.pdf$

Sitemap: https://example.ru/sitemap.xml
"""


class Robots(unittest.TestCase):
    def setUp(self):
        self.r = robots.razobrat(ROBOTS)

    def test_razbor(self):
        self.assertEqual(len(self.r["gruppy"]), 3)
        self.assertEqual(self.r["gruppy"][2]["agenty"], ["googlebot", "googlebot-image"])
        self.assertEqual(self.r["sitemap"], ["https://example.ru/sitemap.xml"])
        self.assertEqual(self.r["clean_param"], ["utm_source /"])

    def test_vybor_gruppy(self):
        self.assertEqual(robots.pravila_bota(self.r, robots.BOTY["Яндекс"])[0], "yandex")
        # у YandexAdditional своей группы нет: действует группа Yandex
        self.assertEqual(robots.pravila_bota(self.r, robots.BOTY["YandexAdditional"])[0], "yandex")
        self.assertEqual(robots.pravila_bota(self.r, robots.BOTY["Google"])[0], "googlebot")

    def test_yandex_ne_beryot_zvezdochku_esli_est_svoya_gruppa(self):
        v = robots.proverit_url(self.r, "https://example.ru/admin/")
        self.assertTrue(v["Яндекс"]["mozhno"])  # /admin/ закрыт только в группе *
        v = robots.proverit_url(self.r, "https://example.ru/poisk/?q=1")
        self.assertFalse(v["Яндекс"]["mozhno"])
        self.assertFalse(v["YandexAdditional"]["mozhno"])
        self.assertTrue(v["Google"]["mozhno"])

    def test_samoe_dlinnoe_pravilo_i_allow_pri_ravenstve(self):
        pravila = [("disallow", "/admin/"), ("allow", "/admin/ceny/")]
        self.assertTrue(robots.proverit_put(pravila, "/admin/ceny/implant/")[0])
        self.assertFalse(robots.proverit_put(pravila, "/admin/drugoe/")[0])
        self.assertTrue(robots.proverit_put([("disallow", "/a"), ("allow", "/a")], "/a")[0])

    def test_zvezdochka_dollar_i_pustoy_disallow(self):
        g = robots.BOTY["Google"]
        _, pravila = robots.pravila_bota(self.r, g)
        self.assertFalse(robots.proverit_put(pravila, "/files/prays.pdf")[0])
        self.assertTrue(robots.proverit_put(pravila, "/files/prays.pdf?v=2")[0])
        self.assertTrue(robots.proverit_put([("disallow", "")], "/lyuboy/")[0])
        _, pravila = robots.pravila_bota(self.r, ("*",))
        self.assertFalse(robots.proverit_put(pravila, "/services/?sort=price")[0])

    def test_kirillica_i_robots_txt(self):
        pravila = [("disallow", "/услуги/старые/")]
        self.assertFalse(robots.proverit_put(pravila, "/%D1%83%D1%81%D0%BB%D1%83%D0%B3%D0%B8/%D1%81%D1%82%D0%B0%D1%80%D1%8B%D0%B5/x")[0])
        self.assertTrue(robots.proverit_put([("disallow", "/")], "/robots.txt")[0])

    def test_zapret_vsem_zakryvaet_i_alisu(self):
        r = robots.razobrat("User-agent: *\nDisallow: /\n")
        v = robots.proverit_url(r, "https://example.ru/services/a/")
        self.assertFalse(v["YandexAdditional"]["mozhno"])
        self.assertEqual(v["YandexAdditional"]["pravilo"], "Disallow: /")

    def test_raznica_versiy(self):
        dob, ubr = robots.raznica("User-agent: *\nDisallow: /a/\n", "User-agent: *\nDisallow: /a/\nDisallow: /b/ # новое\n")
        self.assertEqual(dob, ["Disallow: /b/"])
        self.assertEqual(ubr, [])


def stroka(**kw):
    s = dict.fromkeys(sverka_stranic.POLYA, "")
    s.update(kw)
    return s


class Drejf(unittest.TestCase):
    def test_otmetit_robots(self):
        s = stroka(url="https://example.ru/poisk/")
        sverka_stranic.otmetit_robots(s, {"kod": 200, "razbor": robots.razobrat(ROBOTS)}, "https://example.ru/poisk/")
        self.assertEqual(s["robots_txt_yandex"], "запрет: Disallow: /poisk/")
        self.assertEqual(s["robots_txt_google"], "можно")
        s = stroka(url="https://example.ru/")
        sverka_stranic.otmetit_robots(s, {"kod": 503, "razbor": None}, "https://example.ru/")
        self.assertTrue(s["robots_txt_yandex"].startswith("неизвестно"))  # не «можно»

    def test_zamechanie_pro_robots(self):
        s = stroka(url="https://example.ru/poisk/", itog_url="https://example.ru/poisk/", redirektov=0, kod=200,
                   title="Т", title_dlina=1, description="О", description_dlina=1, h1_shtuk=1, h1="А",
                   canonical="/poisk/",
                   robots_txt_yandex="запрет: Disallow: /poisk/", robots_txt_yandexadditional="запрет: Disallow: /poisk/",
                   robots_txt_google="можно")
        z = sverka_stranic.zamechaniya(s, 200)
        self.assertIn("robots.txt закрывает: Яндекс, YandexAdditional (Disallow: /poisk/)", z)

    def test_krasnoe_zheltoe_svedeniya(self):
        url = "https://example.ru/a/"
        starye = {
            url: stroka(url=url, kod="200", itog_kod="200", itog_url=url, title="Было", h1="H", canonical="/a/",
                        robots="", robots_txt_yandex="можно"),
            "https://example.ru/b/": stroka(url="https://example.ru/b/", kod="200", itog_url="https://example.ru/b/"),
            "https://example.ru/c/": stroka(url="https://example.ru/c/", kod="200", itog_kod="500",
                                            itog_url="https://example.ru/c/"),
        }
        novye = [
            stroka(url=url, kod=200, itog_kod=200, itog_url=url, title="Стало", h1="H", canonical="/drugaya/",
                   robots="robots: noindex", robots_txt_yandex="запрет: Disallow: /a/"),
            stroka(url="https://example.ru/c/", kod=200, itog_kod=200, itog_url="https://example.ru/c/"),
            stroka(url="https://example.ru/d/", kod=200, itog_url="https://example.ru/d/"),
        ]
        izm = sverka_stranic.drejf(novye, starye)
        krasnoe = {(x["url"], x["pole"]) for x in izm if x["uroven"] == "красное"}
        self.assertIn((url, "noindex"), krasnoe)
        self.assertIn((url, "canonical"), krasnoe)
        self.assertIn((url, "robots.txt Яндекс"), krasnoe)
        zheltoe = {(x["url"], x["pole"]) for x in izm if x["uroven"] == "жёлтое"}
        self.assertIn((url, "title"), zheltoe)
        self.assertIn(("https://example.ru/b/", "адрес пропал из списка"), zheltoe)
        svedeniya = {(x["url"], x["pole"]) for x in izm if x["uroven"] == "сведения"}
        self.assertIn(("https://example.ru/d/", "новый адрес"), svedeniya)
        self.assertIn(("https://example.ru/c/", "код ответа снова 200"), svedeniya)
        self.assertEqual(izm[0]["uroven"], "красное")  # красное первым

    def test_ne_200_krasnoe_i_staraya_tablica(self):
        url = "https://example.ru/a/"
        staraya = {url: {"url": url, "kod": "200", "itog_url": url, "title": "Т", "robots": ""}}  # таблица 1.x
        novye = [stroka(url=url, kod=404, itog_kod=404, itog_url=url, robots_txt_yandex="можно")]
        izm = sverka_stranic.drejf(novye, staraya)
        self.assertIn(("красное", "код ответа"), {(x["uroven"], x["pole"]) for x in izm})
        self.assertNotIn("robots.txt Яндекс", {x["pole"] for x in izm})  # сравнивать не с чем

    def test_obhod_nepolnyy(self):
        stroki = [stroka(itog_kod=200) for _ in range(8)] + [stroka(itog_kod=503), stroka(kod="oshibka", itog_kod="oshibka")]
        dolya, nepolnyy = sverka_stranic.obhod_nepolnyy(stroki)
        self.assertAlmostEqual(dolya, 0.2)
        self.assertTrue(nepolnyy)
        self.assertFalse(sverka_stranic.obhod_nepolnyy(stroki[:8] + [stroka(itog_kod=404)])[1])


if __name__ == "__main__":
    unittest.main()
