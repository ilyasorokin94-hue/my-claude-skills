"""Тесты пути сайта без сети: python -m unittest discover -s scripts/tests

put_sayta: источник, файл клиники, следующий шаг, таблица всех сайтов, сторож
пути. Ещё связность папки put/ (ссылки, названия этапов) и чистота листа
фактов. Все данные вымышленные.
"""
import copy
import io
import json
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
        return ps.sostoyanie(self.d, {"сайт": "Пример", "вход": vhod, "начат": nachat}, ryady, segodnya)


class Istochnik(Put):
    def test_istochnik_cel_i_stranica_svezhaya(self):
        self.assertEqual(ps.proverit_istochnik(self.d), [])
        self.assertEqual(ps.STRANICA.read_text(encoding="utf-8"), ps.sobrat_stranicu(self.d),
                         "put/shagi.md отстала: python scripts/put_sayta.py stranica")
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
        self.assertIn("предшественника 9.9 нет", slomat(lambda d, s: s["3.1"].update(posle=["9.9"])))
        self.assertIn("порядок неполный", slomat(lambda d, s: d["vhody"]["б"]["poryadok"].remove("5.7")))
        self.assertIn("стоит раньше своего предшественника", slomat(lambda d, s: s["1.2"].update(posle=["3.1"])))
        self.assertIn("стоит раньше своего предшественника",
                      slomat(lambda d, s: d["vhody"]["б"]["posle"].update({"1.3": ["5.7"]})))
        self.assertIn("открылся бы в первый день", slomat(lambda d, s: d["vhody"]["б"]["posle"].pop("3.1")))
        self.assertIn("ворота этапа 2", slomat(lambda d, s: d["etapy"][1]["vorota"]["shagi"].append("3.1")))
        self.assertIn("ворота на неизвестном шаге", slomat(lambda d, s: d["vhody"]["б"]["vorota"].append("9.9")))
        self.assertIn("круг в зависимостях", slomat(lambda d, s: (s["8.1"].update(posle=["8.2"]), s["8.2"].update(posle=["8.1"]))))

    def test_readme_nazyvaet_te_zhe_etapy_i_vse_razdely(self):
        readme = (ps.KOREN / "put" / "README.md").read_text(encoding="utf-8")
        for e in self.d["etapy"]:
            self.assertIn("| **%s. %s**" % (e["kod"], e["imya"]), readme)
        for f in (ps.KOREN / "put").iterdir():
            if f.name != "README.md":
                self.assertIn("](%s)" % f.name, readme, "раздел не назван в README")

    def test_ssylki_i_yakorya_papki_put(self):
        slomany = []
        for f in sorted((ps.KOREN / "put").glob("*.md")):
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


class Hod(Put):
    def proyti(self, vhod):
        """Закрываем каждый раз следующий шаг: список (этап, часть, шаг)."""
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
            hod.append((s["etap"]["kod"], s["etap"]["chast"], k["shag"]))
            self.zakryt(ryady, k["shag"])

    def test_oba_vhoda_prohodyatsya_do_konca(self):
        chernovik = {s["kod"] for e in self.d["etapy"] if e.get("chernovik") for s in e["shagi"]}
        for vhod in self.d["vhody"]:
            hod, konec = self.proyti(vhod)
            self.assertEqual({k for _, _, k in hod}, set(ps.shagi(self.d)) - chernovik, "вход «%s»" % vhod)
            self.assertEqual(hod[0][2], "1.1")
            self.assertEqual(konec["etap"]["kod"], "7")   # усиление не кончается, черновик не предлагаем

    def test_rabotayushchiy_sayt_ne_pravim_do_snimka(self):
        ryady = self.ryady()
        self.zakryt(ryady, "1.1", "1.2", "1.3", "1.4", "1.5")
        # Снимок ждёт Яндекс: правок ради роста не предлагаем, ремонт и спрос можно.
        for r in ryady:
            if r["shag"] == "2.1":
                r.update({"status": "ждём Яндекс", "sleduyushchee": "кабинет без данных", "srok": "2026-03-10"})
        s = self.gde(ryady)
        predlozheno = {k["shag"] for k in [s["sleduyushchiy"]] + s["ryadom"]}
        self.assertFalse(predlozheno & {"5.1", "5.6", "6.1", "5.3"}, predlozheno)
        self.assertEqual(s["sleduyushchiy"]["shag"], "2.2")
        self.assertIn("3.2", predlozheno)

    def test_novyy_sayt_ne_otkryvaem_bez_podgotovki(self):
        hod, _ = self.proyti("б")
        kody = [k for _, _, k in hod]
        for ranshe in ("1.5", "2.1", "2.2", "3.1", "3.2", "3.4", "5.4", "6.1", "6.4"):
            self.assertLess(kody.index(ranshe), kody.index("5.7"), ranshe)
        for pozzhe in ("2.3", "3.3", "3.5", "3.6", "2.4"):
            self.assertGreater(kody.index(pozzhe), kody.index("5.7"), pozzhe)
        chasti = [c for _, c, _ in hod if c]
        self.assertEqual(list(dict.fromkeys(chasti)), ["до открытия", "открытие", "после открытия"])

        ryady = self.ryady("б")
        self.zakryt(ryady, *[k for k in self.d["vhody"]["б"]["poryadok"][:26] if k != "3.2"])
        for r in ryady:
            if r["shag"] == "3.2":
                r.update({"status": "ждём клинику", "sleduyushchee": "доступ к старому домену", "srok": "2026-03-10"})
        s = self.gde(ryady, "б")
        self.assertNotIn("5.7", [k["shag"] for k in ([s["sleduyushchiy"]] if s["sleduyushchiy"] else []) + s["ryadom"]])
        self.assertEqual(s["derzhit_vorota"]["shag"], "3.2")

    def test_ryadom_idut_vrachi_i_drugie_ispolniteli(self):
        ryady = self.ryady()
        self.zakryt(ryady, *[k for k in self.d["vhody"]["а"]["poryadok"] if k[0] in "12"])
        s = self.gde(ryady)
        self.assertEqual((s["etap"]["kod"], s["sleduyushchiy"]["shag"]), ("3", "3.1"))
        ryadom = {k["shag"]: k["derzhit"] for k in s["ryadom"]}
        self.assertEqual(ryadom.get("6.1"), "проект")       # исполнитель занят этапом 3, но врачи идут рядом
        self.assertEqual(ryadom.get("6.4"), "клиника")
        self.assertNotIn("8.4", ryadom)

    def test_vorota_s_hvostom(self):
        ryady = self.ryady()
        self.zakryt(ryady, *[k for k in self.d["vhody"]["а"]["poryadok"] if k[0] in "12"], "3.1", "3.2", "3.5")
        s = self.gde(ryady)
        self.assertEqual(s["etap"]["kod"], "4")
        self.assertEqual(s["sleduyushchiy"]["shag"], "3.3")   # хвост доделываем, но сайт уже на этапе 4
        self.assertEqual(ps.yacheyka(s["etapy"]["3"]), "✓ 3/6")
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
            if r["shag"] in ("6.1", "6.2", "6.3", "6.5"):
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

    def test_vtoroe_napravlenie_ne_zhdyot_suda_pervogo(self):
        ryady = self.ryady()
        for k in [r["shag"] for r in ryady if r["napravlenie"]]:
            ryady.append(ps.novyy_ryad(k, "Брекеты"))
        self.zakryt([r for r in ryady if r["napravlenie"] != "Брекеты" and r["shag"] != "5.8"],
                    *[k for k in ps.shagi(self.d) if k < "6"])
        for r in ryady:
            if r["shag"] == "5.8" and r["napravlenie"] == "Имплантация":
                r.update({"status": "ждём Яндекс", "sleduyushchee": "28-й день", "srok": "2026-03-30"})
        s = self.gde(ryady)
        self.assertEqual((s["sleduyushchiy"]["shag"], s["sleduyushchiy"]["napravlenie"]), ("5.3", "Брекеты"))
        self.assertEqual([(n["imya"], n["zakryto"], n["vsego"]) for n in s["napravleniya"]],
                         [("Имплантация", 5, 6), ("Брекеты", 0, 6)])


class Fayl(Put):
    def nachat(self, vhod="а"):
        kod, vyvod = tiho(["nachat", str(self.put), "--vhod", vhod, "--sayt", "Клиника-пример"] + SEGODNYA)
        self.assertEqual(kod, 0, vyvod)

    def otmetit(self, *argv):
        return tiho(["otmetit", str(self.put)] + list(argv) + SEGODNYA)

    def test_nachat(self):
        self.nachat("a")                                    # латинская буква тоже понятна
        shapka, ryady = ps.prochitat(self.put)
        self.assertEqual(shapka, {"сайт": "Клиника-пример", "вход": "а", "начат": "2026-03-02"})
        self.assertEqual(len(ryady), len(ps.shagi(self.d)))
        do = self.put.read_text(encoding="utf-8")
        kod, vyvod = tiho(["nachat", str(self.put), "--vhod", "б"] + SEGODNYA)
        self.assertEqual((kod, self.put.read_text(encoding="utf-8")), (2, do), "файл клиники затёрт")
        self.assertIn("поверх не пишу", vyvod)
        self.assertEqual(tiho(["nachat", str(self.papka / "x.tsv"), "--vhod", "в"])[0], 2)

    def test_otmetit_zapisyvaet_i_govorit_sleduyushchiy(self):
        self.nachat()
        kod, vyvod = self.otmetit("1.1", "--status", "готово", "--dokazatelstvo", "seo/profil.md")
        self.assertEqual(kod, 0, vyvod)
        self.assertIn("Записано: 1.1 Профиль сайта, «готово».", vyvod)
        self.assertIn("Следующий шаг: 1.2", vyvod)
        r = ps.prochitat(self.put)[1][0]
        self.assertEqual((r["status"], r["data"], r["dokazatelstvo"]), ("готово", "2026-03-02", "seo/profil.md"))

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
        self.assertEqual(len(ryady), len(ps.shagi(self.d)) + len(krug))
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

    def test_novyy_shag_metodiki_vstaet_sam(self):
        self.nachat()
        tiho(["napravlenie", str(self.put), "Имплантация"] + SEGODNYA)
        tiho(["napravlenie", str(self.put), "Брекеты"] + SEGODNYA)
        stroki = [s for s in self.put.read_text(encoding="utf-8").splitlines() if not s.startswith(("2.4\t", "5.6\t"))]
        self.put.write_text("\n".join(stroki) + "\n", encoding="utf-8")
        shapka, ryady = ps.prochitat_i_proverit(self.d, self.put)
        self.assertEqual([(r["shag"], r["napravlenie"], r["status"]) for r in ryady if r["shag"] in ("2.4", "5.6")],
                         [("2.4", "", "не начато"), ("5.6", "Имплантация", "не начато"), ("5.6", "Брекеты", "не начато")])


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
        self.assertIn("(до открытия)", stroki[3])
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
        self.assertTrue(any("путь: этап 1 «Подключение», следующий шаг 1.1" in s for s in r["svedeniya"]), r["svedeniya"])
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


class VtoroyPut(Put):
    """Тем же счётом ведёт свой путь другой скилл: источник ключом --istochnik и зачёт из пути Яндекса."""

    def setUp(self):
        super().setUp()
        self.yandex = self.papka / "seo" / "put.tsv"
        self.put = self.papka / "seo" / "google" / "put-google.tsv"
        self.koren = self.papka / "skill"
        (self.koren / "put").mkdir(parents=True)
        (self.koren / "put" / "list.md").write_text("лист", encoding="utf-8")
        self.ist = self.koren / "put" / "put-google.json"
        self.g = self.istochnik_google()
        self.ist.write_text(json.dumps(self.g, ensure_ascii=False), encoding="utf-8")

    def istochnik_google(self):
        def shag(kod, posle=(), **eshcho):
            return dict({"kod": kod, "imya": "Шаг " + kod, "kto": "агент", "posle": list(posle), "zachem": "затем",
                         "gotovo": "готово", "dokazatelstvo": "файл", "kak": ["put/list.md"]}, **eshcho)

        def etap(kod, imya, shagi_etapa):
            return {"kod": kod, "imya": imya, "vopros": "?", "agentstvo": "аудит", "klinike": "лист",
                    "vorota": {"tekst": "всё закрыто", "shagi": [shagi_etapa[-1]["kod"]]}, "shagi": shagi_etapa}

        d = copy.deepcopy(self.d)
        d.update({
            "zagolovok": "Шаги второго пути", "fayl": "put-google.json", "komanda": "python put_google.py stranica",
            "fayl_kliniki": "seo/google/put-google.tsv", "processy": [],
            "etapy": [
                etap("1", "Доступ", [
                    shag("1.1", zachet={"shagi": ["1.2"], "polnyy": True}),
                    shag("1.2", ["1.1"], zachet={"shagi": ["3.1"], "ostalos": "право на показ"})]),
                etap("2", "Страницы", [
                    shag("2.1", ["1.2"], krug=True, zachet={"shagi": ["5.3"], "polnyy": True}),
                    shag("2.2", ["2.1"], krug=True)])],
            "vhody": {"а": {"imya": "Сайт уже работает", "kogda": "сайт открыт",
                            "poryadok": ["1.1", "1.2", "2.1", "2.2"]}}})
        d["statusy"] = json.loads(json.dumps(d["statusy"], ensure_ascii=False).replace("ждём Яндекс", "ждём Google"))
        return d

    def google(self, *argv, den=DEN):
        return tiho(["--istochnik", str(self.ist)] + list(argv) + ["--segodnya", den.isoformat()])

    def zavesti(self, sayt="Пример"):
        for kod, vyvod in (
                tiho(["nachat", str(self.yandex), "--vhod", "а", "--sayt", "Пример"] + SEGODNYA),
                tiho(["napravlenie", str(self.yandex), "Имплантация"] + SEGODNYA),
                self.google("nachat", str(self.put), "--sayt", sayt),
                self.google("napravlenie", str(self.put), "Имплантация")):
            self.assertEqual(kod, 0, vyvod)

    def yandex_gotov(self, shag, *argv):
        kod, vyvod = tiho(["otmetit", str(self.yandex), shag, "--status", "готово",
                           "--dokazatelstvo", "файл " + shag] + list(argv) + SEGODNYA)
        self.assertEqual(kod, 0, vyvod)

    def zachest(self, den=DEN):
        return self.google("zachest", str(self.put), "--iz", str(self.yandex), den=den)

    def ryad(self, shag):
        return next(r for r in ps.prochitat(self.put)[1] if r["shag"] == shag)

    def test_svoy_istochnik_i_svoya_stranica(self):
        self.assertEqual(ps.proverit_istochnik(self.g, self.koren), [])
        svoya = ps.STRANICA.read_text(encoding="utf-8")
        kod, vyvod = self.google("proverka")
        self.assertEqual(kod, 2, vyvod)
        self.assertIn("python put_google.py stranica", vyvod, "подсказка зовёт не ту команду")
        self.assertEqual(self.google("stranica")[0], 0)
        self.assertEqual(self.google("proverka")[0], 0)
        stranica = (self.koren / "put" / "shagi.md").read_text(encoding="utf-8")
        self.assertTrue(stranica.startswith("# Шаги второго пути"), stranica[:80])
        self.assertEqual(ps.STRANICA.read_text(encoding="utf-8"), svoya, "страница пути Яндекса затёрта")

    def test_polomki_zacheta_vidny(self):
        def slomat(**zachet):
            d = copy.deepcopy(self.g)
            d["etapy"][0]["shagi"][0]["zachet"] = zachet
            return " | ".join(ps.proverit_istochnik(d, self.koren))

        self.assertIn("9.9, которого в пути Яндекса нет", slomat(shagi=["9.9"], polnyy=True))
        self.assertIn("зачёт без шагов", slomat(shagi=[], polnyy=True))
        self.assertIn("либо полный, либо", slomat(shagi=["1.2"], polnyy=True, ostalos="ещё"))
        self.assertIn("либо полный, либо", slomat(shagi=["1.2"]))

    def test_odin_vhod_i_svoy_poiskovik(self):
        kod, vyvod = self.google("nachat", str(self.put), "--sayt", "Пример")  # вход один: спрашивать нечего
        self.assertEqual(kod, 0, vyvod)
        zhdat = ["otmetit", str(self.put), "1.1", "--chto", "переобход", "--srok", "2026-03-20", "--status"]
        self.assertEqual(self.google(*zhdat, "ждём Яндекс")[0], 2, "чужой поисковик принят")
        kod, vyvod = self.google(*zhdat, "ждём Google")
        self.assertEqual(kod, 0, vyvod)
        self.assertIn("Google", self.google("gde", str(self.put))[1])
        self.assertEqual(self.google("gde", str(self.put), den=date(2026, 3, 25))[0], 3, "срок прошёл молча")

    def test_zachet_celikom_i_chastyu(self):
        self.zavesti()
        self.yandex_gotov("1.2")
        self.yandex_gotov("3.1")
        kod, vyvod = self.zachest()
        self.assertEqual(kod, 0, vyvod)
        r = self.ryad("1.1")
        self.assertEqual((r["status"], r["data"]), ("готово", DEN.isoformat()))
        self.assertIn("зачтено, путь Яндекса 1.2: файл 1.2", r["dokazatelstvo"])
        r = self.ryad("1.2")
        self.assertEqual(r["status"], "не начато", "неполный зачёт закрыл шаг")
        self.assertIn("осталось: право на показ", r["sleduyushchee"])
        self.assertIn("право на показ", vyvod)
        do = self.put.read_text(encoding="utf-8")
        self.assertEqual(self.zachest()[0], 0)
        self.assertEqual(self.put.read_text(encoding="utf-8"), do, "второй зачёт изменил файл")

    def test_zachet_ne_trogaet_otmechennoe(self):
        self.zavesti()
        self.yandex_gotov("1.2")
        self.google("otmetit", str(self.put), "1.1", "--status", "в работе", "--chto", "проверяю сам")
        self.assertEqual(self.zachest()[0], 0)
        r = self.ryad("1.1")
        self.assertEqual((r["status"], r["sleduyushchee"]), ("в работе", "проверяю сам"))

    def test_staroe_dokazatelstvo_ne_zakryvaet(self):
        self.zavesti()
        self.yandex_gotov("1.2")
        self.yandex_gotov("3.1")
        pozzhe = date.fromordinal(DEN.toordinal() + ps.ZACHET_DNEY + 1)
        self.assertEqual(self.zachest(den=pozzhe)[0], 0)
        self.assertEqual(self.ryad("1.1")["status"], "не начато")
        self.assertIn("проверить заново", self.ryad("1.1")["sleduyushchee"])
        self.assertIn("право на показ", self.ryad("1.2")["sleduyushchee"], "потеряно, что осталось")

    def test_krug_tolko_k_svoemu_napravleniyu(self):
        self.zavesti()
        kod, vyvod = tiho(["napravlenie", str(self.yandex), "Брекеты"] + SEGODNYA)
        self.assertEqual(kod, 0, vyvod)
        self.yandex_gotov("5.3", "--napravlenie", "Брекеты")
        kod, vyvod = self.zachest()
        r = self.ryad("2.1")
        self.assertEqual((r["status"], r["sleduyushchee"]), ("не начато", ""), "зачли чужое направление")
        self.assertIn("Брекеты", vyvod, "о направлении, которого нет в этом пути, не сказано")
        self.yandex_gotov("5.3", "--napravlenie", "Имплантация")
        self.assertEqual(self.zachest()[0], 0)
        self.assertEqual(self.ryad("2.1")["status"], "готово")

    def test_raznye_sayty_i_put_bez_zacheta(self):
        self.zavesti(sayt="Другая")
        self.yandex_gotov("1.2")
        do = self.put.read_text(encoding="utf-8")
        kod, vyvod = self.zachest()
        self.assertEqual(kod, 2, vyvod)
        self.assertIn("разные сайты", vyvod)
        self.assertEqual(self.put.read_text(encoding="utf-8"), do, "отказ не должен менять файл")
        kod, vyvod = tiho(["zachest", str(self.yandex), "--iz", str(self.yandex)] + SEGODNYA)
        self.assertEqual(kod, 2, "у пути Яндекса зачитывать не из чего")


class ListFaktov(unittest.TestCase):
    """Проверка текста читает лист фактов целиком: в пустом шаблоне не должно быть ни цифр, ни слов-пропусков."""

    def test_shablon_nichego_ne_razreshaet(self):
        tekst = (ps.KOREN / "shablony" / "fakty-kliniki.yaml").read_text(encoding="utf-8")
        self.assertEqual(proverka_teksta.chisla_faktov(tekst), set())
        for pravilo in proverka_teksta.ZAKON:
            if pravilo[3]:
                self.assertIsNone(re.search(pravilo[3], tekst.lower()), "шаблон снимает запрет: %s" % pravilo[0])


if __name__ == "__main__":
    unittest.main()
