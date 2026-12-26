#!/usr/bin/env python3
"""Путь сайта в поиске: на каком этапе клиника, какой шаг следующий и кто его держит.

Один путь на Яндекс, Google и ответы нейросетей: этапы, шаги и ворота лежат в
put/put-sayta.json. Состояние сайта лежит в закрытой базе клиники: seo/put.tsv,
строка на шаг, а у шагов «по кругу» (5.3–5.9) строка на каждое направление.
Держит порядок код, а не память: следующий шаг у сайта всегда один, «готово»
без доказательства и ожидание без вопроса и срока не принимаются.

Команды:
  python put_sayta.py nachat <база>/seo/put.tsv --vhod а --sayt "Клиника А"
  python put_sayta.py napravlenie <база>/seo/put.tsv "Имплантация"
  python put_sayta.py otmetit <база>/seo/put.tsv 3.3 --status "ждём Яндекс" \\
      --chto "регион на проверке" --srok 2026-10-15
  python put_sayta.py gde <база>/seo/put.tsv      где сайт и что дальше
  python put_sayta.py shag 5.4                    один шаг целиком: зачем, как, чем доказать
  python put_sayta.py svod <база А>/seo/put.tsv <база Б>/seo/put.tsv
  python put_sayta.py svod --spisok <рабочая папка>/seo/spisok-klinik.md
  python put_sayta.py svod          список берём из ~/.config/seo-vedenie/config.json
  python put_sayta.py proverka      цел ли источник и свежи ли страницы
  python put_sayta.py stranica      собрать страницы пути из источника

Вход: «а» сайт уже работает, «б» новый сайт (сначала спрос и карта страниц,
потом разработка), «в» переезд или переделка. Порядок шагов у входов разный.
Код возврата: 0 порядок, 2 ошибка в файле или источнике, 3 есть шаги, у которых
прошёл срок: пора смотреть ответ или замер. Файл клиники меняют только nachat,
napravlenie и otmetit. Появился в методике новый шаг: у клиник он сам встаёт
«не начато».
"""
import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import tablicy  # noqa: E402

KOREN = Path(__file__).resolve().parent.parent
ISTOCHNIK = KOREN / "put" / "put-sayta.json"
PUT_VERSIYA = "3"  # старший номер пути: файл клиники с другим номером ведётся по чужим шагам
STOLBCY = ["shag", "napravlenie", "status", "data", "kto_derzhit", "sleduyushchee", "srok", "dokazatelstvo"]
GOTOVO, NE_NUZHNO = "готово", "не нужно"
ZAKRYT = (GOTOVO, NE_NUZHNO)
ZHDYOM_RUK = "ждём руководителя"
ZHDYOM_LYUDEY = {"ждём клинику": "клиника", ZHDYOM_RUK: "руководитель", "ждём проект": "проект"}
ZHDYOM_POISK = {"ждём Яндекс": "Яндекс", "ждём Google": "Google"}
ZHDYOM = {**ZHDYOM_LYUDEY, **ZHDYOM_POISK}
V_RABOTE, NE_NACHATO = "в работе", "не начато"
VHOD_LATINICEY = {"a": "а", "b": "б", "v": "в"}
POLYA_SHAGA = ("kod", "imya", "kto", "prosto", "gotovo", "dokazatelstvo", "klient", "kak")


METKA_OT, METKA_DO = "<!-- этапы: начало, собирает put_sayta.py stranica -->", "<!-- этапы: конец -->"


class OshibkaPuti(Exception):
    """Файл пути или источник нельзя читать: сообщение для человека."""


# --- источник ---------------------------------------------------------------

def istochnik(put=ISTOCHNIK):
    with open(put, encoding="utf-8") as f:
        return json.load(f)


def shagi(d):
    """Код шага -> шаг с полем etap (код этапа)."""
    return {s["kod"]: dict(s, etap=e["kod"]) for e in d["etapy"] for s in e["shagi"]}


def dostupnye(d, vhod):
    """Шаги, которые есть в этом входе: у работающего сайта нет шага «требования к новому сайту»."""
    return [s["kod"] for e in d["etapy"] for s in e["shagi"] if not s.get("vhody") or vhod in s["vhody"]]


def ranshe(d, vhod, kod):
    """Чего шаг ждёт в этом входе: общие предшественники, которые стоят раньше него, и свои у входа."""
    opis = d["vhody"][vhod]
    mesto = {k: i for i, k in enumerate(opis["poryadok"])}
    obshchie = [p for p in shagi(d)[kod].get("posle", []) if mesto.get(p, 10 ** 6) < mesto[kod]]
    return obshchie + [p for p in opis.get("posle", {}).get(kod, []) if p not in obshchie]


def fazy(d, vhod):
    """Части пути у входа, где порядок другой: [(имя, [коды])]. Нет частей: одна безымянная."""
    opis = d["vhody"][vhod]
    rez = [("", [])]
    nachala = {f["s"]: f["imya"] for f in opis.get("fazy", [])}
    for k in opis["poryadok"]:
        if k in nachala:
            rez.append((nachala[k], []))
        rez[-1][1].append(k)
    return [f for f in rez if f[1]]


def proverit_istochnik(d, koren=KOREN):
    """Ошибки источника пути списком строк (пусто = цел)."""
    osh = []
    kody = [s["kod"] for e in d["etapy"] for s in e["shagi"]]
    for k in sorted({k for k in kody if kody.count(k) > 1}):
        osh.append("код шага повторяется: %s" % k)
    vse = shagi(d)
    for st in list(ZHDYOM_LYUDEY) + list(ZAKRYT) + [V_RABOTE, NE_NACHATO]:
        if st not in d["statusy"]:
            osh.append("в источнике нет статуса «%s», который знает скрипт" % st)
    if not any(st in d["statusy"] for st in ZHDYOM_POISK):
        osh.append("в источнике нет статуса ожидания поисковика: «%s»" % "» или «".join(ZHDYOM_POISK))
    for e in d["etapy"]:
        for s in e["shagi"]:
            for pole in POLYA_SHAGA:
                if not s.get(pole):
                    osh.append("%s: пустое поле %s" % (s.get("kod", "?"), pole))
            if not s["kod"].startswith(e["kod"] + "."):
                osh.append("%s стоит в этапе %s" % (s["kod"], e["kod"]))
            if s.get("kto") not in d["roli"]:
                osh.append("%s: неизвестная роль «%s»" % (s["kod"], s.get("kto")))
            for p in s.get("posle", []):
                if p not in vse:
                    osh.append("%s: предшественника %s нет" % (s["kod"], p))
            for f in s.get("kak", []):
                if not (Path(koren) / f).exists():
                    osh.append("%s: нет файла %s" % (s["kod"], f))
            for v in s.get("vhody", []):
                if v not in d["vhody"]:
                    osh.append("%s: входа «%s» нет" % (s["kod"], v))
        for k in e["vorota"]["shagi"]:
            if k not in vse or vse[k]["etap"] != e["kod"]:
                osh.append("ворота этапа %s: шаг %s не из этого этапа" % (e["kod"], k))
    for p in d.get("processy", []):
        if p.get("nachalo") not in vse:
            osh.append("%s: шага начала %s нет" % (p["kod"], p.get("nachalo")))
        for f in p.get("kak", []):
            if not (Path(koren) / f).exists():
                osh.append("%s: нет файла %s" % (p["kod"], f))
    for v, opis in d["vhody"].items():
        por = opis["poryadok"]
        nuzhny = set(dostupnye(d, v))
        if sorted(por) != sorted(nuzhny):
            lishnie, net = sorted(set(por) - nuzhny), sorted(nuzhny - set(por))
            osh.append("вход «%s»: порядок неполный: лишние %s, нет %s, повторов %d" % (v, lishnie, net, len(por) - len(set(por))))
        for k, svoi in opis.get("posle", {}).items():
            for x in [k] + svoi:
                if x not in vse:
                    osh.append("вход «%s»: в своих зависимостях неизвестный шаг %s" % (v, x))
        for k in opis.get("vorota", []):
            if k not in vse:
                osh.append("вход «%s»: ворота на неизвестном шаге %s" % (v, k))
        for f in opis.get("fazy", []):
            if f["s"] not in vse:
                osh.append("вход «%s»: часть «%s» начинается с неизвестного шага %s" % (v, f["imya"], f["s"]))
    if osh:
        return osh
    # Для работающего сайта порядок обязан уважать все зависимости. У другого входа часть общих
    # зависимостей стоит позже и не действует, но без опоры шаг не остаётся: её даёт сам вход.
    for v, opis in d["vhody"].items():
        por = opis["poryadok"]
        for k in por:
            svoi = opis.get("posle", {}).get(k, [])
            for p in (vse[k].get("posle", []) if v == "а" else []) + svoi:
                if p not in por:
                    osh.append("вход «%s»: %s ждёт %s, а этого шага здесь нет" % (v, k, p))
                elif por.index(p) > por.index(k):
                    osh.append("вход «%s»: %s стоит раньше своего предшественника %s" % (v, k, p))
            if vse[k].get("posle") and not ranshe(d, v, k):
                osh.append("вход «%s»: %s ничего не ждёт и открылся бы в первый день" % (v, k))
    # Круг в зависимостях остановил бы путь навсегда.
    cvet = {}

    def obhod(k, sled):
        if cvet.get(k) == 2:
            return
        if cvet.get(k) == 1:
            osh.append("круг в зависимостях: %s" % " → ".join(sled + [k]))
            return
        cvet[k] = 1
        for p in vse[k].get("posle", []):
            obhod(p, sled + [k])
        cvet[k] = 2

    for k in kody:
        obhod(k, [])
    return osh


def _ssylki(d, kak):
    """Файлы шага ссылками от папки put/, с понятными именами."""
    imena = d.get("imena_faylov", {})
    return ", ".join("[%s](%s)" % (imena.get(f, Path(f).name),
                                   Path(f).name if f.startswith("put/") else "../" + f) for f in kak)


def ves_shag(d, s, ssylki=True):
    """Шаг целиком строками: и на страницу этапа, и в ответ команды shag."""
    kto = s["kto"] + (", нужно «да» руководителя" if s.get("da") else "")
    posle = ", ".join(s.get("posle", [])) or "сразу"
    rez = ["%s" % s["prosto"], "",
           "- **Кто:** %s. **После:** %s.%s" % (kto, posle, " **Круг:** по каждому направлению." if s.get("krug") else ""),
           "- **Готово, когда:** %s." % s["gotovo"].rstrip("."),
           "- **Доказательство:** %s." % s["dokazatelstvo"].rstrip(".")]
    for pole, imya in (("yandex", "Яндекс"), ("google", "Google")):
        if s.get(pole):
            rez.append("- **%s:** %s." % (imya, s[pole].rstrip(".")))
    if s.get("vhody"):
        rez.append("- **Только вход:** %s." % ", ".join("«%s»" % v for v in s["vhody"]))
    kak = _ssylki(d, s["kak"]) if ssylki else ", ".join(s["kak"])
    rez.append("- **Как:** %s.%s" % (kak, " Почему так: %s." % ", ".join(s["znaniya"]) if s.get("znaniya") else ""))
    rez.append("- **Клиенту:** %s." % s["klient"].rstrip("."))
    return rez


def _shapka_stranicy(d, zagolovok):
    return ["# %s" % zagolovok, "",
            "Собрано из [put-sayta.json](put-sayta.json) командой `python3 scripts/put_sayta.py stranica`:",
            "правят источник, а не эту страницу. Путь %s от %s." % (d["versiya"], d["obnovleno"])]


def _fayl_etapa(e):
    return "etap-%02d.md" % int(e["kod"])


def stranica_etapa(d, e):
    """Один этап: читают только текущий, а не весь путь."""
    vorota = e["vorota"]["tekst"].rstrip(".")
    if e["vorota"]["shagi"]:
        vorota += " (шаги %s)" % ", ".join(e["vorota"]["shagi"])
    vyhod = _shapka_stranicy(d, "Этап %s. %s" % (e["kod"], e["imya"]))
    vyhod += ["", "**Вопрос этапа.** %s" % e["vopros"], "", e["prosto"], "",
              "- **Дальше пускают ворота:** %s." % vorota,
              "- **Клиника получает:** %s." % e["klient"].rstrip("."),
              "- **В обычном агентстве это называется:** %s." % e["agentstvo"].rstrip(".")]
    if e.get("krug"):
        vyhod += ["", e["krug"]]
    for s in e["shagi"]:
        vyhod += ["", "## %s %s" % (s["kod"], s["imya"]), ""] + ves_shag(d, s)
    return "\n".join(vyhod) + "\n"


def stranica_shagov(d):
    """Оглавление пути: строка на шаг, процессы и порядок по входам."""
    vyhod = _shapka_stranicy(d, "Шаги пути сайта")
    vyhod += ["", "Здесь только список. Один шаг целиком: `python3 scripts/put_sayta.py shag 5.4` или страница этапа.",
              "«Да»: без согласия руководителя шаг не закрыть. «Круг»: шаг повторяется по каждому направлению."]
    for e in d["etapy"]:
        vyhod += ["", "## Этап %s. [%s](%s)%s" % (e["kod"], e["imya"], _fayl_etapa(e), " · идёт рядом" if e.get("ryadom") else ""), "",
                  "| Шаг | Готово, когда | Кто | После |", "|---|---|---|---|"]
        for s in e["shagi"]:
            kto = s["kto"] + (" + «да»" if s.get("da") else "") + (" · круг" if s.get("krug") else "")
            vyhod.append("| **%s** %s%s | %s | %s | %s |" % (
                s["kod"], s["imya"], " (только вход %s)" % ", ".join("«%s»" % v for v in s["vhody"]) if s.get("vhody") else "",
                s["gotovo"], kto, ", ".join(s.get("posle", [])) or "сразу"))
    vyhod += ["", "## Что повторяется по запросу", "",
              "Само по расписанию ничего не запускается ([механика](../SKILL.md)).", "",
              "| Процесс | Когда | Кто | Зачем | Начинается после | Как |", "|---|---|---|---|---|---|"]
    for p in d["processy"]:
        vyhod.append("| **%s** %s | %s | %s | %s | %s | %s |" % (
            p["kod"], p["imya"], p["kogda"], p["kto"], p["zachem"], p["nachalo"], _ssylki(d, p["kak"])))
    vyhod += ["", "## Порядок по входам", ""]
    for v, opis in d["vhody"].items():
        vyhod.append("- **Вход «%s», %s** (%s): %s." % (
            v, opis["imya"][0].lower() + opis["imya"][1:], opis["kogda"],
            "; ".join((i + ": " if i else "") + " → ".join(kody) for i, kody in fazy(d, v))))
        svoi = opis.get("posle", {})
        if svoi:
            vyhod.append("  Здесь шаги ждут ещё и других: %s." % "; ".join(
                "%s после %s" % (k, ", ".join(svoi[k])) for k in opis["poryadok"] if k in svoi))
        if opis.get("vorota"):
            vyhod.append("  Кроме обычных ворот здесь держат дорогу шаги %s." % ", ".join(opis["vorota"]))
    return "\n".join(vyhod) + "\n"


def tablica_etapov(d):
    """Десять этапов простыми словами: для руководителя и клиники."""
    rez = ["| Этап | Что делаем и зачем | Что получает клиника |", "|---|---|---|"]
    for e in d["etapy"]:
        rez.append("| **%s. %s** | %s | %s |" % (e["kod"], e["imya"], e["prosto"], e["klient"]))
    return "\n".join(rez)


def stranicy(d, koren=KOREN):
    """Все страницы, которые собираются из источника: {путь: текст}."""
    papka = Path(koren) / "put"
    rez = {papka / "shagi.md": stranica_shagov(d)}
    for e in d["etapy"]:
        rez[papka / _fayl_etapa(e)] = stranica_etapa(d, e)
    prosto = papka / "prosto.md"
    if prosto.exists():  # здесь руками написано всё, кроме таблицы между метками
        t = prosto.read_text(encoding="utf-8")
        if METKA_OT in t and METKA_DO in t:
            do, posle = t.split(METKA_OT, 1)[0], t.split(METKA_DO, 1)[1]
            rez[prosto] = do + METKA_OT + "\n" + tablica_etapov(d) + "\n" + METKA_DO + posle
    return rez


# --- файл клиники -----------------------------------------------------------

def novyy_ryad(shag, napravlenie=""):
    r = dict.fromkeys(STOLBCY, "")
    r.update({"shag": shag, "napravlenie": napravlenie, "status": NE_NACHATO})
    return r


def novye_ryady(d, vhod):
    """Строка «не начато» на каждый шаг в порядке входа. Направления добавляет команда napravlenie."""
    return [novyy_ryad(k) for k in d["vhody"][vhod]["poryadok"]]


def fayl_puti(put):
    """Файл пути. Назвали папку (базу клиники или её seo): берём put.tsv внутри."""
    put = Path(put)
    if put.is_dir():
        return put / "put.tsv" if put.name == "seo" else put / "seo" / "put.tsv"
    return put


def spisok_agentstva():
    """Список клиник агентства из настройки {"spisok_klinik": путь}. Настройки нет: None, клиника одна."""
    fayl = Path(os.environ.get("SEO_VEDENIE_CONFIG") or Path.home() / ".config" / "seo-vedenie" / "config.json")
    try:
        spisok = Path(json.loads(fayl.read_text(encoding="utf-8"))["spisok_klinik"]).expanduser()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return spisok if spisok.is_file() else None


def fayl_kliniki(k):
    """Где сейчас файл пути клиники из списка: в её базе, а до переноса там, где назван в столбце «Отметки»."""
    v_baze = Path(k["baza"]) / "seo" / "put.tsv"
    return k["otmetki"] if k["otmetki"] and not v_baze.exists() else v_baze


def uzhe_vedyotsya(put):
    """Файла пути в базе нет, но отметки сайта уже ведут в общей папке: заводить путь заново нельзя."""
    spisok = spisok_agentstva()
    if not spisok or Path(put).name != "put.tsv":
        return ""
    import storozh  # только здесь: сторож сам зовёт этот скрипт
    for k in storozh.spisok_klinik(spisok):
        if k["otmetki"] and k["otmetki"].exists() and Path(k["baza"]).resolve() == Path(put).resolve().parent.parent:
            return ("отметки сайта «%s» уже есть, путь заново не заводите. Сначала перенесите их в эту базу: %s"
                    % (k["klinika"], k["perenos"] or "скопируйте %s в %s" % (k["otmetki"], put)))
    return ""


def prochitat(put):
    """seo/put.tsv -> (шапка {путь, сайт, вход, начат}, строки)."""
    put = fayl_puti(put)
    if not put.exists():
        raise OshibkaPuti("нет файла %s: %s" % (put, uzhe_vedyotsya(put) or "заведите командой nachat"))
    shapka, telo = {}, []
    for s in put.read_text(encoding="utf-8-sig").splitlines():
        if s.startswith("#"):
            for kusok in s.lstrip("# ").split("|"):
                klyuch, _, znachenie = kusok.partition(":")
                shapka[klyuch.strip().lower()] = znachenie.strip()
        elif s.strip():
            telo.append(s)
    zagolovok = [c.strip() for c in telo[0].split("\t")] if telo else []
    net = [c for c in STOLBCY if c not in zagolovok]
    if net:
        raise OshibkaPuti("%s: нет столбцов %s" % (put, ", ".join(net)))
    ryady = []
    for s in telo[1:]:
        yacheyki = [c.strip() for c in s.split("\t")]
        if len(yacheyki) > len(zagolovok) and any(yacheyki[len(zagolovok):]):
            raise OshibkaPuti("%s: лишний столбец в строке «%s»" % (put, s[:60]))
        r = dict(zip(zagolovok, yacheyki))
        ryady.append({c: r.get(c, "") for c in STOLBCY})
    shapka["вход"] = VHOD_LATINICEY.get(shapka.get("вход", "").lower(), shapka.get("вход", "").lower())
    return shapka, ryady


def zapisat(put, shapka, ryady):
    stroki = ["# путь: %s | сайт: %s | вход: %s | начат: %s" % (
        PUT_VERSIYA, shapka.get("сайт", ""), shapka["вход"], shapka.get("начат", "")),
              "\t".join(STOLBCY)]
    stroki += ["\t".join(" ".join(r[c].split()) for c in STOLBCY) for r in ryady]
    put = Path(put)
    put.parent.mkdir(parents=True, exist_ok=True)
    put.write_text("\n".join(stroki) + "\n", encoding="utf-8")


def imya_ryada(d, r):
    s = shagi(d).get(r["shag"])
    return "%s %s%s" % (r["shag"], s["imya"] if s else "?", " (%s)" % r["napravlenie"] if r["napravlenie"] else "")


def proverit_put(d, shapka, ryady):
    """Ошибки файла клиники списком строк (пусто = можно верить)."""
    osh, vse, bylo = [], shagi(d), set()
    if shapka.get("путь", "") != PUT_VERSIYA:
        return ["файл старого пути: номера шагов в нём другие, отмечать по нему нельзя. "
                "Заведите новый командой nachat и перенесите отметки по смыслу, старый файл сохраните"]
    if shapka.get("вход") not in d["vhody"]:
        return ["первая строка: нужен вход %s, а стоит «%s»" % (
            " или ".join("«%s»" % v for v in d["vhody"]), shapka.get("вход", ""))]
    for r in ryady:
        imya = imya_ryada(d, r)
        if r["shag"] not in vse:
            osh.append("неизвестный шаг «%s»" % r["shag"])
            continue
        if r["shag"] not in dostupnye(d, shapka["вход"]):
            osh.append("%s: во входе «%s» этого шага нет" % (imya, shapka["вход"]))
        klyuch = (r["shag"], r["napravlenie"].lower())
        if klyuch in bylo:
            osh.append("%s: строка повторяется" % imya)
        bylo.add(klyuch)
        if r["napravlenie"] and not vse[r["shag"]].get("krug"):
            osh.append("%s: шаг один на сайт, направление не нужно" % imya)
        if r["status"] not in d["statusy"]:
            osh.append("%s: неизвестный статус «%s»" % (imya, r["status"]))
            continue
        for pole in ("data", "srok"):
            if r[pole] and tablicy.data_iz(r[pole]) is None:
                osh.append("%s: в «%s» нужна дата ГГГГ-ММ-ДД, а стоит «%s»" % (imya, pole, r[pole]))
        if r["status"] == "готово" and not (r["dokazatelstvo"] and r["data"]):
            osh.append("%s: «готово» без доказательства или даты" % imya)
        if r["status"] == "не нужно" and not r["dokazatelstvo"]:
            osh.append("%s: «не нужно» без причины" % imya)
        if r["status"] in ZHDYOM and not (r["sleduyushchee"] and r["srok"]):
            osh.append("%s: «%s» без вопроса или срока" % (imya, r["status"]))
    return osh


def dopolnit(d, shapka, ryady):
    """Шаги источника, которых в файле нет, встают «не начато». Возвращает их коды."""
    est = {(r["shag"], r["napravlenie"]) for r in ryady}
    napr, net = _napravleniya(ryady) or [""], []
    for k in d["vhody"].get(shapka.get("вход"), {}).get("poryadok", []):
        for n in napr if shagi(d)[k].get("krug") else [""]:
            if (k, n) not in est:
                ryady.append(novyy_ryad(k, n))
                net.append(k)
    return list(dict.fromkeys(net))


def ubrat_ushedshie(d, shapka, ryady):
    """Шаг методики ушёл из входа, а пустая строка в файле осталась: она не мешает. Сделанное не трогаем."""
    if shapka.get("вход") not in d["vhody"]:
        return ryady
    ushli = set(shagi(d)) - set(dostupnye(d, shapka["вход"]))
    return [r for r in ryady if r["shag"] not in ushli or r["status"] not in (NE_NACHATO, NE_NUZHNO)]


# --- где сайт ---------------------------------------------------------------

def derzhit(d, r):
    """Кто держит строку: явно записанный, тот, кого ждём, или роль шага."""
    return r["kto_derzhit"] or ZHDYOM.get(r["status"]) or shagi(d)[r["shag"]]["kto"]


def _napravleniya(ryady):
    rez = []
    for r in ryady:
        if r["napravlenie"] and r["napravlenie"] not in rez:
            rez.append(r["napravlenie"])
    return rez


def po_poryadku(d, vhod, ryady):
    """Строки в порядке пути; подряд идущие шаги по кругу: сначала всё первое направление."""
    vse = shagi(d)
    karta = {(r["shag"], r["napravlenie"]): r for r in ryady}
    napr = _napravleniya(ryady) or [""]
    rez, por, i = [], d["vhody"][vhod]["poryadok"], 0
    while i < len(por):
        if not vse[por[i]].get("krug"):
            rez.append(karta.get((por[i], "")))
            i += 1
            continue
        j = i
        while j < len(por) and vse[por[j]].get("krug"):
            j += 1
        rez += [karta.get((k, n)) for n in napr for k in por[i:j]]
        i = j
    return [r for r in rez if r]


def zakryt_shag(d, ryady, kod, napravlenie=""):
    """Закрыт ли шаг: для шага по кругу в этом направлении, без направления хотя бы в одном."""
    svoi = [r for r in ryady if r["shag"] == kod]
    if shagi(d)[kod].get("krug") and napravlenie:
        svoi = [r for r in svoi if r["napravlenie"] == napravlenie]
    return any(r["status"] in ZAKRYT for r in svoi)


def mozhno(d, vhod, ryady, r):
    """Чего шаг ещё ждёт от предыдущих: список незакрытых предшественников."""
    return [p for p in ranshe(d, vhod, r["shag"]) if not zakryt_shag(d, ryady, p, r["napravlenie"])]


def _schet(ryady):
    """Сделано и всего. Лишние шаги («не нужно») в счёт не идут: это не работа, а пропуск."""
    nuzhnye = [r for r in ryady if r["status"] != NE_NUZHNO]
    return {"zakryto": sum(1 for r in nuzhnye if r["status"] == GOTOVO), "vsego": len(nuzhnye)}


def _kratko(d, r, segodnya=None):
    s = shagi(d)[r["shag"]]
    rez = {"shag": r["shag"], "imya": s["imya"], "napravlenie": r["napravlenie"], "status": r["status"],
           "derzhit": derzhit(d, r), "chto": r["sleduyushchee"], "srok": r["srok"], "da": bool(s.get("da")), "prosto": s["prosto"]}
    srok = tablicy.data_iz(r["srok"]) if r["srok"] else None
    rez["prosrochen_dney"] = (segodnya - srok).days if segodnya and srok and srok < segodnya else 0
    return rez


def sostoyanie(d, shapka, ryady, segodnya):
    """Этап, ворота, один следующий шаг, что рядом, кого ждём, у чего прошёл срок."""
    vhod = shapka["вход"]
    po_por = po_poryadku(d, vhod, ryady)
    otkrytye = [r for r in po_por if r["status"] not in ZAKRYT]
    etapy = {e["kod"]: e for e in d["etapy"]}

    # Сейчас сайт там, где первый незакрытый шаг ворот. Этапы «рядом» дорогу не держат,
    # если вход не поставил свои ворота: новый сайт не открывают без текстов, врачей и согласий.
    svoi_vorota = d["vhody"][vhod].get("vorota", [])
    vorota = [k for k in d["vhody"][vhod]["poryadok"] if k in svoi_vorota or
              (k in etapy[shagi(d)[k]["etap"]]["vorota"]["shagi"] and not etapy[shagi(d)[k]["etap"]].get("ryadom"))]
    derzhit_kod = next((k for k in vorota if not zakryt_shag(d, ryady, k)), None)
    etap = etapy[shagi(d)[derzhit_kod]["etap"]] if derzhit_kod else d["etapy"][-1]

    idut = [r for r in otkrytye if r["status"] not in ZHDYOM]
    gotovy = [r for r in idut if r["status"] == V_RABOTE] + \
             [r for r in idut if r["status"] == NE_NACHATO and not mozhno(d, vhod, ryady, r)]
    # Первым идёт шаг, который открывает ворота этого этапа. Держат его другие: доделываем начатое и хвосты.
    u_vorot = [r for r in gotovy if r["shag"] in vorota and shagi(d)[r["shag"]]["etap"] == etap["kod"]]
    # Круг: закрытый шаг с полем «povtor» (дней) снова на очереди, когда срок подошёл. Первым последний этап: что подействовало.
    pora = [r for r in po_por if r["status"] == GOTOVO and shagi(d)[r["shag"]].get("povtor") and tablicy.data_iz(r["data"] or "")
            and (segodnya - tablicy.data_iz(r["data"])).days >= shagi(d)[r["shag"]]["povtor"]]
    pora.sort(key=lambda r: shagi(d)[r["shag"]]["etap"] != d["etapy"][-1]["kod"])
    sleduyushchiy = (u_vorot + gotovy + pora)[0] if gotovy or pora else None
    if not derzhit_kod and sleduyushchiy:  # ворота позади, а работа ещё есть: показываем её этап, а не последний
        etap = etapy[shagi(d)[sleduyushchiy["shag"]]["etap"]]
    # Раньше него по порядку стоит шаг, который ждёт чужого ответа: называем, иначе кажется, что ведём не туда.
    ranshe_stoit = None
    if sleduyushchiy and sleduyushchiy["status"] == NE_NACHATO:
        for r in po_por[:po_por.index(sleduyushchiy)]:
            zhdyot = [z for z in mozhno(d, vhod, ryady, r) if any(x["shag"] == z and x["status"] in ZHDYOM for x in ryady)]
            if r["status"] == NE_NACHATO and zhdyot:
                ranshe_stoit = {"shag": r["shag"], "imya": shagi(d)[r["shag"]]["imya"],
                                "zhdyot": [{"shag": z, "imya": shagi(d)[z]["imya"]} for z in zhdyot]}
                break
    # Рядом: по одному шагу на каждого другого исполнителя, и отдельно по этапам, которые идут рядом.
    def polosa(r):
        return bool(etapy[shagi(d)[r["shag"]]["etap"]].get("ryadom")), derzhit(d, r)

    ryadom, zanyaty = [], {polosa(sleduyushchiy)} if sleduyushchiy else set()
    for r in gotovy:
        if r is not sleduyushchiy and polosa(r) not in zanyaty:
            zanyaty.add(polosa(r))
            ryadom.append(_kratko(d, r, segodnya))

    yacheyki = {}
    for e in d["etapy"]:
        svoi = [r for r in ryady if shagi(d)[r["shag"]]["etap"] == e["kod"]]
        proydeny = bool(e["vorota"]["shagi"]) and all(zakryt_shag(d, ryady, k) for k in e["vorota"]["shagi"])
        nachat_ = any(r["status"] not in (NE_NACHATO, NE_NUZHNO) for r in svoi)
        yacheyki[e["kod"]] = dict(_schet(svoi), vorota=proydeny, nachat=nachat_)

    napravleniya = []
    for n in _napravleniya(ryady):
        svoi = [r for r in po_por if r["napravlenie"] == n]
        tek = next((r for r in svoi if r["status"] not in ZAKRYT), None)
        napravleniya.append(dict(_schet(svoi), imya=n, seychas=_kratko(d, tek, segodnya) if tek else None))
    kratko = [_kratko(d, r, segodnya) for r in otkrytye]
    otmetki = [x for x in map(tablicy.data_iz, [r["data"] for r in ryady if r["data"]] + [shapka.get("начат", "")]) if x]
    dney = (segodnya - max(otmetki)).days if otmetki else 0
    return {
        "sayt": shapka.get("сайт", ""), "vhod": vhod, "nachat": shapka.get("начат", ""),
        "etap": {"kod": etap["kod"], "iz": len(d["etapy"]), "imya": etap["imya"], "vopros": etap["vopros"], "vorota": etap["vorota"]["tekst"],
                 "chast": next((i for i, kody in fazy(d, vhod) if derzhit_kod in kody), "")},
        "derzhit_vorota": next((_kratko(d, r, segodnya) for r in po_por
                                if r["shag"] == derzhit_kod and r["status"] not in ZAKRYT), None),
        "sleduyushchiy": _kratko(d, sleduyushchiy, segodnya) if sleduyushchiy else None,
        "ranshe_stoit": ranshe_stoit,
        "ryadom": ryadom,
        "zhdyom": [k for k in kratko if k["status"] in ZHDYOM],
        "prosrocheno": [k for k in kratko if k["prosrochen_dney"] > 0],
        "pora": [dict(_kratko(d, r, segodnya), dney=(segodnya - tablicy.data_iz(r["data"])).days) for r in pora],
        "napravleniya": napravleniya, "etapy": yacheyki,
        "otmetka": max(otmetki).isoformat() if otmetki else "",
        "otmetka_dney": dney,
    }


def strokoy(k):
    chasti = ["%s %s%s" % (k["shag"], k["imya"], " (%s)" % k["napravlenie"] if k["napravlenie"] else "")]
    if k["chto"]:
        chasti.append(k["chto"])
    chasti.append("держит %s" % k["derzhit"] + (", нужно «да» руководителя" if k["da"] and k["status"] not in ZHDYOM else ""))
    if k["srok"]:
        chasti.append("срок %s" % k["srok"] if k["prosrochen_dney"] <= 0 else
                      "можно смотреть с %s" % k["srok"] if k["status"] in ZHDYOM_POISK else
                      "срок %s прошёл, %d дн. назад" % (k["srok"], k["prosrochen_dney"]))
    return "; ".join(chasti)


def tekst_gde(s, posle_otmetki=False):
    """Где сайт и что дальше. После отметки шага коротко: этап, решение, срок, следующий шаг; списки по команде gde."""
    rez = ["%s, вход «%s», на пути с %s" % (s["sayt"] or "Сайт", s["vhod"], s["nachat"] or "?"),
           "Этап %s из %d «%s»%s. %s" % (s["etap"]["kod"], s["etap"]["iz"], s["etap"]["imya"],
                                       ", " + s["etap"]["chast"] if s["etap"]["chast"] else "", s["etap"]["vopros"]),
           "Дальше пустим, когда: %s." % s["etap"]["vorota"].rstrip(".")]
    if s["derzhit_vorota"]:
        rez.append("Держит дорогу: %s (%s)." % (strokoy(s["derzhit_vorota"]), s["derzhit_vorota"]["status"]))
    # Поломку нашли, правка готова, а слово за руководителем: это важнее любого следующего шага.
    resheniya = [k for k in s["zhdyom"] if k["status"] == ZHDYOM_RUK]
    if resheniya:
        rez.append("Сначала решение руководителя:")
        rez += ["  - %s" % strokoy(k) for k in resheniya]
    podoshlo = [k for k in s["prosrocheno"] if k["status"] != ZHDYOM_RUK and k != s["sleduyushchiy"]]
    if podoshlo:
        rez.append("Сначала то, у чего подошёл срок:")
        rez += ["  - %s" % strokoy(k) for k in podoshlo]
    if s["sleduyushchiy"]:
        rez.append("Следующий шаг: %s." % strokoy(s["sleduyushchiy"]))
        rez.append("Зачем он: %s" % s["sleduyushchiy"]["prosto"])
        if s["ranshe_stoit"]:
            rez.append("По порядку раньше стоит %s %s, но он ждёт: %s. Ответят, возвращаемся к нему." % (
                s["ranshe_stoit"]["shag"], s["ranshe_stoit"]["imya"],
                ", ".join("%s %s" % (z["shag"], z["imya"]) for z in s["ranshe_stoit"]["zhdyot"])))
    else:
        rez.append("Следующего шага нет: всё открытое ждёт ответа." if s["zhdyom"] else "Открытых шагов нет.")
    if s["pora"]:
        rez.append("Пора повторить: " + "; ".join("%s %s (прошло %d дн.)" % (k["shag"], k["imya"], k["dney"]) for k in s["pora"]) + ".")
    if posle_otmetki:
        rez.append("Рядом можно вести: %d, ждём ответа: %d. Списком покажет команда gde." % (len(s["ryadom"]), len(s["zhdyom"])))
        return "\n".join(rez)
    if s["otmetka"]:
        rez.append("Последняя отметка %s, %d дн. назад." % (s["otmetka"], s["otmetka_dney"]))
    for zag, spisok in (("Рядом, не дожидаясь", s["ryadom"]), ("Ждём", [k for k in s["zhdyom"] if k["status"] != ZHDYOM_RUK and not k["prosrochen_dney"]])):
        if spisok:
            rez.append(zag + ":")
            rez += ["  - %s" % strokoy(k) for k in spisok]
    for n in s["napravleniya"]:
        rez.append("Направление «%s»: закрыто %d из %d%s" % (
            n["imya"], n["zakryto"], n["vsego"], ", сейчас %s %s" % (n["seychas"]["shag"], n["seychas"]["imya"]) if n["seychas"] else ""))
    return "\n".join(rez)


def yacheyka(e):
    """✓ этап закрыт; ✓ 4/6 ворота пройдены, есть хвост; 2/6 идёт; · не начат; – этому сайту не нужен."""
    if not e["vsego"]:
        return "–"
    if e["zakryto"] == e["vsego"]:
        return "✓"
    if e["vorota"]:
        return "✓ %d/%d" % (e["zakryto"], e["vsego"])
    return "%d/%d" % (e["zakryto"], e["vsego"]) if e["nachat"] else "·"


def tekst_svod(d, sostoyaniya):
    kody = [e["kod"] for e in d["etapy"]]
    rez = ["| Сайт | Этап | %s | Следующий шаг | Держит | Срок | Ждём | Отметка |" % " | ".join(kody),
           "|---|---|%s---|---|---|---|---|" % ("---|" * len(kody))]
    for s in sostoyaniya:
        k = s["sleduyushchiy"]
        rez.append("| %s | %s %s%s | %s | %s | %s | %s | %s | %s |" % (
            s["sayt"], s["etap"]["kod"], s["etap"]["imya"], " (%s)" % s["etap"]["chast"] if s["etap"]["chast"] else "",
            " | ".join(yacheyka(s["etapy"][x]) for x in kody),
            "%s %s%s" % (k["shag"], k["chto"] or k["imya"], " (%s)" % k["napravlenie"] if k["napravlenie"] else "") if k else "нет",
            k["derzhit"] if k else "", (k["srok"] or "") if k else "",
            "; ".join("%s: %s" % (z["derzhit"], z["chto"]) for z in s["zhdyom"]) or "никого",
            s["otmetka"]))
    return "\n".join(rez)


# --- команды ----------------------------------------------------------------

def prochitat_i_proverit(d, put):
    shapka, ryady = prochitat(put)
    ryady = ubrat_ushedshie(d, shapka, ryady)
    osh = proverit_put(d, shapka, ryady)
    if osh:
        raise OshibkaPuti("%s:\n%s" % (put, "\n".join("  - " + o for o in osh)))
    dopolnit(d, shapka, ryady)
    return shapka, ryady


def k_nachat(d, a):
    put = Path(a.put)
    if put.exists():
        raise OshibkaPuti("%s уже есть, поверх не пишу" % put)
    uzhe = uzhe_vedyotsya(put)
    if uzhe:
        raise OshibkaPuti(uzhe)
    vhod = VHOD_LATINICEY.get(a.vhod.lower(), a.vhod.lower())
    if vhod not in d["vhody"]:
        raise OshibkaPuti("вход «%s»: нужен %s" % (a.vhod or "", " или ".join(
            "«%s» (%s)" % (v, o["imya"][0].lower() + o["imya"][1:]) for v, o in d["vhody"].items())))
    zapisat(put, {"сайт": a.sayt, "вход": vhod, "начат": a.segodnya.isoformat()}, novye_ryady(d, vhod))
    print("Заведён %s: вход «%s», %s." % (put, vhod, d["vhody"][vhod]["imya"].lower()))
    return 0


def k_napravlenie(d, a):
    shapka, ryady = prochitat_i_proverit(d, a.put)
    imya = " ".join(a.imya.split())
    if not imya:
        raise OshibkaPuti("направление без названия")
    if imya.lower() in [n.lower() for n in _napravleniya(ryady)]:
        raise OshibkaPuti("направление «%s» уже есть" % imya)
    krug = [k for k in d["vhody"][shapka["вход"]]["poryadok"] if shagi(d)[k].get("krug")]
    pustye = [r for r in ryady if r["shag"] in krug and not r["napravlenie"]]
    if pustye:  # первое направление занимает заготовленные строки
        for r in pustye:
            r["napravlenie"] = imya
    else:
        for k in krug:
            posledniy = max(i for i, r in enumerate(ryady) if r["shag"] == k)
            ryady.insert(posledniy + 1, novyy_ryad(k, imya))
    zapisat(a.put, shapka, ryady)
    print("Направление «%s» добавлено: шаги %s." % (imya, ", ".join(krug)))
    return 0


def k_otmetit(d, a):
    shapka, ryady = prochitat_i_proverit(d, a.put)
    svoi = [r for r in ryady if r["shag"] == a.shag and r["napravlenie"].lower() == (a.napravlenie or "").lower()]
    if not svoi:
        est = [r["napravlenie"] for r in ryady if r["shag"] == a.shag]
        raise OshibkaPuti("нет строки %s%s%s" % (a.shag, " (%s)" % a.napravlenie if a.napravlenie else "",
                                                "; есть направления: %s" % ", ".join(est) if any(est) else ""))
    r = svoi[0]
    r.update({"status": a.status, "data": a.segodnya.isoformat(), "sleduyushchee": a.chto or "",
              "srok": a.srok or "", "kto_derzhit": a.kto or ""})
    if a.dokazatelstvo:
        r["dokazatelstvo"] = a.dokazatelstvo
    osh = proverit_put(d, shapka, ryady)
    if osh:
        raise OshibkaPuti("не записано:\n%s" % "\n".join("  - " + o for o in osh))
    zapisat(a.put, shapka, ryady)
    print("Записано: %s, «%s»." % (imya_ryada(d, r), a.status))
    zhdyot = mozhno(d, shapka["вход"], ryady, r) if a.status == GOTOVO else []
    if zhdyot:
        print("Проверьте: раньше по порядку стоят шаги, которые ещё не закрыты: %s. Если готовое на них "
              "опирается, верните шаг «в работе»; если они сделаны, отметьте и их." % ", ".join(
                  "%s %s" % (k, shagi(d)[k]["imya"]) for k in zhdyot))
    print(tekst_gde(sostoyanie(d, shapka, ryady, a.segodnya), posle_otmetki=True))
    return 0


def k_gde(d, a):
    shapka, ryady = prochitat_i_proverit(d, a.put)
    s = sostoyanie(d, shapka, ryady, a.segodnya)
    print(json.dumps(s, ensure_ascii=False, indent=1) if a.json else tekst_gde(s))
    return 3 if s["prosrocheno"] else 0


def k_svod(d, a):
    puti = []
    for x in a.sayty or []:
        imya, znak, put = x.partition("=")
        puti.append((imya.strip(), fayl_puti(put)) if znak else ("", fayl_puti(x)))  # имя возьмём из шапки файла
    spisok = a.spisok or (None if puti else spisok_agentstva())
    if spisok:
        import storozh  # только здесь: сторож сам зовёт этот скрипт
        puti += [(k["klinika"], fayl_kliniki(k)) for k in storozh.spisok_klinik(spisok)]
    if not puti:
        raise OshibkaPuti("svod: назовите файлы put.tsv (можно «Имя=путь») или --spisok")
    sost, bez = [], []
    for imya, put in puti:
        try:
            shapka, ryady = prochitat_i_proverit(d, put)
        except OshibkaPuti as e:
            bez.append("%s: %s" % (imya or put, e))
            continue
        sost.append(dict(sostoyanie(d, shapka, ryady, a.segodnya), sayt=imya or shapka.get("сайт") or str(put)))
    if a.json:
        print(json.dumps({"segodnya": a.segodnya.isoformat(), "sayty": sost, "ne_prochitano": bez}, ensure_ascii=False, indent=1))
    else:
        print(tekst_svod(d, sost))
        for b in bez:
            print("\nНе в таблице: " + b)
    if bez:
        return 2
    return 3 if any(s["prosrocheno"] for s in sost) else 0


def k_shag(d, a):
    s = shagi(d).get(a.shag)
    if not s:
        raise OshibkaPuti("шага «%s» нет: этапы 1–%d, коды вида 5.4" % (a.shag, len(d["etapy"])))
    etap = next(e for e in d["etapy"] if e["kod"] == s["etap"])
    print("%s %s · этап %s «%s»" % (s["kod"], s["imya"], etap["kod"], etap["imya"]))
    print("\n".join(x.replace("**", "") for x in ves_shag(d, s, ssylki=False) if x))
    for vhod, opis in d["vhody"].items():
        if s["kod"] in dostupnye(d, vhod):
            svoi = ranshe(d, vhod, s["kod"])
            if set(svoi) != set(s.get("posle", [])):   # общее «После» верно не для всех входов
                print("- Вход «%s», %s. После: %s." % (vhod, opis["imya"].lower(), ", ".join(svoi) or "сразу"))
    return 0


def k_proverka(d, a):
    osh = proverit_istochnik(d)
    if not osh:
        osh = ["put/%s отстала от источника: python3 scripts/put_sayta.py stranica" % put.name
               for put, tekst in stranicy(d).items() if not put.exists() or put.read_text(encoding="utf-8") != tekst]
    print("\n".join(osh) if osh else "Путь цел: этапов %d, шагов %d, входов %d." % (
        len(d["etapy"]), len(shagi(d)), len(d["vhody"])))
    return 2 if osh else 0


def k_stranica(d, a):
    osh = proverit_istochnik(d)
    if osh:
        raise OshibkaPuti("источник с ошибками, страницы не собираю:\n%s" % "\n".join("  - " + o for o in osh))
    vse = stranicy(d)
    for put, tekst in vse.items():
        put.write_text(tekst, encoding="utf-8")
    print("Собрано страниц: %d." % len(vse))
    return 0


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Путь сайта: этап, следующий шаг, кого ждём.")
    pod = ap.add_subparsers(dest="komanda", required=True)

    def komanda(imya, func, opisanie, put=True):
        p = pod.add_parser(imya, help=opisanie)
        if put:
            p.add_argument("put", help="seo/put.tsv в базе клиники или сама папка базы")
        p.add_argument("--segodnya", help="дата ГГГГ-ММ-ДД (по умолчанию сегодня)")
        p.set_defaults(func=func)
        return p

    p = komanda("nachat", k_nachat, "завести файл пути")
    p.add_argument("--vhod", default="", help="а: сайт работает; б: новый сайт; в: переезд или переделка")
    p.add_argument("--sayt", default="", help="название клиники")
    p = komanda("napravlenie", k_napravlenie, "добавить направление в шаги по кругу")
    p.add_argument("imya")
    p = komanda("otmetit", k_otmetit, "записать статус шага")
    p.add_argument("shag")
    p.add_argument("--status", required=True)
    p.add_argument("--napravlenie")
    p.add_argument("--chto", help="что делаем дальше или какой вопрос задан")
    p.add_argument("--srok", help="до какой даты, ГГГГ-ММ-ДД")
    p.add_argument("--kto", help="кто держит, если не роль шага")
    p.add_argument("--dokazatelstvo", help="файл, адрес или причина")
    p = komanda("gde", k_gde, "этап, следующий шаг, кого ждём")
    p.add_argument("--json", action="store_true")
    p = komanda("svod", k_svod, "таблица всех сайтов", put=False)
    p.add_argument("sayty", nargs="*", help="файлы put.tsv, имя берём из файла; другое имя: Имя=путь")
    p.add_argument("--spisok", help="список клиник агентства (shablony/spisok-klinik.md)")
    p.add_argument("--json", action="store_true")
    p = komanda("shag", k_shag, "один шаг целиком", put=False)
    p.add_argument("shag", help="код шага, например 5.4")
    komanda("proverka", k_proverka, "проверить источник пути и страницы", put=False)
    komanda("stranica", k_stranica, "собрать страницы пути", put=False)
    a = ap.parse_args(argv)
    a.segodnya = tablicy.data_iz(a.segodnya) if a.segodnya else date.today()
    if a.segodnya is None:
        ap.error("--segodnya: нужна дата ГГГГ-ММ-ДД")
    if getattr(a, "put", None):
        a.put = fayl_puti(a.put)
    try:
        return a.func(istochnik(), a)
    except OshibkaPuti as e:
        print("Ошибка: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
