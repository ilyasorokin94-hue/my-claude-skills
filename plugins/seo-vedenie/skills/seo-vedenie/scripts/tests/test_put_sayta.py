"""Тесты пути сайта без сети: python -m unittest discover -s scripts/tests

put_sayta: источник, файл клиники, следующий шаг, таблица всех сайтов, сторож
пути. Ещё связность папок put/ и google/put/ (ссылки, названия этапов) и
чистота листа фактов. Все данные вымышленные.
"""
import copy
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import proverka_teksta  # noqa: E402
import put_sayta as ps  # noqa: E402
import storozh  # noqa: E402

os.environ["SEO_VEDENIE_CONFIG"] = os.devnull  # настройка агентства на этом компьютере тестам не нужна
DEN = date(2026, 3, 2)
SEGODNYA = ["--segodnya", DEN.isoformat()]


def tiho(argv):
    """Команда скрипта -> (код, вывод вместе с ошибками)."""
    buf = io.StringIO()
    with redirect_stdout(buf), redirect_stderr(buf):
        kod = ps.main(argv)
    return kod, buf.getvalue()


def yakor(zagolovok):
    """Якорь заголовка так, как его делает GitHub."""
    tekst = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", zagolovok).strip().lower()
    return re.sub(r"[^\w\- ]", "", tekst).replace(" ", "-")


class Put(unittest.TestCase):
    def setUp(self):
        self.d = ps.istochnik()
        self.papka = Path(tempfile.mkdtemp())
        self.put = self.papka / "seo" / "put.tsv"

    def tearDown(self):
        shutil.rmtree(self.papka, ignore_errors=True)

    def ryady(self, vhod="а", napravlenie="Имплантация"):
        ryady = ps.novye_ryady(self.d, vhod)
        for r in ryady:
            if ps.shagi(self.d)[r["shag"]].get("krug"):
                r["napravlenie"] = napravlenie
        return ryady

    @staticmethod
    def zakryt(ryady, *kody):
        for r in ryady:
            if r["shag"] in kody:
                r.update({"status": "готово", "data": DEN.isoformat(), "dokazatelstvo": "файл"})

    def gde(self, ryady, vhod="а", segodnya=DEN, nachat=DEN.isoformat()):
        return ps.sostoyanie(self.d, {"путь": ps.PUT_VERSIYA, "сайт": "Пример", "вход": vhod, "начат": nachat}, ryady, segodnya)


class Istochnik(Put):
    def test_istochnik_cel_i_stranicy_svezhie(self):
        self.assertEqual(ps.proverit_istochnik(self.d), [])
        for f, tekst in ps.stranicy(self.d).items():
            self.assertEqual(f.read_text(encoding="utf-8"), tekst,
                             "%s отстала: python3 scripts/put_sayta.py stranica" % f.name)
        kod, vyvod = tiho(["proverka"])
        self.assertEqual(kod, 0, vyvod)

    def test_polomki_istochnika_vidny(self):
        def slomat(func):
            d = copy.deepcopy(self.d)
            func(d, {s["kod"]: s for e in d["etapy"] for s in e["shagi"]})
            return " | ".join(ps.proverit_istochnik(d))

        self.assertIn("повторяется: 1.2", slomat(lambda d, s: s["1.1"].update(kod="1.2")))
        self.assertIn("неизвестная роль", slomat(lambda d, s: s["2.1"].update(kto="бухгалтер")))
        self.assertIn("нет файла", slomat(lambda d, s: s["2.1"].update(kak=["put/netu.md"])))
        self.assertIn("пустое поле gotovo", slomat(lambda d, s: s["3.1"].update(gotovo="")))
        self.assertIn("пустое поле prosto", slomat(lambda d, s: s["3.1"].update(prosto="")))
        self.assertIn("предшественника 9.9 нет", slomat(lambda d, s: s["3.1"].update(posle=["9.9"])))
        self.assertIn("порядок неполный", slomat(lambda d, s: d["vhody"]["б"]["poryadok"].remove("5.8")))
        self.assertIn("стоит раньше своего предшественника", slomat(lambda d, s: s["1.2"].update(posle=["3.1"])))
        self.assertIn("стоит раньше своего предшественника",
                      slomat(lambda d, s: d["vhody"]["б"]["posle"].update({"1.3": ["5.8"]})))
        self.assertIn("открылся бы в первый день", slomat(lambda d, s: d["vhody"]["б"]["posle"].pop("3.1")))
        self.assertIn("ворота этапа 2", slomat(lambda d, s: d["etapy"][1]["vorota"]["shagi"].append("3.1")))
        self.assertIn("ворота на неизвестном шаге", slomat(lambda d, s: d["vhody"]["б"]["vorota"].append("9.9")))
        self.assertIn("круг в зависимостях", slomat(lambda d, s: (s["8.1"].update(posle=["8.2"]), s["8.2"].update(posle=["8.1"]))))

    def test_ob_yasnyaem_prostymi_slovami(self):
        """Руководитель не специалист: у каждого шага и этапа есть объяснение без голых терминов."""
        golye = re.compile(r"\b(?:canonical|noindex|robots|CTR|SERP|LSI|E-E-A-T|краул|релевант|кластер)", re.I)
        for e in self.d["etapy"]:
            for s in [e] + e["shagi"]:
                self.assertTrue(s["prosto"].strip(), s["kod"])
                self.assertIsNone(golye.search(s["prosto"]), "%s: %s" % (s["kod"], s["prosto"]))
                self.assertLess(len(s["prosto"]), 330, "%s: объяснение длинное" % s["kod"])

    def test_odin_shag_na_oba_poiskovika(self):
        """Путь один: шаги, где поисковики ведут себя по-разному, говорят об этом отдельными строками."""
        s = ps.shagi(self.d)
        for kod in ("2.1", "2.4", "3.5", "4.3", "5.3", "5.4", "5.8"):
            self.assertTrue(s[kod].get("yandex") or re.search("Яндекс|Вебмастер|Алис", s[kod]["gotovo"]), kod)
            self.assertTrue(s[kod].get("google") or "Google" in s[kod]["gotovo"], kod)

    def test_listy_nazyvayut_te_zhe_etapy(self):
        prosto = (ps.KOREN / "put" / "prosto.md").read_text(encoding="utf-8")
        self.assertIn(ps.tablica_etapov(self.d).strip(), prosto)
        ogl = (ps.KOREN / "put" / "README.md").read_text(encoding="utf-8")
        for f in (ps.KOREN / "put").iterdir():
            if f.suffix == ".md" and f.name != "README.md" and not f.name.startswith("etap-"):
                self.assertIn("](%s)" % f.name, ogl, "лист не назван в README")

    def test_ssylki_i_yakorya(self):
        slomany = []
        listy = sorted((ps.KOREN / "put").glob("*.md")) + sorted((ps.KOREN / "google" / "put").glob("*.md"))
        for f in listy:
            tekst = re.sub(r"```.*?```", "", f.read_text(encoding="utf-8"), flags=re.S)
            for ssylka in re.findall(r"\]\(([^)\s]+)\)", tekst):
                if ssylka.startswith(("http://", "https://")):
                    continue
                imya, _, metka = ssylka.partition("#")
                cel = (f.parent / imya).resolve() if imya else f
                if not cel.exists():
                    slomany.append("%s: нет файла %s" % (f.name, ssylka))
                elif metka:
                    zagolovki = re.findall(r"^#{1,6}\s+(.+)$", cel.read_text(encoding="utf-8"), re.M)
                    if metka not in [yakor(z) for z in zagolovki]:
                        slomany.append("%s: нет заголовка %s" % (f.name, ssylka))
        self.assertEqual(slomany, [])

    def test_nomera_shagov_v_listah_est_v_puti(self):
        """Лист ссылается на шаг кодом: такой шаг обязан быть в пути."""
        chuzhie, kody = [], set(ps.shagi(self.d))
        listy = [ps.KOREN / "SKILL.md"] + sorted((ps.KOREN / "put").glob("*.md")) + sorted((ps.KOREN / "google" / "put").glob("*.md")) \
            + sorted((ps.KOREN / "moduli").glob("*.md")) + sorted((ps.KOREN / "google" / "shablony").glob("*.md"))
        for f in listy:
            for m in re.finditer(r"\bшаг(?:а|у|и|е|ом|ах|ов)?\s+(\d{1,2}\.\d{1,2})\b", f.read_text(encoding="utf-8")):
                if m.group(1) not in kody:
                    chuzhie.append("%s: %s" % (f.name, m.group(0)))
        self.assertEqual(chuzhie, [])


class Hod(Put):
    def proyti(self, vhod, molchat=()):
        """Закрываем каждый раз следующий шаг: список (этап, часть, шаг). Шаги molchat никто не делает."""
        ryady, hod = self.ryady(vhod), []
        while True:
            s = self.gde(ryady, vhod)
            k = s["sleduyushchiy"]
            if not k:
                return hod, s
            stroka = next(r for r in ryady if r["shag"] == k["shag"])
            self.assertEqual(ps.mozhno(self.d, vhod, ryady, stroka), [], "%s предложен раньше предшественников" % k["shag"])
            for sosed in s["ryadom"]:
                r = next(r for r in ryady if r["shag"] == sosed["shag"])
                self.assertEqual(ps.mozhno(self.d, vhod, ryady, r), [], "рядом предложен %s" % sosed["shag"])
            if k["shag"] in molchat:
                self.assertNotIn(stroka["status"], ps.ZHDYOM_LYUDEY, "%s спрошен дважды" % k["shag"])
                stroka.update({"status": "ждём проект", "sleduyushchee": "вопрос", "srok": "2026-03-10"})
                continue
            hod.append((s["etap"]["kod"], s["etap"]["chast"], k["shag"]))
            self.zakryt(ryady, k["shag"])

    def test_vse_vhody_prohodyatsya_do_konca(self):
        for vhod in self.d["vhody"]:
            hod, konec = self.proyti(vhod)
            self.assertEqual({k for _, _, k in hod}, set(ps.dostupnye(self.d, vhod)), "вход «%s»" % vhod)
            self.assertEqual(hod[0][2], "1.1")
            self.assertEqual(konec["etap"]["kod"], "10")   # рост не кончается

    def test_odin_molchit_stoit_tolko_ego_shag(self):
        """Кабинет закрыт, врач или проект не ответили: техника, спрос и карта страниц идут дальше."""
        for molchat, delaetsya in (("1.2", ("2.2", "2.3", "3.1", "3.2", "3.4", "4.1", "4.5", "4.6", "5.3")),
                                   ("1.4", ("2.1", "3.5", "4.6", "5.3", "6.4", "7.4")),
                                   ("2.7", ("4.6", "5.4", "5.5", "5.7", "6.1", "7.4")),
                                   ("5.6", ("5.7", "6.1", "6.4", "7.4", "8.3", "9.1"))):
            sdelano = {k for _, _, k in self.proyti("а", (molchat,))[0]}
            self.assertEqual([k for k in delaetsya if k not in sdelano], [], "молчит %s" % molchat)

    def test_novyy_sayt_trebovaniya_ne_zhdut_kabinetov(self):
        """Сайта ещё нет, кабинеты и счётчик открыть не на чем: разработчик всё равно получает требования до вёрстки."""
        kody = [k for _, _, k in self.proyti("б", ("1.2",))[0]]
        self.assertEqual([k for k in ("3.2", "4.7", "5.1") if k not in kody], [], "новый сайт, молчит 1.2")
        self.assertLess(kody.index("4.7"), kody.index("5.1"))

    def test_dostupa_net_rabota_idyot(self):
        """Кабинеты не дают: стоят только шаги, где без кабинета никак, а задание, выкладка и отчёт идут."""
        for vhod in ("а", "в"):
            kody = [k for _, _, k in self.proyti(vhod, ("1.2",))[0]]
            self.assertEqual([k for k in ("2.1", "2.8", "3.2", "5.1", "5.4", "6.1") if k not in kody], [], "вход «%s», молчит 1.2" % vhod)
        kody = [k for _, _, k in self.proyti("а", ("1.2",))[0]]
        self.assertEqual([k for k in ("2.6", "5.8", "10.3") if k not in kody], [])

    def test_den_otkrytiya_srazu_posle_vykladki(self):
        for vhod in ("б", "в"):
            kody = [k for _, _, k in self.proyti(vhod)[0]]
            self.assertEqual(kody.index("3.8"), kody.index("5.8") + 1, "вход «%s»" % vhod)

    def test_posle_vorot_etap_po_sleduyushchemu_shagu(self):
        ryady = self.ryady()
        self.zakryt(ryady, *[k for k in self.d["vhody"]["а"]["poryadok"] if int(k.split(".")[0]) < 6 and k != "5.9"])
        for r in ryady:
            if r["shag"] == "5.9":
                r.update({"status": "ждём Яндекс", "sleduyushchee": "28-й день", "srok": "2026-03-30"})
        s = self.gde(ryady)
        self.assertEqual((s["etap"]["kod"], s["sleduyushchiy"]["shag"]), ("6", "6.1"))   # этапы 6-9 не начаты: это не «рост»

    def test_zakrytyy_put_zovyot_na_sleduyushchiy_krug(self):
        ryady = self.ryady()
        self.zakryt(ryady, *[k for k in self.d["vhody"]["а"]["poryadok"]])
        self.assertIsNone(self.gde(ryady)["sleduyushchiy"])
        s = self.gde(ryady, segodnya=date(2026, 4, 15))
        self.assertEqual(s["sleduyushchiy"]["shag"], "10.1")   # круг начинаем с того, что подействовало
        self.assertIn("10.3", [k["shag"] for k in s["pora"]])
        self.assertNotIn("Открытых шагов нет.", ps.tekst_gde(s))

    def test_podoshedshiy_srok_vyshe_sleduyushchego_shaga(self):
        ryady = self.ryady()
        self.zakryt(ryady, "1.1")
        for r in ryady:
            if r["shag"] == "1.4":
                r.update({"status": "ждём клинику", "sleduyushchee": "прайс и врачи", "srok": "2026-02-28"})
        t = ps.tekst_gde(self.gde(ryady))
        self.assertLess(t.index("подошёл срок"), t.index("Следующий шаг:"))
        self.assertEqual(t.count("прайс и врачи"), 1)

    def test_rabotayushchiy_sayt_ne_pravim_do_snimka(self):
        ryady = self.ryady()
        self.zakryt(ryady, "1.1", "1.2", "1.3", "1.4", "1.5")
        # Снимок ждёт Яндекс: правок ради роста не предлагаем, ремонт и спрос можно.
        for r in ryady:
            if r["shag"] == "2.1":
                r.update({"status": "ждём Яндекс", "sleduyushchee": "кабинет без данных", "srok": "2026-03-10"})
        for shag_proekta in ("2.7", "3.2"):   # проекту по одному делу: сначала снимок ответов, потом старые адреса
            s = self.gde(ryady)
            predlozheno = {k["shag"] for k in [s["sleduyushchiy"]] + s["ryadom"]}
            self.assertFalse(predlozheno & {"5.1", "5.4", "5.8", "6.1"}, predlozheno)
            self.assertEqual(s["sleduyushchiy"]["shag"], "2.2")
            self.assertIn(shag_proekta, predlozheno)
            self.zakryt(ryady, shag_proekta)

    def test_zadanie_tolko_posle_sprosa_sosedey_i_obrazca(self):
        for vhod in self.d["vhody"]:
            kody = [k for _, _, k in self.proyti(vhod)[0]]
            for ranshe in ("4.1", "4.4", "4.5", "4.6", "5.2", "5.3"):
                self.assertLess(kody.index(ranshe), kody.index("5.4"), "%s, вход %s" % (ranshe, vhod))
            for ranshe in ("2.7", "5.5", "5.6", "5.7"):
                self.assertLess(kody.index(ranshe), kody.index("5.8"), "%s, вход %s" % (ranshe, vhod))

    def test_novyy_sayt_ne_otkryvaem_bez_podgotovki(self):
        for vhod in ("б", "в"):
            hod, _ = self.proyti(vhod)
            kody = [k for _, _, k in hod]
            for ranshe in ("1.5", "2.2", "3.1", "3.4", "4.7", "5.5", "6.1", "6.4"):
                self.assertLess(kody.index(ranshe), kody.index("5.8"), ranshe)
            for pozzhe in ("2.3", "3.3", "3.5", "3.6", "2.4"):
                self.assertGreater(kody.index(pozzhe), kody.index("5.8"), pozzhe)
            for do_verstki in ("4.1", "4.5", "4.6"):
                self.assertLess(kody.index(do_verstki), kody.index("4.7"), "ядро собираем до требований разработчику")
            self.assertEqual(list(dict.fromkeys(c for _, c, _ in hod if c))[:1], [self.d["vhody"][vhod]["fazy"][0]["imya"]])
        kody = [k for _, _, k in self.proyti("в")[0]]
        for ranshe in ("2.1", "3.2"):   # при переезде старый сайт снимаем и переадресацию готовим до открытия
            self.assertLess(kody.index(ranshe), kody.index("5.8"), ranshe)

    def test_ryadom_idut_vrachi_i_drugie_ispolniteli(self):
        ryady = self.ryady()
        self.zakryt(ryady, *[k for k in self.d["vhody"]["а"]["poryadok"] if k.startswith(("1.", "2.")) and k != "2.7"])
        s = self.gde(ryady)
        self.assertEqual((s["etap"]["kod"], s["sleduyushchiy"]["shag"]), ("3", "3.1"))
        ryadom = {k["shag"]: k["derzhit"] for k in s["ryadom"]}
        self.assertEqual(ryadom.get("6.1"), "проект")       # исполнитель занят этапом 3, но врачи идут рядом
        self.assertEqual(ryadom.get("8.1"), "агент")
        self.assertNotIn("8.4", ryadom)

    def test_vorota_s_hvostom(self):
        ryady = self.ryady()
        self.zakryt(ryady, *[k for k in self.d["vhody"]["а"]["poryadok"] if k.startswith(("1.", "2."))], "3.1", "3.2", "3.5")
        s = self.gde(ryady)
        self.assertEqual(s["etap"]["kod"], "4")
        self.assertEqual(s["sleduyushchiy"]["shag"], "3.3")   # хвост доделываем, но сайт уже на этапе 4
        self.assertEqual(ps.yacheyka(s["etapy"]["3"]), "✓ 3/7")
        self.assertEqual(ps.yacheyka(s["etapy"]["1"]), "✓")
        self.assertEqual(ps.yacheyka(s["etapy"]["5"]), "·")

    def test_v_rabote_vazhnee_novogo(self):
        ryady = self.ryady()
        self.zakryt(ryady, "1.1", "1.2")
        for r in ryady:
            if r["shag"] == "2.2":
                r["status"] = "в работе"
        self.assertEqual(self.gde(ryady)["sleduyushchiy"]["shag"], "2.2")

    def test_snachala_shag_kotoryy_otkryvaet_etap(self):
        ryady = self.ryady()
        self.zakryt(ryady, "1.1", "1.2")
        for r in ryady:
            if r["shag"] in ("1.5", "3.5"):
                r["status"] = "в работе"
        s = self.gde(ryady)
        self.assertEqual((s["etap"]["kod"], s["sleduyushchiy"]["shag"]), ("2", "2.1"))   # этап 2 открывает снимок
        self.assertIn("1.5", [k["shag"] for k in s["ryadom"]])                           # начатое идёт рядом
        for r in ryady:
            if r["shag"] in ("2.1", "2.2"):
                r.update({"status": "ждём руководителя", "sleduyushchee": "утвердить", "srok": "2026-03-10"})
        self.assertEqual(self.gde(ryady)["sleduyushchiy"]["shag"], "1.5")                # ворота держат другие: доделываем начатое

    def test_lishnie_shagi_ne_schitayutsya_sdelannymi(self):
        ryady = self.ryady()
        for r in ryady:
            if r["shag"].startswith("6.") and r["shag"] not in ("6.4", "6.8"):
                r["status"] = "не нужно"
        e = self.gde(ryady)["etapy"]["6"]
        self.assertEqual((e["zakryto"], e["vsego"], e["nachat"], ps.yacheyka(e)), (0, 2, False, "·"))
        for r in ryady:
            if r["shag"] == "6.4":
                r["status"] = "готово"
        e = self.gde(ryady)["etapy"]["6"]
        self.assertEqual((e["vorota"], ps.yacheyka(e)), (True, "✓ 1/2"))
        for r in ryady:
            if r["shag"].startswith("6."):
                r["status"] = "не нужно"
        self.assertEqual(ps.yacheyka(self.gde(ryady)["etapy"]["6"]), "–")

    def test_zhdyom_i_srok_proshyol(self):
        ryady = self.ryady()
        self.zakryt(ryady, "1.1")
        for r in ryady:
            if r["shag"] == "1.2":
                r.update({"status": "ждём клинику", "sleduyushchee": "нужен доступ", "srok": "2026-02-28"})
        s = self.gde(ryady)
        self.assertEqual([(k["shag"], k["derzhit"]) for k in s["zhdyom"]], [("1.2", "клиника")])
        self.assertEqual([(k["shag"], k["prosrochen_dney"]) for k in s["prosrocheno"]], [("1.2", 2)])
        self.assertIn("срок 2026-02-28 прошёл, 2 дн. назад", ps.tekst_gde(s))
        s = self.gde(ryady, segodnya=date(2026, 3, 17))
        self.assertEqual((s["otmetka"], s["otmetka_dney"]), ("2026-03-02", 15))
        self.assertIn("Последняя отметка 2026-03-02, 15 дн. назад.", ps.tekst_gde(s))
        for r in ryady:  # созревший замер не опоздание: его можно снять в любой запрос
            if r["shag"] == "1.2":
                r.update({"status": "ждём Яндекс"})
        self.assertIn("можно смотреть с 2026-02-28", ps.tekst_gde(self.gde(ryady)))

    def test_reshenie_rukovoditelya_pervym(self):
        ryady = self.ryady()
        self.zakryt(ryady, "1.1")
        for r in ryady:
            if r["shag"] == "1.2":
                r.update({"status": "ждём руководителя", "sleduyushchee": "разрешить правку robots.txt", "srok": "2026-03-10"})
        t = ps.tekst_gde(self.gde(ryady))
        self.assertLess(t.index("Сначала решение руководителя:"), t.index("Следующий шаг:"))
        self.assertEqual(t.count("разрешить правку robots.txt"), 1 + t.split("Сначала")[0].count("разрешить правку robots.txt"))

    def test_nazyvaet_shag_kotoryy_stoit_ranshe_i_zhdyot(self):
        """Спрос ждёт ответа о фокусе, дальше идёт переезд: говорим почему, а не молча перескакиваем этап."""
        ryady = self.ryady("б")
        self.zakryt(ryady, "1.1", "1.4", "1.6")
        for r in ryady:
            if r["shag"] in ("1.2", "1.3"):
                r.update({"status": "ждём руководителя", "sleduyushchee": "ответ", "srok": "2026-03-10"})
        s = self.gde(ryady, "б")
        self.assertEqual(s["sleduyushchiy"]["shag"], "3.2")
        self.assertEqual((s["ranshe_stoit"]["shag"], [z["shag"] for z in s["ranshe_stoit"]["zhdyot"]]), ("4.1", ["1.3"]))
        self.assertIn("По порядку раньше стоит 4.1", ps.tekst_gde(s))
        self.zakryt(ryady, "1.3")
        s = self.gde(ryady, "б")
        self.assertEqual((s["sleduyushchiy"]["shag"], s["ranshe_stoit"]), ("4.1", None))

    def test_snimok_neyrosetey_vykladku_ne_derzhit(self):
        """Спрашивать нейросети некому: страницы всё равно выходят."""
        for vhod in ("а", "б", "в"):
            self.assertIn("5.8", [k for _, _, k in self.proyti(vhod, ("2.7",))[0]], "вход «%s», молчит 2.7" % vhod)

    def test_vtoroe_napravlenie_ne_zhdyot_suda_pervogo(self):
        ryady = self.ryady()
        for k in [r["shag"] for r in ryady if r["napravlenie"]]:
            ryady.append(ps.novyy_ryad(k, "Брекеты"))
        self.zakryt([r for r in ryady if r["napravlenie"] != "Брекеты" and r["shag"] != "5.9"],
                    *[k for k in ps.shagi(self.d) if int(k.split(".")[0]) < 6])
        for r in ryady:
            if r["shag"] == "5.9" and r["napravlenie"] == "Имплантация":
                r.update({"status": "ждём Яндекс", "sleduyushchee": "28-й день", "srok": "2026-03-30"})
        s = self.gde(ryady)
        self.assertEqual((s["sleduyushchiy"]["shag"], s["sleduyushchiy"]["napravlenie"]), ("5.3", "Брекеты"))
        self.assertEqual([(n["imya"], n["zakryto"], n["vsego"]) for n in s["napravleniya"]],
                         [("Имплантация", 6, 7), ("Брекеты", 0, 7)])


class Fayl(Put):
    def nachat(self, vhod="а"):
        kod, vyvod = tiho(["nachat", str(self.put), "--vhod", vhod, "--sayt", "Клиника-пример"] + SEGODNYA)
        self.assertEqual(kod, 0, vyvod)

    def otmetit(self, *argv):
        return tiho(["otmetit", str(self.put)] + list(argv) + SEGODNYA)

    def test_nachat(self):
        self.nachat("a")                                    # латинская буква тоже понятна
        shapka, ryady = ps.prochitat(self.put)
        self.assertEqual(shapka, {"путь": ps.PUT_VERSIYA, "сайт": "Клиника-пример", "вход": "а", "начат": "2026-03-02"})
        self.assertEqual(len(ryady), len(ps.dostupnye(self.d, "а")))
        do = self.put.read_text(encoding="utf-8")
        kod, vyvod = tiho(["nachat", str(self.put), "--vhod", "б"] + SEGODNYA)
        self.assertEqual((kod, self.put.read_text(encoding="utf-8")), (2, do), "файл клиники затёрт")
        self.assertIn("поверх не пишу", vyvod)
        self.assertEqual(tiho(["nachat", str(self.papka / "x.tsv"), "--vhod", "ж"])[0], 2)
        self.assertEqual(tiho(["nachat", str(self.papka / "v.tsv"), "--vhod", "v"])[0], 0)   # переезд

    def test_mozhno_nazvat_papku_kliniki(self):
        baza = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, baza, True)
        kod, vyvod = tiho(["nachat", str(baza), "--vhod", "а", "--sayt", "Проба"] + SEGODNYA)
        self.assertEqual(kod, 0, vyvod)
        self.assertTrue((baza / "seo" / "put.tsv").is_file())
        otvety = {tiho(["gde", str(x)] + SEGODNYA) for x in (baza, baza / "seo", baza / "seo" / "put.tsv")}
        self.assertEqual(len(otvety), 1)
        self.assertIn("Проба", tiho(["svod", str(baza)] + SEGODNYA)[1])
        pusto = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, pusto, True)
        kod, vyvod = tiho(["gde", pusto] + SEGODNYA)
        self.assertEqual(kod, 2)
        self.assertIn("заведите командой nachat", vyvod)

    def test_otmetit_zapisyvaet_i_govorit_sleduyushchiy(self):
        self.nachat()
        kod, vyvod = self.otmetit("1.1", "--status", "готово", "--dokazatelstvo", "seo/profil.md")
        self.assertEqual(kod, 0, vyvod)
        self.assertIn("Записано: 1.1 Профиль сайта, «готово».", vyvod)
        self.assertIn("Следующий шаг: 1.2", vyvod)
        self.assertIn("Списком покажет команда gde.", vyvod)     # после отметки коротко, без длинных списков
        self.assertNotIn("Рядом, не дожидаясь", vyvod)
        self.assertLess(len(vyvod), 2000)
        r = ps.prochitat(self.put)[1][0]
        self.assertEqual((r["status"], r["data"], r["dokazatelstvo"]), ("готово", "2026-03-02", "seo/profil.md"))

    def test_otmetit_nazyvaet_nezakrytoe_ranshe(self):
        self.nachat()
        kod, vyvod = self.otmetit("2.3", "--status", "готово", "--dokazatelstvo", "seo/razbory/otchet.md")
        self.assertEqual(kod, 0, vyvod)   # запись не запрещаем: дело могли сделать по-другому
        self.assertIn("ещё не закрыты: 2.2 ", vyvod)
        self.assertNotIn("ещё не закрыты", self.otmetit("2.4", "--status", "в работе")[1])
        for k in ("1.1", "2.2"):
            _, vyvod = self.otmetit(k, "--status", "готово", "--dokazatelstvo", "seo/profil.md")
        self.assertNotIn("ещё не закрыты", vyvod)

    def test_otmetit_ne_verit_na_slovo(self):
        self.nachat()
        do = self.put.read_text(encoding="utf-8")
        for argv, tekst in (
                (["1.1", "--status", "готово"], "без доказательства"),
                (["3.2", "--status", "не нужно"], "без причины"),
                (["1.2", "--status", "ждём клинику", "--chto", "доступ"], "без вопроса или срока"),
                (["1.2", "--status", "ждём клинику", "--srok", "2026-03-10"], "без вопроса или срока"),
                (["1.2", "--status", "ждём клинику", "--chto", "доступ", "--srok", "скоро"], "нужна дата"),
                (["1.1", "--status", "почти"], "неизвестный статус"),
                (["9.9", "--status", "в работе"], "нет строки 9.9"),
                (["5.3", "--status", "в работе", "--napravlenie", "Брекеты"], "нет строки 5.3 (Брекеты)")):
            kod, vyvod = self.otmetit(*argv)
            self.assertEqual(kod, 2, vyvod)
            self.assertIn(tekst, vyvod)
        self.assertEqual(self.put.read_text(encoding="utf-8"), do, "отказ не должен менять файл")

    def test_napravleniya(self):
        self.nachat()
        self.assertEqual(tiho(["napravlenie", str(self.put), "Имплантация"] + SEGODNYA)[0], 0)
        self.assertEqual(tiho(["napravlenie", str(self.put), "Брекеты"] + SEGODNYA)[0], 0)
        kod, vyvod = tiho(["napravlenie", str(self.put), "имплантация"] + SEGODNYA)
        self.assertEqual(kod, 2, vyvod)
        ryady = ps.prochitat(self.put)[1]
        krug = [k for k, s in ps.shagi(self.d).items() if s.get("krug")]
        self.assertEqual(len(ryady), len(ps.dostupnye(self.d, "а")) + len(krug))
        self.assertEqual({r["napravlenie"] for r in ryady if r["shag"] in krug}, {"Имплантация", "Брекеты"})
        self.assertEqual(self.otmetit("5.3", "--napravlenie", "брекеты", "--status", "в работе")[0], 0)

    def test_isporchennyy_fayl(self):
        self.nachat()
        celyy = self.put.read_text(encoding="utf-8")
        for bylo, stalo, tekst in (
                ("вход: а", "вход: ж", "нужен вход"),
                ("\tsrok\t", "\tdedlayn\t", "нет столбцов srok"),
                ("1.2\t\tне начато", "1.1\t\tне начато", "строка повторяется"),
                ("1.2\t\tне начато", "1.7\t\tне начато", "неизвестный шаг «1.7»"),
                ("1.2\t\tне начато", "1.2\tБрекеты\tне начато", "направление не нужно"),
                ("1.2\t\tне начато", "1.2\t\tготово", "без доказательства или даты"),
                ("1.2\t\tне начато\t\t\t\t\t", "1.2\t\tне начато\t\t\t\t\t\tлишнее", "лишний столбец")):
            self.assertIn(bylo, celyy)
            self.put.write_text(celyy.replace(bylo, stalo, 1), encoding="utf-8")
            kod, vyvod = tiho(["gde", str(self.put)] + SEGODNYA)
            self.assertEqual(kod, 2, vyvod)
            self.assertIn(tekst, vyvod)
        self.put.write_bytes(("\ufeff" + celyy).replace("\n", "\r\n").encode("utf-8"))   # сохранили в Windows
        self.assertEqual(tiho(["gde", str(self.put)] + SEGODNYA)[0], 0)
        self.assertEqual(tiho(["gde", str(self.papka / "netu.tsv")] + SEGODNYA)[0], 2)

    def test_fayl_starogo_puti_ne_chitaem_molcha(self):
        """У старого пути те же коды шагов значат другое: такой файл отвергаем и говорим, что делать."""
        self.nachat()
        staryy = self.put.read_text(encoding="utf-8").replace("# путь: 3 | сайт", "# сайт", 1)
        self.put.write_text(staryy, encoding="utf-8")
        kod, vyvod = tiho(["gde", str(self.put)] + SEGODNYA)
        self.assertEqual(kod, 2, vyvod)
        self.assertIn("стар", vyvod.lower())

    def test_shag_odnoy_stranicey(self):
        kod, vyvod = tiho(["shag", "5.3"])
        self.assertEqual(kod, 0, vyvod)
        s = ps.shagi(self.d)["5.3"]
        for pole in ("imya", "prosto", "gotovo", "dokazatelstvo"):
            self.assertIn(s[pole], vyvod)
        self.assertEqual(tiho(["shag", "9.99"])[0], 2)

    def test_shag_nazyvaet_poryadok_svoego_vhoda(self):
        _, vyvod = tiho(["shag", "5.8"])
        stroki = {v: next((s for s in vyvod.splitlines() if s.startswith("- Вход «%s»" % v)), "") for v in "абв"}
        self.assertEqual(stroki["а"], "")   # у работающего сайта порядок общий
        for v in "бв":
            nazvano = re.findall(r"\d+\.\d+", stroki[v])
            self.assertEqual(nazvano, ps.ranshe(self.d, v, "5.8"))
            self.assertIn("6.4", nazvano)
        self.assertNotIn("Вход «", tiho(["shag", "1.1"])[1])   # порядок у всех один: лишних строк нет

    def test_novyy_shag_metodiki_vstaet_sam(self):
        self.nachat()
        tiho(["napravlenie", str(self.put), "Имплантация"] + SEGODNYA)
        tiho(["napravlenie", str(self.put), "Брекеты"] + SEGODNYA)
        stroki = [s for s in self.put.read_text(encoding="utf-8").splitlines() if not s.startswith(("2.4\t", "5.6\t"))]
        self.put.write_text("\n".join(stroki) + "\n", encoding="utf-8")
        shapka, ryady = ps.prochitat_i_proverit(self.d, self.put)
        self.assertEqual([(r["shag"], r["napravlenie"], r["status"]) for r in ryady if r["shag"] in ("2.4", "5.6")],
                         [("2.4", "", "не начато"), ("5.6", "Имплантация", "не начато"), ("5.6", "Брекеты", "не начато")])

    def test_shag_ushyol_iz_vhoda_fayl_zhiv(self):
        """Методика убрала шаг из входа: старый файл клиники читается, а не останавливает «что дальше»."""
        self.nachat("б")
        celyy = self.put.read_text(encoding="utf-8")
        self.put.write_text(celyy + "7.1\t\tне начато\t\t\t\t\t\n", encoding="utf-8")
        kod, vyvod = tiho(["gde", str(self.put)] + SEGODNYA)
        self.assertEqual(kod, 0, vyvod)
        self.assertNotIn("7.1", vyvod)
        self.put.write_text(celyy + "7.1\t\tготово\t2026-03-01\t\t\t\tфайл\n", encoding="utf-8")
        kod, vyvod = tiho(["gde", str(self.put)] + SEGODNYA)
        self.assertEqual(kod, 2, vyvod)
        self.assertIn("этого шага нет", vyvod)


class ObshchayaPapka(Put):
    """Отметки сайта ведут в общей папке агентства, а в базе клиники их ещё нет."""

    def setUp(self):
        super().setUp()
        self.baza, self.obshch = self.papka / "bazy" / "a", self.papka / "obshch"
        self.baza.mkdir(parents=True)
        self.v_baze, self.otmetki = self.baza / "seo" / "put.tsv", self.obshch / "put" / "a.tsv"
        tiho(["nachat", str(self.otmetki), "--vhod", "а", "--sayt", "Первая"] + SEGODNYA)
        spisok = self.obshch / "spisok-klinik.md"
        spisok.write_text("| Клиника | База | Этап | Отметки | Перенос |\n|---|---|---|---|---|\n"
                          "| Первая | %s | ведение | `put/a.tsv` | `python3 perenos.py a` |\n"
                          "| Вторая | %s | ведение | | |\n" % (self.baza, self.papka / "bazy" / "b"), encoding="utf-8")
        nastroyka = self.papka / "config.json"
        nastroyka.write_text(json.dumps({"spisok_klinik": str(spisok)}), encoding="utf-8")
        os.environ["SEO_VEDENIE_CONFIG"] = str(nastroyka)
        self.addCleanup(os.environ.__setitem__, "SEO_VEDENIE_CONFIG", os.devnull)

    def test_put_zanovo_ne_zavodim(self):
        for argv in (["gde", str(self.baza)], ["nachat", str(self.baza), "--vhod", "а"]):
            kod, vyvod = tiho(argv + SEGODNYA)
            self.assertEqual(kod, 2, vyvod)
            self.assertIn("заново не заводите", vyvod)
            self.assertIn("python3 perenos.py a", vyvod)
        self.assertFalse(self.v_baze.exists(), "поверх уже отмеченного пути завели новый")
        dela, _ = storozh.put_kliniki(self.baza / "seo", DEN)
        self.assertIn("python3 perenos.py a", dela[0]["tekst"])
        kod, vyvod = tiho(["gde", str(self.papka / "bazy" / "b")] + SEGODNYA)
        self.assertIn("заведите командой nachat", vyvod)       # этого сайта в общей папке нет

    def test_posle_perenosa_glavnaya_baza_kliniki(self):
        kod, vyvod = tiho(["svod"] + SEGODNYA)                   # список взят из настройки
        self.assertEqual(kod, 2)                                # у второй клиники пути нет нигде
        self.assertIn("| Первая |", vyvod)
        self.v_baze.parent.mkdir()
        shutil.copy(self.otmetki, self.v_baze)
        self.assertEqual(tiho(["otmetit", str(self.baza), "1.1", "--status", "готово", "--dokazatelstvo", "файл"] + SEGODNYA)[0], 0)
        sost = json.loads(tiho(["svod", "--json"] + SEGODNYA)[1])["sayty"][0]
        self.assertEqual((sost["sayt"], sost["sleduyushchiy"]["shag"] != "1.1"), ("Первая", True), "сводка читает старый файл")


class Svod(Put):
    def setUp(self):
        super().setUp()
        self.b = self.papka / "b" / "seo" / "put.tsv"
        tiho(["nachat", str(self.put), "--vhod", "а", "--sayt", "Первая"] + SEGODNYA)
        tiho(["nachat", str(self.b), "--vhod", "б", "--sayt", "Вторая"] + SEGODNYA)

    def test_tablica_i_kody(self):
        argv = ["svod", "Первая=%s" % self.put, "Вторая=%s" % self.b] + SEGODNYA
        kod, vyvod = tiho(argv)
        self.assertEqual(kod, 0, vyvod)
        stroki = [s for s in vyvod.splitlines() if s.startswith("|")]
        self.assertEqual(len(stroki), 4)
        self.assertEqual({s.count("|") for s in stroki}, {stroki[0].count("|")}, "строки таблицы разной ширины")
        self.assertIn("(%s)" % self.d["vhody"]["б"]["fazy"][0]["imya"], stroki[3])
        kod, vyvod = tiho(argv[:3] + ["Третья=%s" % (self.papka / "netu.tsv")] + SEGODNYA)
        self.assertEqual(kod, 2)
        self.assertIn("Не в таблице: Третья", vyvod)
        kod, vyvod = tiho(["svod", "Первая=%s" % self.put, "--segodnya", "2026-05-20"])
        self.assertEqual(kod, 0)  # сайт открывают по запросу: перерыв не ошибка
        self.assertIn("| 2026-03-02 |", vyvod)
        self.assertEqual(tiho(["svod"])[0], 2)

    def test_imya_iz_fayla(self):
        kod, vyvod = tiho(["svod", str(self.put), str(self.b), "--json"] + SEGODNYA)
        self.assertEqual(kod, 0, vyvod)
        self.assertEqual([s["sayt"] for s in json.loads(vyvod)["sayty"]], ["Первая", "Вторая"])

    def test_spisok_i_json(self):
        spisok = self.papka / "spisok-klinik.md"
        spisok.write_text("| № | Клиника | База | Этап |\n|---|---|---|---|\n| 1 | Вторая | b | ведение |\n", encoding="utf-8")
        kod, vyvod = tiho(["svod", "--spisok", str(spisok), "--json"] + SEGODNYA)
        self.assertEqual(kod, 0, vyvod)
        self.assertEqual([s["sayt"] for s in json.loads(vyvod)["sayty"]], ["Вторая"])

    def test_storozh_vidit_put(self):
        def proverit(den, etap="ведение"):
            return storozh.proverit_kliniku({"klinika": "Первая", "baza": self.papka, "etap": etap}, den)

        r = proverit(DEN)
        self.assertEqual(r["nakopilos"], [])
        self.assertTrue(any("путь: этап 1 «Вход и доступы», следующий шаг 1.1" in s for s in r["svedeniya"]), r["svedeniya"])
        tiho(["otmetit", str(self.put), "1.1", "--status", "ждём клинику", "--chto", "прайс", "--srok", "2026-03-05"] + SEGODNYA)
        self.assertEqual([(p["vid"], p["dney"]) for p in proverit(date(2026, 3, 9))["nakopilos"]], [("путь", 4)])
        self.assertEqual(proverit(date(2026, 3, 9), "пауза")["nakopilos"], [])
        tiho(["otmetit", str(self.put), "1.1", "--status", "в работе"] + SEGODNYA)
        r = proverit(date(2026, 3, 20))
        self.assertEqual(r["nakopilos"], [])
        self.assertIn("последняя отметка на пути 2026-03-02, 18 дн. назад", r["svedeniya"])
        self.put.write_text("что-то другое\n", encoding="utf-8")
        self.assertIn("не читается", proverit(DEN)["nakopilos"][0]["tekst"])
        self.put.unlink()
        r = proverit(DEN)
        self.assertEqual(r["nakopilos"], [])
        self.assertIn("путь сайта не заведён (seo/put.tsv)", r["svedeniya"])

    def test_storozh_ne_prosit_snimok_do_otkrytiya(self):
        """Сайта ещё нет: монитору не на что смотреть. Открыли, и напоминание возвращается."""
        prosit = "снимка сайта ещё нет: запусти monitor_vnedreniya.py"

        def svedeniya():
            return storozh.proverit_kliniku({"klinika": "Первая", "baza": self.papka, "etap": "ведение"}, DEN)["svedeniya"]

        self.assertIn(prosit, svedeniya())
        self.put.unlink()
        tiho(["nachat", str(self.put), "--sayt", "Новая", "--vhod", "б"] + SEGODNYA)
        self.assertIn("сайт ещё не открыт, снимать нечего", svedeniya())
        self.assertNotIn(prosit, svedeniya())
        tiho(["otmetit", str(self.put), "3.8", "--status", "готово", "--dokazatelstvo", "приёмка"] + SEGODNYA)
        self.assertIn(prosit, svedeniya())


class ListFaktov(unittest.TestCase):
    """Пустой шаблон листа фактов ничего не разрешает и ничего не запрещает: в нём нет ни цифр, ни слов."""

    def test_shablon_nichego_ne_razreshaet(self):
        tekst = (ps.KOREN / "shablony" / "fakty-kliniki.yaml").read_text(encoding="utf-8")
        self.assertEqual(proverka_teksta.chisla_faktov(tekst), set())
        self.assertEqual(proverka_teksta.chasti_faktov(tekst)[2], [])
        for pravilo in proverka_teksta.ZAKON:
            if pravilo[3]:
                self.assertIsNone(re.search(pravilo[3], tekst.lower()), "шаблон снимает запрет: %s" % pravilo[0])


if __name__ == "__main__":
    unittest.main()
