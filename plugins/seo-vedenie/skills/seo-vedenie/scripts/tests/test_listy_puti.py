"""Листы пути и бланки без сети: каждая команда из листа есть в скрипте, а текст
чист от внутренних кодов. Листы читает человек, поэтому номера карточек
исследования остаются в базе знаний, в листах их нет.
"""
import json
import re
import sys
import unittest
from pathlib import Path

KOREN = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KOREN / "scripts"))

GOOGLE = KOREN / "google"
LISTY = [KOREN / "SKILL.md"] + [f for p in ("put", "moduli", "shablony", "google/put", "google/shablony", "google/kompas")
                                for f in sorted((KOREN / p).glob("*.md"))]
ISTOCHNIK = KOREN / "put" / "put-sayta.json"
S_KOMANDAMI = {"gsc.py", "zamer_otvetov.py", "put_sayta.py", "storozh.py", "uchebnye.py"}


def sosed(imya):
    """Папка соседнего скилла: в установленной папке или соседним плагином в репозитории."""
    varianty = [KOREN.parent / imya] + [p / imya / "skills" / imya for p in list(KOREN.parents)[:4]]
    return next((p for p in varianty if (p / "SKILL.md").is_file()), None)


def skripty():
    rez = {}
    for papka in [KOREN, GOOGLE] + [p for p in map(sosed, ("google-search-console", "yandex-webmaster", "yandex-metrika",
                                                           "yandex-search-api", "yandex-wordstat", "crawl4ai-seo")) if p]:
        for f in [*(papka / "scripts").glob("*.py"), *(papka / "scripts" / "lib").glob("*.py")]:
            rez.setdefault(f.name, []).append(f.read_text(encoding="utf-8"))
    return rez


class Listy(unittest.TestCase):
    def test_komandy_est_v_skriptah(self):
        """Команда с ключом, которого скрипт не знает, хуже молчания."""
        est, bedy = skripty(), []
        svoi = {f.name for p in (KOREN, GOOGLE) for f in (p / "scripts").rglob("*.py")}
        for f in LISTY + [ISTOCHNIK]:
            tekst = f.read_text(encoding="utf-8")
            kuski = re.findall(r"`([^`\n]+)`", tekst) + [s for b in re.findall(r"```[a-z]*\n(.*?)```", tekst, re.S) for s in b.splitlines()]
            for kusok in kuski:
                m = re.search(r"(?<![\w/])(?:[\w./-]*/)?([a-z_0-9]+\.py)\b(.*)", kusok)
                if not m:
                    continue
                imya, hvost = m.groups()
                if imya not in est:
                    if sosed("google-search-console") and imya not in svoi:
                        bedy.append("%s: скрипта %s нет" % (f.name, imya))
                    continue
                for klyuch in re.findall(r"(?<!\S)(--[a-z][a-z-]*)", hvost):
                    if not any(klyuch in kod for kod in est[imya]):
                        bedy.append("%s: у %s нет ключа %s" % (f.name, imya, klyuch))
                slovo = re.match(r"\s+([a-z]+)\b(?![./])", hvost)
                if slovo and imya in S_KOMANDAMI and not any(re.search(r"[\"']%s[\"']" % slovo.group(1), kod) for kod in est[imya]):
                    bedy.append("%s: у %s нет команды %s" % (f.name, imya, slovo.group(1)))
        self.assertEqual(sorted(set(bedy)), [])

    def test_komandy_zapuskayutsya_iz_kornya(self):
        """Команда целиком копируется в терминал, поэтому путь к скрипту пишем от корня скилла."""
        bedy = []
        for f in sorted(KOREN.rglob("*.md")):
            for put in re.findall(r"python3? ([\w./-]+\.py)", f.read_text(encoding="utf-8")):
                if not put.startswith("../") and not (KOREN / put).is_file():
                    bedy.append("%s: %s" % (f.relative_to(KOREN), put))
        self.assertEqual(sorted(set(bedy)), [])

    def test_bez_dlinnyh_tire_i_vnutrennih_kodov(self):
        for f in LISTY:
            tekst = f.read_text(encoding="utf-8")
            self.assertNotIn("\u2014", tekst, f.name)
            self.assertNotRegex(tekst, r"thr_[a-z0-9]{6}|issledovanie-(?:google|2026)", f.name)
            if f.relative_to(KOREN).parts[0] == "google" and f.parent.name != "kompas":
                self.assertNotRegex(tekst, r"\bT[1-6]-\d\d\b", f.name)

    def test_znaniya_shagov_est_v_baze(self):
        """Шаг называет карточки базы Google: каждая должна существовать."""
        est = {k for p in (GOOGLE / "baza-znaniy").glob("t[1-6]-*.md")
               for k in re.findall(r"(?m)^#+ (T[1-6]-\d\d)\.", p.read_text(encoding="utf-8"))}
        self.assertGreater(len(est), 150)
        for e in json.loads(ISTOCHNIK.read_text(encoding="utf-8"))["etapy"]:
            for s in e["shagi"]:
                self.assertEqual([n for n in s.get("znaniya") or [] if n not in est], [], s["kod"])


if __name__ == "__main__":
    unittest.main()
