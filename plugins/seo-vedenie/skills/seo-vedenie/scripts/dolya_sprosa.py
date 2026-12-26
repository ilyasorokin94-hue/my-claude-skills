#!/usr/bin/env python3
"""Какую долю спроса города собирает сайт: по карте запросов, без сети.

Читает карту клиники seo/karta-zaprosov.md (бланк: shablony/karta-zaprosov.md):
спрос берёт из таблицы «Группа → адрес», места из «Выдача по группе». Считает
отдельно Яндекс и Google: сколько тем стоит на местах 1–3, 4–10, 11–20 и
дальше и какую часть спроса эти темы собирают.

Правила (лист put/mesta-i-vid.md):
- в счёт идут все группы карты, кроме решения «не берём»; «позже» и «нужна»
  остаются: это спрос, которого сайт пока не получает;
- место «нет» значит «искали и не нашли»; пустая клетка, «не смотрели» и «-»
  значат «не снято». Не снятое в долю не входит и печатается отдельно;
- клиенту доля годится, когда снято не меньше 80 % спроса, а замеры сделаны в
  пределах двух недель;
- с прошлым замером сравниваются только общие группы, и вес у них один и тот
  же, сегодняшний: иначе доля поедет от нового списка, а не от мест;
- спрос взят из Яндекса. Для Google это тот же вес, а не спрос в Google.

Примеры:
  python3 scripts/dolya_sprosa.py БАЗА/seo/karta-zaprosov.md
  python3 scripts/dolya_sprosa.py БАЗА/seo/karta-zaprosov.md --sohranit БАЗА/seo/dannye/2026-12/mesta.tsv
  python3 scripts/dolya_sprosa.py БАЗА/seo/karta-zaprosov.md --sravnit БАЗА/seo/dannye/2026-09/mesta.tsv

Код возврата: 0 доля посчитана, 3 посчитана, но клиенту её показывать рано
(причина в выводе), 2 карту не прочитать.
"""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import tablicy  # noqa: E402

POISKOVIKI = (("yandex", "Яндекс"), ("google", "Google"))
KORZINY = (("1-3", "места 1–3"), ("4-10", "места 4–10"), ("11-20", "места 11–20"),
           ("dalshe", "дальше или не нашли"))
MIN_SNYATO = 0.8       # меньше: доля говорит о том, что успели снять, а не о сайте
RAZBROS_DNEY = 14      # замеры дальше друг от друга не складываем в одну долю
STARYY_ZAMER = 45      # дней: дальше место успело поменяться
U_GRANICY = 3          # сдвиг меньше трёх мест у десятки бывает сам по себе
NET = "нет"
STOLBCY = ("gruppa", "spros", "reshenie", "data", "yandex", "google", "adres")

_CHISLO_SPROSA = re.compile(r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?!\d)|\d+")
_MESTO = re.compile(r"\d+(?:[.,]\d+)?")
_NE_NASHLI = re.compile(r"^(?:нет\b|не\s+наш|не\s+найд|вне\b|ниже|дальше|глубже|>|больше)|\d\s*\+$", re.I)
_NE_SNYATO = re.compile(r"^(?:|[-–\u2014?]+|не\s+(?:смотр|снят|снима|провер).*)$", re.I)


class OshibkaKarty(Exception):
    """Карту прочитать нельзя: нет таблицы, столбца или ни одного спроса."""


def norm(tekst):
    return re.sub(r"\s+", " ", (tekst or "").replace("ё", "е").replace("Ё", "Е")).strip().lower()


def tablica(tekst, zagolovok):
    """Первая таблица под заголовком «## …» -> список словарей по шапке."""
    stroki = tekst.splitlines()
    nachalo = None
    for i, s in enumerate(stroki):
        if s.startswith("## ") and norm(s[3:]).startswith(norm(zagolovok)):
            nachalo = i + 1
            break
    if nachalo is None:
        return None
    shapka, ryady = None, []
    for s in stroki[nachalo:]:
        if s.startswith("## "):
            break
        if not s.strip().startswith("|"):
            if shapka and ryady:
                break
            continue
        yach = [c.strip() for c in s.strip().strip("|").split("|")]
        if shapka is None:
            shapka = [norm(c) for c in yach]
            continue
        if all(re.fullmatch(r":?-{2,}:?", c) for c in yach if c):
            if any(yach):
                continue
        ryady.append({shapka[i]: (yach[i] if i < len(yach) else "") for i in range(len(shapka))})
    return ryady if shapka else None


def pole(ryad, nachalo):
    """Значение столбца, чьё имя начинается с нужных слов."""
    for k, v in ryad.items():
        if k.startswith(norm(nachalo)):
            return v
    return None


def spros_iz(kletka):
    """«1 200, растёт» -> 1200; пусто или заготовка в скобках -> None."""
    t = (kletka or "").strip()
    if not t or t.startswith("["):
        return None
    m = _CHISLO_SPROSA.search(t)
    return int(re.sub(r"\D", "", m.group(0))) if m else None


def mesto_iz(chast):
    """«7», «7,4», «нет», «> 50», пусто -> число, NET или None (не снято)."""
    t = (chast or "").strip()
    if t.startswith("[") or _NE_SNYATO.match(t):
        return None
    if _NE_NASHLI.search(t):
        return NET
    m = _MESTO.search(t)
    if not m:
        return None
    return float(m.group(0).replace(",", "."))


def prochitat_kartu(tekst):
    """Карта -> (группы, замечания). Группа: imya, spros, reshenie, adres, data, yandex, google."""
    karta = tablica(tekst, "Группа → адрес")
    if karta is None:
        raise OshibkaKarty("в файле нет таблицы «Группа → адрес»" + (
            ". Похоже на карту старого образца: как перенести её в бланк, написано в put/spros-i-karta.md, "
            "раздел «Карта старого образца»" if re.search(r"^\|\s*Группа\s*\|", tekst, re.M) else ""))
    if karta and pole(karta[0], "Спрос") is None:
        raise OshibkaKarty("в таблице «Группа → адрес» нет столбца «Спрос в регионе, ход»")
    gruppy, zamech, uzhe = [], [], {}
    for r in karta:
        imya = (pole(r, "Группа") or "").strip()
        if not imya or imya.startswith("["):
            continue
        klyuch = norm(imya)
        if klyuch in uzhe:
            zamech.append("группа «%s» стоит в карте дважды: взята первая строка" % imya)
            continue
        g = {"imya": imya, "spros": spros_iz(pole(r, "Спрос")), "reshenie": (pole(r, "Решение") or "").strip(),
             "adres": (pole(r, "Адрес") or "").strip(), "data": "", "yandex": None, "google": None}
        uzhe[klyuch] = g
        gruppy.append(g)
    if not gruppy:
        raise OshibkaKarty("в таблице «Группа → адрес» нет ни одной группы")
    for r in tablica(tekst, "Выдача по группе") or []:
        imya = (pole(r, "Группа") or "").strip()
        if not imya or imya.startswith("["):
            continue
        g = uzhe.get(norm(imya))
        if g is None:
            zamech.append("группа «%s» есть в выдаче, но её нет в таблице «Группа → адрес»" % imya)
            continue
        data = tablicy.DATA_ISO.search(pole(r, "Дата") or "")
        kletka = (pole(r, "Место") or "").strip()
        chasti = kletka.split("/")
        if len(chasti) != 2:
            if not _NE_SNYATO.match(kletka) and not kletka.startswith("["):
                zamech.append("«%s»: место «%s» не понято, нужно два значения через «/»: Яндекс / Google"
                              % (imya, kletka))
            continue
        ya, go = mesto_iz(chasti[0]), mesto_iz(chasti[1])
        if ya is None and go is None:
            continue
        if not data:
            zamech.append("«%s»: место без даты, в счёт не взято" % imya)
            continue
        novaya = data.group(0)
        if g["data"] and g["data"] >= novaya:
            continue  # строк с датами несколько: действует последняя
        g.update(data=novaya, yandex=ya, google=go)
    return gruppy, zamech


def korzina(mesto):
    if mesto == NET:
        return "dalshe"
    # Средняя позиция кабинета дробная: 3,4 это «в среднем третье место».
    m = round(mesto)
    return "1-3" if m <= 3 else "4-10" if m <= 10 else "11-20" if m <= 20 else "dalshe"


def na_pervoy(mesto):
    return mesto is not None and mesto != NET and round(mesto) <= 10


def v_schet(gruppy):
    """Группы, которые входят в спрос: без «не берём» и без пустого спроса."""
    return [g for g in gruppy if not norm(g["reshenie"]).startswith("не бер") and g["spros"]]


def poschitat(gruppy, segodnya):
    """Доли по обоим поисковикам и причины, по которым клиенту показывать рано."""
    schet = v_schet(gruppy)
    vsego = sum(g["spros"] for g in schet)
    if not vsego:
        raise OshibkaKarty("ни у одной группы не записан спрос: доле не от чего считаться")
    itog = {"grupp": len(schet), "spros": vsego, "rano": [], "poiskoviki": {},
            "bez_sprosa": [g["imya"] for g in gruppy
                           if g["spros"] is None and not norm(g["reshenie"]).startswith("не бер")]}
    for kod, imya in POISKOVIKI:
        snyato = [g for g in schet if g[kod] is not None]
        spros_snyato = sum(g["spros"] for g in snyato)
        r = {"imya": imya, "snyato_grupp": len(snyato), "snyato_dolya": spros_snyato / vsego,
             "ne_snyato": [g["imya"] for g in schet if g[kod] is None], "korziny": {}}
        for k, _ in KORZINY:
            vnutri = [g for g in snyato if korzina(g[kod]) == k]
            r["korziny"][k] = {"grupp": len(vnutri),
                               "dolya": sum(g["spros"] for g in vnutri) / spros_snyato if spros_snyato else None}
        v10 = [g for g in snyato if na_pervoy(g[kod])]
        r["pervaya_grupp"] = len(v10)
        r["pervaya_dolya"] = sum(g["spros"] for g in v10) / spros_snyato if spros_snyato else None
        itog["poiskoviki"][kod] = r
        if snyato and r["snyato_dolya"] < MIN_SNYATO:
            itog["rano"].append("%s: места сняты только у %s спроса, нужно от %s"
                                % (imya, proc(r["snyato_dolya"]), proc(MIN_SNYATO)))
        elif not snyato:
            itog["rano"].append("%s: ни одного места не снято" % imya)
    oba = [g for g in schet if g["yandex"] is not None and g["google"] is not None]
    spros_oba = sum(g["spros"] for g in oba)
    v_oboih = [g for g in oba if na_pervoy(g["yandex"]) and na_pervoy(g["google"])]
    itog["v_oboih"] = {"grupp": len(v_oboih),
                       "dolya": sum(g["spros"] for g in v_oboih) / spros_oba if spros_oba else None}
    daty = sorted(date.fromisoformat(g["data"]) for g in schet if g["data"])
    if daty:
        itog["daty"] = [daty[0].isoformat(), daty[-1].isoformat()]
        if (daty[-1] - daty[0]).days > RAZBROS_DNEY:
            itog["rano"].append("места сняты в разное время, с %s по %s: переснимите в пределах двух недель"
                                % tuple(itog["daty"]))
        if (segodnya - daty[-1]).days > STARYY_ZAMER:
            itog["rano"].append("последний замер старый: %s" % itog["daty"][1])
    return itog


def prochitat_zamer(put):
    zag, ryady = tablicy.prochitat(put)
    if not {"gruppa", "yandex", "google"} <= set(zag):
        raise OshibkaKarty("%s: это не замер мест, нужны столбцы %s" % (put, ", ".join(STOLBCY)))
    return {norm(r["gruppa"]): {"yandex": mesto_iz(r["yandex"]), "google": mesto_iz(r["google"]),
                                "data": r.get("data", "")} for r in ryady if r.get("gruppa")}


def sravnit(gruppy, bylo):
    """Те же группы тогда и сейчас, вес сегодняшний."""
    itog = {}
    for kod, imya in POISKOVIKI:
        para = []
        for g in v_schet(gruppy):
            b = bylo.get(norm(g["imya"]))
            if b and b[kod] is not None and g[kod] is not None:
                para.append((g, b[kod]))
        ves = sum(g["spros"] for g, _ in para)
        r = {"imya": imya, "obshchih": len(para), "bylo": None, "stalo": None, "voshli": [], "vyshli": []}
        if ves:
            r["bylo"] = sum(g["spros"] for g, b in para if na_pervoy(b)) / ves
            r["stalo"] = sum(g["spros"] for g, _ in para if na_pervoy(g[kod])) / ves
        for g, b in para:
            do, posle = na_pervoy(b), na_pervoy(g[kod])
            if do == posle:
                continue
            u_granicy = NET not in (b, g[kod]) and abs(g[kod] - b) < U_GRANICY
            (r["voshli"] if posle else r["vyshli"]).append(
                {"gruppa": g["imya"], "bylo": b, "stalo": g[kod], "u_granicy": u_granicy})
        itog[kod] = r
    return itog


def proc(d):
    return "нет данных" if d is None else "%d %%" % round(d * 100)


def slovo(n, odna, dve, pyat):
    if 11 <= n % 100 <= 14:
        return pyat
    return odna if n % 10 == 1 else dve if n % 10 in (2, 3, 4) else pyat


def mesto_slovom(m):
    return "" if m is None else NET if m == NET else ("%g" % m).replace(".", ",")


def fraza(itog, sravnenie=None):
    """Одна-две фразы для отчёта клинике."""
    chasti = []
    for kod, imya in POISKOVIKI:
        r = itog["poiskoviki"][kod]
        if r["pervaya_dolya"] is None:
            continue
        chasti.append("в %s по %d (%s спроса)" % ("Яндексе" if kod == "yandex" else imya, r["pervaya_grupp"],
                                                  proc(r["pervaya_dolya"])))
    if not chasti:
        return ""
    n = itog["grupp"]
    t = "Из %d %s, которые ищут в вашем городе, сайт стоит на первой странице: %s." % (
        n, slovo(n, "темы", "тем", "тем"), ", ".join(chasti))
    for kod, _ in POISKOVIKI:
        s = (sravnenie or {}).get(kod)
        if s and s["bylo"] is not None:
            t += " %s по тем же темам: было %s, стало %s." % (s["imya"], proc(s["bylo"]), proc(s["stalo"]))
    return t


def pechat(itog, zamech, sravnenie):
    n = itog["grupp"]
    spros = "{:,}".format(itog["spros"]).replace(",", " ")
    print("В счёте %d %s, спрос %s в месяц (решение «не берём» не считаем)."
          % (n, slovo(n, "тема", "темы", "тем"), spros))
    if itog.get("daty"):
        print("Места сняты: %s." % (itog["daty"][0] if itog["daty"][0] == itog["daty"][1]
                                    else "%s … %s" % tuple(itog["daty"])))
    print()
    print("| Где стоит сайт | Яндекс: тем | доля спроса | Google: тем | доля спроса |")
    print("|---|---|---|---|---|")
    ya, go = (itog["poiskoviki"][k] for k, _ in POISKOVIKI)
    for k, imya in KORZINY:
        print("| %s | %d | %s | %d | %s |" % (imya, ya["korziny"][k]["grupp"], proc(ya["korziny"][k]["dolya"]),
                                              go["korziny"][k]["grupp"], proc(go["korziny"][k]["dolya"])))
    print("| **первая страница** | %d | **%s** | %d | **%s** |"
          % (ya["pervaya_grupp"], proc(ya["pervaya_dolya"]), go["pervaya_grupp"], proc(go["pervaya_dolya"])))
    print("| не снято | %d | %s всего спроса | %d | %s всего спроса |"
          % (len(ya["ne_snyato"]), proc(1 - ya["snyato_dolya"]), len(go["ne_snyato"]), proc(1 - go["snyato_dolya"])))
    print()
    print("На первой странице сразу в обоих: %d, %s спроса." % (itog["v_oboih"]["grupp"], proc(itog["v_oboih"]["dolya"])))
    if sravnenie:
        print("\nС прошлым замером, только общие темы:")
        for kod, imya in POISKOVIKI:
            s = sravnenie[kod]
            if s["bylo"] is None:
                print("- %s: общих снятых тем нет." % imya)
                continue
            print("- %s: %s → %s, общих тем %d." % (imya, proc(s["bylo"]), proc(s["stalo"]), s["obshchih"]))
            for spisok, chto in ((s["voshli"], "вошли"), (s["vyshli"], "вышли")):
                if spisok:
                    print("  %s: %s." % (chto, "; ".join(
                        "%s (%s → %s%s)" % (x["gruppa"], mesto_slovom(x["bylo"]), mesto_slovom(x["stalo"]),
                                            ", у границы, может вернуться" if x["u_granicy"] else "")
                        for x in spisok)))
    for kod, imya in POISKOVIKI:
        ne = itog["poiskoviki"][kod]["ne_snyato"]
        if ne and len(ne) < n:
            print("\nНе снято в %s: %s." % ("Яндексе" if kod == "yandex" else imya, ", ".join(ne)))
    if itog["bez_sprosa"]:
        print("\nСпрос не записан, в счёт не вошли: %s." % ", ".join(itog["bez_sprosa"]))
    for z in zamech:
        print("\nЗамечание: %s." % z)
    if itog["rano"]:
        print("\nКлинике показывать рано: %s." % "; ".join(itog["rano"]))
    else:
        print("\nДля отчёта клинике: %s" % fraza(itog, sravnenie))
    print("\nДля seo/snimki.csv (grupp_v_schete;ya_grupp_v_10;g_grupp_v_10;ya_dolya_10;g_dolya_10): %s" % ";".join(
        [str(n), str(ya["pervaya_grupp"]) if ya["snyato_grupp"] else "",
         str(go["pervaya_grupp"]) if go["snyato_grupp"] else "",
         "" if ya["pervaya_dolya"] is None else str(round(ya["pervaya_dolya"] * 100)),
         "" if go["pervaya_dolya"] is None else str(round(go["pervaya_dolya"] * 100))]))


def sohranit(gruppy, put):
    """Замер отдельным файлом. Чужой замер не затирает."""
    stroki = ["\t".join(STOLBCY)]
    for g in gruppy:
        stroki.append("\t".join(str(x).replace("\t", " ") for x in (
            g["imya"], "" if g["spros"] is None else g["spros"], g["reshenie"], g["data"],
            mesto_slovom(g["yandex"]), mesto_slovom(g["google"]), g["adres"])))
    tekst = "\n".join(stroki) + "\n"
    put = Path(put)
    if put.exists() and put.read_text(encoding="utf-8") != tekst:
        raise OshibkaKarty("файл %s уже есть и отличается: назовите новый замер иначе" % put)
    put.parent.mkdir(parents=True, exist_ok=True)
    put.write_text(tekst, encoding="utf-8")


def main(argv=None):
    p = argparse.ArgumentParser(description="Доля спроса по карте запросов: Яндекс и Google отдельно")
    p.add_argument("karta", help="карта клиники, seo/karta-zaprosov.md")
    p.add_argument("--sohranit", metavar="ФАЙЛ", help="записать этот замер, например seo/dannye/ГГГГ-ММ/mesta.tsv")
    p.add_argument("--sravnit", metavar="ФАЙЛ", help="прошлый замер, записанный ключом --sohranit")
    p.add_argument("--segodnya", metavar="ГГГГ-ММ-ДД", help="дата отсчёта, по умолчанию сегодня")
    p.add_argument("--json", action="store_true", help="то же в JSON")
    a = p.parse_args(argv)
    try:
        segodnya = date.fromisoformat(a.segodnya) if a.segodnya else date.today()
        gruppy, zamech = prochitat_kartu(Path(a.karta).read_text(encoding="utf-8-sig"))
        itog = poschitat(gruppy, segodnya)
        sravnenie = sravnit(gruppy, prochitat_zamer(a.sravnit)) if a.sravnit else None
        if a.sohranit:
            sohranit(gruppy, a.sohranit)
    except (OshibkaKarty, OSError, ValueError) as e:
        print("Не посчитано: %s." % e, file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({"itog": itog, "sravnenie": sravnenie, "zamechaniya": zamech,
                          "fraza": "" if itog["rano"] else fraza(itog, sravnenie)}, ensure_ascii=False, indent=1))
    else:
        pechat(itog, zamech, sravnenie)
    return 3 if itog["rano"] else 0


if __name__ == "__main__":
    sys.exit(main())
