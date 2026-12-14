#!/usr/bin/env python3
"""Снимок «Видимости сайта в Алисе AI» из Вебмастера: история доли, среднее за 4 недели.

У раздела нет API (Я12, Z-06): данные за 3 месяца по неделям, доля скачет
неделя к неделе. Скрипт сам в кабинет не ходит и cookie не берёт: читает то,
что сохранил человек или браузер (решение о доступе по cookie, приём T-30,
за руководителем):
- сохранённая страница раздела (HTML с window._initData): из неё берётся
  только блок alice, страница целиком не хранится;
- JSON блока alice (init.json скилла yandex-webmaster или свой);
- таблица sov.tsv (date_from, date_to, share) или CSV с датой и долей.

Что делает:
1. Кладёт снимок блока alice в <папка>/ГГГГ-ММ-ДД.json и дописывает недели
   в историю <папка>/sov-istoriya.tsv: date_from, date_to, share (0..1),
   status (ок / недостаточно данных), snyato, sposob, istochnik, bylo.
   Неделя, которую кабинет пересчитал задним числом, получает новое
   значение, старое остаётся в столбце bylo.
2. Считает по истории: пропущенные недели «не снято» (не ноль), среднее за
   последние 4 недели и за 4 недели до них, сдвиг в процентных пунктах.
   Вывод «сдвиг» только если сдвиг не меньше 5 п. п. в одну сторону два
   разбора подряд (сейчас и 2 недели назад); иначе «недельные скачки».
3. Пишет раздел alice-sov в manifest.json папки (arhiv_dannyh.py).

Доля Вебмастера считает только запросы, где сайт уже высоко, и это «сайт в
источниках ответа». «Клиника названа в тексте ответа» другая метрика (Q-07):
здесь не меряется и с этой долей не складывается (О-25).

Код возврата 3, если точек с долей нет (раздел пуст, «Пока недостаточно данных»
или файл не прочитан): в отчёт пишется «не снято», а не 0.

Примеры:
  python alice_sov.py alice-2026-12-14.html --baza <база> --sposob "страница сохранена браузером"
  python alice_sov.py init.json --baza <база> --sposob "alice.sh, cookie руководителя" --snyato 2026-12-14
  python alice_sov.py --baza <база>      (только посчитать по истории)
"""
import argparse
import csv
import io
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import arhiv_dannyh  # noqa: E402

ISTORIYA = "sov-istoriya.tsv"
POLYA = ("date_from", "date_to", "share", "status", "snyato", "sposob", "istochnik", "bylo")
OK, MALO = "ок", "недостаточно данных"
NE_SNYATO = "не снято"
OKNO = 4                # недель в среднем
POROG_PP = 5.0          # сдвиг среднего, процентных пунктов
SHAG_RAZBORA = 2        # недель между разборами
ISTOCHNIK = "Вебмастер: Видимость сайта в Алисе AI"


def _data(x):
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(x or ""))
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", str(x or ""))
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


def iz_html(tekst):
    """Сохранённая страница -> блок alice из window._initData или None."""
    m = re.search(r"window\._initData\s*=\s*", tekst)
    if not m:
        return None
    try:
        init, _ = json.JSONDecoder().raw_decode(tekst, m.end())
    except ValueError:
        return None
    return init.get("alice") if isinstance(init, dict) else None


def dolya(znach, v_procentah):
    s = str(znach or "").strip().replace(",", ".").replace(" ", "")
    if not s:
        return None
    procent = s.endswith("%")
    try:
        x = float(s.rstrip("%").strip())
    except ValueError:
        return None
    return x / 100 if (procent or v_procentah) else x


def iz_tablicy(tekst):
    """sov.tsv или CSV -> точки [{date_from, date_to, share}]."""
    pervaya = tekst.splitlines()[0] if tekst.strip() else ""
    razd = "\t" if "\t" in pervaya else (";" if ";" in pervaya and pervaya.count(";") >= pervaya.count(",") else ",")
    ryady = list(csv.reader(io.StringIO(tekst), delimiter=razd))
    if not ryady:
        return []
    zag = [z.strip().lower() for z in ryady[0]]

    def najti(*imena):
        for k, z in enumerate(zag):
            if any(re.search(i, z) for i in imena):
                return k
        return None
    k_s = najti(r"date_?from|^с$|начал|недел|^дата|^date")
    k_po = najti(r"date_?to|^по$|конец|оконч")
    k_d = najti(r"^share$|sharepercent|^доля|^sov|видимост")
    k_pct = najti(r"share_pct|процент|%")
    if k_d is None:
        k_d = k_pct
    if k_s is None or k_d is None:
        return []
    znacheniya = [r[k_d] for r in ryady[1:] if len(r) > k_d and r[k_d].strip()]
    v_procentah = (k_d == k_pct and zag[k_d] != "share") or \
        (znacheniya and all(dolya(z, False) is not None for z in znacheniya)
         and any(not z.strip().endswith("%") and dolya(z, False) > 1 for z in znacheniya))
    tochki = []
    for r in ryady[1:]:
        if len(r) <= max(k_s, k_d):
            continue
        s = _data(r[k_s])
        if not s:
            continue
        po = _data(r[k_po]) if k_po is not None and len(r) > k_po else None
        tochki.append({"date_from": s, "date_to": po or s + timedelta(days=6), "share": dolya(r[k_d], v_procentah)})
    return tochki


def iz_alice(alice):
    """Блок alice -> (точки, alertType, счётчики примеров)."""
    tochki = []
    for p in alice.get("sov") or []:
        s, po = _data(p.get("dateFrom")), _data(p.get("dateTo"))
        if not s:
            continue
        x = p.get("sharePercent")
        tochki.append({"date_from": s, "date_to": po or s + timedelta(days=6),
                       "share": float(x) if isinstance(x, (int, float)) else None})
    q = alice.get("queries") or {}
    ex = q.get("EXAMPLES") or {}
    schet = {"konkurenty": len(q.get("GENERAL") or []), "zaprosy_s_saytom": len(ex.get("hasOwnExamples") or []),
             "zaprosy_bez_sayta": len(ex.get("noOwnExamples") or [])}
    return tochki, alice.get("alertType"), schet


def prochitat_vhod(put):
    """Файл -> (точки, alertType, счётчики, блок alice для снимка или None)."""
    put = Path(put)
    tekst = put.read_text(encoding="utf-8-sig", errors="replace")
    if put.suffix.lower() in (".html", ".htm") or "window._initData" in tekst:
        alice = iz_html(tekst)
        if alice is None:
            return [], None, {}, None
        t, alert, schet = iz_alice(alice)
        return t, alert, schet, alice
    if put.suffix.lower() == ".json":
        try:
            dannye = json.loads(tekst)
        except ValueError:
            return [], None, {}, None
        alice = dannye.get("alice", dannye) if isinstance(dannye, dict) else None
        if not isinstance(alice, dict):
            return [], None, {}, None
        t, alert, schet = iz_alice(alice)
        return t, alert, schet, alice
    return iz_tablicy(tekst), None, {}, None


def prochitat_istoriyu(papka):
    put = Path(papka) / ISTORIYA
    if not put.exists():
        return []
    with open(put, encoding="utf-8", newline="") as f:
        ryady = list(csv.DictReader(f, delimiter="\t"))
    for r in ryady:
        r["date_from"], r["date_to"] = _data(r["date_from"]), _data(r["date_to"])
        r["share"] = float(r["share"]) if r.get("share") not in (None, "") else None
    return [r for r in ryady if r["date_from"]]


def zapisat_istoriyu(papka, ryady):
    put = Path(papka) / ISTORIYA
    vremennyy = put.with_suffix(".tmp")
    with open(vremennyy, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(POLYA)
        for r in sorted(ryady, key=lambda x: x["date_from"]):
            w.writerow([r["date_from"].isoformat(), r["date_to"].isoformat(),
                        "" if r["share"] is None else "%.4f" % r["share"]] + [r.get(k) or "" for k in POLYA[3:]])
    vremennyy.replace(put)


def obedinit(istoriya, tochki, snyato, sposob, istochnik):
    """История + новые точки -> (история, пересчитанные недели). Значение берётся из позднего снятия."""
    po_nedele = {r["date_from"]: r for r in istoriya}
    peresschet = []
    for t in tochki:
        status = OK if t["share"] is not None else MALO
        stroka = {"date_from": t["date_from"], "date_to": t["date_to"], "share": t["share"], "status": status,
                  "snyato": snyato.isoformat(), "sposob": sposob, "istochnik": istochnik, "bylo": ""}
        staraya = po_nedele.get(t["date_from"])
        if staraya and staraya.get("snyato", "") > snyato.isoformat():
            continue  # в истории снятие новее
        if staraya and staraya["share"] is not None and t["share"] is not None and abs(staraya["share"] - t["share"]) > 0.0005:
            stroka["bylo"] = "%.4f (снято %s)" % (staraya["share"], staraya.get("snyato", ""))
            peresschet.append((t["date_from"], staraya["share"], t["share"]))
        elif staraya and staraya.get("bylo"):
            stroka["bylo"] = staraya["bylo"]
        po_nedele[t["date_from"]] = stroka
    return list(po_nedele.values()), peresschet


def nedeli(istoriya):
    """История -> непрерывный ряд недель от первой до последней; пропуски «не снято»."""
    if not istoriya:
        return []
    po = {r["date_from"]: r for r in istoriya}
    nachalo, konec = min(po), max(po)
    ryad, d = [], nachalo
    while d <= konec:
        ryad.append(po.get(d) or {"date_from": d, "date_to": d + timedelta(days=6), "share": None, "status": NE_SNYATO})
        d += timedelta(days=7)
    # недели, которые начались не по сетке (сдвиг дня), добавляются как есть
    lishnie = [r for k, r in po.items() if (k - nachalo).days % 7]
    return sorted(ryad + lishnie, key=lambda r: r["date_from"])


def srednee(ryad, konec_idx):
    """Среднее доли за OKNO недель, кончая konec_idx включительно -> (среднее или None, точек)."""
    if konec_idx < OKNO - 1:
        return None, 0
    chast = ryad[konec_idx - OKNO + 1:konec_idx + 1]
    est = [r["share"] for r in chast if r["share"] is not None]
    return (sum(est) / len(est) if len(est) == OKNO else None), len(est)


def sdvig(ryad, konec_idx):
    """Сдвиг среднего за 4 недели к 4 неделям до них, п. п., или None."""
    teper, _ = srednee(ryad, konec_idx)
    ranshe, _ = srednee(ryad, konec_idx - OKNO)
    if teper is None or ranshe is None:
        return None
    return round((teper - ranshe) * 100, 2)


def raschet(istoriya):
    ryad = nedeli(istoriya)
    rez = {"nedel": len(ryad), "s_dolej": sum(1 for r in ryad if r["share"] is not None),
           "ne_snyato": sum(1 for r in ryad if r["status"] == NE_SNYATO),
           "malo_dannyh": sum(1 for r in ryad if r["status"] == MALO),
           "srednee_4": None, "tochek_4": 0, "srednee_4_ranshe": None, "sdvig_pp": None, "sdvig_pp_proshlyy": None,
           "vyvod": "", "posledniya_nedelya": ryad[-1]["date_to"].isoformat() if ryad else None}
    if not ryad:
        rez["vyvod"] = "не снято: точек нет"
        return rez, ryad
    i = len(ryad) - 1
    rez["srednee_4"], rez["tochek_4"] = srednee(ryad, i)
    rez["srednee_4_ranshe"], _ = srednee(ryad, i - OKNO)
    rez["sdvig_pp"] = sdvig(ryad, i)
    rez["sdvig_pp_proshlyy"] = sdvig(ryad, i - SHAG_RAZBORA)
    if rez["s_dolej"] == 0:
        rez["vyvod"] = "не снято: в разделе «Пока недостаточно данных» или пусто; это не 0"
    elif rez["srednee_4"] is None:
        rez["vyvod"] = "мало точек: за последние 4 недели с долей %d из 4, среднего нет" % rez["tochek_4"]
    elif rez["sdvig_pp"] is None or rez["sdvig_pp_proshlyy"] is None:
        rez["vyvod"] = "среднее есть, сдвиг не считается: нужно 10 недель подряд с долей"
    elif abs(rez["sdvig_pp"]) >= POROG_PP and abs(rez["sdvig_pp_proshlyy"]) >= POROG_PP \
            and (rez["sdvig_pp"] > 0) == (rez["sdvig_pp_proshlyy"] > 0):
        rez["vyvod"] = "сдвиг %s: %+.1f п. п. сейчас и %+.1f п. п. разбор назад" % (
            "вверх" if rez["sdvig_pp"] > 0 else "вниз", rez["sdvig_pp"], rez["sdvig_pp_proshlyy"])
    else:
        rez["vyvod"] = ("сдвиг не подтверждён: среднее %+.1f п. п. сейчас и %+.1f п. п. разбор назад, нужно %g п. п. "
                        "в одну сторону два разбора подряд" % (rez["sdvig_pp"], rez["sdvig_pp_proshlyy"], POROG_PP))
    return rez, ryad


def _pp(x):
    return "не снято" if x is None else "%.1f%%" % (x * 100)


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Снимок «Видимости в Алисе AI» из сохранённого файла и история доли.")
    ap.add_argument("fayly", nargs="*", help="сохранённая страница (.html), JSON блока alice, sov.tsv или CSV")
    ap.add_argument("--baza", help="база клиники (папка по умолчанию seo/dannye/alice)")
    ap.add_argument("--papka", help="папка истории (по умолчанию <база>/seo/dannye/alice)")
    ap.add_argument("--sposob", help="как снято: «страница сохранена браузером», «alice.sh, cookie руководителя», «CSV из кабинета»")
    ap.add_argument("--snyato", help="дата снятия ГГГГ-ММ-ДД (по умолчанию сегодня)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not a.papka and not a.baza:
        ap.error("нужна --baza или --papka")
    if a.fayly and not a.sposob:
        ap.error("нужен --sposob: способ снятия пишется в каждую строку истории (О-25)")
    papka = Path(a.papka) if a.papka else Path(a.baza) / "seo" / "dannye" / "alice"
    snyato = _data(a.snyato) if a.snyato else date.today()
    istoriya = prochitat_istoriyu(papka)
    vsego_tochek, alerty, schet, peresschet, prochitano = 0, [], {}, [], []
    for f in a.fayly:
        tochki, alert, sch, alice = prochitat_vhod(f)
        prochitano.append({"fayl": str(f), "tochek": len(tochki), "alertType": alert})
        if alert:
            alerty.append(str(alert))
        schet.update(sch)
        papka.mkdir(parents=True, exist_ok=True)
        if alice is not None:
            snimok = papka / ("%s.json" % snyato.isoformat())
            snimok.write_text(json.dumps({"snyato": snyato.isoformat(), "sposob": a.sposob, "istochnik": Path(f).name,
                                          "alice": alice}, ensure_ascii=False, indent=1), encoding="utf-8")
        istoriya, pr = obedinit(istoriya, tochki, snyato, a.sposob, Path(f).name)
        peresschet += pr
        vsego_tochek += len(tochki)
    if a.fayly:
        zapisat_istoriyu(papka, istoriya)
    rez, ryad = raschet(istoriya)
    rez["peresschet"] = [(d.isoformat(), b, n) for d, b, n in peresschet]
    rez["alertType"] = alerty
    rez["primery"] = schet
    rez["prochitano"] = prochitano

    if a.fayly:
        s_dolej = sum(1 for r in istoriya if r["share"] is not None and r.get("snyato") == snyato.isoformat())
        status = "ok" if s_dolej else ("pusto" if vsego_tochek or alerty else "oshibka")
        manifest = arhiv_dannyh.prochitat_manifest(papka)
        sroki = [r["date_from"] for r in istoriya if r.get("snyato") == snyato.isoformat()]
        zapis = {
            "razdel": "alice-sov", "istochnik": "%s (%s)" % (ISTOCHNIK, a.sposob), "fayl": ISTORIYA,
            "period": {"s": min(sroki).isoformat() if sroki else None,
                       "po": max(r["date_to"] for r in istoriya if r.get("snyato") == snyato.isoformat()).isoformat()
                       if sroki else None, "tekst": None},
            "parametry": None, "snyato": snyato.isoformat(), "strok": vsego_tochek,
            "pervaya_data": min(sroki).isoformat() if sroki else None,
            "poslednyaya_data": max(sroki).isoformat() if sroki else None,
            "status": status, "status_tekst": arhiv_dannyh.STATUSY[status],
            "prichina": "" if status == "ok" else ("«Пока недостаточно данных»%s" % (" (alertType %s)" % ", ".join(alerty) if alerty else "")
                                                   if status == "pusto" else "файл не прочитан: нет window._initData или таблицы с долей"),
            "log": None,
        }
        manifest["razdely"] = [r for r in manifest.get("razdely", []) if r.get("razdel") != "alice-sov"] + [zapis]
        arhiv_dannyh.zapisat_manifest(papka, manifest)

    if a.json:
        print(json.dumps({"papka": str(papka), "itog": rez,
                          "nedeli": [{"date_from": r["date_from"].isoformat(), "date_to": r["date_to"].isoformat(),
                                      "share": r["share"], "status": r["status"]} for r in ryad]},
                         ensure_ascii=False, indent=1, default=str))
    else:
        print("Видимость сайта в Алисе AI (%s), история %s" % (ISTOCHNIK, papka / ISTORIYA))
        for p in prochitano:
            print("  прочитано %s: недель %d%s" % (p["fayl"], p["tochek"], ", alertType %s" % p["alertType"] if p["alertType"] else ""))
        print("Недель в истории %d: с долей %d, «недостаточно данных» %d, не снято %d." % (
            rez["nedel"], rez["s_dolej"], rez["malo_dannyh"], rez["ne_snyato"]))
        for r in ryad[-12:]:
            print("  %s..%s  %s%s" % (r["date_from"].isoformat(), r["date_to"].isoformat(),
                                      _pp(r["share"]) if r["status"] == OK else r["status"],
                                      "  (пересчитано, было %s)" % r["bylo"] if r.get("bylo") else ""))
        print("Среднее за 4 недели: %s; 4 недели до них: %s." % (_pp(rez["srednee_4"]), _pp(rez["srednee_4_ranshe"])))
        print("Вывод: %s." % rez["vyvod"])
        if peresschet:
            print("Кабинет пересчитал задним числом недель: %d (старое значение в столбце bylo)." % len(peresschet))
        if schet:
            print("Примеры: запросов с сайтом в ответе %d, без сайта %d, сайтов-конкурентов %d." % (
                schet.get("zaprosy_s_saytom", 0), schet.get("zaprosy_bez_sayta", 0), schet.get("konkurenty", 0)))
        print("Это доля «сайт в источниках ответа»; «клиника названа в тексте» здесь не меряется (Q-07).")
    if a.fayly:
        return 0 if any(r["share"] is not None and r.get("snyato") == snyato.isoformat() for r in istoriya) else 3
    return 3 if rez["s_dolej"] == 0 else 0


if __name__ == "__main__":
    sys.exit(main())
