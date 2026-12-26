#!/usr/bin/env python3
"""Суд пакета правок на D+28 и D+56: пакет против контрольных страниц.

Считает код, модель только толкует. Для каждого пакета ПК-N из журнала и
каждого его поисковика отдельно:
- отсчёт от «Робот увидел» (последняя дата по правкам пакета); без неё
  «ждём робота», до D+N плюс 3 дня (кабинеты догружают) «рано»;
- окна «до» и «после» равной длины с одинаковыми днями недели
  (lib/zamer.py okna: «до» кончается накануне выкладки), плацебо на
  прошлом окне;
- суммы кликов и показов и позиция с весом показов по страницам пакета
  и контрольным страницам из дневных рядов (дата × страница);
- контрольная страница, которую саму правили внутри окон (это видно по
  журналу), из сравнения выходит: на маленьком сайте следующую услугу берут,
  не дожидаясь суда;
- вердикт lib/zamer.py sud_paketa: рост, падение, шум (не отличить от
  шума), мало данных (меньше 100 кликов и 1000 показов или меньше трёх
  контрольных), не измеримо (событие в окне, значимое плацебо), нет данных
  (ряд не покрывает окно или в нём пропущены дни между двумя выгрузками:
  неизвестно, а не ноль);
- в окно попали новогодние (31.12–08.01) или майские (01.05–09.05) праздники
  либо обновление поисковика из sobytiya.csv: «рано судить», итог даёт
  следующий срок пакета (для декабря и января это февраль). На последнем
  сроке праздники только замечание: их прошли и пакет, и контроль. Падение
  сильнее контроля показываем сразу;
- условие отката по умолчанию (T5-10): цифра пакета на треть ниже «до» при
  |z| ≥ 2. Своё условие из журнала печатается рядом для человека.

«Сбылось / не сбылось» решает сравнение с прогнозом журнала: его делает
модель по этому файлу, скрипт его не угадывает. Открытые правки, у которых
поле «Пакет» пустое, скрипт не судит и перечисляет в конце.

Дневные ряды: TSV или CSV со столбцами дата, страница, клики, показы и, если
есть, позиция и запрос. Google: gsc.py perf --dims date,page. Яндекс: архив
клиники (seo/dannye/arhiv/yandex-stranicy-po-dnyam.tsv, копится сбором), а за
дни, которых в архиве нет, расширенная выгрузка Вебмастера (search_export.sh).
Рядов можно дать несколько: день страницы, который есть в двух файлах, берётся
из первого. Запрос в ряду есть: брендовые строки убираются масками --brend.

Выход: seo/zamery/PK-N_D28.json со всеми цифрами, окнами и файлами; с
--zapisat строка в поле D+N журнала (карточка пакета и правки, где в поле
стоял план): дата снятия, цифры, вердикт, путь к файлу.

Примеры:
  python zamer_paketa.py --baza <база> --google <ряд>/gsc-date-page.tsv --yandex <ряд>/yandex-date-page.tsv
  python zamer_paketa.py --zhurnal zhurnal-pravok.md --paket ПК-1 --srok 28 --google ryad.tsv \\
      --sobytiya sobytiya.csv --brend "клиник[аи] пример" --zapisat
"""
import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sroki_zamerov  # noqa: E402
from lib import tablicy  # noqa: E402
from lib import zamer  # noqa: E402
from lib import zhurnal  # noqa: E402

SLOVA = {"rost": "рост", "padenie": "падение", "shum": "шум (не отличить от шума)", "malo_dannyh": "мало данных",
         "ne_izmerimo": "не измеримо", "net_dannyh": "нет данных", "zhdem_robota": "ждём робота", "rano": "рано",
         "rano_sudit": "рано судить"}
ITOGOVYE = ("rost", "padenie", "shum", "malo_dannyh", "ne_izmerimo", "rano_sudit")  # такие пишутся в журнал
PRAZDNIKI = (("новогодние праздники", (12, 31), (1, 8)), ("майские праздники", (5, 1), (5, 9)))
PROHODIT = re.compile(r"праздник|апдейт|обновлени", re.I)  # помеха кончается сама: ждём следующий срок
OTKAT_DOLYA = 1 / 3
DYRA_DNEY = 3  # столько дней подряд без единой строки: пропуск между выгрузками, а не ноль
DOGRUZIT = {"Яндекс": "search_export.sh отдаёт прошлые даты", "Google": "gsc.py perf --dims date,page отдаёт прошлые даты"}


def zagruzit(faily, maski):
    """Дневные ряды -> (строки, покрытие, замечания).

    Строка: (дата, ключ страницы, клики, показы, позиция). Покрытие: по каждому
    файлу (его даты, его страницы); пустой список: рядов нет.
    """
    stroki, pokrytie, zam, vzyato = [], [], [], {}
    for nomer, put in enumerate(faily or []):
        zag, ryady = tablicy.prochitat(put)
        k_d, k_u = tablicy.kolonka(zag, "data"), tablicy.kolonka(zag, "url", ryady)
        k_k, k_p = tablicy.kolonka(zag, "kliki"), tablicy.kolonka(zag, "pokazy")
        k_poz, k_z = tablicy.kolonka(zag, "poziciya"), tablicy.kolonka(zag, "zapros", ryady)
        if not k_d or not k_u:
            zam.append("%s: нет столбца даты или страницы, нужен дневной ряд «дата × страница»" % put)
            continue
        ubrano = povtor = 0
        daty, stranicy = set(), set()
        for r in ryady:
            d = tablicy.data_iz(r.get(k_d, ""))
            if not d:
                continue
            k = tablicy.klyuch_adresa(r.get(k_u, ""))
            daty.add(d)
            stranicy.add(k)
            if vzyato.setdefault((d, k), nomer) != nomer:
                povtor += 1  # этот день страницы уже взят из файла выше: второй раз не складываем
                continue
            if k_z and maski and zamer.brend(r.get(k_z, ""), maski):
                ubrano += 1
                continue
            stroki.append((d, k,
                           tablicy.chislo(r.get(k_k)) if k_k else None,
                           tablicy.chislo(r.get(k_p)) if k_p else None,
                           tablicy.chislo(r.get(k_poz)) if k_poz else None))
        if daty:
            pokrytie.append((daty, stranicy))
        if povtor:
            zam.append("%s: строк уже есть в рядах выше: %d, второй раз не считаем" % (put, povtor))
        if k_z and maski:
            zam.append("%s: брендовых строк убрано %d" % (put, ubrano))
        elif not k_z:
            zam.append("%s: запросов в ряду нет, бренд не отделён (ряд по страницам)" % put)
    return stroki, pokrytie, zam


def propuski(pokrytie, klyuchi, *okna):
    """Дни окон, за которые ряда нет -> ([(первый день, последний, сколько страниц)], коротких пропусков в днях).

    Страницы нет ни в одном файле: показов у неё не было, смотрим общие дни.
    """
    dlinnye, korotkie = {}, set()
    vse_dni = set().union(*(d for d, _ in pokrytie)) if pokrytie else set()
    for k in klyuchi:
        dni = set().union(*(d for d, st in pokrytie if k in st)) or vse_dni
        for s, po in okna:
            podryad, d = [], s
            while d <= po + timedelta(days=1):
                if d <= po and d not in dni:
                    podryad.append(d)
                elif podryad:
                    if len(podryad) >= DYRA_DNEY:
                        kray = (podryad[0], podryad[-1])
                        dlinnye[kray] = dlinnye.get(kray, 0) + 1
                    else:
                        korotkie.update(podryad)
                    podryad = []
                d += timedelta(days=1)
    return [(s, po, n) for (s, po), n in sorted(dlinnye.items())], sorted(korotkie)


def summy(stroki, klyuchi, okno):
    """Суммы по страницам за окно: клики, показы, позиция с весом показов. Нет столбца: None."""
    s, po = okno
    est_k = any(r[2] is not None for r in stroki)
    est_p = any(r[3] is not None for r in stroki)
    kliki = pokazy = 0.0
    ves = poz = 0.0
    for d, k, kl, pk, pz in stroki:
        if s <= d <= po and k in klyuchi:
            kliki += kl or 0
            pokazy += pk or 0
            if pz is not None and pk:
                ves += pk
                poz += pz * pk
    return {"kliki": int(round(kliki)) if est_k else None, "pokazy": int(round(pokazy)) if est_p else None,
            "poziciya": round(poz / ves, 1) if ves else None}


def sobytiya_v_okne(faily, pk, nachalo, konec, paket):
    """Общие и клиничные события (sobytiya.csv), задевающие окно этого поисковика."""
    rez = []
    for put in faily or []:
        _, ryady = tablicy.prochitat(put)
        for r in ryady:
            s = tablicy.data_iz(r.get("data_s", "") or r.get("data", ""))
            po = tablicy.data_iz(r.get("data_po", "")) or s
            if not s or po < nachalo or s > konec:
                continue
            kto = (r.get("poiskovik") or "").lower()
            if kto and not re.search(r"оба|все|both|all", kto):
                if pk == "Яндекс" and not re.search(r"яндекс|yandex", kto):
                    continue
                if pk == "Google" and not re.search(r"google|гугл", kto):
                    continue
            if (r.get("tip") or "").lower() in ("vykladka", "выкладка") and paket in (r.get("kommentariy") or ""):
                continue  # выкладка самого пакета не мешает его суду
            rez.append("%s%s %s: %s" % (s.isoformat(), ".." + po.isoformat() if po != s else "", r.get("tip", ""),
                                        (r.get("kommentariy") or r.get("istochnik") or "")[:80]))
    return rez


def prazdniki_v_okne(okno):
    """Новогодние и майские праздники, задевшие окно «до» или «после».

    Спрос в эти дни падает у разных услуг по-разному, контроль снимает это не до конца."""
    rez = []
    for god in range(okno["do"][0].year - 1, okno["posle"][1].year + 1):
        for imya, s, po in PRAZDNIKI:
            nachalo = date(god, *s)
            konec = date(god + (po < s), *po)
            if any(nachalo <= b and konec >= a for a, b in (okno["do"], okno["posle"])):
                rez.append("%s %s–%s" % (imya, nachalo.strftime("%d.%m"), konec.strftime("%d.%m.%Y")))
    return rez


def pravlennyy_kontrol(paket, pk, okno):
    """Контрольные страницы, которые сами правили внутри окон -> {ключ: (номер правки, выложено)}.

    Правка мешает со дня выкладки до дня, когда её увидел робот: такая страница уже не мерило."""
    rez = {}
    for k in sorted(paket["kontrol_klyuchi"]):
        for nomer, vylozheno, robot in paket.get("kontrol_pravki", {}).get(k, []):
            if vylozheno <= okno["posle"][1] and max(vylozheno, robot.get(pk) or vylozheno) >= okno["do"][0]:
                rez.setdefault(k, (nomer, vylozheno))
    return rez


def otkat_po_umolchaniyu(sud):
    """Цифра пакета на треть ниже «до» при |z| ≥ 2 -> True; посчитать нельзя -> None."""
    p = sud.get("paket")
    if not p or p.get("z") is None or not p.get("do"):
        return None
    return p["posle"] <= (1 - OTKAT_DOLYA) * p["do"] and abs(p["z"]) >= zamer.Z_POROG


def sudit(paket, pk, n, segodnya, dannye, sobytiya_faily):
    """Один пакет, один поисковик, один срок -> словарь с вердиктом."""
    rez = {"poiskovik": pk, "srok": n, "kod": None, "vyvod": None}
    if not paket["klyuchi"]:
        rez.update(kod="net_dannyh", prichina="у пакета нет ни одного адреса страницы: допиши заголовки правок "
                                              "или «Страницы пакета»")
        return rez
    nachalo = paket["robot"].get(pk)
    if nachalo is None:
        ne_vnesli = paket.get("ne_vnesli", [])
        rez.update(kod="zhdem_robota", prichina="нет даты «робот увидел» у всех правок пакета (%s)" % pk + (
            "; не выложены %s: прошла неделя после срока, закрой их с итогом «снята», тогда судим внесённое" % ", ".join(ne_vnesli)
            if ne_vnesli else ""))
        return rez
    srok = nachalo + timedelta(days=n)
    polnye = srok + timedelta(days=zamer.ZAPAS_DANNYH)
    rez["data_sroka"] = srok
    if segodnya < polnye:
        rez.update(kod="rano", prichina="D+%d %s, данные полные с %s" % (n, srok.isoformat(), polnye.isoformat()))
        return rez
    dney = n - n % 7
    okno = zamer.okna(nachalo, dney, paket["vylozheno"])
    placebo = zamer.okno_placebo(okno)
    rez["okna"] = {"do": okno["do"], "posle": okno["posle"], "placebo_do": placebo["do"], "placebo_posle": placebo["posle"]}
    stroki, fayly_ryada, zam = dannye.get(pk, ([], [], []))
    rez["zamechaniya"] = list(zam)
    if not fayly_ryada:
        rez.update(kod="net_dannyh", prichina="нет дневного ряда по %s: неизвестно, а не ноль" % pk)
        return rez
    pokrytie = (min(min(d) for d, _ in fayly_ryada), max(max(d) for d, _ in fayly_ryada))
    rez["pokrytie"] = pokrytie
    if pokrytie[0] > okno["do"][0] or pokrytie[1] < okno["posle"][1]:
        rez.update(kod="net_dannyh", prichina="ряд %s..%s не покрывает окна %s..%s: неизвестно, а не ноль" % (
            pokrytie[0], pokrytie[1], okno["do"][0], okno["posle"][1]))
        return rez
    vyshli = pravlennyy_kontrol(paket, pk, okno)
    k_p, k_k = paket["klyuchi"], paket["kontrol_klyuchi"] - set(vyshli)
    if vyshli:
        rez["vyshli_iz_kontrolya"] = sorted(vyshli)
        rez["zamechaniya"].append("из сравнения вышли, их самих правили внутри окон: %s; контрольных осталось %d" % (
            ", ".join("%s (%s, %s)" % (k, n, d.isoformat()) for k, (n, d) in sorted(vyshli.items())), len(k_k)))
    dyry, korotkie = propuski(fayly_ryada, k_p | k_k, okno["do"], okno["posle"])
    if dyry:
        rez.update(kod="net_dannyh", prichina="в ряду нет дней %s: неизвестно, а не ноль. Догрузить: %s" % (
            ", ".join("%s..%s (страниц %d)" % x for x in dyry[:4]) + (" …" if len(dyry) > 4 else ""), DOGRUZIT[pk]))
        return rez
    if korotkie:
        rez["zamechaniya"].append("нет строк за отдельные дни (%d), посчитаны нулём: %s" % (
            len(korotkie), ", ".join(d.isoformat() for d in korotkie[:5]) + (" …" if len(korotkie) > 5 else "")))
    p = {"do": summy(stroki, k_p, okno["do"]), "posle": summy(stroki, k_p, okno["posle"])}
    k = {"do": summy(stroki, k_k, okno["do"]), "posle": summy(stroki, k_k, okno["posle"])}
    pl = None
    dyry = propuski(fayly_ryada, k_p | k_k, placebo["do"], placebo["posle"])[0]
    if pokrytie[0] <= placebo["do"][0] and not dyry:
        pl = {"paket": {"do": summy(stroki, k_p, placebo["do"]), "posle": summy(stroki, k_p, placebo["posle"])},
              "kontrol": {"do": summy(stroki, k_k, placebo["do"]), "posle": summy(stroki, k_k, placebo["posle"])}}
    elif dyry:
        rez["zamechaniya"].append("плацебо не посчитано: в ряду нет дней %s..%s" % dyry[0][:2])
    else:
        rez["zamechaniya"].append("плацебо: ряд начинается %s, позже окна %s" % (pokrytie[0], placebo["do"][0]))
    sob = sobytiya_v_okne(sobytiya_faily, pk, okno["do"][0], okno["posle"][1], paket["nomer"])
    prazdniki = prazdniki_v_okne(okno)
    prohodit = prazdniki + [x for x in sob if PROHODIT.search(x)]
    dalshe = [x for x in paket["dni"] if x > n]
    meshaet = [x for x in sob if not PROHODIT.search(x) or (not dalshe and "праздник" not in x.lower())]
    sud = zamer.sud_paketa(p, k, len(k_k), pl, meshaet)
    svoi = rez["zamechaniya"]
    if prohodit and dalshe and sud["kod"] in ("rost", "shum"):
        sud["prichina"] = "в окне %s; пока выходит «%s», судим на D+%d, %s" % (
            "; ".join(prohodit), sud["vyvod"], min(dalshe), (nachalo + timedelta(days=min(dalshe))).isoformat())
        sud.update(kod="rano_sudit", vyvod=SLOVA["rano_sudit"], itog_zhurnala=SLOVA["rano_sudit"])
    elif prazdniki:
        svoi.append("в окне %s: их прошли и пакет, и контрольные, но услуги проседают по-разному; "
                    "вывод говорим с этой оговоркой" % "; ".join(prazdniki))
    rez.update(sud)
    rez["zamechaniya"] = svoi + list(sud.get("zamechaniya", []))
    rez["summy"] = {"paket": p, "kontrol": k}
    rez["otkat_po_umolchaniyu"] = otkat_po_umolchaniyu(sud)
    return rez


def stroka_zhurnala(r, put_fayla, segodnya):
    """Вердикт -> строка поля D+N журнала (дата снятия первой, путь к файлу)."""
    m = r.get("metrika")
    if m:
        p, k = r["summy"]["paket"], r["summy"]["kontrol"]
        slovo = "клики" if m == "kliki" else "показы"
        tsifry = "%s пакета %s → %s, контроль %s → %s, разность разностей %s, z пакета %s, z против контроля %s" % (
            slovo, p["do"][m], p["posle"][m], k["do"][m], k["posle"][m],
            "%+.0f%%" % (100 * r["did"]["did"]) if r["did"]["did"] is not None else "?",
            r["paket"]["z"], r["did"]["z"])
    else:
        tsifry = r.get("prichina", "")
    return "%s %s: %s: %s, файл %s" % (segodnya.isoformat(), r["poiskovik"], tsifry, SLOVA[r["kod"]], put_fayla)


def _json(obj):
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, (set, tuple)):
        return list(obj)
    raise TypeError(type(obj))


def zapusk(a):
    segodnya = tablicy.data_iz(a.segodnya) if a.segodnya else date.today()
    baza = Path(a.baza) if a.baza else None
    seo = baza / "seo" if baza else Path(a.zhurnal).resolve().parent
    put_zhurnala = Path(a.zhurnal) if a.zhurnal else seo / "zhurnal-pravok.md"
    papka = Path(a.papka) if a.papka else seo / "zamery"

    pravki, karty = sroki_zamerov.razobrat_vse(put_zhurnala.read_text(encoding="utf-8"))
    sost = [sroki_zamerov.sostoyanie(p, segodnya) for p in pravki]
    dannye = {}
    for pk, faily in (("Яндекс", a.yandex), ("Google", a.google)):
        if faily:
            dannye[pk] = zagruzit(faily, a.brend)

    vykladki = {}  # все выкладки журнала, ремонт тоже: по ним видно, какую контрольную страницу правили
    for s in sost:
        for u in s["adresa"] if s["vylozheno"] else ():
            vykladki.setdefault(tablicy.klyuch_adresa(u), []).append((s["nomer"], s["vylozheno"], s["robot"]))

    pakety, ne_vnesli = {}, {}
    for p, s in zip(pravki, sost):
        if not s["paket"] or s["bez_zamera"]:
            continue
        if a.paket and s["paket"] not in a.paket:
            continue
        if s["zakryta"] and not s["vylozheno"]:  # «снята»: проект не внёс, судим внесённое
            ne_vnesli.setdefault(s["paket"], set()).update(tablicy.klyuch_adresa(u) for u in s["adresa"])
            continue
        if not a.paket and s["zakryta"]:
            continue
        z = pakety.setdefault(s["paket"], {"nomer": s["paket"], "pravki": [], "stranicy": [], "kontrol": [],
                                           "vylozheno": None, "robot": {}, "poiskoviki": [], "dni": s["dni"],
                                           "tip": s["tip"]})
        z["pravki"].append((p, s))
        z["stranicy"] += s["adresa"] + sroki_zamerov.adresa_iz(sroki_zamerov.pole(p, "Страницы пакета"))
        z["kontrol"] += sroki_zamerov.adresa_iz(sroki_zamerov.pole(p, "Контрольные страницы") or
                                                sroki_zamerov.pole(p, "Контрольные URL"))
        if s["vylozheno"]:
            z["vylozheno"] = min(z["vylozheno"] or s["vylozheno"], s["vylozheno"])
        for pk in s["poiskoviki"]:
            if pk not in z["poiskoviki"]:
                z["poiskoviki"].append(pk)
    for z in pakety.values():
        vyl = [s for _, s in z["pravki"] if s["vylozheno"]]
        z["ne_vnesli"] = [s["nomer"] for _, s in z["pravki"] if not s["vylozheno"]] if vyl else []
        for pk in z["poiskoviki"]:
            nuzhen = [s for s in vyl if pk in s["poiskoviki"]]
            daty = [s["robot"].get(pk) for s in nuzhen]
            z["robot"][pk] = max(daty) if nuzhen and all(daty) and len(nuzhen) == len(
                [s for _, s in z["pravki"] if pk in s["poiskoviki"]]) else None
        vnesli = {tablicy.klyuch_adresa(u) for _, s in z["pravki"] for u in s["adresa"]}
        z["klyuchi"] = {tablicy.klyuch_adresa(u) for u in z["stranicy"]} - (ne_vnesli.get(z["nomer"], set()) - vnesli)
        z["kontrol_klyuchi"] = {tablicy.klyuch_adresa(u) for u in z["kontrol"]} - z["klyuchi"]
        z["kontrol_pravki"] = {k: vykladki[k] for k in z["kontrol_klyuchi"] if k in vykladki}

    bez_paketa = [{"nomer": s["nomer"], "stranica": s["stranica"], "vylozheno": s["vylozheno"]}
                  for p, s in zip(pravki, sost)
                  if not a.paket and s["vylozheno"] and not s["zakryta"] and not s["bez_zamera"]
                  and not p["polya"].get("Пакет", "").strip()]

    vse, izmeneniya, trevoga = [], [], False
    for nomer in sorted(pakety, key=lambda x: int(x.split("-")[1])):
        z = pakety[nomer]
        sroki = [n for n in (a.srok or z["dni"]) if a.srok or n != 14]
        for n in sroki:
            rezultaty = [sudit(z, pk, n, segodnya, dannye, a.sobytiya) for pk in z["poiskoviki"]]
            imya = "PK-%s_D%d.json" % (nomer.split("-")[1], n)
            put_fayla = papka / imya
            otnositelno = "zamery/" + imya
            gotovye = [r for r in rezultaty if r["kod"] in ITOGOVYE]
            zapis = {
                "paket": nomer, "srok": "D+%d" % n, "snyato": segodnya, "tip": z["tip"],
                "vylozheno": z["vylozheno"], "robot_uvidel": z["robot"],
                "stranicy_paketa": sorted(z["klyuchi"]), "kontrolnye": sorted(z["kontrol_klyuchi"]),
                "gipoteza": sroki_zamerov.pole(z["pravki"][0][0], "Гипотеза пакета"),
                "uslovie_otkata": sroki_zamerov.pole(z["pravki"][0][0], "Условие отката"),
                "prognozy": {p["nomer"]: p["polya"].get("Прогноз", "") for p, _ in z["pravki"]},
                "dannye": {pk: list(f or []) for pk, f in (("Яндекс", a.yandex), ("Google", a.google))},
                "sobytiya_faily": list(a.sobytiya or []),
                "poiskoviki": {r["poiskovik"]: r for r in rezultaty},
                "stroki_zhurnala": [stroka_zhurnala(r, otnositelno, segodnya) for r in gotovye],
            }
            if gotovye:
                papka.mkdir(parents=True, exist_ok=True)
                with open(put_fayla, "w", encoding="utf-8") as f:
                    json.dump(zapis, f, ensure_ascii=False, indent=1, default=_json)
                zapis["fayl"] = str(put_fayla)
            vse.append(zapis)
            for r in gotovye:
                if r.get("otkat_po_umolchaniyu"):
                    trevoga = True
                izmeneniya += zapisi_zhurnala(karty.get(nomer), z["pravki"], n, r["poiskovik"],
                                              stroka_zhurnala(r, otnositelno, segodnya), segodnya)

    zapisano = []
    if a.zapisat and izmeneniya:
        zapisano = zhurnal.zapisat_fayl(put_zhurnala, izmeneniya)

    if a.json:
        print(json.dumps({"segodnya": segodnya, "pakety": vse, "bez_paketa": bez_paketa, "zapisano": zapisano},
                         ensure_ascii=False, indent=1, default=_json))
        return 3 if trevoga else 0
    ne_sudim = ("Выложены, а поле «Пакет» пустое, их скрипт не судит: %s. Нужен вывод: заведи карточку ПК-N с "
                "контрольными страницами (пакет бывает и из одной правки) и впиши номер в правки; не нужен: «Пакет: нет»." %
                ", ".join("%s %s" % (z["nomer"], z["stranica"]) for z in bez_paketa)) if bez_paketa else ""
    if not vse:
        print("Пакетов для суда нет (нет правок с «Пакет: ПК-N» или все закрыты).")
        if ne_sudim:
            print(ne_sudim)
        return 0
    for zp in vse:
        print("%s, %s (тип: %s, выложено %s):" % (zp["paket"], zp["srok"], zp["tip"], zp["vylozheno"] or "?"))
        print("  страниц пакета %d, контрольных %d%s" % (
            len(zp["stranicy_paketa"]), len(zp["kontrolnye"]),
            " (меньше %d: «мало данных»)" % zamer.MIN_KONTROL if len(zp["kontrolnye"]) < zamer.MIN_KONTROL else ""))
        for pk, r in zp["poiskoviki"].items():
            print("  %s: %s (%s)" % (pk, SLOVA[r["kod"]], r.get("prichina", "")))
            if r.get("metrika"):
                p, k = r["summy"]["paket"], r["summy"]["kontrol"]
                m = r["metrika"]
                print("    окна: до %s..%s, после %s..%s; судим по %s (%s)" % (
                    r["okna"]["do"][0], r["okna"]["do"][1], r["okna"]["posle"][0], r["okna"]["posle"][1],
                    "кликам" if m == "kliki" else "показам", r["porog"]))
                print("    пакет %s → %s (z %s), контроль %s → %s (z %s), разность разностей %s (z %s)" % (
                    p["do"][m], p["posle"][m], r["paket"]["z"], k["do"][m], k["posle"][m], r["kontrol"]["z"],
                    r["did"]["did"], r["did"]["z"]))
                if r.get("placebo"):
                    print("    плацебо: z %s" % r["placebo"]["z"])
                if r.get("otkat_po_umolchaniyu"):
                    print("    условие отката по умолчанию сработало: пакет на треть ниже «до» при |z| ≥ 2. "
                          "Сверь с условием журнала: %s" % (zp["uslovie_otkata"] or "не записано"))
            for zm in r.get("zamechaniya", []):
                print("    замечание: " + zm)
        for s in zp["stroki_zhurnala"]:
            print("  в журнал D+N: " + s)
        if zp.get("fayl"):
            print("  файл: " + zp["fayl"])
    print("Итог журнала («сбылось / не сбылось») решает сравнение вердикта с прогнозом журнала (он в файле замера).")
    for s in zapisano:
        print("журнал: " + s)
    if izmeneniya and not a.zapisat:
        print("Без --zapisat строки в журнал не записаны.")
    if ne_sudim:
        print(ne_sudim)
    return 3 if trevoga else 0


def zapisi_zhurnala(karta, pravki_paketa, n, pk, stroka, segodnya):
    """Куда и как писать D+N: карточка пакета и правки, где в поле план или замер другого поисковика."""
    pole = "D+%d" % n
    rez = []

    def kak(bylo):
        otm = sroki_zamerov.otmetka_polya(bylo, segodnya)
        if otm is None:
            return "esli_pusto"
        if otm["vid"] == "план":
            return "zamenit"
        if otm["poiskoviki"] and pk not in otm["poiskoviki"]:
            return "dopisat"
        return None

    if karta is not None:
        rezhim = kak(karta["polya"].get(pole, ""))
        if rezhim:
            rez.append((karta["nomer"], pole, stroka, rezhim, ("Тип и срок", "Условие отката")))
    for p, _ in pravki_paketa:
        svoe = p["polya"].get(pole, "").strip()
        if not svoe and karta is not None:
            continue  # правка возьмёт поле из карточки
        rezhim = kak(svoe)
        if rezhim:
            rez.append((p["nomer"], pole, stroka, rezhim, ("Робот увидел",)))
    return rez


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Суд пакета правок против контрольных страниц (D+28, D+56, D+90).")
    ap.add_argument("--baza", help="папка базы клиники (в ней seo/)")
    ap.add_argument("--zhurnal", help="журнал правок (по умолчанию <база>/seo/zhurnal-pravok.md)")
    ap.add_argument("--paket", action="append", help="номер пакета ПК-N (можно несколько); по умолчанию все открытые")
    ap.add_argument("--srok", type=int, action="append", help="D+N: 28, 56 или 90 (по умолчанию все сроки пакета, кроме D+14)")
    ap.add_argument("--yandex", nargs="+", help="дневные ряды Яндекса «дата × страница»")
    ap.add_argument("--google", nargs="+", help="дневные ряды Google «дата × страница» (gsc.py perf --dims date,page)")
    ap.add_argument("--sobytiya", nargs="+", help="sobytiya.csv: общий агентства и клиники")
    ap.add_argument("--brend", action="append", help="маска бренда (регулярное выражение из профиля), если в ряду есть запросы")
    ap.add_argument("--papka", help="куда класть файлы замеров (по умолчанию <база>/seo/zamery)")
    ap.add_argument("--segodnya", help="дата ГГГГ-ММ-ДД (по умолчанию сегодня)")
    ap.add_argument("--zapisat", action="store_true", help="записать строку замера в поле D+N журнала")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not a.baza and not a.zhurnal:
        ap.error("нужна --baza или --zhurnal")
    if a.segodnya and not tablicy.data_iz(a.segodnya):
        ap.error("--segodnya: нужна дата ГГГГ-ММ-ДД")
    return zapusk(a)


if __name__ == "__main__":
    sys.exit(main())
