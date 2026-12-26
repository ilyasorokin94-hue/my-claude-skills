# -*- coding: utf-8 -*-
"""Вход скилла: размер, описание, версия, живые ссылки и якоря."""
import json
import re
import unittest
from pathlib import Path

KOREN = Path(__file__).resolve().parents[2]
VHOD = (KOREN / "SKILL.md").read_text(encoding="utf-8")
VERSIYA = r"\d+\.\d+\.\d+(?:-beta\.\d+)?"


def yakor(zagolovok):
    """Якорь заголовка так, как его строит GitHub."""
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", zagolovok).strip().lower()
    t = re.sub(r"[^\w\- ]", "", t, flags=re.U)
    return t.replace(" ", "-")


def yakorya(put):
    t = re.sub(r"```.*?```", "", put.read_text(encoding="utf-8"), flags=re.S)
    return {yakor(m) for m in re.findall(r"^#{1,6} (.+)$", t, re.M)}


class Vhod(unittest.TestCase):
    def test_razmer(self):
        self.assertLessEqual(len(VHOD), 15000, "вход читают при каждом запуске: длиннее 15 000 знаков нельзя")

    def test_opisanie(self):
        shapka = re.match(r"---\n(.*?)\n---\n", VHOD, re.S).group(1)
        self.assertRegex(shapka, r"(?m)^name: seo-vedenie$")
        opis = shapka.split("description: |\n", 1)[1]
        self.assertLessEqual(len("\n".join(x.strip() for x in opis.split("\n"))), 1024)
        for slovo in ("яндекс", "google", "семантическое ядро", "статьи", "нейросет", "тз"):
            self.assertIn(slovo, opis.lower())

    def test_versiya_sovpadaet(self):
        m = re.search(r"^Версия (%s) \((\d\d\.\d\d\.\d{4})\)" % VERSIYA, VHOD, re.M)
        self.assertTrue(m, "нет строки «Версия X.Y.Z (ДД.ММ.ГГГГ)»: по ней сверяют свежесть копии")
        zhurnal = (KOREN / "CHANGELOG.md").read_text(encoding="utf-8")
        z = re.search(r"^## (%s) \((\d\d\.\d\d\.\d{4})" % VERSIYA, zhurnal, re.M)
        self.assertEqual(m.groups(), z.groups(), "версия во входе и в журнале изменений разная")
        plugin = KOREN.parents[1] / ".claude-plugin" / "plugin.json"
        if plugin.is_file():
            self.assertEqual(json.loads(plugin.read_text(encoding="utf-8"))["version"], m.group(1))

    def test_ssylki_i_yakorya_zhivy(self):
        plohie = []
        for f in sorted(KOREN.rglob("*.md")):
            if f.name == "CHANGELOG.md":
                continue
            t = re.sub(r"```.*?```", "", f.read_text(encoding="utf-8"), flags=re.S)
            for cel in re.findall(r"\]\(([^)\s]+)\)", t):
                if re.match(r"[a-z]+:", cel) or "<" in cel:
                    continue
                put, _, metka = cel.partition("#")
                gde = (f.parent / put).resolve() if put else f
                if not gde.exists():
                    plohie.append("%s → %s: файла нет" % (f.relative_to(KOREN), cel))
                elif metka and gde.suffix == ".md" and metka not in yakorya(gde):
                    plohie.append("%s → %s: раздела нет" % (f.relative_to(KOREN), cel))
        self.assertEqual(plohie, [])


if __name__ == "__main__":
    unittest.main()
