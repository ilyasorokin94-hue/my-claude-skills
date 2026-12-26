#!/usr/bin/env python3
"""Общая библиотека замеров: шум двух периодов, разность разностей, сроки.

Числа считает код, модель их только толкует. Неизвестное (None) остаётся
неизвестным и никогда не превращается в ноль.

Что внутри:
  shum(do, posle)           коридор шума для сравнения двух периодов: 2√(до + после)
  did(...)                  разность разностей пакета против контрольных страниц
  sud_paketa(...)           вердикт пакета: пороги, события в окне, плацебо, шум
  okna(nachalo)             окна «до» и «после» равной длины, дни недели совпадают
  okno_placebo(okno)        прошлое окно без правки для плацебо
  sroki_po_tipu(tekst)      какие D+N нужны по полю журнала «Тип и срок»
  sroki(robot, tip)         даты D+14 / D+28 / D+56 / D+90 от даты «робот увидел»
  otkryta_s(vylozheno, ...) с какой даты страница пакета открыта для новых правок
  brend(zapros, maski)      брендовый ли запрос (маски из профиля клиники)

Почему 2√(до + после), а не ±2√N. У счётной цифры (клики, показы) за один
период случайный разброс около √N. Когда сравниваем два периода, разбросы
обоих складываются: у разницы «после − до» разброс √(до + после), примерно
в 1,4 раза шире, чем у одного периода. Сдвиг за коридором 2√(до + после)
(|z| ≥ 2) считаем сигналом, внутри него «не отличить от шума».

Из командной строки (разбор может звать без своего кода):
  python3 scripts/lib/zamer.py shum 25 35
  python3 scripts/lib/zamer.py sud --paket-kliki 60 95 --kontrol-kliki 300 310 --kontrol-stranic 4
  python3 scripts/lib/zamer.py sroki --robot 2026-12-05 --tip "ссылки" --vylozheno 2026-12-01
  python3 scripts/lib/zamer.py okna --robot 2026-12-05 --vylozheno 2026-12-01
Ключ --json печатает результат для других скриптов.
"""
import argparse
import json
import math
import re
import sys
from datetime import date, timedelta

Z_POROG = 2.0               # |z| ≥ 2: сигнал, меньше: шум
MIN_SUMMA_SHUM = 10         # «до + после» меньше 10 кликов: не измеримо
POROG_POKAZOV_OBEKTA = 50   # запрос или страница меньше 50 показов за 28 дней: шум
POROG_KLIKOV_PAKETA = 100   # пакет судим по кликам от 100 кликов «до + после»
POROG_POKAZOV_PAKETA = 1000  # иначе по показам от 1 000 «до + после», иначе «мало данных»
MIN_KLIKOV_OKNA = 100       # для слова «помогло»: столько переходов нужно в каждом окне
MIN_KONTROL = 3             # контрольных страниц того же шаблона не меньше
OKNO = 28                   # дней в окне суда
OTKRYTA_CHEREZ = 28         # страница пакета открыта через 28 дней от «робот увидел»
ZAKRYTA_MAKS = 42           # и не позже 42 дней от выкладки
ZHDAT_ROBOTA = 14           # дней без «робот увидел»: задача звену 2 (изменённая страница)
ZHDAT_ROBOTA_NOVAYA = 7     # то же для новой страницы
ZAPAS_DANNYH = 3            # последние 2-3 дня в кабинетах неполные
SROKI_PO_UMOLCHANIYU = (14, 28, 56)

NAZNACHENIE = {
    14: "поломка: робот увидел, ничего не сломалось",
    28: "суд: позиция и показы группы",
    56: "клики и заявки",
    90: "ссылки и перелинковка; статья: места, посетители, ушли на услугу",
    180: "статья: вошла ли в первую десятку",
}

# Тип правки -> какие замеры нужны (T5-07, H-08). D+14 есть у каждой правки, кроме статьи:
# её смотрят на 28-й, 90-й и 180-й день (put/stati.md, раздел «Замер и уход»).
STATYA = re.compile(r"\bстать[яеиюё]\w*", re.I)
SROKI_STATI = (28, 90, 180)
TIPY_PRAVOK = (
    ("ссылки", re.compile(r"ссылк|перелинк", re.I), (14, 28, 56, 90)),
    ("контент", re.compile(r"контент|текст|блок|нов\w*\s+страниц", re.I), (14, 28, 56)),
    ("метаданные", re.compile(r"мета|title|description|заголов|описани|сниппет", re.I), (14, 28)),
    ("техника", re.compile(r"техн|ремонт|редирект|sitemap|индексац|robots|canonical", re.I), (14, 28)),
)

VYVOD = {
    "rost": "рост",
    "padenie": "падение",
    "shum": "не отличить от шума",
    "malo_dannyh": "мало данных",
    "ne_izmerimo": "не измеримо",
    "net_dannyh": "нет данных",
}

# Как вердикт ложится в поле «Итог» журнала. «Сбылось / не сбылось» решает
# сравнение с прогнозом журнала, а не эта библиотека.
ITOG_ZHURNALA = {
    "rost": "сигнал: сравнить с прогнозом (сбылось или не сбылось)",
    "padenie": "сигнал: сравнить с прогнозом и с условием отката",
    "shum": "не отличить от шума",
    "malo_dannyh": "не измеримо (мало данных)",
    "ne_izmerimo": "не измеримо",
    "net_dannyh": "не измеримо (нет данных)",
}


def _okr(x, znakov=2):
    return None if x is None else round(x, znakov)


def _vyvod(rez, kod, prichina=""):
    rez["kod"] = kod
    rez["vyvod"] = VYVOD[kod]
    rez["prichina"] = prichina
    return rez


def shum(do, posle, min_summa=MIN_SUMMA_SHUM):
    """Сравнение двух периодов одной счётной цифры (клики или показы).

    z = (после − до) / √(до + после); коридор 2√(до + после).
    Возвращает словарь: do, posle, delta, koridor, z, kod, vyvod, prichina.
    """
    rez = {"do": do, "posle": posle, "delta": None, "koridor": None, "z": None}
    if do is None or posle is None:
        return _vyvod(rez, "net_dannyh", "нет цифры «до» или «после»: неизвестно, а не ноль")
    if do < 0 or posle < 0:
        raise ValueError("счётная цифра не бывает отрицательной")
    summa = do + posle
    rez["delta"] = posle - do
    rez["koridor"] = _okr(2 * math.sqrt(summa), 1)
    if summa < min_summa:
        return _vyvod(rez, "ne_izmerimo", "«до + после» = %s, меньше %s" % (summa, min_summa))
    z = (posle - do) / math.sqrt(summa)
    rez["z"] = _okr(z)
    if abs(z) < Z_POROG:
        return _vyvod(rez, "shum", "сдвиг %+g внутри коридора ±%s" % (rez["delta"], rez["koridor"]))
    return _vyvod(rez, "rost" if z > 0 else "padenie",
                  "сдвиг %+g за коридором ±%s" % (rez["delta"], rez["koridor"]))


def did(p_do, p_posle, k_do, k_posle):
    """Разность разностей в долях: (П_после / П_до) − (К_после / К_до).

    z считается по логарифму отношения отношений, у счётных цифр его разброс
    √(1/П_до + 1/П_после + 1/К_до + 1/К_после). Для одного пакета без контроля
    это та же формула шума (после − до) / √(до + после).
    Возвращает словарь: did, otnoshenie_paketa, otnoshenie_kontrolya,
    ozhidanie (сколько было бы у пакета, иди он как контроль), raznica, z, kod, vyvod.
    """
    rez = {"p_do": p_do, "p_posle": p_posle, "k_do": k_do, "k_posle": k_posle,
           "did": None, "otnoshenie_paketa": None, "otnoshenie_kontrolya": None,
           "ozhidanie": None, "raznica": None, "z": None}
    if None in (p_do, p_posle, k_do, k_posle):
        return _vyvod(rez, "net_dannyh", "нет одной из четырёх цифр: неизвестно, а не ноль")
    if min(p_do, p_posle, k_do, k_posle) < 0:
        raise ValueError("счётная цифра не бывает отрицательной")
    if p_do == 0 or k_do == 0:
        return _vyvod(rez, "ne_izmerimo", "в окне «до» ноль у пакета или контроля: доли не считаются")
    rp = p_posle / p_do
    rk = k_posle / k_do
    rez["otnoshenie_paketa"] = _okr(rp, 3)
    rez["otnoshenie_kontrolya"] = _okr(rk, 3)
    rez["did"] = _okr(rp - rk, 3)
    rez["ozhidanie"] = _okr(p_do * rk, 1)
    rez["raznica"] = _okr(p_posle - p_do * rk, 1)
    # Поправка 0,5 только при нуле «после»: иначе логарифм не определён.
    popravka = 0.5 if 0 in (p_posle, k_posle) else 0.0
    a, b, c, d = (x + popravka for x in (p_do, p_posle, k_do, k_posle))
    z = (math.log(b / a) - math.log(d / c)) / math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
    rez["z"] = _okr(z)
    if abs(z) < Z_POROG:
        return _vyvod(rez, "shum", "разность разностей %+.1f%% внутри шума" % (100 * (rp - rk)))
    return _vyvod(rez, "rost" if z > 0 else "padenie",
                  "разность разностей %+.1f%% за коридором" % (100 * (rp - rk)))


def _summa(okno, pole):
    if okno is None:
        return None
    return okno.get(pole)


def vybor_metriki(paket):
    """Чем судить пакет: клики от 100, иначе показы от 1 000, иначе мало данных."""
    kliki = (_summa(paket.get("do"), "kliki"), _summa(paket.get("posle"), "kliki"))
    pokazy = (_summa(paket.get("do"), "pokazy"), _summa(paket.get("posle"), "pokazy"))
    if None not in kliki and sum(kliki) >= POROG_KLIKOV_PAKETA:
        return "kliki", "кликов «до + после» %d" % sum(kliki)
    if None not in pokazy and sum(pokazy) >= POROG_POKAZOV_PAKETA:
        k = "кликов %d < %d" % (sum(kliki), POROG_KLIKOV_PAKETA) if None not in kliki else "клики неизвестны"
        return "pokazy", "%s; показов «до + после» %d" % (k, sum(pokazy))
    if None in kliki and None in pokazy:
        return None, "нет ни кликов, ни показов пакета"
    chasti = []
    if None not in kliki:
        chasti.append("кликов %d < %d" % (sum(kliki), POROG_KLIKOV_PAKETA))
    if None not in pokazy:
        chasti.append("показов %d < %d" % (sum(pokazy), POROG_POKAZOV_PAKETA))
    return "", ", ".join(chasti)


def _poziciya_did(paket, kontrol):
    try:
        dp = paket["posle"]["poziciya"] - paket["do"]["poziciya"]
        dk = kontrol["posle"]["poziciya"] - kontrol["do"]["poziciya"]
    except (KeyError, TypeError):
        return None
    return _okr(dp - dk, 1)


def sud_paketa(paket, kontrol, kontrol_stranic, placebo=None, sobytiya=()):
    """Вердикт пакета правок против контрольных страниц того же шаблона.

    paket, kontrol: {"do": {"kliki", "pokazy", "poziciya"}, "posle": {...}},
    суммы по страницам за окна равной длины (okna()); позиция средняя с весом
    показов. placebo: {"paket": {...}, "kontrol": {...}} на прошлом окне
    (okno_placebo()) или None. sobytiya: события в окне (апдейт, сбой, праздник).

    Порядок: мало контрольных или мало данных -> «мало данных»; событие в
    окне или значимое плацебо -> «не измеримо»; |z| пакета < 2 или разность
    разностей внутри шума -> «не отличить от шума»; иначе «рост» или «падение».
    """
    rez = {"metrika": None, "porog": "", "kontrol_stranic": kontrol_stranic,
           "paket": None, "kontrol": None, "did": None, "placebo": None,
           "poziciya_did": _poziciya_did(paket, kontrol), "sobytiya": list(sobytiya or ()),
           "zamechaniya": []}
    if rez["poziciya_did"] is not None:
        rez["zamechaniya"].append(
            "позиция: разность разностей %+g мест (минус = пакет поднялся сильнее контроля); "
            "коридора у позиции нет, это справка" % rez["poziciya_did"])
    if kontrol_stranic is None or kontrol_stranic < MIN_KONTROL:
        _vyvod(rez, "malo_dannyh", "контрольных страниц того же шаблона %s, нужно %d+" % (
            "не указано" if kontrol_stranic is None else kontrol_stranic, MIN_KONTROL))
        rez["itog_zhurnala"] = ITOG_ZHURNALA[rez["kod"]]
        return rez
    metrika, porog = vybor_metriki(paket)
    rez["porog"] = porog
    if metrika is None:
        _vyvod(rez, "net_dannyh", porog)
    elif metrika == "":
        _vyvod(rez, "malo_dannyh", porog)
    if metrika:
        rez["metrika"] = metrika
        rez["paket"] = shum(paket["do"].get(metrika), paket["posle"].get(metrika))
        rez["kontrol"] = shum(kontrol["do"].get(metrika), kontrol["posle"].get(metrika))
        rez["did"] = did(paket["do"].get(metrika), paket["posle"].get(metrika),
                         kontrol["do"].get(metrika), kontrol["posle"].get(metrika))
        if placebo:
            rez["placebo"] = did(placebo["paket"]["do"].get(metrika), placebo["paket"]["posle"].get(metrika),
                                 placebo["kontrol"]["do"].get(metrika), placebo["kontrol"]["posle"].get(metrika))
        else:
            rez["zamechaniya"].append("плацебо не считали: вывод слабее")
        if rez["sobytiya"]:
            _vyvod(rez, "ne_izmerimo", "событие в окне: " + "; ".join(rez["sobytiya"]))
        elif rez["did"]["kod"] in ("net_dannyh", "ne_izmerimo"):
            _vyvod(rez, rez["did"]["kod"], rez["did"]["prichina"])
        elif rez["placebo"] and rez["placebo"]["z"] is not None and abs(rez["placebo"]["z"]) >= Z_POROG:
            _vyvod(rez, "ne_izmerimo", "плацебо значимо (z %s): пакет и контроль расходились и без правки"
                   % rez["placebo"]["z"])
        elif rez["paket"]["kod"] in ("shum", "ne_izmerimo") or rez["did"]["kod"] == "shum":
            _vyvod(rez, "shum", "пакет: %s; против контроля: %s" % (rez["paket"]["prichina"], rez["did"]["prichina"]))
        else:
            _vyvod(rez, rez["did"]["kod"], rez["did"]["prichina"])
    if rez["kod"] == "rost":
        malo = _malo_dlya_pomoglo(paket)
        if malo:
            rez["zamechaniya"].append(malo)
    rez["itog_zhurnala"] = ITOG_ZHURNALA[rez["kod"]]
    return rez


def _malo_dlya_pomoglo(paket):
    """Рост есть, но людей мало: словом «помогло» его ещё не называем."""
    kliki = [paket[okno].get("kliki") for okno in ("do", "posle")]
    if None not in kliki and min(kliki) >= MIN_KLIKOV_OKNA:
        return ""
    skolko = ("переходы неизвестны" if None in kliki
              else "сейчас %d и %d" % (kliki[0], kliki[1]))
    return ("для слова «помогло» мало людей: нужно по %d переходов в каждом окне, %s; "
            "пишем «рано судить» и ждём следующий замер, а на последнем сроке «не видно» "
            "(правку оставляем, если она полезна пациенту)"
            % (MIN_KLIKOV_OKNA, skolko))


def okna(nachalo, dney=OKNO, vylozheno=None):
    """Окна «до» и «после» равной длины с одинаковыми днями недели.

    «После» начинается в день «робот увидел» (D+0) и длится dney дней.
    «До» кончается накануне выкладки (если дата дана) или накануне начала:
    дни между выкладкой и «робот увидел» в суд не идут.
    """
    if dney <= 0 or dney % 7:
        raise ValueError("длина окна кратна 7 дням, иначе дни недели не совпадут")
    konec_do = (vylozheno or nachalo) - timedelta(days=1)
    return {
        "dney": dney,
        "do": (konec_do - timedelta(days=dney - 1), konec_do),
        "posle": (nachalo, nachalo + timedelta(days=dney - 1)),
        "polnye_dannye_s": nachalo + timedelta(days=dney - 1 + ZAPAS_DANNYH),
    }


def okno_placebo(okno):
    """Плацебо: то же сравнение на двух прошлых окнах, где правки не было."""
    d = okno["dney"]
    s = okno["do"][0]
    return {"dney": d, "do": (s - timedelta(days=d), s - timedelta(days=1)), "posle": okno["do"]}


def sroki_po_tipu(tekst):
    """Поле «Тип и срок» -> (кортеж дней D+N, название типа).

    Явные «D+N» в поле главнее типа. D+14 (проверка поломки) есть всегда,
    кроме статьи: у неё свои дни 28, 90 и 180, поле начинается со слова «статья».
    Пустое или непонятное поле: D+14, D+28, D+56, как в журналах 1.x.
    """
    tekst = tekst or ""
    yavnye = {int(n) for n in re.findall(r"D\s*\+\s*(\d{1,3})", tekst, re.I)}
    if STATYA.match(tekst.strip()):     # «ссылки из статьи» остаются ссылками
        return tuple(sorted(yavnye)) or SROKI_STATI, "статья"
    if yavnye:
        return tuple(sorted(yavnye | {14})), "по полю"
    dni, tipy = set(), []
    for imya, shablon, sroki_tipa in TIPY_PRAVOK:
        if shablon.search(tekst):
            dni |= set(sroki_tipa)
            tipy.append(imya)
    if not dni:
        return SROKI_PO_UMOLCHANIYU, "не указан"
    return tuple(sorted(dni)), ", ".join(tipy)


def sroki(robot, tip=None):
    """Даты замеров от даты «робот увидел»: {N: дата}. Без даты робота пусто."""
    if robot is None:
        return {}
    dni, _ = sroki_po_tipu(tip)
    return {n: robot + timedelta(days=n) for n in dni}


def otkryta_s(vylozheno, roboty):
    """С какой даты страница пакета открыта для новых правок.

    roboty: {поисковик: дата «робот увидел» или None} по поисковикам правки.
    Правило: 28 дней от «робот увидел» в каждом поисковике правки, но не
    дольше 42 дней от выкладки; без даты робота страница закрыта 42 дня.
    Возвращает {"data", "do_suda"}: do_suda = True, если страница откроется
    раньше D+28 хотя бы в одном поисковике (новая правка смешает замер).
    """
    rez = {"data": None, "do_suda": False}
    sroki_suda = [r + timedelta(days=OTKRYTA_CHEREZ) for r in roboty.values() if r]
    predel = vylozheno + timedelta(days=ZAKRYTA_MAKS) if vylozheno else None
    if roboty and all(roboty.values()):
        data = max(sroki_suda)
        if predel and predel < data:
            data = predel
    else:
        data = predel
    rez["data"] = data
    rez["do_suda"] = bool(data and sroki_suda and data < max(sroki_suda))
    return rez


def _norm(tekst):
    return (tekst or "").lower().replace("ё", "е")


def brend(zapros, maski):
    """Брендовый ли запрос. maski: регулярное выражение или список (из профиля)."""
    if isinstance(maski, str):
        maski = [maski]
    z = _norm(zapros)
    return any(re.search(_norm(m), z) for m in maski if m)


def _data(tekst):
    try:
        return date.fromisoformat(tekst)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("нужна дата ГГГГ-ММ-ДД: %s" % tekst)


def _para(values):
    return {"do": int(values[0]), "posle": int(values[1])}


def _dlya_json(obj):
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, tuple):
        return list(obj)
    raise TypeError(type(obj))


def _pechat(rez, kak_json):
    if kak_json:
        print(json.dumps(rez, ensure_ascii=False, indent=2, default=_dlya_json))
        return True
    return False


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Замеры: шум, разность разностей, сроки.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("shum", help="две цифры: до и после")
    p.add_argument("do", type=int)
    p.add_argument("posle", type=int)
    p.add_argument("--min", type=int, default=MIN_SUMMA_SHUM, help="меньше в сумме: не измеримо")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("sud", help="пакет против контрольных страниц")
    for kto in ("paket", "kontrol", "placebo-paket", "placebo-kontrol"):
        p.add_argument("--%s-kliki" % kto, nargs=2, metavar=("ДО", "ПОСЛЕ"))
        p.add_argument("--%s-pokazy" % kto, nargs=2, metavar=("ДО", "ПОСЛЕ"))
    p.add_argument("--kontrol-stranic", type=int, help="сколько контрольных страниц того же шаблона")
    p.add_argument("--sobytie", action="append", default=[], help="событие в окне (можно несколько)")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("sroki", help="даты D+N от «робот увидел»")
    p.add_argument("--robot", type=_data, required=True)
    p.add_argument("--tip", default="", help="поле «Тип и срок» журнала")
    p.add_argument("--vylozheno", type=_data)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("okna", help="окна «до» и «после» для суда")
    p.add_argument("--robot", type=_data, required=True)
    p.add_argument("--vylozheno", type=_data)
    p.add_argument("--dney", type=int, default=OKNO)
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "shum":
        rez = shum(a.do, a.posle, a.min)
        if not _pechat(rez, a.json):
            print("До %s, после %s: сдвиг %s, коридор ±%s, z = %s. Итог: %s (%s)." % (
                rez["do"], rez["posle"], "%+d" % rez["delta"] if rez["delta"] is not None else "?",
                rez["koridor"], rez["z"], rez["vyvod"], rez["prichina"]))
        return 0

    if a.cmd == "sud":
        def okno(kto):
            k, p_ = getattr(a, kto + "_kliki"), getattr(a, kto + "_pokazy")
            do, posle = {}, {}
            for pole, znach in (("kliki", k), ("pokazy", p_)):
                if znach:
                    do[pole], posle[pole] = int(znach[0]), int(znach[1])
            return {"do": do, "posle": posle}
        placebo = None
        if a.placebo_paket_kliki or a.placebo_paket_pokazy:
            placebo = {"paket": okno("placebo_paket"), "kontrol": okno("placebo_kontrol")}
        rez = sud_paketa(okno("paket"), okno("kontrol"), a.kontrol_stranic, placebo, a.sobytie)
        if not _pechat(rez, a.json):
            print("Итог: %s (%s)." % (rez["vyvod"], rez["prichina"]))
            if rez["metrika"]:
                print("Судим по: %s (%s)." % ("кликам" if rez["metrika"] == "kliki" else "показам", rez["porog"]))
                print("Пакет: z = %s; контроль: z = %s; разность разностей %s, z = %s." % (
                    rez["paket"]["z"], rez["kontrol"]["z"], rez["did"]["did"], rez["did"]["z"]))
            for z in rez["zamechaniya"]:
                print("Замечание: " + z)
            print("В журнал: " + rez["itog_zhurnala"])
        return 0

    if a.cmd == "sroki":
        daty = sroki(a.robot, a.tip)
        dni, tip = sroki_po_tipu(a.tip)
        rez = {"robot_uvidel": a.robot, "tip": tip, "sroki": {"D+%d" % n: d for n, d in daty.items()}}
        if a.vylozheno:
            rez["otkryta_s"] = otkryta_s(a.vylozheno, {"vse": a.robot})["data"]
        if not _pechat(rez, a.json):
            print("Робот увидел %s, тип: %s." % (a.robot.isoformat(), tip))
            for n, d in daty.items():
                print("  D+%d: %s, %s" % (n, d.isoformat(), NAZNACHENIE.get(n, "")))
            if a.vylozheno:
                print("Страница открыта для новых правок с %s." % rez["otkryta_s"].isoformat())
        return 0

    if a.cmd == "okna":
        rez = okna(a.robot, a.dney, a.vylozheno)
        rez["placebo"] = okno_placebo(rez)
        if not _pechat(rez, a.json):
            print("До: %s..%s; после: %s..%s (по %d дней)." % (
                rez["do"][0], rez["do"][1], rez["posle"][0], rez["posle"][1], rez["dney"]))
            print("Плацебо: %s..%s против %s..%s." % (
                rez["placebo"]["do"][0], rez["placebo"]["do"][1], rez["placebo"]["posle"][0], rez["placebo"]["posle"][1]))
            print("Данные окна «после» полные с %s (кабинеты догружают 2-3 дня)." % rez["polnye_dannye_s"])
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
