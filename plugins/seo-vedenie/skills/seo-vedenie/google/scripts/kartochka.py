#!/usr/bin/env python3
"""Карточки базы знаний: показать, найти, раскрыть источник.

  python3 scripts/kartochka.py T4-06 T5-01          карточка целиком, источники со ссылками
  python3 scripts/kartochka.py --shag 5.4           знания одного шага пути
  python3 scripts/kartochka.py --slovo "цена врач"  найти карточки, где есть все слова
  python3 scripts/kartochka.py --spisok T4          заголовки темы (без темы: все)
  python3 scripts/kartochka.py "01 №24" "закон B1"  запись источника
  --korotko                                         без источников

Файлы базы целиком в разговор не читай: бери нужные карточки отсюда.
Код возврата: 0 найдено, 2 такого нет.
"""
import argparse
import json
import re
import sys
from pathlib import Path

KOREN = Path(__file__).resolve().parents[1]
BAZA = KOREN / "baza-znaniy"
PUT = KOREN.parent / "put" / "put-sayta.json"
ID = r"[A-Za-z0-9_-]{11}"
KARTA = re.compile(r"^### (T\d-\d\d)\. (.+?)\n(.*?)(?=^### |^## |\Z)", re.M | re.S)
MINUTY = re.compile(r"(?<![\w-])(%s)((?: \[\d+:\d\d\],?)+)" % ID)
NAHODEN_BOLSHE = 15


def chitat(imya):
    return (BAZA / imya).read_text(encoding="utf-8")


def karty():
    """{номер: (заголовок, текст)} по всем темам, порядок файлов сохраняется."""
    vse = {}
    for f in sorted(BAZA.glob("t[0-9]-*.md")):
        for m in KARTA.finditer(f.read_text(encoding="utf-8")):
            vse[m[1]] = (m[2].strip(), m[3].strip())
    return vse


def istochniki():
    """{«01 №24», «05 D2», «закон B1», «разбор 07»: строка записи}."""
    est, t = {}, chitat("istochniki.md")
    for a, n, chto in re.findall(r"^- \*\*(\d\d) (№?\w+)\.\*\* (.+)$", t, re.M):
        est["%s %s" % (a, n)] = chto
    for n, chto in re.findall(r"^\| (\d+) \| (\[.+)$", t, re.M):
        est["04 №%s" % n] = chto.strip(" |")
    for n, chto in re.findall(r"^- \*\*(B\d)\.\*?\*? ?(.+)$", t, re.M):
        est["закон %s" % n] = chto.replace("**", "")
    for n, chto in re.findall(r"^\| (\d\d) \| (.+)$", t, re.M):
        est["разбор %s" % n] = chto.strip(" |")
    return est


def video():
    """{ID: (название, кто говорит, дата)}."""
    est = {}
    for l in chitat("video.md").splitlines():
        p = [x.strip() for x in l.strip().strip("|").split(" | ")]
        if len(p) >= 4 and re.fullmatch(ID, p[0]):
            est[p[0]] = (" | ".join(p[1:-3]), p[-3], p[-2])
    return est


def kody(tekst):
    """Коды записей, на которые ссылается текст, по порядку и без повторов."""
    naideno = []
    for m in re.finditer(r"(?<![\d.])(0[1-9]|11) ((?:№\d+(?:[–-]\d+)?(?: \([^()]*\))?(?:, | и )?)+)", tekst):
        naideno += [(m.start(), "%s №%s" % (m[1], a)) for a in re.findall(r"№(\d+)", m[2])]
    for m in re.finditer(r"(?<![\d.])05 ([A-F]\d+)((?:, [A-F]\d+)*)", tekst):
        naideno += [(m.start(), "05 " + a) for a in [m[1]] + re.findall(r"[A-F]\d+", m[2])]
    naideno += [(m.start(), "закон " + m[1]) for m in re.finditer(r"закон\w* (B\d)", tekst)]
    naideno += [(m.start(), "разбор " + m[1]) for m in re.finditer(r"разбор\w* видео (\d\d)", tekst)]
    return list(dict.fromkeys(k for _, k in sorted(naideno)))


def ssylki(tekst):
    """[(ID, [«м:сс», …])] в порядке появления."""
    est = {}
    for m in MINUTY.finditer(tekst):
        est.setdefault(m[1], []).extend(x for x in re.findall(r"\d+:\d\d", m[2]) if x not in est.get(m[1], ()))
    return list(est.items())


def adres(vid, minuta):
    m, s = minuta.split(":")
    return "https://youtu.be/%s?t=%d" % (vid, int(m) * 60 + int(s))


def raskryt(tekst):
    """Строки источников карточки с полными адресами."""
    est, rol, stroki = istochniki(), video(), []
    for k in kody(tekst):
        stroki.append("- %s: %s" % (k, est.get(k, "НЕТ ТАКОЙ ЗАПИСИ")))
    for vid, minuty in ssylki(tekst):
        imya, kto, data = rol.get(vid, ("НЕТ ТАКОГО ВИДЕО", "", ""))
        stroki.append("- «%s», %s, %s: %s" % (imya, kto, data, " ".join(adres(vid, x) for x in minuty)))
    return stroki


def nomer(s):
    """«т4-6» -> «T4-06»; None, если это не номер карточки."""
    m = re.fullmatch(r"[TТтt](\d)-(\d{1,2})", s.strip())
    return "T%s-%02d" % (m[1], int(m[2])) if m else None


def kod_zapisi(s):
    """«01 24», «01 №24», «05 d2», «закон B1», «B1» -> ключ istochniki()."""
    s = " ".join(s.replace("№", " ").split())
    m = re.fullmatch(r"(?:закон )?[BВbв](\d)", s, re.I)
    if m:
        return "закон B" + m[1]
    m = re.fullmatch(r"разбор(?: видео)? (\d\d)", s, re.I)
    if m:
        return "разбор " + m[1]
    m = re.fullmatch(r"(\d\d) ([A-Fa-f]?)(\d+)", s)
    return "%s %s%s" % (m[1], m[2].upper() or "№", m[3]) if m else None


def osnova(slovo):
    """Начало слова без окончания: «цены» и «цена» дают «цен»."""
    s = slovo.lower().replace("ё", "е")
    return re.sub(r"[аеиоуыэюяйь]{1,2}$", "", s) if len(s) > 3 else s


def nayti(slova, vse):
    """Номера карточек, где есть все слова; сначала те, где слова в заголовке."""
    nado = [osnova(x) for x in re.findall(r"[\w-]+", slova)]
    itog = []
    for k, (zag, telo) in vse.items():
        z, t = (" " + x.lower().replace("ё", "е") for x in (zag, telo.split("\n- Откуда:")[0]))
        v_zag = sum(bool(re.search(r"(?<!\w)" + re.escape(o), z)) for o in nado)
        if nado and all(re.search(r"(?<!\w)" + re.escape(o), z + t) for o in nado):
            itog.append((-v_zag, prioritet(telo), k))
    return [k for _, _, k in sorted(itog)]


def prioritet(telo):
    m = re.search(r"Приоритет (\d)", telo)
    return int(m[1]) if m else 9


def znaniya(shag):
    for e in json.loads(PUT.read_text(encoding="utf-8"))["etapy"]:
        for s in e["shagi"]:
            if s["kod"] == shag:
                return s["imya"], s.get("znaniya") or []
    return None, []


def pechat(k, vse, korotko, vyvod):
    zag, telo = vse[k]
    if korotko:
        telo = telo.split("\n- Откуда:")[0]
    vyvod("### %s. %s\n\n%s" % (k, zag, telo))
    if not korotko:
        stroki = raskryt(telo)
        if stroki:
            vyvod("\nИсточники:\n" + "\n".join(stroki))
    vyvod("")


def main(argv=None, vyvod=print):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("chto", nargs="*", help="номера карточек или коды источников")
    p.add_argument("--shag", help="номер шага пути, например 5.4")
    p.add_argument("--slovo", help="слова через пробел, карточка должна содержать все")
    p.add_argument("--spisok", nargs="?", const="", metavar="T4", help="заголовки темы")
    p.add_argument("--korotko", action="store_true", help="без источников")
    a = p.parse_args(argv)
    vse, kod = karty(), 0
    if a.spisok is not None:
        tema = a.spisok.upper().replace("Т", "T")
        stroki = ["%s  приоритет %d  %s" % (k, prioritet(t), z) for k, (z, t) in vse.items() if k.startswith(tema)]
        if not stroki:
            vyvod("Нет такой темы: %s. Есть T1…T6." % a.spisok)
            return 2
        vyvod("\n".join(stroki))
    nuzhny = []
    if a.shag:
        imya, nuzhny = znaniya(a.shag)
        if not imya:
            vyvod("Нет шага %s: список шагов в ../put/shagi.md" % a.shag)
            return 2
        vyvod("Шаг %s «%s», карточек %d\n" % (a.shag, imya, len(nuzhny)))
    if a.slovo:
        est = nayti(a.slovo, vse)
        if not est:
            vyvod("Ничего не нашлось: попробуй одно слово вместо нескольких")
            kod = 2
        for k in est[:NAHODEN_BOLSHE]:
            vyvod("%s  приоритет %d  %s" % (k, prioritet(vse[k][1]), vse[k][0]))
        if len(est) > NAHODEN_BOLSHE:
            vyvod("и ещё %d: уточни слова" % (len(est) - NAHODEN_BOLSHE))
    zapisi = None
    for x in list(nuzhny) + a.chto:
        k = nomer(x)
        if k in vse:
            pechat(k, vse, a.korotko, vyvod)
            continue
        zapisi = zapisi or istochniki()
        z = kod_zapisi(x)
        if z in zapisi:
            vyvod("%s: %s\n" % (z, zapisi[z]))
        else:
            vyvod("Нет в базе: %s\n" % x)
            kod = 2
    if not (a.chto or a.shag or a.slovo or a.spisok is not None):
        p.error("что показать: номер карточки, --shag, --slovo или --spisok")
    return kod


if __name__ == "__main__":
    sys.exit(main())
