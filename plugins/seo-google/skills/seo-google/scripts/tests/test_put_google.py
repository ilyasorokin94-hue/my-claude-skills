"""Тесты пути Google без сети: python -m unittest discover -s scripts/tests

Источник пути цел, страница шагов свежая, ссылки и якоря листов живые, каждая
команда из листа и бланка есть в скрипте. Все данные вымышленные.
"""
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import put_google as pg  # noqa: E402
from lib import sosedi  # noqa: E402

KOREN = Path(__file__).resolve().parent.parent.parent
LISTY = sorted((KOREN / "put").glob("*.md")) + sorted((KOREN / "shablony").glob("*.md"))
EST_SOSED = sosedi.papka("seo-vedenie") is not None


def yakor(zagolovok):
    """Якорь заголовка так, как его делает GitHub."""
    tekst = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", zagolovok).strip().lower()
    return re.sub(r"[^\w\- ]", "", tekst).replace(" ", "-")


class Obyortka(unittest.TestCase):
    def setUp(self):
        self.papka = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.papka, ignore_errors=True)

    def test_bez_soseda_i_so_starym_sosedom(self):
        cmd, beda = pg.komanda(["gde", "x.tsv"], self.papka)
        self.assertIsNone(cmd)
        self.assertIn("нет скилла seo-vedenie", beda)
        (self.papka / "scripts").mkdir()
        (self.papka / "scripts" / "put_sayta.py").write_text("print('старый')", encoding="utf-8")
        cmd, beda = pg.komanda(["gde", "x.tsv"], self.papka)
        self.assertIsNone(cmd)
        self.assertIn("обновите", beda)

    def test_beda_eto_vyhod_dva(self):
        prezhnyaya, buf = pg.komanda, io.StringIO()
        pg.komanda = lambda argv, papka=None: (None, "нет соседа")
        try:
            with redirect_stderr(buf):
                self.assertEqual(pg.main(["gde", "x.tsv"]), 2)
        finally:
            pg.komanda = prezhnyaya
        self.assertIn("Ошибка: нет соседа.", buf.getvalue())

    def test_podskazka_bez_soseda(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(pg.main([]), 0)
        self.assertIn("zachest", buf.getvalue())


@unittest.skipUnless(EST_SOSED, "рядом нет seo-vedenie")
class Put(unittest.TestCase):
    def setUp(self):
        self.papka = Path(tempfile.mkdtemp())
        self.put = self.papka / "seo" / "google" / "put-google.tsv"
        self.d = json.loads(pg.ISTOCHNIK.read_text(encoding="utf-8"))

    def tearDown(self):
        shutil.rmtree(self.papka, ignore_errors=True)

    def google(self, *argv):
        cmd, beda = pg.komanda(list(argv))
        self.assertTrue(cmd, beda)
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", cwd=str(self.papka))
        return r.returncode, r.stdout + r.stderr

    def test_istochnik_cel_i_stranica_svezhaya(self):
        kod, vyvod = self.google("proverka")
        self.assertEqual(kod, 0, vyvod)

    def test_put_prohoditsya_do_konca(self):
        """Каждый раз закрываем шаг, который назван следующим: тупика и лишнего ожидания нет."""
        kod = """
import json, sys
from datetime import date
sys.path.insert(0, sys.argv[1])
import put_sayta as ps
d, den = ps.istochnik(sys.argv[2]), date(2026, 3, 2)
ryady = ps.novye_ryady(d, "а")
for r in ryady:
    if ps.shagi(d)[r["shag"]].get("krug"):
        r["napravlenie"] = "Имплантация"
hod = []
for _ in ryady:
    s = ps.sostoyanie(d, {"сайт": "Пример", "вход": "а", "начат": den.isoformat()}, ryady, den)
    if not s["sleduyushchiy"]:
        break
    shag = s["sleduyushchiy"]["shag"]
    hod.append(shag)
    for r in ryady:
        if r["shag"] == shag:
            r.update({"status": "готово", "data": den.isoformat(), "dokazatelstvo": "файл"})
print(json.dumps(hod))
"""
        sosed = sosedi.papka("seo-vedenie") / "scripts"
        r = subprocess.run([sys.executable, "-c", kod, str(sosed), str(pg.ISTOCHNIK)],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        hod = json.loads(r.stdout)
        shagi = {s["kod"]: s for e in self.d["etapy"] for s in e["shagi"]}
        for i, shag in enumerate(hod):
            for p in shagi[shag].get("posle", []):
                self.assertIn(p, hod[:i], "%s открылся раньше %s" % (shag, p))
        self.assertEqual(sorted(hod), sorted(shagi), "путь остановился после %s" % hod[-1:])

    def test_komandy_dohodyat_do_soseda(self):
        self.assertEqual(self.google("nachat", str(self.put), "--sayt", "Пример")[0], 0)
        kod, vyvod = self.google("gde", str(self.put))
        self.assertEqual(kod, 0, vyvod)
        self.assertIn("0.1 Кабинет Google", vyvod)
        self.assertEqual(self.google("otmetit", str(self.put), "0.1", "--status", "готово")[0], 2, "поверил на слово")

    def test_readme_nazyvaet_vse_etapy(self):
        readme = (KOREN / "put" / "README.md").read_text(encoding="utf-8")
        for e in self.d["etapy"]:
            self.assertRegex(readme, r"\| \*\*%s\. " % e["kod"], "в README нет этапа %s" % e["kod"])


class Listy(unittest.TestCase):
    def test_ssylki_i_yakorya(self):
        bedy = []
        for f in LISTY:
            tekst = f.read_text(encoding="utf-8")
            for adres in re.findall(r"\]\(([^)\s]+)\)", tekst):
                if re.match(r"[a-z]+:", adres) or adres.startswith("["):
                    continue
                put, _, mesto = adres.partition("#")
                cel = (f.parent / put).resolve() if put else f
                if not cel.exists():
                    bedy.append("%s: нет файла %s" % (f.name, adres))
                elif mesto:
                    zagolovki = re.findall(r"^#+ (.+)$", cel.read_text(encoding="utf-8"), re.M)
                    if mesto not in [yakor(z) for z in zagolovki]:
                        bedy.append("%s: нет якоря %s" % (f.name, adres))
        self.assertEqual(bedy, [])

    def test_komandy_iz_listov_est_v_skriptah(self):
        """Команда в листе с ключом, которого скрипт не знает, хуже молчания."""
        skripty = {}
        for papka in [KOREN] + [p for p in map(sosedi.papka, ("seo-vedenie", "google-search-console")) if p]:
            for f in (papka / "scripts").glob("*.py"):
                skripty.setdefault(f.name, f.read_text(encoding="utf-8"))
        bedy = []
        for f in LISTY + [pg.ISTOCHNIK]:
            for kusok in re.findall(r"`([^`\n]+)`", f.read_text(encoding="utf-8")):
                m = re.search(r"([a-z_0-9]+\.py)\b(.*)", kusok)
                if not m:
                    continue
                imya, hvost = m.groups()
                if imya not in skripty:
                    if EST_SOSED:
                        bedy.append("%s: скрипта %s нет" % (f.name, imya))
                    continue
                kod = skripty["put_sayta.py"] if imya == "put_google.py" and EST_SOSED else skripty[imya]
                for klyuch in re.findall(r"(--[a-z][a-z-]*)", hvost):
                    if klyuch not in kod:
                        bedy.append("%s: у %s нет ключа %s" % (f.name, imya, klyuch))
                slovo = re.match(r"\s+([a-z]+)\b", hvost)
                if slovo and imya in ("gsc.py", "zamer_otvetov.py", "put_google.py", "put_sayta.py"):
                    if not re.search(r"[\"']%s[\"']" % slovo.group(1), kod):
                        bedy.append("%s: у %s нет команды %s" % (f.name, imya, slovo.group(1)))
        self.assertEqual(bedy, [])

    def test_bez_dlinnyh_tire_i_vnutrennih_kodov(self):
        """Листы читает человек: номера карточек исследования и внутренние пути ему ничего не говорят."""
        for f in LISTY:
            tekst = f.read_text(encoding="utf-8")
            self.assertNotIn("\u2014", tekst, f.name)
            self.assertNotRegex(tekst, r"thr_|MedVector|issledovanie-google", f.name)
            if f.name != "shagi.md":  # там номера ведут в базу знаний
                self.assertNotRegex(tekst, r"\bT[1-6]-\d\d\b", f.name)


if __name__ == "__main__":
    unittest.main()
