#!/usr/bin/env python3
"""Монитор внедрения: сверяет страницы с прошлым снимком и ставит «Выложено».

Скрипт без модели, запускается в начале каждого запроса по сайту. Что смотрит:
- эталонные страницы (seo/etalon-url.tsv или список адресов);
- страницы правок, которые стоят в ТЗ и ещё не выложены;
- страницы пакетов на замере и их контрольные страницы (из журнала правок).

Что делает:
1. Снимает страницы через sverka_stranic.py (код, редиректы, title, H1,
   description, canonical, noindex и X-Robots-Tag, robots.txt, слова,
   внутренние ссылки, цены, формы, подзаголовки) и кладёт снимок дня
   seo/dannye/monitor/ГГГГ-ММ-ДД.tsv. Там же смотрит срок сертификата https:
   истёк или выдан другому адресу, это красное; осталось мало дней, жёлтое.
2. Сравнивает с прошлым снимком: дрейф красный (поломка: код, noindex,
   robots.txt, canonical, редирект, пропал H1, цены или форма) и жёлтый
   (title, description, слова ±50 %, ссылки ±25 %, пропала треть
   подзаголовков, всё вне ТЗ). Изменение на
   странице правки из ТЗ идёт в сведения. Смена title или H1 у страницы
   топ-5, правка контрольной страницы или страницы пакета до даты открытия:
   инцидент (замер под угрозой), руководителю сразу.
3. Для каждой правки в ТЗ проверяет поле «Признаки» (journal или пункт ТЗ
   по полю журнала «ТЗ:»): все сошлись, правка выложена. С --zapisat ставит в
   журнал «Выложено» (дата из отметки проекта в ТЗ или «не позже» дня
   сверки), «Кто поставил «Выложено»» и статус «выложена».
   Сошлись не все: «внесено иначе или частично», смотрит человек.
   Признаков нет: строка «без признаков», смотрит человек. В заголовке
   правки нет одного адреса страницы: «не проверено», карточку дописать.
   Признак, верный ещё до правки, ничего не доказывает: в день задания
   монитор запоминает, что уже верно, и такие признаки дальше не считает.
4. Называет страницы, которые прямо сейчас закрыты от поиска или не
   открываются, даже если прошлого снимка нет.
Сайт не отвечает почти целиком (90 % страниц и больше) или ни одной страницы не
открывали (нет адреса сайта, списка страниц и правок с адресом): снимок не
сохраняется и журнал не трогается, иначе следующий запрос сравнил бы сайт со
сбоем сети или с пустотой.

Код возврата: 0 спокойно, 3 есть красное или инцидент либо сайт не проверен
(сказать руководителю первой строкой ответа), 2 ошибка вызова.

Примеры:
  python monitor_vnedreniya.py --baza <база клиники> --zapisat
  python monitor_vnedreniya.py --baza <база> --top5 <база>/seo/dannye/2026-12/api-14/yandex-stranicy-14dn.tsv
  python monitor_vnedreniya.py --zhurnal zhurnal-pravok.md --etalon adresa.txt --sayt https://example.ru --papka cache/monitor
"""
import argparse
import csv
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sroki_zamerov  # noqa: E402
import sverka_stranic  # noqa: E402
from lib import priznaki as pr  # noqa: E402
from lib import sertifikat  # noqa: E402
from lib import tablicy  # noqa: E402
from lib import tz as tz_lib  # noqa: E402
from lib import zhurnal  # noqa: E402

KRASNOE, INCIDENT, ZHELTOE, SVEDENIYA = "красное", "инцидент", "жёлтое", "сведения"
PORYADOK = {KRASNOE: 0, INCIDENT: 1, ZHELTOE: 2, SVEDENIYA: 3}
SNIMOK = re.compile(r"^(\d{4}-\d{2}-\d{2})\.tsv$")
DATA_OTMETKI = re.compile(r"выложено\s+(\d{4}-\d{2}-\d{2})", re.I)
SAYT_MOLCHIT = 0.9  # такая доля страниц без ответа: сайт отсюда не открывается, снимка нет
NE_POKAZYVAYUT = ("kod", "pokaz", "ssylka", "telefon")  # чаще верны и до правки: по ним не видно, что её начали
ZAKRYTO = ("запрет индексации", "robots.txt закрывает", "canonical на другой адрес", "ответ ", "не открылась",
           "страницы нет")  # замечания: в поиске страницы нет
IMYA_NE_KUPLENO = re.compile(r"\bне\s+(?:куплен|выбран|оформлен|зарегистрирован)|\bещ[её]\s+нет\b", re.I)
IMYA_SOVET = re.compile(r"\bнет\b|\bсовет|\bвариант|\bпредлага|\bдумаем|\bхотим", re.I)  # слова до имени
BEZ_ADRESA = "в заголовке правки нет одного адреса страницы: допиши карточку (модуль 03, «Карточки старого образца»)"


def _soderzhanie(pole):
    """Поле дрейфа про содержание страницы (а не про поломку)."""
    return pole in ("title", "H1", "description") or pole.startswith(
        ("слов в тексте", "внутренних ссылок", "пропали подзаголовки"))


def sayt_iz_profilya(seo):
    """Адрес сайта из профиля. Имя ещё не купили («нет, совет: …») -> "": такое имя может быть чужим сайтом."""
    put = Path(seo) / "profil.md"
    if not put.exists():
        return ""
    for s in put.read_text(encoding="utf-8").splitlines():
        if "Домен и главное зеркало" in s:
            skazano = s.split(":", 1)[-1]
            m = re.search(r"https?://[^\s,;]+|\b[\w.-]+\.[a-zа-я]{2,}\b", skazano, re.I)
            if m and not IMYA_NE_KUPLENO.search(skazano) and not IMYA_SOVET.search(skazano[:m.start()]):
                return m.group(0)
    return ""


def priznaki_pravki(pravka, seo):
    """Признаки правки: поле журнала или пункт ТЗ. -> (текст, откуда, отметка проекта)."""
    tekst = pravka["polya"].get("Признаки", "").strip()
    punkt, _ = tz_lib.punkt_po_ssylke(pravka["polya"].get("ТЗ", ""), seo, pravka["nomer"])
    otmetka = punkt["polya"].get("Отметка проекта", "") if punkt else ""
    if tekst:
        return tekst, "журнал", otmetka
    if punkt and punkt["polya"].get("Признаки", "").strip():
        return punkt["polya"]["Признаки"].strip(), "ТЗ", otmetka
    return "", "", otmetka


def sobrat(pravki, sost, segodnya):
    """Журнал -> (открытые правки в ТЗ, страницы пакетов на замере, контрольные страницы)."""
    v_tz, na_zamere, kontrol = [], {}, {}
    otkrytye_pakety = set()
    for p, s in zip(pravki, sost):
        if s["zakryta"] or s["bez_zamera"]:
            continue
        if s["vylozheno"] is None:
            if not s["vylozheno_neizvestno"] and sroki_zamerov.V_TZ.search(s["status"]):
                v_tz.append((p, s))
            continue
        if s["paket"]:
            otkrytye_pakety.add(s["paket"])
        if s["otkryta_s"] and s["otkryta_s"] > segodnya:
            for a in s["adresa"] + sroki_zamerov.adresa_iz(sroki_zamerov.pole(p, "Страницы пакета")):
                k = tablicy.klyuch_adresa(a)
                na_zamere[k] = {"url": a, "do": max(na_zamere.get(k, {}).get("do", s["otkryta_s"]), s["otkryta_s"]),
                                "paket": s["paket"] or s["nomer"]}
    for p, s in zip(pravki, sost):
        if s["paket"] in otkrytye_pakety:
            tekst = sroki_zamerov.pole(p, "Контрольные страницы") or sroki_zamerov.pole(p, "Контрольные URL")
            for a in sroki_zamerov.adresa_iz(tekst):
                kontrol.setdefault(tablicy.klyuch_adresa(a), {"url": a, "paket": s["paket"]})
    return v_tz, na_zamere, kontrol


def _nepolnyy(snimok):
    """Сводка снимка говорит «обход неполный». Сводки нет или она не читается: снимок годен."""
    try:
        return bool(json.loads(snimok.with_suffix(".json").read_text(encoding="utf-8")).get("obhod_nepolnyy"))
    except (OSError, ValueError, AttributeError):
        return False


def proshlyy_snimok(papka, segodnya):
    """Последний снимок до сегодняшнего. Неполный обход берём, только если полного нет: в нём сбой, а не сайт."""
    snimki = sorted((f for f in Path(papka).glob("*.tsv")
                     if SNIMOK.match(f.name) and SNIMOK.match(f.name).group(1) < segodnya.isoformat()),
                    key=lambda f: f.name, reverse=True)
    return next((f for f in snimki if not _nepolnyy(f)), snimki[0] if snimki else None)


def klassificirovat(izm, v_tz_po_klyuchu, top5, kontrol, na_zamere):
    """Дрейф sverka_stranic.drejf -> тот же список с уровнем монитора и пояснением klass."""
    rez = []
    for x in izm:
        x = dict(x)
        k = tablicy.klyuch_adresa(x["url"])
        x["klass"] = ""
        if x["uroven"] == sverka_stranic.KRASNOE:
            x["uroven"] = KRASNOE
        elif _soderzhanie(x["pole"]) and k in v_tz_po_klyuchu:
            x["uroven"], x["klass"] = SVEDENIYA, "по ТЗ: " + ", ".join(v_tz_po_klyuchu[k])
        elif x["pole"] in ("title", "H1") and k in top5:
            x["uroven"], x["klass"] = INCIDENT, "топ-5: title и H1 не трогаем"
        elif _soderzhanie(x["pole"]) and k in kontrol:
            x["uroven"], x["klass"] = INCIDENT, "контрольная страница %s изменилась: замер под угрозой" % kontrol[k]["paket"]
        elif _soderzhanie(x["pole"]) and k in na_zamere:
            x["uroven"], x["klass"] = INCIDENT, "страница %s на замере до %s: правка смешает замер" % (
                na_zamere[k]["paket"], na_zamere[k]["do"].isoformat())
        elif x["uroven"] == sverka_stranic.ZHELTOE and _soderzhanie(x["pole"]):
            x["klass"] = "вне ТЗ: записать в журнал «изменение не по ТЗ»"
        rez.append(x)
    rez.sort(key=lambda x: (PORYADOK.get(x["uroven"], 9), x["url"]))
    return rez


def znachenie_vylozheno(otmetka, segodnya):
    """Что писать в «Выложено»: дата из отметки проекта, если она есть и не в будущем, иначе «не позже»."""
    m = DATA_OTMETKI.search(otmetka or "")
    if m:
        d = tablicy.data_iz(m.group(1))
        if d and d <= segodnya:
            return "%s (отметка проекта, признаки совпали при сверке)" % d.isoformat()
    return "не позже %s (monitor_vnedreniya.py: признаки совпали)" % segodnya.isoformat()


def bylo_do_pravok(*snimki):
    """{номер правки: {признак: был ли верен до неё}} из сводок прошлых сверок; последняя важнее."""
    itog = {}
    for snimok in snimki:
        try:
            itog.update(json.loads(snimok.with_suffix(".json").read_text(encoding="utf-8")).get("do_pravki") or {})
        except (OSError, ValueError, AttributeError):  # снимка нет, сводки нет или она старая
            pass
    return itog


def nachata(spisok_pr, itogi, do):
    """Начали ли вносить: верен хоть один признак, который до правки верен не был."""
    for p, x in zip(spisok_pr, itogi):
        bylo = do.get(p["ishodnik"])
        if x["ok"] is True and (bylo is False or bylo is None and p["vid"] not in NE_POKAZYVAYUT):
            return True
    return False


def zakrytye(stroki, v_tz_po_klyuchu):
    """Страницы, которых сейчас нет в поиске: закрыты или не открываются. С номером правки, если она в ТЗ."""
    rez = []
    for s in stroki:
        prichiny = [z for z in (s["zamechaniya"] or "").split("; ") if z.startswith(ZAKRYTO)]
        if prichiny:
            rez.append({"url": s["url"], "prichina": "; ".join(prichiny),
                        "v_tz": v_tz_po_klyuchu.get(tablicy.klyuch_adresa(s["url"]), [])})
    return rez


def zapusk(a, proverit=sverka_stranic.proverit, srok=None, podlozhnye=None):
    if proverit is sverka_stranic.proverit:  # со своей проверкой страниц (тесты) в сеть не ходим
        srok, podlozhnye = srok or sertifikat.srok, podlozhnye or sverka_stranic.otmetit_podlozhnye
    segodnya = tablicy.data_iz(a.segodnya) if a.segodnya else date.today()
    baza = Path(a.baza) if a.baza else None
    seo = baza / "seo" if baza else (Path(a.zhurnal).resolve().parent if a.zhurnal else Path("."))
    put_zhurnala = Path(a.zhurnal) if a.zhurnal else seo / "zhurnal-pravok.md"
    papka = Path(a.papka) if a.papka else seo / "dannye" / "monitor"
    put_etalona = Path(a.etalon) if a.etalon else (seo / "etalon-url.tsv")
    sayt = a.sayt or sayt_iz_profilya(seo)

    pravki = sroki_zamerov.razobrat(put_zhurnala.read_text(encoding="utf-8")) if put_zhurnala.exists() else []
    sost = [sroki_zamerov.sostoyanie(p, segodnya) for p in pravki]
    v_tz, na_zamere, kontrol = sobrat(pravki, sost, segodnya)
    top5 = tablicy.top5(a.top5) if a.top5 else set()

    nablyudaem = {}  # ключ -> {"url", "roli"}

    def dobavit(url, rol):
        k = tablicy.klyuch_adresa(url)
        if not k:
            return
        z = nablyudaem.setdefault(k, {"url": tablicy.polnyy_adres(url, sayt), "roli": []})
        if re.match(r"^https?://", url, re.I) and not re.match(r"^https?://", z["url"], re.I):
            z["url"] = url
        if rol not in z["roli"]:
            z["roli"].append(rol)

    etalon = []
    if put_etalona.exists():
        etalon, _, _ = tablicy.adresa_iz_spiska(put_etalona)
        for u in etalon:
            dobavit(u, "эталон")
            if not sayt and re.match(r"^https?://", u):
                sayt = re.match(r"^https?://[^/]+", u).group(0)
    v_tz_po_klyuchu = {}
    for p, s in v_tz:
        if s["adres"]:
            dobavit(s["adres"], "ТЗ " + s["nomer"])
            v_tz_po_klyuchu.setdefault(tablicy.klyuch_adresa(s["adres"]), []).append(s["nomer"])
    for k, z in na_zamere.items():
        dobavit(z["url"], "пакет " + z["paket"])
    for k, z in kontrol.items():
        dobavit(z["url"], "контроль " + z["paket"])
    for z in nablyudaem.values():  # адрес страницы переписан на полный после того, как стал известен сайт
        if not re.match(r"^https?://", z["url"], re.I):
            z["url"] = tablicy.polnyy_adres(z["url"], sayt)

    bez_sayta = [z for z in nablyudaem.values() if not re.match(r"^https?://", z["url"], re.I)]
    if bez_sayta:
        print("Адрес сайта неизвестен (--sayt или «Домен и главное зеркало» в профиле): пропускаю %d путей: %s" % (
            len(bez_sayta), ", ".join(z["url"] for z in bez_sayta[:5])))
    spisok = [z for z in nablyudaem.values() if re.match(r"^https?://", z["url"], re.I)][:a.max]

    sert = srok(sayt, segodnya) if srok and sayt and spisok else None
    stroka_serta = "  [%s] %s" % (sert["uroven"], sert["tekst"]) if sert and sert["uroven"] else ""
    krasnyy_sert = bool(sert and sert["uroven"] == sertifikat.KRASNOE)

    robots_kesh = None if a.bez_robots else {}
    stroki, po_klyuchu = [], {}
    for i, z in enumerate(spisok):
        if i and a.delay:
            time.sleep(a.delay)
        s = proverit(z["url"], a.timeout, robots_kesh=robots_kesh)
        s["url"] = z["url"]
        stroki.append(s)
        po_klyuchu[tablicy.klyuch_adresa(z["url"])] = s

    if not stroki:
        print("Ни одной страницы не открывали, снимка нет: %s." % (
            "неизвестен адрес сайта" if bez_sayta else
            "в журнале нет правок с адресом страницы, списка страниц тоже нет. Дай его: --etalon <файл с адресами>"))
        for _, s in v_tz:
            if not s["adres"]:
                print("Не проверено: %s %s | %s" % (s["nomer"], s["stranica"], BEZ_ADRESA))
        return 3

    dolya, nepolnyy = sverka_stranic.obhod_nepolnyy(stroki)
    if dolya >= SAYT_MOLCHIT:
        print("Сайт с этого компьютера не открывается: без ответа %.0f%% страниц из %d. Снимок не сохранён, журнал не "
              "тронут." % (100 * dolya, len(stroki)))
        if stroka_serta:
            print(stroka_serta)
        print("Проверь сайт с другого компьютера или из браузера. Там открывается: сверку сделать там. "
              "Не открывается нигде: это красное, руководителю сразу.")
        return 3

    na_vydumannyy = podlozhnye(stroki, a.timeout) if podlozhnye else {}
    papka.mkdir(parents=True, exist_ok=True)
    put_snimka = papka / ("%s.tsv" % segodnya.isoformat())
    prev = proshlyy_snimok(papka, segodnya)
    do_pravki = bylo_do_pravok(prev, put_snimka)  # сегодня уже сверяли: утренняя сводка тоже нужна
    with open(put_snimka, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=sverka_stranic.POLYA, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(stroki)
    if robots_kesh is not None:
        with open(put_snimka.with_suffix(".robots.json"), "w", encoding="utf-8") as f:
            json.dump({sayt_: {"kod": r["kod"], "status": r["status"], "tekst": r["tekst"]}
                       for sayt_, r in robots_kesh.items()}, f, ensure_ascii=False, indent=1)

    drejf = []
    izm_robots = {}
    if prev:
        # Сравниваем только страницы, которые наблюдаем сегодня: правка ушла из ТЗ или пакет закрыт,
        # и страница выпала из списка; это не дрейф сайта.
        nashi = set(po_klyuchu)
        starye = {u: r for u, r in sverka_stranic.prochitat_tsv(prev).items() if tablicy.klyuch_adresa(u) in nashi}
        drejf = klassificirovat(sverka_stranic.drejf(stroki, starye), v_tz_po_klyuchu, top5, kontrol, na_zamere)
        st_robots = prev.with_suffix(".robots.json")
        if robots_kesh is not None and st_robots.exists():
            with open(st_robots, encoding="utf-8") as f:
                izm_robots = sverka_stranic.drejf_robots(robots_kesh, json.load(f))
    with open(put_snimka.with_suffix(".drejf.tsv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["uroven", "url", "pole", "bylo", "stalo", "klass"], delimiter="\t",
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(drejf)

    vylozheny, inache, zhdut, bez_priznakov, ne_otkrylis = [], [], [], [], []
    izmeneniya = []
    for p, s in v_tz:
        tekst, otkuda, otmetka = priznaki_pravki(p, seo)
        stranica = po_klyuchu.get(tablicy.klyuch_adresa(s["adres"])) if s["adres"] else None
        zapis = {"nomer": s["nomer"], "stranica": s["stranica"], "zhdet_dney": s["zhdet_dney"], "otkuda": otkuda}
        if not tekst:
            bez_priznakov.append(zapis)
            continue
        spisok_pr, oshibki = pr.razobrat(tekst)
        if oshibki or not spisok_pr:
            zapis["oshibki"] = oshibki or ["признаков не найдено"]
            bez_priznakov.append(zapis)
            continue
        if stranica is None:
            zapis["prichina"] = "страница не снята (нет адреса сайта или лимит --max)" if s["adres"] else BEZ_ADRESA
            ne_otkrylis.append(zapis)
            continue
        itogi = pr.proverit(spisok_pr, stranica)
        zapis["itogi"] = itogi
        if s["zhdet_dney"] == 0 and s["nomer"] not in do_pravki and all(x["ok"] is not None for x in itogi):
            do_pravki[s["nomer"]] = {x["priznak"]: x["ok"] for x in itogi}  # день задания: так было до правки
        do = do_pravki.get(s["nomer"], {})
        if any(x["ok"] is None for x in itogi):
            zapis["prichina"] = "; ".join(x["fakt"] for x in itogi if x["ok"] is None)[:200]
            ne_otkrylis.append(zapis)
        elif all(x["ok"] is True and do.get(x["priznak"]) for x in itogi):
            zapis["prichina"] = ("признаки сошлись, но они были верны уже в день задания; внесено: поставь «Выложено» "
                                 "сам, не внесено: замени признаки")
            bez_priznakov.append(zapis)
        elif all(x["ok"] is True for x in itogi):
            zapis["vylozheno"] = znachenie_vylozheno(otmetka, segodnya)
            vylozheny.append(zapis)
            izmeneniya += [
                (s["nomer"], "Выложено", zapis["vylozheno"], "esli_pusto", ()),
                (s["nomer"], "Кто поставил «Выложено»", "monitor_vnedreniya.py %s" % segodnya.isoformat(),
                 "esli_pusto", ("Выложено",)),
            ]
            if sroki_zamerov.V_TZ.search(s["status"]):
                izmeneniya.append((s["nomer"], "Статус", "выложена", "zamenit", ()))
        elif nachata(spisok_pr, itogi, do):
            inache.append(zapis)
        else:
            zhdut.append(zapis)

    zapisano = []
    if a.zapisat and izmeneniya and put_zhurnala.exists():
        zapisano = zhurnal.zapisat_fayl(put_zhurnala, izmeneniya)

    zakryto = zakrytye(stroki, v_tz_po_klyuchu)
    schet = {u: sum(1 for x in drejf if x["uroven"] == u) for u in PORYADOK}
    svodka = {
        "data": segodnya.isoformat(), "stranic": len(stroki), "etalon": len(etalon),
        "proshlyy_snimok": prev.name if prev else None, "obhod_nepolnyy": nepolnyy,
        "dolya_bez_otveta": round(dolya, 3), "drejf": schet,
        "vylozheno": vylozheny, "inache": inache, "zhdut": zhdut,
        "bez_priznakov": bez_priznakov, "ne_otkrylis": ne_otkrylis,
        "zakryto": zakryto, "na_vydumannyy_adres": na_vydumannyy,
        "do_pravki": {s["nomer"]: do_pravki[s["nomer"]] for _, s in v_tz if s["nomer"] in do_pravki},
        "zapisano_v_zhurnal": zapisano, "robots_izmenilsya": sorted(izm_robots), "sertifikat": sert,
        # Уже закрытая страница: тревога один раз, при первом знакомстве. Дальше её напоминает строка «Закрыто».
        "trevoga": bool(schet[KRASNOE] or schet[INCIDENT] or krasnyy_sert or zakryto and not prev),
    }
    with open(put_snimka.with_suffix(".json"), "w", encoding="utf-8") as f:
        json.dump(svodka, f, ensure_ascii=False, indent=1, default=str)

    print("Монитор внедрения, %s: страниц %d (эталон %d, правок в ТЗ %d, страниц на замере %d, контрольных %d)%s." % (
        segodnya.isoformat(), len(stroki), len(etalon), len(v_tz), len(na_zamere), len(kontrol),
        "" if prev else "; прошлого снимка нет, сравнивать начнём со следующего запроса"))
    if nepolnyy:
        print("Обход неполный: %.0f%% страниц без ответа. Дрейф по кодам может быть сбоем сети, повторить." % (100 * dolya))
    if zakryto:
        print("Сейчас закрыто от поиска или не открывается: %d из %d страниц" % (len(zakryto), len(stroki)))
    for s in sverka_stranic.tekst_podlozhnyh(na_vydumannyy):
        print(s)
    print("%s: красное %d | инциденты %d | жёлтое %d | выложено сейчас %d | внесено иначе %d | ждут выкладки %d | без признаков %d" % (
        "Изменилось с прошлого раза" if prev else "Сравнивать пока не с чем",
        schet[KRASNOE], schet[INCIDENT], schet[ZHELTOE], len(vylozheny), len(inache), len(zhdut), len(bez_priznakov)))
    for x in [d for d in drejf if d["uroven"] in (KRASNOE, INCIDENT, ZHELTOE)][:25]:
        print("  [%s] %s | %s: «%s» -> «%s»%s" % (x["uroven"], x["url"], x["pole"], x["bylo"][:70], x["stalo"][:70],
                                                 " | " + x["klass"] if x["klass"] else ""))
    for z in zakryto[:15]:
        print("  Закрыто от поиска или не открывается: %s | %s%s" % (
            z["url"], z["prichina"], " | в ТЗ " + ", ".join(z["v_tz"]) if z["v_tz"] else ""))
    if len(zakryto) > 15:
        print("  … ещё %d, все в %s" % (len(zakryto) - 15, put_snimka.with_suffix(".json").name))
    for sayt_, (dob, ubr) in izm_robots.items():
        print("  [жёлтое] robots.txt %s изменился: %s" % (sayt_, "; ".join(["+ " + s for s in dob] + ["- " + s for s in ubr])[:200]))
    if sert:
        print(stroka_serta or "%s%s" % (sert["tekst"][0].upper(), sert["tekst"][1:]))
    for z in vylozheny:
        print("Выложено: %s %s -> «Выложено: %s»%s" % (z["nomer"], z["stranica"], z["vylozheno"],
                                                       "" if a.zapisat else " (без --zapisat в журнал не записано)"))
    for z in inache:
        print("Внесено иначе или частично: %s %s | %s" % (z["nomer"], z["stranica"], "; ".join(
            "%s: %s" % (x["priznak"], x["fakt"]) for x in z["itogi"] if x["ok"] is not True)[:240]))
    for z in zhdut:
        print("Ждёт выкладки: %s %s%s" % (z["nomer"], z["stranica"],
                                         ", в ТЗ %d дн." % z["zhdet_dney"] if z["zhdet_dney"] is not None else ""))
    for z in bez_priznakov:
        poyasnenie = "непонятно: " + "; ".join(z["oshibki"]) if z.get("oshibki") else z.get("prichina")
        print("Без признаков, смотрит человек: %s %s%s" % (z["nomer"], z["stranica"],
                                                         " | " + poyasnenie if poyasnenie else ""))
    for z in ne_otkrylis:
        print("Не проверено: %s %s | %s" % (z["nomer"], z["stranica"], z.get("prichina", "")))
    if svodka["trevoga"]:
        print("Красное и инциденты: руководителю сразу (компас 3, «Сразу звать руководителя»); ремонт вне очереди.")
    print("Снимок: %s; дрейф: %s; сводка: %s" % (put_snimka, put_snimka.with_suffix(".drejf.tsv").name,
                                                 put_snimka.with_suffix(".json").name))
    return 3 if svodka["trevoga"] else 0


def main(argv=None, proverit=sverka_stranic.proverit):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Монитор внедрения правок и дрейфа страниц (только чтение сайта).")
    ap.add_argument("--baza", help="папка базы клиники (в ней seo/)")
    ap.add_argument("--zhurnal", help="журнал правок (по умолчанию <база>/seo/zhurnal-pravok.md)")
    ap.add_argument("--etalon", help="эталонные адреса: TSV со столбцом url или список (по умолчанию <база>/seo/etalon-url.tsv)")
    ap.add_argument("--top5", help="страницы топ-5: таблица с позицией (берутся позиции 1–5) или список адресов")
    ap.add_argument("--sayt", help="адрес сайта для путей из журнала (по умолчанию из профиля)")
    ap.add_argument("--papka", help="куда класть снимки (по умолчанию <база>/seo/dannye/monitor)")
    ap.add_argument("--segodnya", help="дата ГГГГ-ММ-ДД (по умолчанию сегодня)")
    ap.add_argument("--zapisat", action="store_true", help="поставить «Выложено» в журнал правок")
    ap.add_argument("--max", type=int, default=150, help="не больше стольких страниц")
    ap.add_argument("--delay", type=float, default=0.5)
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("--bez-robots", action="store_true", help="не читать robots.txt")
    a = ap.parse_args(argv)
    if not a.baza and not a.zhurnal and not a.etalon:
        ap.error("нужна --baza, или --zhurnal, или --etalon")
    if a.segodnya and not tablicy.data_iz(a.segodnya):
        ap.error("--segodnya: нужна дата ГГГГ-ММ-ДД")
    return zapusk(a, proverit)


if __name__ == "__main__":
    sys.exit(main())
