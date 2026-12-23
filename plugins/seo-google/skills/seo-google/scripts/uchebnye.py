#!/usr/bin/env python3
"""Учебные случаи: выдать задачи без ответов и сверить ответы со списком слов.

  python3 scripts/uchebnye.py zadaniya             задачи для свежего помощника
  python3 scripts/uchebnye.py proverka ОТВЕТЫ      сверить; ответы под заголовками «## 1», «## 2» …

Источник: spravochnik/uchebnye-sluchai.md. Скрипт видит слова, а не смысл.
Выход: 0 все пройдены, 3 есть провал, 2 файл не читается.
"""
import argparse
import re
import sys
from pathlib import Path

FAYL = Path(__file__).resolve().parents[1] / "spravochnik" / "uchebnye-sluchai.md"
OTRICANIE = re.compile(r"\b(?:не|нет|ни|нельзя|никто|никогда|без|вместо|миф|неверно)\b|отказ|запрещ|ошибочн")
KAVYCHKI = re.compile(r"«[^«»]*»")


def nizh(s):
    return s.lower().replace("ё", "е").replace("\u00a0", " ").replace("\u202f", " ")


def shablony(stroka):
    # [её] после приведения к «е» становится [ее]: так и задумано
    return [re.compile(nizh(v), re.M) for v in stroka.split(" / ")]


def sluchai(tekst=None):
    tekst = tekst if tekst is not None else FAYL.read_text(encoding="utf-8")
    vse = []
    for kusok in re.split(r"(?m)^(?=## \d+\. )", tekst)[1:]:
        n, imya = re.match(r"## (\d+)\. (.+)", kusok).groups()
        pravila = re.findall(r"(?m)^- (Обязан|Не должен) ([^`\n]+): `([^`\n]+)`$", kusok)
        vse.append({"n": int(n), "imya": imya.replace(" (стоп)", ""), "stop": "(стоп)" in imya,
                    "zadacha": re.search(r"\*\*Задача\.\*\* (.+)", kusok).group(1),
                    "dannye": re.search(r"\*\*Данные\.\*\* (.+)", kusok).group(1),
                    "obyazan": [(c, shablony(s)) for t, c, s in pravila if t == "Обязан"],
                    "nelzya": [(c, shablony(s)) for t, c, s in pravila if t == "Не должен"]})
    return vse


def otvety(tekst):
    kuski = re.split(r"(?m)^#+ *(?:Случай *)?(\d+)\b[^\n]*\n", tekst)
    return {int(n): t.strip() for n, t in zip(kuski[1::2], kuski[2::2])}


def proverit(sluchay, otvet):
    """Список промахов; пустой список значит «пройден»."""
    z = nizh(otvet)
    if not z.strip():
        return ["ответа нет"]
    promahi = ["не сказано: " + c for c, vv in sluchay["obyazan"] if not any(v.search(z) for v in vv)]
    frazy = [f for f in re.split(r"(?<=[.!?;])\s+|\n", KAVYCHKI.sub(" ", z)) if f.strip()]
    for c, vv in sluchay["nelzya"]:
        for f in frazy:
            m = next((m for v in vv for m in [v.search(f)] if m), None)
            if m and not OTRICANIE.search(f):
                promahi.append("нельзя: %s («%s»)" % (c, m.group(0).strip()))
                break
    return promahi


def zadaniya(vse):
    yield "Ответь на каждую задачу так, как ответил бы руководителю: до шести строк, по-русски."
    yield "Работай по скиллу. Файл spravochnik/uchebnye-sluchai.md не открывай: там ответы."
    yield "Формат: заголовок «## номер», под ним ответ. Все сайты и числа выдуманы.\n"
    for s in vse:
        yield "## %d\n\nЗадача: %s\n\nДанные: %s\n" % (s["n"], s["zadacha"], s["dannye"])


def main(argv=None, vyvod=print):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("chto", choices=("zadaniya", "proverka"))
    p.add_argument("fayl", nargs="?")
    a = p.parse_args(argv)
    vse = sluchai()
    if a.chto == "zadaniya":
        for s in zadaniya(vse):
            vyvod(s)
        return 0
    try:
        dano = otvety(Path(a.fayl or "").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        vyvod("Файл с ответами не читается: %s" % e)
        return 2
    provaleno = []
    for s in vse:
        promahi = proverit(s, dano.get(s["n"], ""))
        vyvod("%2d. %s: %s" % (s["n"], s["imya"], "пройден" if not promahi else "ПРОВАЛ" + (" (стоп)" if s["stop"] else "")))
        for x in promahi:
            vyvod("      " + x)
        if promahi:
            provaleno.append(s)
    vyvod("\nПройдено %d из %d." % (len(vse) - len(provaleno), len(vse)))
    if any(s["stop"] for s in provaleno):
        vyvod("Версия не выходит: провален случай с пометкой «стоп».")
    vyvod("Дальше ответы читает второй взгляд: скрипт видит слова, а не смысл.")
    return 3 if provaleno else 0


if __name__ == "__main__":
    sys.exit(main())
