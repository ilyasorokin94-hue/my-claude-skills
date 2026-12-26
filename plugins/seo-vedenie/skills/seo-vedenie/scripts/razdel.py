#!/usr/bin/env python3
"""Печатает из листа скилла только нужные разделы: длинный лист целиком не читаем.

  python3 scripts/razdel.py kompas/02-istochniki-i-zamery.md
      оглавление: раздел и его размер в знаках
  python3 scripts/razdel.py kompas/02-istochniki-i-zamery.md "Периоды" "Шум или сигнал"
      только эти разделы, вместе с их подразделами

Имя раздела можно дать частью или номером («3а»), регистр не важен. Раздела нет или под имя
подходят несколько: скрипт называет их и выходит с кодом 1.
"""
import argparse
import re
import sys
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
ZAGOLOVOK = re.compile(r"^(#{2,4})\s+(.+?)\s*$")


def norm(s):
    """Имя раздела без номера впереди, регистра, буквы «ё» и лишних пробелов."""
    s = re.sub(r"^\d+[а-я]?\.\s*", "", s.strip().lower().replace("ё", "е"))
    return re.sub(r"\s+", " ", s)


def razdely(tekst):
    """Разделы листа: [{"imya", "uroven", "nachalo", "konec"}], строки кода заголовками не считаются."""
    stroki, najdeno, v_kode = tekst.split("\n"), [], False
    for i, s in enumerate(stroki):
        if s.lstrip().startswith("```"):
            v_kode = not v_kode
            continue
        m = None if v_kode else ZAGOLOVOK.match(s)
        if m:
            najdeno.append({"imya": m.group(2), "uroven": len(m.group(1)), "nachalo": i, "konec": len(stroki)})
    for i, r in enumerate(najdeno):
        for d in najdeno[i + 1:]:
            if d["uroven"] <= r["uroven"]:
                r["konec"] = d["nachalo"]
                break
    return stroki, najdeno


def najti(najdeno, imya):
    """Разделы, подходящие под имя: сначала номер («2.», «3а»), потом точное совпадение, начало имени, часть."""
    iskat = norm(imya)
    nomer = re.fullmatch(r"\s*(\d+[а-я]?)\.?\s*", imya.lower())
    if nomer:
        est = [r for r in najdeno if re.match(re.escape(nomer.group(1)) + r"\.(?!\d)", r["imya"].lower())]
        if est:
            return est
    for prohodit in (lambda x: x == iskat, lambda x: x.startswith(iskat), lambda x: iskat in x):
        est = [r for r in najdeno if prohodit(norm(r["imya"]))]
        if est:
            return est
    return []


def main(argv=None):
    p = argparse.ArgumentParser(description="Оглавление листа или только названные разделы.")
    p.add_argument("list", help="лист скилла, например put/README.md")
    p.add_argument("razdel", nargs="*", help="имя раздела или его часть")
    a = p.parse_args(argv)
    put = Path(a.list)
    if not put.is_file():
        put = KOREN / a.list
    if not put.is_file():
        print("Листа нет: %s" % a.list, file=sys.stderr)
        return 1
    stroki, najdeno = razdely(put.read_text(encoding="utf-8"))
    if not a.razdel:
        for r in najdeno:
            print("%s%s  (%d знаков)" % ("  " * (r["uroven"] - 2), r["imya"],
                                         len("\n".join(stroki[r["nachalo"]:r["konec"]]))))
        return 0
    kod = 0
    for imya in a.razdel:
        est = najti(najdeno, imya)
        if len(est) != 1:
            kod = 1
            print("Раздел «%s»: %s" % (imya, "подходят несколько: " + "; ".join(r["imya"] for r in est) if est
                                       else "такого нет. Есть: " + "; ".join(r["imya"] for r in najdeno)),
                  file=sys.stderr)
            continue
        print("\n".join(stroki[est[0]["nachalo"]:est[0]["konec"]]).rstrip() + "\n")
    return kod


if __name__ == "__main__":
    sys.exit(main())
