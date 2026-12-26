#!/usr/bin/env python3
"""Сроки замеров по журналу правок клиники.

Читает seo/zhurnal-pravok.md (формат: shablony/zhurnal-pravok.md) и
показывает: у каких правок пора снять D+14 / D+28 / D+56 / D+90, какие ждут
выкладки, какие ждут робота, где в поле D+N стоит план, а не снятый замер,
и с какой даты страница пакета открыта для новых правок.

Правила (компас 2, «Замеры правок»; расчёт дат в lib/zamer.py):
- отсчёт замера только от даты «Робот увидел», по каждому поисковику правки
  отдельно. Выкладка, IndexNow 202 и «заявка обработана» отсчёт не начинают;
- без даты робота статус «ждём робота»: замеры не назначаются, страница
  закрыта до 42 дней от выкладки; через 14 дней (новая страница: 7) это
  задача звену 2;
- какие D+N нужны, решает поле «Тип и срок»: по умолчанию D+14, D+28, D+56,
  у ссылок и перелинковки ещё D+90, у статьи D+28, D+90 и D+180;
- поле D+N считается снятым замером, только если в нём результат. Одна дата
  или слово «план» в начале поля значит план, а не замер;
- страница пакета открыта через 28 дней от «робот увидел» и не позже 42 дней
  от выкладки.

Старые журналы (1.x) читаются: сроки берутся по умолчанию, «Запрос и цифра
«до»» считается полем «Цифра «до»». Чего не хватает открытой правке, чтобы её
видели остальные скрипты (один адрес страницы в заголовке, «Пакет», «Цифра
«до»»), говорит storozh.py. Поля пакета (гипотеза, контрольные страницы,
условие отката, тип и срок) можно писать один раз в карточке «### ПК-N · …»:
правки пакета берут их оттуда.

Примеры:
  python sroki_zamerov.py путь/к/базе/seo/zhurnal-pravok.md
  python sroki_zamerov.py zhurnal-pravok.md --segodnya 2026-12-15
  python sroki_zamerov.py zhurnal-pravok.md --json > sroki.json
"""
import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import zamer  # noqa: E402

POISKOVIKI = ("Яндекс", "Google")
DATA = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
DATA_RU = re.compile(r"\b\d{1,2}\.\d{1,2}(?:\.\d{2,4})?\b")
ZAGOLOVOK = re.compile(r"^###\s+(П-\d+)\s*·\s*(.*)$")
ZAGOLOVOK_PAKETA = re.compile(r"^###\s+(ПК-\d+)\s*(?:·\s*(.*))?$")
POLE = re.compile(r"^([^:\n]{1,40}):\s*(.*)$")
NOMER_PAKETA = re.compile(r"^\s*(ПК-\d+)")  # «вне ПК-1», «нет» пакетом не считаются
STARYE_POLYA = {"Запрос и цифра «до»": "Цифра «до»"}  # имя поля в журналах 1.x -> нынешнее
ZAMERY = (14, 28, 56, 90, 180)
# Поля, которые правка берёт из карточки пакета, если у неё своих нет.
NASLEDUEMYE = ("Гипотеза пакета", "Страницы пакета", "Контрольные страницы", "Контрольные URL",
               "Условие отката", "Тип и срок") + tuple("D+%d" % d for d in ZAMERY)
ZAKRYTA = re.compile(r"^(закрыта|отменена|снята|не вносится)", re.I)
BEZ_ZAMERA = re.compile(r"замера не было|без замера|изменение не по тз", re.I)
VYLOZHENA = re.compile(r"выложен|внесен|сделан", re.I)
V_TZ = re.compile(r"в тз", re.I)
# Оговорки в поле «Робот увидел»: такая дата отсчёт не начинает.
OGOVORKA = re.compile(r"частично|не\s+проиндекс|не\s+в\s+индекс|не\s+увидел|не\s+видел|"
                      r"до\s+выкладки|не\s+совпа|стар\w+\s+(?:заголов|верси|title)|\?", re.I)
RAZDEL_ROBOTA = re.compile(r"\s*;\s*|\s*,\s*(?=(?:яндекс|yandex|google|гугл)\b|\d{4}-\d{2}-\d{2})", re.I)
NACHALO_ROBOTA = re.compile(r"^(?:(?:яндекс|yandex|google|гугл)\s*:?\s*)?(\d{4}-\d{2}-\d{2})", re.I)
FAYL = re.compile(r"[\w./\\-]+\.(?:json|tsv|csv|md|txt|xlsx)\b|dannye/|zamery/", re.I)
SLOVA_PLANA = re.compile(r"^\s*(?:план|срок|снять|ожида|жд[её]м|не раньше)", re.I)
NOVAYA_STRANICA = re.compile(r"нов\w*\s+страниц", re.I)
ADRES = re.compile(r"https?://[^\s,;()]+|(?<![\w.])/[^\s,;()«»]*")
DOMEN_S_PUTEM = re.compile(r"^(?:[\w-]+\.)+[a-zа-яё]{2,}/\S*$", re.I)  # «example.ru/a/» без https://


def data_iz(tekst):
    m = DATA.search(tekst or "")
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def vse_daty(tekst):
    daty = []
    for m in DATA.finditer(tekst or ""):
        try:
            daty.append(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
        except ValueError:
            pass
    return daty


def poiskoviki_v(tekst):
    """Какие поисковики названы в тексте (в порядке POISKOVIKI)."""
    t = (tekst or "").lower()
    est = []
    if re.search(r"яндекс|yandex", t):
        est.append("Яндекс")
    if re.search(r"google|гугл", t):
        est.append("Google")
    if not est and re.search(r"\bоба\b|обоих", t):
        est = list(POISKOVIKI)
    return est


def razobrat_vse(tekst):
    """Текст журнала -> (правки, карточки пакетов). Блоки в рамке ``` не считаются."""
    pravki, pakety, tekushchiy, v_kode = [], {}, None, False
    for stroka in tekst.splitlines():
        if stroka.strip().startswith("```"):
            v_kode = not v_kode
            continue
        if v_kode:
            continue
        m = ZAGOLOVOK.match(stroka)
        if m:
            tekushchiy = {"nomer": m.group(1), "nazvanie": m.group(2).strip(), "polya": {}}
            pravki.append(tekushchiy)
            continue
        m = ZAGOLOVOK_PAKETA.match(stroka)
        if m:
            tekushchiy = {"nomer": m.group(1), "nazvanie": (m.group(2) or "").strip(), "polya": {}}
            pakety[m.group(1)] = tekushchiy
            continue
        if stroka.startswith("#"):
            tekushchiy = None
            continue
        if tekushchiy is not None:
            m = POLE.match(stroka)
            if m:
                tekushchiy["polya"][m.group(1).strip()] = m.group(2).strip()
    for p in pravki:
        for staroe, novoe in STARYE_POLYA.items():
            if p["polya"].get(staroe) and not p["polya"].get(novoe):
                p["polya"][novoe] = p["polya"][staroe]
        m = NOMER_PAKETA.match(p["polya"].get("Пакет", ""))
        p["paket"] = m.group(1) if m else None
        p["karta"] = pakety.get(p["paket"], {}).get("polya", {}) if p["paket"] else {}
    return pravki, pakety


def razobrat(tekst):
    """Текст журнала -> список правок (словари с полями и полями карточки пакета)."""
    return razobrat_vse(tekst)[0]


def pole(pravka, imya):
    """Поле правки; если пусто и поле пакетное, то из карточки пакета."""
    znach = pravka["polya"].get(imya, "").strip()
    if not znach and imya in NASLEDUEMYE:
        znach = pravka.get("karta", {}).get(imya, "").strip()
    return znach


def roboty_iz(tekst, poiskoviki, vylozheno, segodnya=None):
    """Поле «Робот увидел» -> ({поисковик: дата или None}, [непринятые куски]).

    Дата принимается, только если кусок начинается с неё (или с поисковика и
    даты) и в нём нет оговорки («частично», «не проиндексирована», «до
    выкладки»…). Дата без поисковика относится ко всем поисковикам правки.
    """
    roboty = {p: None for p in poiskoviki}
    otkloneno = []
    for kusok in RAZDEL_ROBOTA.split(tekst or ""):
        kusok = kusok.strip()
        if not kusok:
            continue
        m = NACHALO_ROBOTA.match(kusok)
        if not m:
            if DATA.search(kusok):
                otkloneno.append(kusok)
            continue
        if OGOVORKA.search(kusok):
            otkloneno.append(kusok)
            continue
        d = data_iz(m.group(1))
        if d is None:
            otkloneno.append(kusok)
            continue
        if vylozheno and d < vylozheno:
            otkloneno.append(kusok + " (раньше выкладки)")
            continue
        if segodnya and d > segodnya:
            otkloneno.append(kusok + " (дата в будущем)")
            continue
        kto = poiskoviki_v(kusok) or list(poiskoviki)
        for p in kto:
            if p in roboty and (roboty[p] is None or d < roboty[p]):
                roboty[p] = d
    return roboty, otkloneno


def otmetka_polya(tekst, segodnya):
    """Поле D+N -> None (пусто), «план» или «снят» и признаки результата."""
    tekst = (tekst or "").strip()
    if not tekst:
        return None
    rez = {"vid": "снят", "fayl": bool(FAYL.search(tekst)), "poiskoviki": poiskoviki_v(tekst), "tekst": tekst}
    daty = vse_daty(tekst)
    bez_dat = DATA_RU.sub(" ", DATA.sub(" ", tekst))
    rez["cifry"] = bool(re.search(r"\d", bez_dat))
    ostatok = re.sub(r"[\W_]+", "", re.sub(r"план\w*|срок|МСК", "", bez_dat, flags=re.I))
    if SLOVA_PLANA.match(tekst) or (daty and min(daty) > segodnya) or not ostatok:
        rez["vid"] = "план"
    return rez


def adresa_iz(tekst):
    """Адреса страниц в тексте поля, по порядку: пути от «/» и полные адреса."""
    return [a.rstrip(".") for a in ADRES.findall(tekst or "")]


def chislo_adresov(tekst):
    """Сколько адресов перечислено в поле (None, если адресов нет)."""
    return len(set(adresa_iz(tekst))) or None


def adresa_zagolovka(nazvanie):
    """Адреса страниц в заголовке правки (до первого «·»), без повторов.

    «sitemap.xml», «весь сайт», «example.ru и drugoy.example», «/uslugi/*» не адрес
    страницы: скриптам такую правку искать негде, и подставлять главную нельзя.
    """
    nachalo = nazvanie.split("·")[0].strip()
    if DOMEN_S_PUTEM.match(nachalo):
        return ["https://" + nachalo]
    return [a for a in dict.fromkeys(adresa_iz(nachalo)) if "*" not in a]


def adres_zagolovka(nazvanie):
    """Единственный адрес страницы в заголовке правки или "", если его нет или их несколько."""
    adresa = adresa_zagolovka(nazvanie)
    return adresa[0] if len(adresa) == 1 else ""


def sostoyanie(pravka, segodnya):
    """Правка -> словарь: статус, выкладка, робот по поисковикам, замеры, дата открытия."""
    p = pravka["polya"]
    status = p.get("Статус", "")
    itog = p.get("Итог", "")
    tekst_vyl = p.get("Выложено", "").strip()
    daty_vyl = vse_daty(tekst_vyl)
    vylozheno = max(daty_vyl) if daty_vyl else None
    tip_tekst = pole(pravka, "Тип и срок")
    dni, tip = zamer.sroki_po_tipu(tip_tekst)
    poiskoviki = poiskoviki_v(p.get("Группа и поиск", "")) or list(POISKOVIKI)
    s = {
        "nomer": pravka["nomer"],
        "nazvanie": pravka["nazvanie"],
        "stranica": pravka["nazvanie"].split("·")[0].strip(),  # как написано, для вывода
        "adresa": adresa_zagolovka(pravka["nazvanie"]),
        "adres": adres_zagolovka(pravka["nazvanie"]),  # по нему правку находят скрипты
        "status": status,
        "paket": pravka.get("paket"),
        "vylozheno": vylozheno,
        "vylozheno_neizvestno": False,
        "zakryta": bool(ZAKRYTA.match(status.strip())) or bool(itog and "рано" not in itog.lower()),
        "bez_zamera": "",
        "zhdet_dney": None,
        "poiskoviki": poiskoviki,
        "tip": tip,
        "dni": dni,
        "robot": {},
        "robot_otkloneno": [],
        "robot_vidyel": False,
        "nachalo": None,
        "zamery": {},
        "pora": [],
        "pora_po": [],
        "plan_v_pole": [],
        "bez_fayla": [],
        "zhdem_robota": {},
        "zveno2": False,
        "otkryta_s": None,
        "do_suda": False,
    }
    if BEZ_ZAMERA.search(status):
        s["bez_zamera"] = status
    elif re.match(r"не\s+применимо", tekst_vyl, re.I):
        s["bez_zamera"] = "выкладки нет: " + tekst_vyl
    if vylozheno is None:
        if V_TZ.search(status):
            s_tz = data_iz(status)
            if s_tz:
                s["zhdet_dney"] = (segodnya - s_tz).days
        elif tekst_vyl or VYLOZHENA.search(status):
            s["vylozheno_neizvestno"] = not s["bez_zamera"]
        return s
    if s["bez_zamera"]:
        return s

    roboty, s["robot_otkloneno"] = roboty_iz(p.get("Робот увидел", ""), poiskoviki, vylozheno, segodnya)
    s["robot"] = roboty
    s["robot_vidyel"] = all(roboty.values())
    if s["robot_vidyel"]:
        s["nachalo"] = max(roboty.values())
    otk = zamer.otkryta_s(vylozheno, roboty)
    s["otkryta_s"], s["do_suda"] = otk["data"], otk["do_suda"]
    porog = zamer.ZHDAT_ROBOTA_NOVAYA if NOVAYA_STRANICA.search(tip_tekst + " " + pravka["nazvanie"]) else zamer.ZHDAT_ROBOTA
    for pk, d in roboty.items():
        if d is None:
            dney = (segodnya - vylozheno).days
            s["zhdem_robota"][pk] = dney
            if dney >= porog:
                s["zveno2"] = True

    for n in dni:
        otm = otmetka_polya(pole(pravka, "D+%d" % n), segodnya)
        if otm and otm["vid"] == "план":
            s["plan_v_pole"].append(n)
        s["zamery"][n] = {}
        for pk in poiskoviki:
            robot = roboty.get(pk)
            if robot is None:
                s["zamery"][n][pk] = "ждём робота"
                continue
            srok = robot + timedelta(days=n)
            snyat = otm and otm["vid"] == "снят" and (not otm["poiskoviki"] or pk in otm["poiskoviki"])
            if snyat:
                s["zamery"][n][pk] = "снят" if otm["fayl"] else "снят без файла"
                if not otm["fayl"] and n not in s["bez_fayla"]:
                    s["bez_fayla"].append(n)
            elif srok <= segodnya:
                s["zamery"][n][pk] = "пора (срок %s)" % srok.isoformat()
                if not s["zakryta"]:
                    s["pora_po"].append((n, pk, srok))
                    if n not in s["pora"]:
                        s["pora"].append(n)
            else:
                s["zamery"][n][pk] = "через %d дн. (%s)" % ((srok - segodnya).days, srok.isoformat())
    return s


def probely_kartochki(pravka, s):
    """Чего не хватает открытой правке в ТЗ или на сайте, чтобы её видели скрипты -> что дописать.

    Без одного адреса в заголовке её не находят монитор и robot_uvidel.py, без поля
    «Пакет» не судит zamer_paketa.py, без «Цифры «до»» замер не с чем сравнить.
    «Пакет: нет» и «вне пакета» заполнены: это решение, а не пробел.
    """
    if s["zakryta"] or s["bez_zamera"] or not (s["vylozheno"] or s["zhdet_dney"] is not None):
        return []
    net = []
    if not s["adresa"]:
        net.append("адрес страницы в заголовок или «без замера» в статус")
    elif not s["adres"]:
        net.append("один адрес в заголовок, остальные в «Страницы пакета»")
    if not pravka["polya"].get("Пакет", "").strip():
        net.append("поле «Пакет»")
    if not pravka["polya"].get("Цифра «до»", "").strip():
        net.append("«Цифру «до»»")
    return net


def svodka_paketov(pravki, sost):
    """Пакеты с открытыми правками -> строки сводки."""
    po_paketu = {}
    for pr, s in zip(pravki, sost):
        if s["paket"] and not s["zakryta"] and not s["bez_zamera"]:
            po_paketu.setdefault(s["paket"], []).append((pr, s))
    svodka = []
    for nomer in sorted(po_paketu, key=lambda x: int(x.split("-")[1])):
        spisok = po_paketu[nomer]
        pr0 = spisok[0][0]
        vylozheny = [s for _, s in spisok if s["vylozheno"]]
        robot = {}
        for pk in POISKOVIKI:
            nuzhen = [s for s in vylozheny if pk in s["poiskoviki"]]
            if not nuzhen:
                continue
            vidyel = [s["robot"].get(pk) for s in nuzhen if s["robot"].get(pk)]
            robot[pk] = {"vidyel": len(vidyel), "iz": len(nuzhen),
                         "nachalo": max(vidyel) if len(vidyel) == len(nuzhen) else None}
        kontrol_tekst = pole(pr0, "Контрольные страницы") or pole(pr0, "Контрольные URL")
        kontrol = chislo_adresov(kontrol_tekst)
        nedostayet = [imya for imya, znach in (
            ("гипотеза пакета", pole(pr0, "Гипотеза пакета")),
            ("контрольные страницы", kontrol_tekst),
            ("условие отката", pole(pr0, "Условие отката"))) if not znach]
        svodka.append({"paket": nomer, "pravok": len(spisok), "vylozheno": len(vylozheny),
                       "robot": robot, "kontrol": kontrol, "kontrol_tekst": kontrol_tekst,
                       "nedostayet": nedostayet})
    return svodka


def _d(x):
    return x.isoformat() if x else "?"


def _dlya_json(obj):
    if isinstance(obj, date):
        return obj.isoformat()
    raise TypeError(type(obj))


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Сроки замеров по журналу правок.")
    ap.add_argument("zhurnal", help="путь к seo/zhurnal-pravok.md")
    ap.add_argument("--segodnya", help="дата разбора ГГГГ-ММ-ДД (по умолчанию сегодня)")
    ap.add_argument("--json", action="store_true", help="всё состояние одним JSON для других скриптов")
    a = ap.parse_args(argv)

    segodnya = data_iz(a.segodnya) if a.segodnya else date.today()
    if segodnya is None:
        ap.error("--segodnya: нужна дата ГГГГ-ММ-ДД")
    pravki = razobrat(Path(a.zhurnal).read_text(encoding="utf-8"))
    if not pravki:
        print("В журнале нет правок (блоков «### П-N · …»).")
        return 0

    sost = [sostoyanie(p, segodnya) for p in pravki]
    pakety = svodka_paketov(pravki, sost)
    if a.json:
        print(json.dumps({"segodnya": segodnya, "pravki": sost, "pakety": pakety},
                         ensure_ascii=False, indent=2, default=_dlya_json))
        return 0

    otkrytye = [s for s in sost if not s["zakryta"] and not s["bez_zamera"]]
    bez_zamera = [s for s in sost if s["bez_zamera"] and not s["zakryta"]]
    print("Дата: %s. Правок: %d, открытых: %d, без замера: %d, закрыто: %d." % (
        segodnya.isoformat(), len(sost), len(otkrytye), len(bez_zamera), sum(1 for s in sost if s["zakryta"])))
    print("Отсчёт замеров только от «робот увидел»; без него замеры не назначаются.")

    pora = [s for s in otkrytye if s["pora_po"]]
    print("\nПора снять замер: %d" % len(pora))
    for s in pora:
        print("  %s · %s | %s" % (s["nomer"], s["nazvanie"], ", ".join(
            "D+%d %s (срок %s)" % (n, pk, srok.isoformat()) for n, pk, srok in s["pora_po"])))

    zhdem = [s for s in otkrytye if s["zhdem_robota"]]
    print("\nЖдём робота (отсчёт не начат, замеры не назначены): %d" % len(zhdem))
    for s in zhdem:
        dney = max(s["zhdem_robota"].values())
        print("  %s · %s | выложено %s, %d дн. | нет даты: %s | страница закрыта до %s%s" % (
            s["nomer"], s["nazvanie"], s["vylozheno"].isoformat(), dney, ", ".join(s["zhdem_robota"]),
            _d(s["otkryta_s"]), " | звено 2: проверить индекс, IndexNow, переобход" if s["zveno2"] else ""))

    zhdut = [s for s in otkrytye if s["vylozheno"] is None and not s["vylozheno_neizvestno"]]
    print("\nЖдут выкладки: %d" % len(zhdut))
    for s in zhdut:
        skolko = "%d дн." % s["zhdet_dney"] if s["zhdet_dney"] is not None else "срок неизвестен"
        print("  %s · %s | %s | ждёт %s" % (s["nomer"], s["nazvanie"], s["status"] or "нет статуса", skolko))

    vperedi = [s for s in otkrytye if s["vylozheno"] and any(s["robot"].values()) and not s["pora_po"]]
    print("\nВыложены, замер впереди: %d" % len(vperedi))
    for s in vperedi:
        chasti = []
        for pk, robot in s["robot"].items():
            if robot:
                chasti.append("%s с %s: %s" % (pk, robot.isoformat(), ", ".join(
                    "D+%d %s" % (n, s["zamery"][n][pk]) for n in s["dni"])))
        print("  %s · %s | %s" % (s["nomer"], s["nazvanie"], "; ".join(chasti)))

    plan = [s for s in otkrytye if s["plan_v_pole"]]
    if plan:
        print("\nВ поле D+N план, а не снятый замер: %d" % len(plan))
        for s in plan:
            print("  %s · %s | %s" % (s["nomer"], s["nazvanie"], ", ".join("D+%d" % n for n in s["plan_v_pole"])))
        print("  План считает этот скрипт; в поле D+N пишут результат: дата, цифры, путь к файлу выгрузки.")

    bez_fayla = [s for s in otkrytye if s["bez_fayla"]]
    if bez_fayla:
        print("\nЗамер снят без файла данных (впиши путь к выгрузке рядом с цифрами): %d" % len(bez_fayla))
        for s in bez_fayla:
            print("  %s · %s | %s" % (s["nomer"], s["nazvanie"], ", ".join("D+%d" % n for n in s["bez_fayla"])))

    otkl = [s for s in otkrytye if s["robot_otkloneno"]]
    if otkl:
        print("\nДата в «Робот увидел» не принята как начало отсчёта: %d" % len(otkl))
        for s in otkl:
            print("  %s · %s | %s" % (s["nomer"], s["nazvanie"], " | ".join("«%s»" % k[:100] for k in s["robot_otkloneno"])))
        print("  Формат: «2026-12-05 Яндекс; 2026-12-08 Google», без оговорок; частичное пиши словами без даты.")

    neizv = [s for s in otkrytye if s["vylozheno_neizvestno"]]
    if neizv:
        print("\nВыложена, но дата выкладки не распознана (нужна ГГГГ-ММ-ДД): %d" % len(neizv))
        for s in neizv:
            print("  %s · %s | %s" % (s["nomer"], s["nazvanie"], s["status"] or "нет статуса"))

    if pakety:
        print("\nПакеты с открытыми правками: %d" % len(pakety))
        for pk in pakety:
            robot = "; ".join("%s %d из %d%s" % (
                imya, r["vidyel"], r["iz"], ", отсчёт пакета с %s" % r["nachalo"].isoformat() if r["nachalo"] else "")
                for imya, r in pk["robot"].items()) or "нет выложенных"
            kontrol = ("%d" % pk["kontrol"] if pk["kontrol"] else
                       "не перечислены адресами" if pk["kontrol_tekst"] else "нет")
            stroka = "  %s | правок %d, выложено %d | робот увидел: %s | контрольных: %s" % (
                pk["paket"], pk["pravok"], pk["vylozheno"], robot, kontrol)
            if pk["kontrol"] and pk["kontrol"] < zamer.MIN_KONTROL:
                stroka += " (меньше %d: суд даст «мало данных»)" % zamer.MIN_KONTROL
            if pk["nedostayet"]:
                stroka += " | не записано: " + ", ".join(pk["nedostayet"])
            print(stroka)

    if bez_zamera:
        print("\nБез замера (до скилла, не по ТЗ, без выкладки): %d" % len(bez_zamera))
        for s in bez_zamera:
            print("  %s · %s | %s" % (s["nomer"], s["nazvanie"], s["bez_zamera"]))

    na_zamere, rano = {}, set()
    v_tz = set()
    for s in otkrytye:
        stranica = s["stranica"]
        if s["vylozheno"] is None:
            if not s["vylozheno_neizvestno"]:
                v_tz.add(stranica)
        elif s["otkryta_s"] and s["otkryta_s"] > segodnya:
            na_zamere[stranica] = max(na_zamere.get(stranica, s["otkryta_s"]), s["otkryta_s"])
            if s["do_suda"]:
                rano.add(stranica)
    if na_zamere:
        print("\nСтраницы на замере (до даты только ремонт; в списке «Как поднять позиции» правка с датой «не раньше»):")
        for stranica in sorted(na_zamere):
            print("  %s | открыта с %s%s" % (stranica, na_zamere[stranica].isoformat(),
                                             " (раньше D+28: робот поздно, новая правка смешает замер)" if stranica in rano else ""))
    if v_tz:
        print("\nСтраницы с правкой в ТЗ, ждут выкладки (новое на них не дублируем):")
        for stranica in sorted(v_tz):
            print("  " + stranica)
    return 0


if __name__ == "__main__":
    sys.exit(main())
