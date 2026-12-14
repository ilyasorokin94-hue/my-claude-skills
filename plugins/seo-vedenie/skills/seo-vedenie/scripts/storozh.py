#!/usr/bin/env python3
"""Сторож цикла: что просрочено у клиник SEO-ведения. Для расписания и уведомлений.

Цикл держит код, а не память людей и модели. Сторож читает базы клиник
(список клиник агентства или пути к базам) и ищет:
- разбор не прошёл в срок: плановая дата из списка клиник («Следующий
  разбор», «Пересмотр») или из записки («Следующий запуск»), прошло больше
  3 дней (перенос допустим на 1–3 дня), а папки разбора с этой даты нет;
  плана нет, а последний разбор старше 17 дней;
- замер D+N пропущен: срок прошёл больше чем на 7 дней (3 дня кабинеты
  догружают данные, ещё несколько на запуск), а замера в журнале нет;
- «Робот увидел» не записан: правка выложена 14 дней назад (новая
  страница 7) и робота нет: задача звену 2;
- правка в ТЗ ждёт выкладки дольше 14 дней;
- урок (seo/uroki-vhodyashchie.md, блок «### У-…» с пустым «Итог») ждёт
  дольше 14 дней: знание не внесено пакетом или маршрут без ответа
  руководителя;
- ежедневный монитор не шёл 2 дня или в последнем снимке красное или
  инцидент.
Ещё сведения (не просрочки): пропускная способность проекта по журналу
(медиана выложенных правок за 3 последних двухнедельных цикла) и
«отстающий проект»: 3 просрочки и больше или просрочка дольше 14 дней.

Выход: короткий текст для уведомления (в консоль и, с --uvedomlenie, в
файл), --json для других скриптов. Код возврата 3, если есть просрочки или
красное (повод уведомить руководителя), 0 если всё в срок. Сам сторож
ничего не отправляет и ничего не меняет: канал уведомлений выбирает
руководитель.

Примеры:
  python storozh.py --spisok <рабочая папка>/seo/spisok-klinik.md
  python storozh.py --baza <база клиники А> <база клиники Б> --uvedomlenie storozh.txt
"""
import argparse
import json
import re
import statistics
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sroki_zamerov  # noqa: E402
from lib import tablicy  # noqa: E402

DOPUSK_RAZBORA = 3      # перенос разбора не позже чем на 3 дня
RITM = 14               # разбор раз в 2 недели
DOPUSK_ZAMERA = 7       # D+N: 3 дня догрузки кабинетов и несколько дней на запуск
VYKLADKA_DNEY = 14      # правка в ТЗ дольше 14 дней: отстаёт выкладка
UROK_DNEY = 14          # урок старше 14 дней без итога
MONITOR_DNEY = 2        # монитор молчит 2 дня
OTSTAYOT_PROSROCHEK = 3
DATA_RU = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")
PAPKA_RAZBORA = re.compile(r"^(\d{4}-\d{2}-\d{2})")
UROK = re.compile(r"^###\s+(У-(\d{2})(\d{2})[-\w]*)\s*:?\s*(.*)$")


def spisok_klinik(put):
    """Таблица шаблона spisok-klinik.md -> [{klinika, baza, plan_razbora, plan_peresmotra}]."""
    put = Path(put)
    rez, zagolovok = [], None
    for s in put.read_text(encoding="utf-8").splitlines():
        s = s.strip()
        if not s.startswith("|"):
            zagolovok = None if not s else zagolovok
            continue
        yacheyki = [c.strip() for c in s.strip("|").split("|")]
        if zagolovok is None:
            if any(c.lower() == "база" for c in yacheyki):
                zagolovok = [c.lower() for c in yacheyki]
            continue
        if all(set(c) <= set("-: ") for c in yacheyki):
            continue
        r = dict(zip(zagolovok, yacheyki))
        baza = r.get("база", "").replace("\\", "/")
        if not baza or baza in ("…", "..."):
            continue
        put_bazy = Path(baza) if Path(baza).is_absolute() else put.parent / baza
        rez.append({"klinika": r.get("клиника", "") or put_bazy.name, "baza": put_bazy,
                    "plan_razbora": tablicy.data_iz(r.get("следующий разбор", "")),
                    "plan_peresmotra": tablicy.data_iz(r.get("пересмотр", "")),
                    "etap": r.get("этап", "")})
    return rez


def plan_iz_zapiski(seo):
    put = Path(seo) / "zapiska.md"
    if not put.exists():
        return None
    for s in put.read_text(encoding="utf-8").splitlines():
        if s.lower().startswith("следующий запуск"):
            return tablicy.data_iz(s)
    return None


def poslednij_razbor(seo):
    papka = Path(seo) / "razbory"
    daty = []
    if papka.is_dir():
        for f in papka.iterdir():
            m = PAPKA_RAZBORA.match(f.name)
            if f.is_dir() and m:
                d = tablicy.data_iz(m.group(1))
                if d:
                    daty.append(d)
    return max(daty) if daty else None


def data_uroka(dd, mm, tekst, segodnya):
    """Дата урока: первая полная дата в тексте блока, иначе ДДММ из номера (год ближайший прошедший)."""
    m = DATA_RU.search(tekst)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    d = tablicy.data_iz(tekst)
    if d:
        return d
    try:
        d = date(segodnya.year, int(mm), int(dd))
    except ValueError:
        return None
    return d if d <= segodnya else date(segodnya.year - 1, int(mm), int(dd))


def uroki(seo, segodnya):
    """Блоки «### У-…» без итога -> [{nomer, nazvanie, data, dorozhka}]."""
    put = Path(seo) / "uroki-vhodyashchie.md"
    if not put.exists():
        return []
    rez, tek, telo = [], None, []

    def zakryt():
        if tek is None:
            return
        tekst = "\n".join(telo)
        itog = re.search(r"^Итог:\s*(.*)$", tekst, re.M)
        if itog and itog.group(1).strip():
            return
        dor = re.search(r"^Дорожка:\s*(.*)$", tekst, re.M)
        tek["data"] = data_uroka(tek["dd"], tek["mm"], tekst, segodnya)
        tek["dorozhka"] = "маршрут" if dor and "маршрут" in dor.group(1) else "знание"
        rez.append(tek)

    for s in put.read_text(encoding="utf-8").splitlines():
        m = UROK.match(s)
        if m:
            zakryt()
            tek, telo = {"nomer": m.group(1), "dd": m.group(2), "mm": m.group(3), "nazvanie": m.group(4)}, []
        elif s.startswith("#"):
            zakryt()
            tek = None
        elif tek is not None:
            telo.append(s)
    zakryt()
    return rez


def monitor(seo, segodnya):
    """Последний снимок монитора -> (дата или None, тревога в нём, путь)."""
    papka = Path(seo) / "dannye" / "monitor"
    if not papka.is_dir():
        return None, False, None
    svodki = sorted(f for f in papka.glob("*.json") if re.match(r"^\d{4}-\d{2}-\d{2}\.json$", f.name))
    snimki = sorted(f for f in papka.glob("*.tsv") if re.match(r"^\d{4}-\d{2}-\d{2}\.tsv$", f.name))
    if not snimki:
        return None, False, None
    d = tablicy.data_iz(snimki[-1].name)
    trevoga = False
    if svodki and svodki[-1].stem == snimki[-1].stem:
        try:
            with open(svodki[-1], encoding="utf-8") as f:
                trevoga = bool(json.load(f).get("trevoga"))
        except (OSError, ValueError):
            pass
    return d, trevoga, snimki[-1]


def propusknaya(sost, segodnya, ciklov=3):
    """Выложенные правки за последние циклы по 14 дней -> (медиана, по циклам от свежего)."""
    po_ciklam = []
    for i in range(ciklov):
        konec = segodnya - timedelta(days=RITM * i)
        nachalo = konec - timedelta(days=RITM - 1)
        po_ciklam.append(sum(1 for s in sost if s["vylozheno"] and nachalo <= s["vylozheno"] <= konec))
    return statistics.median(po_ciklam), po_ciklam


def proverit_kliniku(klinika, segodnya):
    """База клиники -> {klinika, prosrochki: [...], svedeniya: [...]}."""
    seo = Path(klinika["baza"]) / "seo"
    rez = {"klinika": klinika["klinika"], "baza": str(klinika["baza"]), "prosrochki": [], "svedeniya": [],
           "otstayot": False}
    pr_, sv = rez["prosrochki"], rez["svedeniya"]
    if not seo.is_dir():
        pr_.append({"vid": "база", "dney": None, "tekst": "нет папки seo/ в %s" % klinika["baza"]})
        return rez
    if (klinika.get("etap") or "").lower().startswith("пауза"):
        sv.append("клиника на паузе: разборы не проверяются")
    posledniy = poslednij_razbor(seo)
    plany = [("разбор", klinika.get("plan_razbora") or plan_iz_zapiski(seo)),
             ("пересмотр", klinika.get("plan_peresmotra"))]
    if not (klinika.get("etap") or "").lower().startswith("пауза"):
        bylo_plana = False
        for vid, plan in plany:
            if not plan:
                continue
            bylo_plana = True
            dney = (segodnya - plan).days
            if dney > DOPUSK_RAZBORA and (posledniy is None or posledniy < plan):
                pr_.append({"vid": vid, "dney": dney, "tekst": "%s просрочен на %d дн.: план %s, последний разбор %s" % (
                    vid, dney, plan.isoformat(), posledniy.isoformat() if posledniy else "нет")})
        if not bylo_plana and posledniy and (segodnya - posledniy).days > RITM + DOPUSK_RAZBORA:
            dney = (segodnya - posledniy).days
            pr_.append({"vid": "разбор", "dney": dney - RITM,
                        "tekst": "плана нет, последний разбор %s (%d дн. назад)" % (posledniy.isoformat(), dney)})

    put_zh = seo / "zhurnal-pravok.md"
    sost = []
    if put_zh.exists():
        pravki = sroki_zamerov.razobrat(put_zh.read_text(encoding="utf-8"))
        sost = [sroki_zamerov.sostoyanie(p, segodnya) for p in pravki]
    for s in sost:
        if s["zakryta"] or s["bez_zamera"]:
            continue
        for n, pk, srok in s["pora_po"]:
            dney = (segodnya - srok).days
            if dney > DOPUSK_ZAMERA:
                pr_.append({"vid": "замер", "dney": dney, "tekst": "замер D+%d %s %s %s пропущен: срок %s, прошло %d дн." % (
                    n, s["nomer"], s["stranica"], pk, srok.isoformat(), dney)})
        if s["zveno2"]:
            dney = max(s["zhdem_robota"].values())
            pr_.append({"vid": "робот", "dney": dney, "tekst": "«Робот увидел» нет %d дн. после выкладки: %s %s (%s): звено 2" % (
                dney, s["nomer"], s["stranica"], ", ".join(s["zhdem_robota"]))})
        if s["zhdet_dney"] is not None and s["zhdet_dney"] > VYKLADKA_DNEY:
            pr_.append({"vid": "выкладка", "dney": s["zhdet_dney"], "tekst": "в ТЗ %d дн., не выложено: %s %s" % (
                s["zhdet_dney"], s["nomer"], s["stranica"])})
    if sost:
        med, cikly = propusknaya(sost, segodnya)
        sv.append("пропускная способность по журналу: медиана %g правок за 2 недели (циклы от свежего: %s)" % (
            med, ", ".join(str(c) for c in cikly)))

    for u in uroki(seo, segodnya):
        if u["data"] and (segodnya - u["data"]).days > UROK_DNEY:
            dney = (segodnya - u["data"]).days
            chto = "ждёт «ок» руководителя" if u["dorozhka"] == "маршрут" else "не внесён пакетом в базу"
            pr_.append({"vid": "урок", "dney": dney, "tekst": "урок %s %s %d дн.: %s" % (u["nomer"], chto, dney, u["nazvanie"][:70])})

    d_mon, trevoga, put_mon = monitor(seo, segodnya)
    if d_mon is None:
        sv.append("ежедневного монитора нет (seo/dannye/monitor/ пуст)")
    else:
        if (segodnya - d_mon).days >= MONITOR_DNEY:
            pr_.append({"vid": "монитор", "dney": (segodnya - d_mon).days,
                        "tekst": "ежедневный монитор не шёл %d дн. (последний снимок %s)" % ((segodnya - d_mon).days, d_mon.isoformat())})
        if trevoga:
            pr_.append({"vid": "красное", "dney": (segodnya - d_mon).days,
                        "tekst": "в мониторе %s красное или инцидент: %s" % (d_mon.isoformat(), put_mon.with_suffix(".json"))})
    dlinnye = [p for p in pr_ if (p["dney"] or 0) > RITM]
    rez["otstayot"] = len(pr_) >= OTSTAYOT_PROSROCHEK or bool(dlinnye)
    return rez


def tekst_uvedomleniya(rezultaty, segodnya):
    s_prosr = [r for r in rezultaty if r["prosrochki"]]
    vsego = sum(len(r["prosrochki"]) for r in rezultaty)
    stroki = ["Сторож SEO-ведения, %s: %s." % (
        segodnya.isoformat(),
        "всё в срок" if not vsego else "просрочек %d у %d из %d клиник" % (vsego, len(s_prosr), len(rezultaty)))]
    for r in rezultaty:
        if not r["prosrochki"]:
            continue
        stroki.append("%s%s:" % (r["klinika"], " (отстающий проект)" if r["otstayot"] else ""))
        for p in sorted(r["prosrochki"], key=lambda x: -(x["dney"] or 0)):
            stroki.append("  - " + p["tekst"])
    return "\n".join(stroki)


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Сторож цикла: просрочки разборов, замеров, «робот увидел», уроков.")
    ap.add_argument("--spisok", help="список клиник агентства (shablony/spisok-klinik.md)")
    ap.add_argument("--baza", nargs="+", help="папки баз клиник (если списка нет)")
    ap.add_argument("--segodnya", help="дата ГГГГ-ММ-ДД (по умолчанию сегодня)")
    ap.add_argument("--uvedomlenie", help="записать текст уведомления в этот файл")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not a.spisok and not a.baza:
        ap.error("нужен --spisok или --baza")
    segodnya = tablicy.data_iz(a.segodnya) if a.segodnya else date.today()
    if segodnya is None:
        ap.error("--segodnya: нужна дата ГГГГ-ММ-ДД")
    kliniki = spisok_klinik(a.spisok) if a.spisok else []
    for b in a.baza or []:
        kliniki.append({"klinika": Path(b).name, "baza": Path(b), "plan_razbora": None, "plan_peresmotra": None, "etap": ""})
    rezultaty = [proverit_kliniku(k, segodnya) for k in kliniki]
    tekst = tekst_uvedomleniya(rezultaty, segodnya)
    if a.uvedomlenie:
        Path(a.uvedomlenie).write_text(tekst + "\n", encoding="utf-8")
    if a.json:
        print(json.dumps({"segodnya": segodnya.isoformat(), "kliniki": rezultaty}, ensure_ascii=False, indent=1, default=str))
    else:
        print(tekst)
        for r in rezultaty:
            for s in r["svedeniya"]:
                print("  (%s) %s" % (r["klinika"], s))
    return 3 if any(r["prosrochki"] for r in rezultaty) else 0


if __name__ == "__main__":
    sys.exit(main())
