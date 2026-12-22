#!/usr/bin/env python3
"""«Робот увидел»: дата, с которой поисковик видит правку, по данным кабинетов.

От этой даты идут все замеры D+N (sroki_zamerov.py, lib/zamer.py). Выкладка,
ответ IndexNow 202 и «заявка обработана» её не заменяют.

Для каждой выложенной правки, у которой нет даты «Робот увидел» по одному из
её поисковиков, скрипт ищет свидетельства после даты выкладки:

Яндекс, по выгрузкам Вебмастера (TSV скилла yandex-webmaster, --vebmaster):
  - страницы в поиске (insearch.sh --action samples: url, title, last_access),
    события поиска (search_events.sh --action samples: url, title, event,
    event_date), история важной страницы (important_urls.sh --action history,
    через --istoriya АДРЕС ФАЙЛ): версия страницы в поиске и её дата;
  - история обхода (indexing.sh --action samples: url, http_code, access_date):
    робот скачал страницу после выкладки с ответом 200.
  Есть ожидаемый title (признак «title «…»» правки или смена title на живой
  странице по снимкам монитора): нужен этот title в поиске. В поиске другой
  title после выкладки: «в поиске прежняя версия», ждём. Только обход без
  версии в поиске: дата обхода (так считает и Справка Яндекса).
  С ключом и --search-api: запрос «url:адрес» в Search API (платно, в
  пределах пакета клиники, не больше --limit вызовов за запуск); совпал
  title или фрагмент текста из признаков: дата снятия, «не позже».
Google, по проверке адреса Search Console (gsc.py inspect, --gsc): обход
  после выкладки и страница в индексе.
Нет данных: честно «не видно» с причиной. Через 14 дней после выкладки
(новая страница: через 7) это задача звену 2: IndexNow, переобход, ссылки.
В заголовке правки нет одного адреса страницы («sitemap.xml», «весь сайт»,
три адреса сразу): искать нечего, скрипт просит дописать карточку и чужую
дату не ставит.

С --zapisat дата ставится в журнал правок в поле «Робот увидел» в формате
«2026-12-05 Яндекс (robot_uvidel.py: как найдено)», уже записанное не
трогается. Код возврата 3, если есть правки для звена 2 или без адреса.

Примеры:
  python robot_uvidel.py --baza <база> --vebmaster <выгрузка>/insearch.tsv <выгрузка>/indexing.tsv \\
      --gsc <выгрузка>/google-indeks.tsv --zapisat
  python robot_uvidel.py --zhurnal zhurnal-pravok.md --istoriya https://example.ru/a/ istoriya-a.tsv
  python robot_uvidel.py --baza <база> --search-api --limit 10 --region 213
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sroki_zamerov  # noqa: E402
import monitor_vnedreniya  # noqa: E402
from lib import priznaki as pr  # noqa: E402
from lib import tablicy  # noqa: E402
from lib import zamer  # noqa: E402
from lib import zhurnal  # noqa: E402

UVIDEL, STARAYA, NE_VIDNO = "увидел", "в поиске прежняя версия", "не видно"
BEZ_ADRESA = ("в заголовке правки нет одного адреса страницы, искать нечего: допиши карточку "
              "(модуль 03, «Карточки старого образца»)")


def _kolonka(zagolovok, *imena):
    nizhnie = {z.lower(): z for z in zagolovok}
    for i in imena:
        if i in nizhnie:
            return nizhnie[i]
    return None


def _title(x):
    x = (x or "").strip()
    return None if x in ("", "-") else x


def prochitat_vebmaster(put, url_po_umolchaniyu=None):
    """TSV Вебмастера -> список свидетельств {klyuch, data, vid (poisk | obhod), title, kod, istochnik}."""
    zagolovok, ryady = tablicy.prochitat(put)
    k_url = _kolonka(zagolovok, "url")
    k_title = _kolonka(zagolovok, "title")
    k_kod = _kolonka(zagolovok, "http_code", "kod")
    rez = []
    if _kolonka(zagolovok, "event_date"):
        vid_fayla, k_data, istochnik = "sobytiya", _kolonka(zagolovok, "event_date"), "события поиска Вебмастера"
    elif _kolonka(zagolovok, "last_access"):
        vid_fayla, k_data, istochnik = "poisk", _kolonka(zagolovok, "last_access"), "страницы в поиске Вебмастера"
    elif _kolonka(zagolovok, "update_date"):
        vid_fayla, k_data, istochnik = "istoriya", _kolonka(zagolovok, "update_date"), "история важной страницы Вебмастера"
    elif _kolonka(zagolovok, "access_date"):
        vid_fayla, k_data, istochnik = "obhod", _kolonka(zagolovok, "access_date"), "история обхода Вебмастера"
    else:
        return rez, "не узнал формат (нужен столбец last_access, event_date, update_date или access_date)"
    k_event = _kolonka(zagolovok, "event")
    k_search = _kolonka(zagolovok, "searchable")
    for r in ryady:
        url = r.get(k_url, "") if k_url else (url_po_umolchaniyu or "")
        d = tablicy.data_iz(r.get(k_data, ""))
        if not url or not d:
            continue
        vid = "poisk"
        if vid_fayla == "obhod":
            vid = "obhod"
        elif vid_fayla == "sobytiya":
            sob = (r.get(k_event, "") if k_event else "").upper()
            if sob and "APPEAR" not in sob and "ПОЯВ" not in sob:
                continue  # выпадение из поиска не свидетельство «увидел»
        elif vid_fayla == "istoriya":
            s = (r.get(k_search, "") if k_search else "").lower()
            if s in ("false", "нет", "0"):
                vid = "obhod"
        rez.append({"klyuch": tablicy.klyuch_adresa(url), "data": d, "vid": vid,
                    "title": _title(r.get(k_title)) if k_title else None,
                    "kod": (r.get(k_kod, "") if k_kod else "").strip(), "istochnik": istochnik,
                    "poiskovik": "Яндекс"})
    return rez, ""


def prochitat_gsc(put):
    """gsc.py inspect TSV -> свидетельства Google {klyuch, data (последний обход), v_indekse, sostoyanie}."""
    zagolovok, ryady = tablicy.prochitat(put)
    k_url = _kolonka(zagolovok, "url")
    k_data = _kolonka(zagolovok, "lastcrawltime")
    k_verdict = _kolonka(zagolovok, "verdict")
    k_cov = _kolonka(zagolovok, "coveragestate")
    rez = []
    if not k_url or not k_data:
        return rez, "нужны столбцы url и lastCrawlTime (gsc.py inspect)"
    for r in ryady:
        d = tablicy.data_iz(r.get(k_data, ""))
        cov = r.get(k_cov, "") if k_cov else ""
        verdict = (r.get(k_verdict, "") if k_verdict else "").upper()
        v_indekse = verdict == "PASS" or bool(
            re.search(r"(?<!не )проиндексирован|submitted and indexed|^indexed", cov, re.I)) and not re.search(
            r"не проиндекс|not indexed", cov, re.I)
        rez.append({"klyuch": tablicy.klyuch_adresa(r.get(k_url, "")), "data": d, "v_indekse": v_indekse,
                    "sostoyanie": cov or verdict, "poiskovik": "Google"})
    return rez, ""


def prochitat_vydachu(put):
    """JSON результатов Search API (скилл yandex-search-api) -> список {url, title, snippet}."""
    with open(put, encoding="utf-8") as f:
        d = json.load(f)
    if isinstance(d, dict):
        d = d.get("results") or d.get("docs") or []
    return [x for x in d if isinstance(x, dict)]


def vyzvat_search_api(zapros, skilly, region=None):
    """Один запрос через скрипт скилла yandex-search-api; результат из его кэша. Ключ не читаем и не выводим."""
    papka = Path(skilly) / "yandex-search-api"
    skript = papka / "scripts" / "web_search_sync.sh"
    if not skript.exists():
        raise RuntimeError("нет скилла yandex-search-api: %s" % skript)
    cmd = ["bash", str(skript), "--query", zapros, "--no-snippets", "--results", "5"]
    if region:
        cmd += ["--region-id", str(region)]
    p = subprocess.run(cmd, cwd=str(papka), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=180)
    if p.returncode != 0:
        raise RuntimeError("Search API: код %s" % p.returncode)
    hesh = hashlib.md5(zapros.strip().encode()).hexdigest()[:12]
    put = papka / "cache" / "results" / ("%s.json" % hesh)
    if not put.exists():
        raise RuntimeError("Search API: нет файла результата %s" % put.name)
    return prochitat_vydachu(put)


def title_iz_monitora(papka, klyuch, vylozheno):
    """Title после выкладки, если он отличается от title до неё по снимкам монитора; иначе None."""
    papka = Path(papka)
    if not papka.is_dir() or not vylozheno:
        return None
    do, posle = None, None
    for f in sorted(papka.glob("*.tsv")):
        m = monitor_vnedreniya.SNIMOK.match(f.name)
        if not m:
            continue
        d = tablicy.data_iz(m.group(1))
        if d < vylozheno:
            do = f
        elif posle is None:
            posle = f
    if not do or not posle:
        return None

    def title(f):
        for u, r in monitor_vnedreniya.sverka_stranic.prochitat_tsv(f).items():
            if tablicy.klyuch_adresa(u) == klyuch:
                return r.get("title") or ""
        return None

    t_do, t_posle = title(do), title(posle)
    if t_do is not None and t_posle and pr.norm(t_do) != pr.norm(t_posle):
        return t_posle
    return None


def sovpadaet_title(nashli, ozhidaem):
    """Title из поиска совпадает с ожидаемым; обрезанный многоточием считается совпавшим по началу."""
    a, b = pr.norm(nashli), pr.norm(ozhidaem)
    if not a or not b:
        return False
    if a == b:
        return True
    obrez = a.rstrip(". …")
    return (a.endswith(("…", "...")) and len(obrez) >= 20 and b.startswith(obrez))


def reshit_yandex(vylozheno, ozhidaem, svid):
    """Свидетельства Вебмастера по адресу -> {status, data, sposob}."""
    posle = [e for e in svid if e["data"] >= vylozheno]
    poisk = sorted([e for e in posle if e["vid"] == "poisk"], key=lambda e: e["data"])
    obhod = sorted([e for e in posle if e["vid"] == "obhod" and e.get("kod", "") in ("", "-", "200")],
                   key=lambda e: e["data"])
    if not svid:
        return {"status": NE_VIDNO, "data": None, "sposob": "в выгрузках Вебмастера адреса нет"}
    if ozhidaem:
        sovp = [e for e in poisk if e["title"] and sovpadaet_title(e["title"], ozhidaem)]
        if sovp:
            return {"status": UVIDEL, "data": sovp[0]["data"], "sposob": "title в поиске совпал (%s)" % sovp[0]["istochnik"]}
        drugie = [e for e in poisk if e["title"]]
        if drugie:
            e = drugie[-1]
            return {"status": STARAYA, "data": None,
                    "sposob": "%s: в поиске title «%s», ждём «%s»" % (e["data"].isoformat(), e["title"][:80], ozhidaem[:80])}
        obhod = sorted(obhod + [e for e in poisk if not e["title"]], key=lambda e: e["data"])
        if obhod:
            return {"status": UVIDEL, "data": obhod[0]["data"],
                    "sposob": "обход после выкладки с ответом 200 (%s), title в поиске ещё не сверен" % obhod[0]["istochnik"]}
    else:
        if poisk:
            return {"status": UVIDEL, "data": poisk[0]["data"],
                    "sposob": "версия в поиске от даты обхода после выкладки (%s)" % poisk[0]["istochnik"]}
        if obhod:
            return {"status": UVIDEL, "data": obhod[0]["data"],
                    "sposob": "обход после выкладки с ответом 200 (%s)" % obhod[0]["istochnik"]}
    if posle:
        kody = sorted({e.get("kod") or "?" for e in posle})
        return {"status": NE_VIDNO, "data": None,
                "sposob": "после выкладки только обход с ответом %s" % ", ".join(kody)}
    posledniy = max(e["data"] for e in svid)
    return {"status": NE_VIDNO, "data": None,
            "sposob": "после выкладки обхода нет: последнее свидетельство %s" % posledniy.isoformat()}


def reshit_google(vylozheno, svid):
    if not svid:
        return {"status": NE_VIDNO, "data": None, "sposob": "в проверке адресов Search Console адреса нет"}
    posle = sorted([e for e in svid if e["data"] and e["data"] >= vylozheno], key=lambda e: e["data"])
    v_indekse = [e for e in posle if e["v_indekse"]]
    if v_indekse:
        return {"status": UVIDEL, "data": v_indekse[0]["data"],
                "sposob": "проверка адреса Search Console: обход после выкладки, страница в индексе"}
    if posle:
        return {"status": NE_VIDNO, "data": None,
                "sposob": "обход %s после выкладки, но страница вне индекса: %s" % (
                    posle[-1]["data"].isoformat(), posle[-1]["sostoyanie"][:80])}
    daty = [e["data"] for e in svid if e["data"]]
    return {"status": NE_VIDNO, "data": None,
            "sposob": "последний обход %s, до выкладки" % max(daty).isoformat() if daty else "даты обхода нет"}


def reshit_vydacha(rezultaty, klyuch, ozhidaem, fragmenty, segodnya):
    """Результаты Search API по «url:адрес» -> {status, data, sposob}."""
    nashi = [r for r in rezultaty if tablicy.klyuch_adresa(r.get("url", "")) == klyuch]
    if not nashi:
        return {"status": NE_VIDNO, "data": None, "sposob": "Search API: адреса нет в выдаче по url:"}
    r = nashi[0]
    if ozhidaem and sovpadaet_title(r.get("title", ""), ozhidaem):
        return {"status": UVIDEL, "data": segodnya, "sposob": "Search API: title в выдаче совпал, не позже даты снятия"}
    snippet = pr.norm(r.get("snippet", "") + " " + r.get("extract", ""))
    for f in fragmenty:
        if pr.norm(f) and pr.norm(f) in snippet:
            return {"status": UVIDEL, "data": segodnya,
                    "sposob": "Search API: фрагмент из признаков в сниппете, не позже даты снятия"}
    if ozhidaem:
        return {"status": STARAYA, "data": None, "sposob": "Search API: в выдаче title «%s»" % r.get("title", "")[:80]}
    return {"status": NE_VIDNO, "data": None,
            "sposob": "Search API: страница в выдаче, но версию сверить не с чем (нет признака title или текст)"}


def zapusk(a, search_api=vyzvat_search_api):
    segodnya = tablicy.data_iz(a.segodnya) if a.segodnya else date.today()
    baza = Path(a.baza) if a.baza else None
    seo = baza / "seo" if baza else Path(a.zhurnal).resolve().parent
    put_zhurnala = Path(a.zhurnal) if a.zhurnal else seo / "zhurnal-pravok.md"
    papka_monitora = Path(a.monitor) if a.monitor else seo / "dannye" / "monitor"
    sayt = a.sayt or monitor_vnedreniya.sayt_iz_profilya(seo)

    svid_ya, svid_g, zamechaniya = {}, {}, []
    for put in a.vebmaster or []:
        rows, osh = prochitat_vebmaster(put)
        if osh:
            zamechaniya.append("%s: %s" % (put, osh))
        if not rows and not osh:
            zamechaniya.append("%s: строк нет (данные не загружены или выгрузка пустая): по ней «не видно»" % put)
        for e in rows:
            svid_ya.setdefault(e["klyuch"], []).append(e)
    for url, put in a.istoriya or []:
        rows, osh = prochitat_vebmaster(put, url)
        if osh:
            zamechaniya.append("%s: %s" % (put, osh))
        for e in rows:
            svid_ya.setdefault(e["klyuch"], []).append(e)
    for put in a.gsc or []:
        rows, osh = prochitat_gsc(put)
        if osh:
            zamechaniya.append("%s: %s" % (put, osh))
        for e in rows:
            svid_g.setdefault(e["klyuch"], []).append(e)
    vydacha = {}
    for put in a.vydacha or []:
        snyato = date.fromtimestamp(Path(put).stat().st_mtime)
        for r in prochitat_vydachu(put):
            vydacha.setdefault(tablicy.klyuch_adresa(r.get("url", "")), []).append((r, snyato))

    mozhno_api = bool(a.search_api and os.environ.get("YANDEX_AI_API_KEY"))
    if a.search_api and not mozhno_api:
        zamechaniya.append("--search-api: ключа YANDEX_AI_API_KEY в окружении нет, Search API не используем")
    vyzovov = 0

    pravki = sroki_zamerov.razobrat(put_zhurnala.read_text(encoding="utf-8"))
    itogi, izmeneniya = [], []
    for p in pravki:
        s = sroki_zamerov.sostoyanie(p, segodnya)
        if s["zakryta"] or s["bez_zamera"] or not s["vylozheno"]:
            continue
        nuzhno = [pk for pk, d in s["robot"].items() if d is None]
        if not nuzhno:
            continue
        if not s["adres"]:
            for pk in nuzhno:
                itogi.append({"nomer": s["nomer"], "stranica": s["stranica"], "poiskovik": pk,
                              "vylozheno": s["vylozheno"], "dney": (segodnya - s["vylozheno"]).days,
                              "ozhidaem_title": None, "otkuda_title": "", "status": NE_VIDNO, "data": None,
                              "sposob": BEZ_ADRESA, "zveno2": False, "porog": None, "bez_adresa": True})
            continue
        klyuch = tablicy.klyuch_adresa(s["adres"])
        spisok_pr, _ = pr.razobrat(monitor_vnedreniya.priznaki_pravki(p, seo)[0])
        ozhidaem = pr.ozhidaemyy_title(spisok_pr)
        otkuda_title = "признак правки" if ozhidaem else ""
        if not ozhidaem:
            ozhidaem = title_iz_monitora(papka_monitora, klyuch, s["vylozheno"])
            otkuda_title = "смена title на живой странице (снимки монитора)" if ozhidaem else ""
        for pk in nuzhno:
            if pk == "Яндекс":
                r = reshit_yandex(s["vylozheno"], ozhidaem, svid_ya.get(klyuch, []))
                if r["status"] != UVIDEL and klyuch in vydacha:
                    for rez_v, snyato in vydacha[klyuch]:
                        r2 = reshit_vydacha([rez_v], klyuch, ozhidaem, pr.fragmenty_teksta(spisok_pr), snyato)
                        if r2["status"] == UVIDEL and r2["data"] >= s["vylozheno"]:
                            r = r2
                            break
                if r["status"] != UVIDEL and mozhno_api and vyzovov < a.limit:
                    url = tablicy.polnyy_adres(s["adres"], sayt)
                    if re.match(r"^https?://", url):
                        vyzovov += 1
                        try:
                            r2 = reshit_vydacha(search_api("url:" + url, a.skilly, a.region), klyuch, ozhidaem,
                                                pr.fragmenty_teksta(spisok_pr), segodnya)
                            if r2["status"] == UVIDEL or r["status"] == NE_VIDNO:
                                r = r2
                        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as e:
                            zamechaniya.append("Search API для %s: %s" % (s["nomer"], e))
            else:
                r = reshit_google(s["vylozheno"], svid_g.get(klyuch, []))
            dney = (segodnya - s["vylozheno"]).days
            porog = zamer.ZHDAT_ROBOTA_NOVAYA if sroki_zamerov.NOVAYA_STRANICA.search(
                sroki_zamerov.pole(p, "Тип и срок") + " " + p["nazvanie"]) else zamer.ZHDAT_ROBOTA
            zapis = {"nomer": s["nomer"], "stranica": s["stranica"], "poiskovik": pk, "vylozheno": s["vylozheno"],
                     "dney": dney, "ozhidaem_title": ozhidaem, "otkuda_title": otkuda_title,
                     "status": r["status"], "data": r["data"], "sposob": r["sposob"],
                     "zveno2": r["status"] != UVIDEL and dney >= porog, "porog": porog, "bez_adresa": False}
            itogi.append(zapis)
            if r["status"] == UVIDEL:
                znach = "%s %s (robot_uvidel.py: %s)" % (r["data"].isoformat(), pk, r["sposob"].replace(";", ","))
                izmeneniya.append((s["nomer"], "Робот увидел", znach, "dopisat", ("Переобход", "IndexNow", "Выложено")))

    zapisano = []
    if a.zapisat and izmeneniya:
        zapisano = zhurnal.zapisat_fayl(put_zhurnala, izmeneniya)

    if a.json:
        print(json.dumps({"segodnya": segodnya, "itogi": itogi, "zapisano": zapisano, "zamechaniya": zamechaniya,
                          "vyzovov_search_api": vyzovov}, ensure_ascii=False, indent=1, default=str))
    else:
        uvideli = [z for z in itogi if z["status"] == UVIDEL]
        print("Робот увидел, %s: правок без даты робота %d, нашёл дату %d, вызовов Search API %d." % (
            segodnya.isoformat(), len({z["nomer"] for z in itogi}), len(uvideli), vyzovov))
        for z in itogi:
            print("  %s %s | %s | выложено %s, %d дн. | %s%s | %s%s" % (
                z["nomer"], z["stranica"], z["poiskovik"], z["vylozheno"].isoformat(), z["dney"], z["status"],
                " " + z["data"].isoformat() if z["data"] else "", z["sposob"],
                " | звено 2: IndexNow, переобход, ссылки (%d+ дн.)" % z["porog"] if z["zveno2"] else ""))
        for s in zapisano:
            print("  журнал: " + s)
        if uvideli and not a.zapisat:
            print("  Без --zapisat даты в журнал не записаны.")
        for zm in zamechaniya:
            print("Замечание: " + zm)
    return 3 if any(z["zveno2"] or z["bez_adresa"] for z in itogi) else 0


def main(argv=None, search_api=vyzvat_search_api):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Дата «робот увидел» по Вебмастеру, Search Console и Search API.")
    ap.add_argument("--baza", help="папка базы клиники (в ней seo/)")
    ap.add_argument("--zhurnal", help="журнал правок (по умолчанию <база>/seo/zhurnal-pravok.md)")
    ap.add_argument("--vebmaster", nargs="+", help="TSV Вебмастера: страницы в поиске, события, история обхода")
    ap.add_argument("--istoriya", nargs=2, action="append", metavar=("АДРЕС", "ФАЙЛ"),
                    help="история важной страницы (important_urls.sh --action history) для адреса")
    ap.add_argument("--gsc", nargs="+", help="проверка адресов Search Console (gsc.py inspect, TSV)")
    ap.add_argument("--vydacha", nargs="+", help="сохранённые результаты Search API (JSON скилла yandex-search-api)")
    ap.add_argument("--search-api", action="store_true", help="спросить Search API «url:адрес» (платно, нужен ключ)")
    ap.add_argument("--limit", type=int, default=10, help="не больше стольких вызовов Search API за запуск")
    ap.add_argument("--region", help="регион выдачи Search API (id)")
    ap.add_argument("--skilly", default=os.environ.get("S") or str(Path.home() / ".claude" / "skills"),
                    help="папка со скиллами агентства")
    ap.add_argument("--monitor", help="снимки монитора (по умолчанию <база>/seo/dannye/monitor)")
    ap.add_argument("--sayt", help="адрес сайта для путей из журнала (по умолчанию из профиля)")
    ap.add_argument("--segodnya", help="дата ГГГГ-ММ-ДД (по умолчанию сегодня)")
    ap.add_argument("--zapisat", action="store_true", help="поставить даты в журнал правок")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not a.baza and not a.zhurnal:
        ap.error("нужна --baza или --zhurnal")
    if a.segodnya and not tablicy.data_iz(a.segodnya):
        ap.error("--segodnya: нужна дата ГГГГ-ММ-ДД")
    return zapusk(a, search_api)


if __name__ == "__main__":
    sys.exit(main())
