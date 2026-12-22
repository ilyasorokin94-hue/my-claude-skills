#!/usr/bin/env python3
"""Выгрузки кабинетов: манифест, статус данных, архив.

Кабинет бывает не загружен (NOT_LOADED), раздел пуст, доступа нет, а
Вебмастер хранит мониторинг запросов около 2 недель. Скрипт следит, чтобы
ни одна выгрузка не лежала молча пустой и ни одна не терялась.

  zapis     записать раздел выгрузки в manifest.json папки: источник, период,
            дата снятия, строк, первая и последняя дата в данных, статус,
            причина. Статус определяется по файлу, коду возврата и выводу
            скрипта (лог): ок, неполно, пусто, не загружены, нет доступа,
            ошибка, нет файла, пропущено.
  proverit  «Статус данных» по manifest.json и «Сверка с итогом кабинета»:
            показы по страницам против показов всего сайта за те же дни. Код
            возврата 0, если все разделы «ок» и сверка сошлась, и 3, если
            нет: такие цифры в отчёт не идут нулём, а при расхождении выводов
            по страницам и запросам Яндекса нет.
  arhiv     сложить выгрузки папки в архив клиники (по умолчанию
            seo/dannye/arhiv/ рядом с папкой). Дневные ряды склеиваются в
            один длинный ряд, остальное ложится копией с периодом. Правки
            задним числом (день из прошлой выгрузки сдвинулся больше чем на
            10%) видны: последние 14 дней перевыгрузить, выводов по ним не делать.

Примеры:
  python arhiv_dannyh.py zapis --papka <база>/seo/dannye/2026-12/api-14 \\
      --razdel yandex-zaprosy-po-dnyam --istochnik "Вебмастер API: queries_history.sh" \\
      --fayl yandex-vse-zaprosy-po-dnyam.tsv --s 2026-09-17 --po 2026-12-11 \\
      --log log/yandex-zaprosy-po-dnyam.txt --kod 0
  python arhiv_dannyh.py proverit --papka <база>/seo/dannye/2026-12/api-14
  python arhiv_dannyh.py arhiv --papka <база>/seo/dannye/2026-12/api-14
"""
import argparse
import csv
import hashlib
import json
import re
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

MANIFEST = "manifest.json"
STATUSY = {
    "ok": "ок",
    "nepolno": "неполно",
    "pusto": "пусто",
    "ne_zagruzheny": "не загружены",
    "net_dostupa": "нет доступа",
    "oshibka": "ошибка",
    "net_fayla": "нет файла",
    "propushcheno": "пропущено",
}
NE_ZAGRUZHEN = re.compile(r"NOT_LOADED|NOT_INDEXED", re.I)
NET_DOSTUPA = re.compile(r"HTTP 40[13]\b|ACCESS_DENIED|FORBIDDEN|PERMISSION|нет среди доступных|"
                         r"нет доступа|TOKEN not found|токена нет|invalid_grant|Unauthorized", re.I)
OSHIBKA = re.compile(r"^(?:Error|Ошибка|Traceback)|curl failed|Rate limit|HTTP [45]\d\d", re.I | re.M)
DATA_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}")
IMYA_DATY = {"date", "дата", "day", "день", "data"}
ZAPAS_DNEY = 3          # конец данных отстаёт от конца периода больше чем на 3 дня: неполно
OKNO_PEREPISI = 14      # кабинет догружает и правит последние дни: перевыгружаем 14 дней
PROPUSK_DNEY = 3        # нет трёх дней подряд и больше: пропуск между выгрузками, а не ноль
POROG_PEREPISI = 0.10   # день из прошлой выгрузки сдвинулся больше чем на 10%: правка задним числом
SAYT_PO_DNYAM = "yandex-zaprosy-po-dnyam"      # весь сайт: столбец shows
STRANICY_PO_DNYAM = "yandex-stranicy-po-dnyam"  # каждая страница: столбец impressions
STRANICY_SUMMY = "yandex-stranicy-14dn"         # та же выгрузка суммами: её читает разбор
SVERKA_OT, SVERKA_DO = 0.7, 1.3                 # доля показов по страницам от показов сайта


def _seychas():
    return datetime.now().replace(microsecond=0).isoformat()


def _data(tekst):
    try:
        return date.fromisoformat((tekst or "")[:10])
    except ValueError:
        return None


def prochitat_manifest(papka):
    put = Path(papka) / MANIFEST
    if put.exists():
        with open(put, encoding="utf-8") as f:
            return json.load(f)
    return {"versiya": 1, "sozdan": _seychas(), "razdely": []}


def zapisat_manifest(papka, manifest):
    manifest["obnovlen"] = _seychas()
    put = Path(papka) / MANIFEST
    vremennyy = put.with_suffix(".json.tmp")
    with open(vremennyy, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    vremennyy.replace(put)


def prochitat_tablicu(put):
    """TSV или CSV -> (заголовок, строки). BOM и пустые строки отбрасываются."""
    razdel = "," if str(put).lower().endswith(".csv") else "\t"
    with open(put, encoding="utf-8-sig", newline="") as f:
        stroki = [s for s in csv.reader(f, delimiter=razdel) if any(x.strip() for x in s)]
    if not stroki:
        return [], []
    return stroki[0], stroki[1:]


def kolonka_daty(zagolovok, stroki):
    """Номер столбца с датой (по имени или по значениям ГГГГ-ММ-ДД) или None."""
    for i, imya in enumerate(zagolovok):
        if imya.strip().lower() in IMYA_DATY:
            return i
    proba = stroki[:5]
    for i in range(len(zagolovok)):
        if proba and all(i < len(s) and DATA_ISO.match(s[i].strip()) for s in proba):
            return i
    return None


def chislo(x):
    try:
        return float(str(x).replace(",", ".").replace(" ", "").strip())
    except ValueError:
        return None


def ocenit_fayl(put, s=None, po=None):
    """Файл выгрузки -> {strok, pervaya_data, poslednyaya_data, status, prichina}."""
    rez = {"strok": None, "pervaya_data": None, "poslednyaya_data": None, "status": "ok", "prichina": ""}
    put = Path(put)
    if not put.exists():
        rez.update(status="net_fayla", prichina="файла нет: скрипт не отдал выгрузку")
        return rez
    if put.suffix.lower() not in (".tsv", ".csv"):
        tekst = put.read_text(encoding="utf-8", errors="replace").strip()
        rez["strok"] = len(tekst.splitlines())
        if not tekst:
            rez.update(status="pusto", prichina="файл пустой")
        return rez
    zagolovok, stroki = prochitat_tablicu(put)
    rez["strok"] = len(stroki)
    if not stroki:
        rez.update(status="pusto", prichina="только заголовок, строк нет" if zagolovok else "файл пустой")
        return rez
    i = kolonka_daty(zagolovok, stroki)
    if i is not None:
        daty = [d for d in (_data(r[i]) for r in stroki if i < len(r)) if d]
        if daty:
            rez["pervaya_data"], rez["poslednyaya_data"] = min(daty).isoformat(), max(daty).isoformat()
            if po and max(daty) < po - timedelta(days=ZAPAS_DNEY):
                rez.update(status="nepolno", prichina="данные по %s, период до %s: отчёт застыл или догружается" % (
                    max(daty).isoformat(), po.isoformat()))
            elif s and min(daty) > s + timedelta(days=ZAPAS_DNEY):
                rez.update(status="nepolno", prichina="данные с %s, период с %s: начала периода нет" % (
                    min(daty).isoformat(), s.isoformat()))
    return rez


def pervaya_stroka(regulyarka, tekst):
    for stroka in tekst.splitlines():
        if regulyarka.search(stroka):
            return stroka.strip()[:160]
    return ""


def opredelit_status(fayl_put, log_tekst, kod, host_status, s, po, vid):
    """Статус раздела по файлу, коду возврата, выводу скрипта и статусу хоста."""
    host_ne_zagruzhen = bool(host_status and NE_ZAGRUZHEN.search(host_status)) or bool(
        log_tekst and NE_ZAGRUZHEN.search(log_tekst))
    if log_tekst and NET_DOSTUPA.search(log_tekst):
        return {"status": "net_dostupa", "prichina": pervaya_stroka(NET_DOSTUPA, log_tekst), "strok": None}
    oshibka = (kod not in (None, 0)) or bool(log_tekst and OSHIBKA.search(log_tekst))
    if fayl_put is None:
        rez = {"strok": None, "status": "ok", "prichina": ""}
        if oshibka:
            rez.update(status="oshibka", prichina=pervaya_stroka(OSHIBKA, log_tekst or "") or "код возврата %s" % kod)
        elif not (log_tekst or "").strip():
            rez.update(status="pusto", prichina="скрипт ничего не вывел")
    else:
        rez = ocenit_fayl(fayl_put, s, po)
        # сводка текстом при сбое не пустая: в файле лежит сама ошибка
        if oshibka and (rez["status"] in ("net_fayla", "pusto") or vid == "tekst" and kod not in (None, 0)):
            rez.update(status="oshibka", prichina=pervaya_stroka(OSHIBKA, log_tekst or "") or "код возврата %s" % kod)
    if host_ne_zagruzhen:
        if vid == "tekst" or rez["status"] in ("pusto", "net_fayla", "oshibka"):
            rez.update(status="ne_zagruzheny",
                       prichina="данные Вебмастера не загружены (NOT_LOADED): нули и пустота не значат ноль; "
                                "индекс по нижней границе site: через Search API, клики из Search Console")
        else:
            rez["prichina"] = (rez["prichina"] + "; " if rez["prichina"] else "") + \
                "хост NOT_LOADED, но раздел отдал строки"
    return rez


def cmd_zapis(a):
    papka = Path(a.papka)
    papka.mkdir(parents=True, exist_ok=True)
    s, po = _data(a.s), _data(a.po)
    log_tekst = None
    if a.log:
        put_loga = Path(a.log) if Path(a.log).is_absolute() else papka / a.log
        if put_loga.exists():
            log_tekst = put_loga.read_text(encoding="utf-8", errors="replace")
    fayl_put = None if not a.fayl or a.fayl == "-" else (papka / a.fayl)
    if a.status:
        rez = ocenit_fayl(fayl_put, s, po) if fayl_put else {"strok": None}
        rez.update(status=a.status, prichina=a.prichina or rez.get("prichina", ""))
    else:
        rez = opredelit_status(fayl_put, log_tekst, a.kod, a.host_status, s, po, a.vid)
        if a.prichina:
            rez["prichina"] = (a.prichina + "; " + rez["prichina"]) if rez.get("prichina") else a.prichina
    zapis = {
        "razdel": a.razdel,
        "istochnik": a.istochnik,
        "fayl": a.fayl if fayl_put else None,
        "period": {"s": a.s, "po": a.po, "tekst": a.period_tekst},
        "parametry": a.parametry,
        "snyato": _seychas(),
        "strok": rez.get("strok"),
        "pervaya_data": rez.get("pervaya_data"),
        "poslednyaya_data": rez.get("poslednyaya_data"),
        "status": rez["status"],
        "status_tekst": STATUSY[rez["status"]],
        "prichina": rez.get("prichina", ""),
        "log": a.log,
    }
    manifest = prochitat_manifest(papka)
    manifest["razdely"] = [r for r in manifest["razdely"] if r.get("razdel") != a.razdel] + [zapis]
    zapisat_manifest(papka, manifest)
    print("%s: %s%s" % (a.razdel, zapis["status_tekst"], " (%s)" % zapis["prichina"] if zapis["prichina"] else ""))
    return 0


def tablica_statusa(manifest):
    stroki = ["| Раздел | Источник | Период | Строк | Данные по | Статус | Причина |",
              "|---|---|---|---|---|---|---|"]
    for r in manifest.get("razdely", []):
        p = r.get("period") or {}
        if p.get("s") and p.get("po"):
            period = "%s..%s" % (p["s"], p["po"])
        elif p.get("s") or p.get("po"):
            period = "с %s" % p["s"] if p.get("s") else "по %s" % p["po"]
        else:
            period = p.get("tekst") or ""
        stroki.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            r.get("razdel"), r.get("istochnik") or "", period,
            "?" if r.get("strok") is None else r["strok"], r.get("poslednyaya_data") or "",
            r.get("status_tekst") or STATUSY.get(r.get("status"), r.get("status")), (r.get("prichina") or "")[:120]))
    return "\n".join(stroki)


def _summy(put, stolbec):
    """Выгрузка -> ({дата: сумма столбца}, общая сумма). Нет столбца или даты: пустой словарь."""
    zagolovok, stroki = prochitat_tablicu(put)
    if stolbec not in zagolovok:
        return {}, None
    i, j = kolonka_daty(zagolovok, stroki), zagolovok.index(stolbec)
    po_dnyam, vsego = {}, 0.0
    for r in stroki:
        x = chislo(r[j]) if j < len(r) else None
        if x is None:
            continue
        vsego += x
        d = _data(r[i]) if i is not None and i < len(r) else None
        if d:
            po_dnyam[d] = po_dnyam.get(d, 0.0) + x
    return po_dnyam, vsego


def sverka_s_itogom(papka, razdely):
    """Показы по страницам против показов всего сайта за те же дни -> (строка, сошлось: да, нет или None).

    Ловит число не за тот срок: скрипт однажды отдавал один день из 14, и это не было видно.
    """
    fayly = {r.get("razdel"): Path(papka) / r["fayl"] for r in razdely
             if r.get("fayl") and r.get("status") in ("ok", "nepolno") and (Path(papka) / r["fayl"]).exists()}
    if STRANICY_PO_DNYAM not in fayly and STRANICY_SUMMY not in fayly:
        return None, None
    if SAYT_PO_DNYAM not in fayly or STRANICY_PO_DNYAM not in fayly:
        net = SAYT_PO_DNYAM if SAYT_PO_DNYAM not in fayly else STRANICY_PO_DNYAM
        return "не с чем сверить, нет раздела %s: первое число по страницам сверь с кабинетом глазами" % net, None
    sayt, _ = _summy(fayly[SAYT_PO_DNYAM], "shows")
    stranicy, po_dnyam = _summy(fayly[STRANICY_PO_DNYAM], "impressions")
    obshchie = sorted(set(sayt) & set(stranicy))
    itog = sum(sayt[d] for d in obshchie)
    if not obshchie or not itog:
        return "не с чем сверить: общих дней с показами нет", None
    chislo_stranic = sum(stranicy[d] for d in obshchie)
    doli = [chislo_stranic / itog]
    tekst = "показы по страницам %d, весь сайт за те же дни %d (дней %d, %s..%s): %d%%" % (
        chislo_stranic, itog, len(obshchie), obshchie[0].isoformat(), obshchie[-1].isoformat(), round(100 * doli[0]))
    summy = _summy(fayly[STRANICY_SUMMY], "impressions")[1] if STRANICY_SUMMY in fayly else None
    if summy is not None and po_dnyam:
        doli.append(summy / po_dnyam)
        if not SVERKA_OT <= doli[1] <= SVERKA_DO:
            tekst += "; таблица сумм %d, а по дням за тот же срок %d" % (summy, po_dnyam)
    soshlos = all(SVERKA_OT <= x <= SVERKA_DO for x in doli)
    return tekst + (", сходится" if soshlos else ", РАСХОДИТСЯ"), soshlos


def cmd_proverit(a):
    papka = Path(a.papka)
    if not (papka / MANIFEST).exists():
        print("Статус данных: в %s нет %s. Выгрузка без манифеста: не ясно, что снято и что пусто." % (papka, MANIFEST))
        return 3
    manifest = prochitat_manifest(papka)
    razdely = manifest.get("razdely", [])
    print("Статус данных (%s, обновлён %s):" % (papka, manifest.get("obnovlen", "?")))
    print(tablica_statusa(manifest))
    schet = {}
    for r in razdely:
        schet[r.get("status")] = schet.get(r.get("status"), 0) + 1
    print("\nИтог: " + ", ".join("%s %d" % (STATUSY.get(k, k), v) for k, v in sorted(schet.items())))
    sverka, soshlos = sverka_s_itogom(papka, razdely)
    if sverka:
        print("Сверка с итогом кабинета: %s." % sverka)
    if soshlos is False:
        print("Выводов по страницам и запросам Яндекса нет, пока не найдена причина: сверь одно число с кабинетом глазами.")
    ne_ok = [r for r in razdely if r.get("status") != "ok"]
    if ne_ok:
        print("Что не «ок», в отчёт в «Чего не было» с причиной; цифры этих разделов не писать нулём.")
    return 3 if ne_ok or soshlos is False else 0


def papka_arhiva(papka, yavno):
    if yavno:
        return Path(yavno)
    for roditel in [Path(papka).resolve()] + list(Path(papka).resolve().parents):
        if roditel.name == "dannye":
            return roditel / "arhiv"
    return None


def _klyuchevye(zagolovok, stroki, i_daty):
    """Столбцы-ключи: дата и все нечисловые; остальные значения."""
    klyuch = []
    for i in range(len(zagolovok)):
        if i == i_daty or not all(chislo(r[i]) is not None for r in stroki if i < len(r) and r[i].strip()):
            klyuch.append(i)
    return klyuch


def skleit_ryad(novyy_put, arhiv_put):
    """Дневной ряд -> в длинный ряд архива. Возвращает (новых строк, правки задним числом)."""
    zagolovok, stroki = prochitat_tablicu(novyy_put)
    i_daty = kolonka_daty(zagolovok, stroki)
    klyuch = _klyuchevye(zagolovok, stroki, i_daty)
    starye = {}
    if arhiv_put.exists():
        st_zag, st_stroki = prochitat_tablicu(arhiv_put)
        if st_zag != zagolovok:
            raise ValueError("столбцы изменились: %s -> %s" % (st_zag, zagolovok))
        starye = {tuple(r[i] for i in klyuch): r for r in st_stroki}
    novyh, perepis = 0, []
    obshchie = dict(starye)
    for r in stroki:
        k = tuple(r[i] for i in klyuch)
        st = starye.get(k)
        if st is None:
            novyh += 1
        elif st != r:
            for i, imya in enumerate(zagolovok):
                if i in klyuch or i >= len(r) or i >= len(st):
                    continue
                a, b = chislo(st[i]), chislo(r[i])
                if a is None or b is None or a == b:
                    continue
                if abs(b - a) > POROG_PEREPISI * max(abs(a), 1):
                    perepis.append("%s %s: %s -> %s" % (r[i_daty], imya, st[i], r[i]))
        obshchie[k] = r
    razdel = "," if str(arhiv_put).lower().endswith(".csv") else "\t"
    arhiv_put.parent.mkdir(parents=True, exist_ok=True)
    with open(arhiv_put, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=razdel, lineterminator="\n")
        w.writerow(zagolovok)
        w.writerows(sorted(obshchie.values(), key=lambda r: tuple(r[i] for i in klyuch)))
    return novyh, perepis


def propuski_ryada(daty):
    """Дыры в ряду -> [«первый пропущенный день..последний»]: столько дней подряд нет ни одной строки."""
    dni = sorted(set(daty))
    return ["%s..%s" % ((a + timedelta(days=1)).isoformat(), (b - timedelta(days=1)).isoformat())
            for a, b in zip(dni, dni[1:]) if (b - a).days - 1 >= PROPUSK_DNEY]


def _hesh(put):
    return hashlib.sha256(Path(put).read_bytes()).hexdigest()


def cmd_arhiv(a):
    papka = Path(a.papka)
    arhiv = papka_arhiva(papka, a.arhiv)
    if arhiv is None:
        print("Архив: не нашёл папку dannye над %s; укажи --arhiv." % papka)
        return 2
    manifest = prochitat_manifest(papka)
    arhiv.mkdir(parents=True, exist_ok=True)
    man_arhiva = prochitat_manifest(arhiv)
    po_razdelu = {r["razdel"]: r for r in man_arhiva["razdely"]}
    itogi, trevogi = [], []
    for r in manifest.get("razdely", []):
        fayl = r.get("fayl")
        if not fayl or r.get("status") not in ("ok", "nepolno"):
            continue
        put = papka / fayl
        if not put.exists():
            continue
        zap = po_razdelu.setdefault(r["razdel"], {"razdel": r["razdel"], "istochnik": r.get("istochnik"),
                                                  "fayly": [], "status": "ok", "status_tekst": STATUSY["ok"]})
        istochnik_zapisi = {"iz": str(papka), "snyato": r.get("snyato"), "period": r.get("period")}
        zagolovok, stroki = prochitat_tablicu(put) if put.suffix.lower() in (".tsv", ".csv") else ([], [])
        if stroki and kolonka_daty(zagolovok, stroki) is not None:
            cel = arhiv / (r["razdel"] + put.suffix)
            try:
                novyh, perepis = skleit_ryad(put, cel)
            except ValueError as e:
                cel = arhiv / r["razdel"] / ("%s%s" % (r.get("snyato", _seychas())[:10], put.suffix))
                cel.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(put, cel)
                itogi.append("%s: ряд не склеен (%s), копия %s" % (r["razdel"], e, cel.name))
                continue
            zg, vse = prochitat_tablicu(cel)
            i = kolonka_daty(zg, vse)
            daty = sorted(d for d in (_data(x[i]) for x in vse) if d)
            dyry = propuski_ryada(daty)
            zap.update(fayl=cel.name, vid="ryad", strok=len(vse), propuski=dyry,
                       pervaya_data=daty[0].isoformat() if daty else None,
                       poslednyaya_data=daty[-1].isoformat() if daty else None, obnovlen=_seychas())
            itogi.append("%s: ряд %s, +%d новых строк, всего %d (%s..%s)" % (
                r["razdel"], cel.name, novyh, len(vse), zap["pervaya_data"], zap["poslednyaya_data"]) +
                ("; нет дней %s: это «неизвестно», а не ноль" % ", ".join(dyry[-3:]) if dyry else ""))
            if perepis:
                trevogi.append("%s: дни из прошлых выгрузок сдвинулись больше чем на 10%%: %s" % (
                    r["razdel"], "; ".join(perepis[:5]) + (" …" if len(perepis) > 5 else "")))
        else:
            p = r.get("period") or {}
            metka = "%s_%s" % (p.get("s"), p.get("po")) if p.get("s") and p.get("po") else "snyato-" + (r.get("snyato") or _seychas())[:10]
            cel = arhiv / r["razdel"] / (metka + put.suffix)
            cel.parent.mkdir(parents=True, exist_ok=True)
            if cel.exists() and _hesh(cel) != _hesh(put):
                cel = cel.with_name("%s_snyato-%s%s" % (metka, (r.get("snyato") or _seychas())[:10], put.suffix))
            if not cel.exists():
                shutil.copyfile(put, cel)
                itogi.append("%s: снимок %s/%s" % (r["razdel"], r["razdel"], cel.name))
            else:
                itogi.append("%s: снимок уже в архиве" % r["razdel"])
            zap.update(vid="snimki", obnovlen=_seychas())
        if istochnik_zapisi not in zap["fayly"]:
            zap["fayly"].append(istochnik_zapisi)
    man_arhiva["razdely"] = list(po_razdelu.values())
    zapisat_manifest(arhiv, man_arhiva)
    print("Архив: %s" % arhiv)
    for s in itogi:
        print("  " + s)
    if trevogi:
        print("Правки задним числом (перевыгрузить последние %d дней, по ним выводов не делать):" % OKNO_PEREPISI)
        for s in trevogi:
            print("  " + s)
        return 3
    return 0


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Манифест, статус данных и архив выгрузок.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("zapis", help="записать раздел выгрузки в manifest.json")
    p.add_argument("--papka", required=True, help="папка выгрузки (seo/dannye/ГГГГ-ММ/api-ДД)")
    p.add_argument("--razdel", required=True, help="короткое имя раздела, латиницей")
    p.add_argument("--istochnik", required=True, help="откуда: кабинет и скрипт")
    p.add_argument("--fayl", help="файл выгрузки внутри папки (или - если файла нет)")
    p.add_argument("--s", help="начало периода ГГГГ-ММ-ДД")
    p.add_argument("--po", help="конец периода ГГГГ-ММ-ДД")
    p.add_argument("--period-tekst", default="", help="период словами, если дат нет")
    p.add_argument("--parametry", default="", help="параметры вызова без ключей и токенов")
    p.add_argument("--log", help="вывод скрипта (путь внутри папки или полный)")
    p.add_argument("--kod", type=int, help="код возврата скрипта")
    p.add_argument("--host-status", default="", help="статус хоста Вебмастера (OK, NOT_LOADED, NOT_INDEXED)")
    p.add_argument("--vid", choices=("tablica", "tekst"), default="tablica",
                   help="tekst: вывод без таблицы (сводка), при NOT_LOADED он не данные")
    p.add_argument("--status", choices=sorted(STATUSY), help="поставить статус явно")
    p.add_argument("--prichina", default="", help="причина словами")
    p = sub.add_parser("proverit", help="статус данных по manifest.json")
    p.add_argument("--papka", required=True)
    p = sub.add_parser("arhiv", help="сложить выгрузки в архив клиники")
    p.add_argument("--papka", required=True)
    p.add_argument("--arhiv", help="папка архива (по умолчанию seo/dannye/arhiv)")
    a = ap.parse_args(argv)
    return {"zapis": cmd_zapis, "proverit": cmd_proverit, "arhiv": cmd_arhiv}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
