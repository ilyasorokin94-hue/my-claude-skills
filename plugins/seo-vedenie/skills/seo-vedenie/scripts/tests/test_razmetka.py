"""Куски разметки из shablony/razmetka.md вставляют на живые сайты: проверяем, что они целые."""

import json
import re
import unittest
from pathlib import Path

KOREN = Path(__file__).resolve().parents[2]
LIST = KOREN / "shablony" / "razmetka.md"
ZAPRET = {"FAQPage", "QAPage", "Review", "AggregateRating"}


def kuski():
    tekst = LIST.read_text(encoding="utf-8")
    return [json.loads(k) for k in re.findall(r"```json\n(.*?)\n```", tekst, re.S)]


def vse_uzly(uzel):
    if isinstance(uzel, dict):
        yield uzel
        for znachenie in uzel.values():
            yield from vse_uzly(znachenie)
    elif isinstance(uzel, list):
        for znachenie in uzel:
            yield from vse_uzly(znachenie)


class Razmetka(unittest.TestCase):
    def test_kazhdyy_kusok_chitaetsya(self):
        tipy = [k["@type"] for k in kuski()]
        self.assertEqual(
            tipy,
            ["Dentist", "WebSite", "Dentist", "BreadcrumbList", "Person", "Service",
             "MedicalWebPage", "VideoObject"],
        )
        for k in kuski():
            self.assertEqual(k["@context"], "https://schema.org")

    def test_net_zapreshchennogo_i_pustogo(self):
        for k in kuski():
            for uzel in vse_uzly(k):
                self.assertNotIn(uzel.get("@type"), ZAPRET)
                self.assertNotIn("aggregateRating", uzel)
                self.assertNotIn("review", uzel)
                for pole, znachenie in uzel.items():
                    self.assertNotIn(znachenie, ("", None, [], {}), pole)

    def test_ssylki_vedut_na_opisannoe(self):
        opisano = {k["@id"] for k in kuski() if "@id" in k}
        for k in kuski():
            for uzel in vse_uzly(k):
                if set(uzel) == {"@id"}:
                    self.assertIn(uzel["@id"], opisano)

    def test_kroshki_po_pravilam_yandeksa(self):
        kroshki = next(k for k in kuski() if k["@type"] == "BreadcrumbList")
        zvenya = kroshki["itemListElement"]
        self.assertLessEqual(len(zvenya), 3)
        self.assertEqual([z["position"] for z in zvenya], list(range(1, len(zvenya) + 1)))
        for z in zvenya[:-1]:
            self.assertTrue(z["item"].startswith("https://example.ru/"))
        for z in zvenya:
            self.assertGreaterEqual(len(z["name"]), 4)

    def test_u_vazhnyh_kuskov_est_obyazatelnoe(self):
        po_tipu = {}
        for k in kuski():
            po_tipu.setdefault(k["@type"], k)
        self.assertLessEqual({"name", "url"}, set(po_tipu["WebSite"]))
        self.assertLessEqual({"name", "address", "telephone", "url"}, set(po_tipu["Dentist"]))
        self.assertLessEqual({"name", "thumbnailUrl", "uploadDate"}, set(po_tipu["VideoObject"]))
        self.assertLessEqual({"name", "jobTitle", "worksFor"}, set(po_tipu["Person"]))

    def test_shapka_polnaya(self):
        tekst = LIST.read_text(encoding="utf-8")
        shapka = re.search(r"```html\n(.*?)\n```", tekst, re.S).group(1)
        for nuzhno in ("<title>", 'name="description"', 'name="viewport"', 'rel="canonical"',
                       'rel="icon"', "og:title", "og:description", "og:image", "og:url",
                       "og:site_name"):
            self.assertIn(nuzhno, shapka)
        zagolovok = re.search(r"<title>(.*?)</title>", shapka).group(1)
        self.assertLessEqual(len(zagolovok), 70)


if __name__ == "__main__":
    unittest.main()
