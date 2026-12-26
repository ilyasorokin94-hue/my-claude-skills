#!/usr/bin/env python3
"""Сверка страниц живого сайта: что реально отдаёт сервер.

Для каждой страницы: код ответа (первый и итоговый), редиректы, title,
description, H1, canonical, запрет индексации (meta robots и X-Robots-Tag),
robots.txt для Яндекса, YandexAdditional и Google, число слов. Только чтение,
без зависимостей и без выполнения скриптов страницы.

У каждого сайта один раз открываем выдуманный адрес. Верный ответ на него 404.
Сайт ответил 200 и показал ту же страницу, что и по адресу из списка: такой
страницы нет, хотя сервер говорит «200».

Ещё по каждой странице: сколько разных внутренних адресов в ссылках, сколько
раз в тексте встречается цена (число с ₽ или «руб»), сколько форм и какие
подзаголовки (h2 и h3 без меню и подвала).

Сравнение с прошлым снимком (--sravnit) делит изменения на дрейф:
- красное: появился noindex, Disallow в robots.txt, сменился canonical или
  редирект, страница перестала отвечать 200, пропал H1, пропали цены или
  форма;
- жёлтое: изменились title, H1, description, robots.txt; слов в тексте
  больше или меньше чем на 50 %, внутренних ссылок на 25 %; пропала треть
  подзаголовков (от трёх): страницу переделали и потеряли темы; адрес пропал
  из списка;
- сведения: новый адрес, поломка исправилась.
Таблицы прошлых версий без новых столбцов читаются: чего в них нет, то не
сравнивается.
Рядом с таблицей кладутся robots.txt (*.robots.json) и дрейф (*.drejf.tsv).

Примеры:
  python sverka_stranic.py https://example.ru/ https://example.ru/ceny/
  python sverka_stranic.py --sitemap https://example.ru/sitemap.xml --out stranicy.tsv
  python sverka_stranic.py --file adresa.txt --sravnit proshlaya.tsv

В консоль идёт короткая сводка (до 30 строк), полная таблица в TSV.
"""
import argparse
import csv
import gzip
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import robots as robots_txt  # noqa: E402

UA = "Mozilla/5.0 (compatible; seo-vedenie-sverka/1.0; read-only site check)"
# Новые столбцы дописаны в конец: старые таблицы и их читатели не ломаются.
POLYA = [
    "url", "kod", "itog_url", "redirektov", "title", "title_dlina",
    "description", "description_dlina", "h1_shtuk", "h1", "canonical",
    "robots", "slov", "zamechaniya",
    "itog_kod", "robots_txt_yandex", "robots_txt_yandexadditional", "robots_txt_google",
    "ssylok", "ceny", "formy", "podzagolovki",
]
VYDUMANNYY = "/takoy-stranicy-tochno-net/"
NET_STRANICY = "200, но страницы нет"  # итоговый код пустышки: ни сравнение, ни признак «код 200» её не примут
ROBOTS_POLYA = {"Яндекс": "robots_txt_yandex", "YandexAdditional": "robots_txt_yandexadditional",
                "Google": "robots_txt_google"}
NEPOLNYY_OBHOD = 0.10  # больше 10% страниц без ответа (5xx, 403, 429, ошибка): обход неполный
TITLE_MAX = 70
DESCRIPTION_MAX = 160
DREJF_SLOV = 0.50    # слов в тексте больше или меньше на 50%: жёлтое
DREJF_SSYLOK = 0.25  # внутренних ссылок больше или меньше на 25%: жёлтое
# Пропали от трёх подзаголовков и от 30% прежних: переделали страницу и потеряли темы. Жёлтое.
DREJF_PODZAGOLOVKOV, DREJF_PODZAGOLOVKOV_OT = 0.30, 3
PODZAGOLOVKOV_MAX = 100
MEZHDU = " | "       # разделитель подзаголовков в ячейке таблицы
CENA = re.compile(r"\d[\d\s\u00a0]*(?:[.,]\d+)?\s*(?:₽|руб\b|руб\.|р\.)", re.I)


class Stranica(HTMLParser):
    """Достаёт из HTML то, что видит робот без выполнения скриптов."""

    PROPUSK = {"script", "style", "noscript", "template", "svg"}
    BEZ_PARY = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
    # Меню, шапка и подвал: ссылка оттуда стоит на каждой странице и ничего не говорит об этой.
    OBOLOCHKA = {"nav", "header", "footer", "aside"}
    KLASS_OBOLOCHKI = re.compile(r"(?:^|[\s_-])(?:menu|nav|navbar|header|footer|sidebar|breadcrumbs?)(?:$|[\s_-])", re.I)

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.description = ""
        self.robots = ""
        self.canonical = ""
        self.h1 = []
        self.podzagolovki = []
        self.slov = 0
        self.ssylki = []
        self.ssylki_teksta = []
        self._stek = []
        self.formy = 0
        self.tekst = []
        self._v_title = False
        self._v_h1 = False
        self._v_podzagolovke = False
        self._propusk = 0
        self._v_body = False

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag not in self.BEZ_PARY:
            self._stek.append((tag, tag in self.OBOLOCHKA or tag in ("div", "section", "ul") and bool(
                self.KLASS_OBOLOCHKI.search(a.get("class", "") + " " + a.get("id", "")))))
        if tag in self.PROPUSK:
            self._propusk += 1
        elif tag == "title" and not self.title:
            self._v_title = True
        elif tag == "h1":
            self._v_h1 = True
            self.h1.append("")
        elif tag in ("h2", "h3"):
            # По тегам, а не по классам: заголовок раздела часто лежит в <div class="section-header">.
            if not any(x[0] in ("nav", "footer", "aside") for x in self._stek):
                self._v_podzagolovke = True
                self.podzagolovki.append("")
        elif tag == "body":
            self._v_body = True
        elif tag == "a" and a.get("href"):
            self.ssylki.append(a["href"].strip())
            if not any(x[1] for x in self._stek):
                self.ssylki_teksta.append(a["href"].strip())
        elif tag == "form":
            self.formy += 1
        elif tag == "meta":
            imya = a.get("name", "").lower()
            if imya == "description" and not self.description:
                self.description = szhat(a.get("content", ""))
            elif imya in ("robots", "yandex", "googlebot"):
                znachenie = szhat(a.get("content", "")).lower()
                if znachenie:
                    self.robots = (self.robots + "; " if self.robots else "") + imya + ": " + znachenie
        elif tag == "link":
            if "canonical" in a.get("rel", "").lower().split() and not self.canonical:
                self.canonical = a.get("href", "").strip()

    def handle_endtag(self, tag):
        for i in range(len(self._stek) - 1, -1, -1):
            if self._stek[i][0] == tag:
                del self._stek[i:]
                break
        if tag in self.PROPUSK and self._propusk:
            self._propusk -= 1
        elif tag == "title":
            self._v_title = False
        elif tag == "h1":
            self._v_h1 = False
        elif tag in ("h2", "h3"):
            self._v_podzagolovke = False

    def handle_data(self, data):
        if self._propusk:
            return
        if self._v_title:
            self.title += data
        if self._v_h1 and self.h1:
            self.h1[-1] += data
        if self._v_podzagolovke:
            self.podzagolovki[-1] += data
        if self._v_body:
            self.slov += len(re.findall(r"\w+", data))
            self.tekst.append(data)


def szhat(tekst):
    return re.sub(r"\s+", " ", tekst or "").strip()


def razobrat_html(html):
    """HTML -> словарь полей страницы."""
    p = Stranica()
    try:
        p.feed(html)
        p.close()
    except Exception:  # битая вёрстка не должна ронять сверку
        pass
    h1 = [szhat(x) for x in p.h1]
    title = szhat(p.title)
    tekst = szhat(" ".join(p.tekst))
    podzagolovki = [szhat(x).replace("|", "/") for x in p.podzagolovki]
    return {
        "title": title,
        "title_dlina": len(title),
        "description": p.description,
        "description_dlina": len(p.description),
        "h1_shtuk": len(h1),
        "h1": h1[0] if h1 else "",
        "canonical": p.canonical,
        "robots": p.robots,
        "slov": p.slov,
        "ceny": len(CENA.findall(tekst)),
        "formy": p.formy,
        "podzagolovki": MEZHDU.join(list(dict.fromkeys(x for x in podzagolovki if x))[:PODZAGOLOVKOV_MAX]),
        "_tekst": tekst,      # для признаков приёмки (monitor_vnedreniya.py), в таблицу не идёт
        "_ssylki": p.ssylki,  # сырые href, в таблицу не идёт
        "_ssylki_teksta": p.ssylki_teksta,
        "_telefony": [x[4:] for x in p.ssylki if x.lower().startswith("tel:")],
    }


def vnutrennie_ssylki(ssylki, url):
    """href страницы -> отсортированный список разных внутренних адресов (без #якоря)."""
    hozyain = (urllib.parse.urlsplit(url).hostname or "").lower()
    hozyain = hozyain[4:] if hozyain.startswith("www.") else hozyain
    rez = set()
    for href in ssylki or ():
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        try:
            ch = urllib.parse.urlsplit(urllib.parse.urljoin(url, href))
        except ValueError:                      # «http://[адрес]/»: ссылка записана с ошибкой
            continue
        h = (ch.hostname or "").lower()
        h = h[4:] if h.startswith("www.") else h
        if ch.scheme in ("http", "https") and h == hozyain:
            rez.add(urllib.parse.urlunsplit((ch.scheme, ch.netloc, ch.path or "/", ch.query, "")))
    return sorted(rez)


def adres(osnova, ssylka):
    """Ссылка страницы -> полный адрес; записанную с ошибкой оставляем как есть."""
    try:
        return normalizovat(urllib.parse.urljoin(osnova, ssylka))
    except ValueError:
        return ssylka


def normalizovat(url):
    """Кириллический домен и путь -> адрес, который примет urllib."""
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    ch = urllib.parse.urlsplit(url)
    host = ch.hostname or ""
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    netloc = host + (":%d" % ch.port if ch.port else "")
    put = urllib.parse.quote(ch.path or "/", safe="/%:@!$&'()*+,;=~-._")
    zapros = urllib.parse.quote(ch.query, safe="=&%:@!$'()*+,;/?~-._")
    return urllib.parse.urlunsplit((ch.scheme.lower(), netloc, put, zapros, ""))


class BezRedirekta(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OTKRYVATEL = urllib.request.build_opener(BezRedirekta)


def zaprosit(url, timeout):
    """Один запрос без следования редиректам: (код, заголовки, тело-байты)."""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Encoding": "gzip",
        "Accept-Language": "ru,en;q=0.8",
    })
    try:
        with OTKRYVATEL.open(req, timeout=timeout) as otvet:
            telo = otvet.read()
            return otvet.status, otvet.headers, telo
    except urllib.error.HTTPError as e:
        try:
            telo = e.read()
        except Exception:
            telo = b""
        return e.code, e.headers, telo


def raskodirovat(telo, zagolovki):
    if (zagolovki.get("Content-Encoding") or "").lower() == "gzip":
        try:
            telo = gzip.decompress(telo)
        except OSError:
            pass
    kodirovka = None
    m = re.search(r"charset=([\w-]+)", zagolovki.get("Content-Type") or "", re.I)
    if m:
        kodirovka = m.group(1)
    else:
        m = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", telo[:4096], re.I)
        if m:
            kodirovka = m.group(1).decode("ascii", "replace")
    for k in (kodirovka, "utf-8", "cp1251"):
        if not k:
            continue
        try:
            return telo.decode(k)
        except (LookupError, UnicodeDecodeError):
            continue
    return telo.decode("utf-8", "replace")


def origin(url):
    ch = urllib.parse.urlsplit(url)
    return "%s://%s" % (ch.scheme, ch.netloc)


def zagruzit_robots(nachalo, timeout=20, max_redirektov=5):
    """robots.txt сайта -> {"kod", "status", "tekst", "razbor"}.

    status: ok (прочитан), net (4xx: ограничений нет), nedostupen (5xx или
    ошибка: что видит робот, неизвестно; не «можно»).
    """
    url = nachalo + "/robots.txt"
    try:
        for _ in range(max_redirektov + 1):
            kod, zagolovki, telo = zaprosit(url, timeout)
            if kod in (301, 302, 303, 307, 308) and zagolovki.get("Location"):
                url = normalizovat(urllib.parse.urljoin(url, zagolovki["Location"]))
                continue
            break
    except Exception as e:
        return {"kod": "oshibka", "status": "nedostupen", "tekst": "", "razbor": None,
                "prichina": szhat(str(e))[:120]}
    if kod == 200:
        tekst = raskodirovat(telo, zagolovki)
        return {"kod": kod, "status": "ok", "tekst": tekst, "razbor": robots_txt.razobrat(tekst)}
    if 400 <= kod < 500 and kod != 429:
        return {"kod": kod, "status": "net", "tekst": "", "razbor": robots_txt.razobrat("")}
    return {"kod": kod, "status": "nedostupen", "tekst": "", "razbor": None}


def otmetit_robots(stroka, robots, url):
    """Вердикты robots.txt по роботам в столбцы строки."""
    if robots is None:
        return
    if robots["razbor"] is None:
        for pole in ROBOTS_POLYA.values():
            stroka[pole] = "неизвестно: robots.txt ответ %s" % robots["kod"]
        return
    for imya, v in robots_txt.proverit_url(robots["razbor"], url).items():
        stroka[ROBOTS_POLYA[imya]] = "можно" if v["mozhno"] else "запрет: " + v["pravilo"]


def proverit(url, timeout=20, max_redirektov=5, robots_kesh=None):
    """Страница -> строка таблицы (словарь по POLYA).

    robots_kesh: словарь {сайт: robots.txt}; None, если robots.txt не проверяем.
    """
    stroka = dict.fromkeys(POLYA, "")
    stroka["url"] = url
    tekushchiy = normalizovat(url)
    redirektov = 0
    try:
        while True:
            kod, zagolovki, telo = zaprosit(tekushchiy, timeout)
            if kod in (301, 302, 303, 307, 308) and zagolovki.get("Location") and redirektov < max_redirektov:
                if redirektov == 0:
                    stroka["kod"] = kod
                tekushchiy = normalizovat(urllib.parse.urljoin(tekushchiy, zagolovki["Location"]))
                redirektov += 1
                continue
            break
    except Exception as e:
        stroka["kod"] = "oshibka"
        stroka["itog_kod"] = "oshibka"
        stroka["zamechaniya"] = "не открылась: %s" % szhat(str(e))[:120]
        return stroka

    if not stroka["kod"]:
        stroka["kod"] = kod
    stroka["itog_kod"] = kod
    stroka["itog_url"] = tekushchiy
    stroka["redirektov"] = redirektov
    x_robots = szhat(zagolovki.get("X-Robots-Tag") or "").lower()
    tip = (zagolovki.get("Content-Type") or "").lower()
    if kod == 200 and ("html" in tip or not tip):
        stroka.update(razobrat_html(raskodirovat(telo, zagolovki)))
        stroka["_ssylki"] = vnutrennie_ssylki(stroka.get("_ssylki"), tekushchiy)
        stroka["_ssylki_teksta"] = vnutrennie_ssylki(stroka.get("_ssylki_teksta"), tekushchiy)
        stroka["ssylok"] = len(stroka["_ssylki"])
    elif kod == 200 and ("xml" in tip or tip.startswith("text/")):  # карта сайта, robots.txt: только текст
        stroka["_tekst"] = raskodirovat(telo, zagolovki)
    if x_robots:
        stroka["robots"] = (stroka["robots"] + "; " if stroka["robots"] else "") + "x-robots-tag: " + x_robots
    if robots_kesh is not None:
        sayt = origin(tekushchiy)
        if sayt not in robots_kesh:
            robots_kesh[sayt] = zagruzit_robots(sayt, timeout)
        otmetit_robots(stroka, robots_kesh[sayt], tekushchiy)
    stroka["zamechaniya"] = "; ".join(zamechaniya(stroka, kod))
    return stroka


def bez_slesha(url):
    return url.rstrip("/").lower()


def zamechaniya(s, itog_kod):
    z = []
    if s["redirektov"]:
        z.append("редирект %s -> код %s" % (s["kod"], itog_kod))
    if itog_kod != 200:
        z.append("ответ %s" % itog_kod)
        return z
    if s["h1_shtuk"] == "":  # карта сайта, robots.txt, файл: заголовков у них не бывает, noindex им не помеха
        return z
    if not s["title"]:
        z.append("нет title")
    elif s["title_dlina"] > TITLE_MAX:
        z.append("title длиннее %d" % TITLE_MAX)
    if not s["description"]:
        z.append("нет description")
    elif s["description_dlina"] > DESCRIPTION_MAX:
        z.append("description длиннее %d" % DESCRIPTION_MAX)
    if s["h1_shtuk"] == 0:
        z.append("нет H1")
    elif s["h1_shtuk"] > 1:
        z.append("H1: %d" % s["h1_shtuk"])
    if "noindex" in s["robots"] or re.search(r":\s*none", s["robots"]):
        z.append("запрет индексации")
    zapret = [imya for imya, pole in ROBOTS_POLYA.items() if str(s.get(pole, "")).startswith("запрет")]
    if zapret:
        pravilo = str(s.get(ROBOTS_POLYA[zapret[0]], "")).split(": ", 1)[-1]
        z.append("robots.txt закрывает: %s (%s)" % (", ".join(zapret), pravilo))
    if any(str(s.get(pole, "")).startswith("неизвестно") for pole in ROBOTS_POLYA.values()):
        z.append("robots.txt не прочитан: что видит робот, неизвестно")
    if not s["canonical"]:
        z.append("нет canonical")
    elif bez_slesha(adres(s["itog_url"], s["canonical"])) != bez_slesha(s["itog_url"]):
        z.append("canonical на другой адрес")
    return z


def _lico(s):
    """По чему узнать одинаковые страницы: title и H1, а без H1 ещё и число слов."""
    return str(s.get("title") or ""), str(s.get("h1") or ""), "" if s.get("h1") else str(s.get("slov") or "")


def _stranica(s):
    """Открылась с ответом 200, и это страница, а не карта сайта или файл."""
    return _kod(s) == "200" and s.get("h1_shtuk") not in ("", None)


def otmetit_podlozhnye(stroki, timeout=20, proverit=proverit):
    """Найти пустышки: адрес отвечает 200, а показывает то же, что и выдуманный адрес.

    -> {сайт: что он ответил на выдуманный адрес}; сайт с верным ответом 404 сюда не попадает.
    Сайт-оболочка, где и у главной то же лицо, страниц не теряет: без скриптов их не различить.
    """
    otvety, po_saytam = {}, {}
    for s in stroki:
        if _stranica(s):
            po_saytam.setdefault(origin(s["itog_url"] or s["url"]), []).append(s)
    for sayt, svoi in po_saytam.items():
        proba = proverit(sayt + VYDUMANNYY, timeout)
        if not _stranica(proba):
            continue
        if proba["redirektov"]:
            otvety[sayt] = "переносит на %s" % proba["itog_url"]
            continue
        otvety[sayt] = "отвечает 200 «%s»" % (proba["h1"] or proba["title"] or "без заголовка")[:60]
        pustye = [s for s in svoi if _lico(s) == _lico(proba)]
        if not pustye or _lico(proverit(sayt + "/", timeout)) == _lico(proba):
            continue
        for s in pustye:
            s["itog_kod"], s["zamechaniya"] = NET_STRANICY, "страницы нет, а сервер ответил 200"
    return otvety


def tekst_podlozhnyh(otvety):
    """Строки для сводки: что не так с ответом на адрес, которого нет."""
    return ["Адрес, которого нет: %s %s. Верный ответ 404, это правка проекту." % x for x in sorted(otvety.items())]


def adresa_iz_sitemap(url, timeout=20, glubina=0, predel=5000):
    """Адреса из sitemap.xml, в том числе из индекса sitemap."""
    kod, zagolovki, telo = zaprosit(normalizovat(url), timeout)
    for _ in range(5):
        if kod in (301, 302, 303, 307, 308) and zagolovki.get("Location"):
            url = urllib.parse.urljoin(url, zagolovki["Location"])
            kod, zagolovki, telo = zaprosit(normalizovat(url), timeout)
        else:
            break
    if kod != 200:
        raise RuntimeError("sitemap %s: ответ %s" % (url, kod))
    if (zagolovki.get("Content-Encoding") or "").lower() == "gzip" or url.endswith(".gz"):
        try:
            telo = gzip.decompress(telo)
        except OSError:
            pass
    koren = ElementTree.fromstring(telo)
    imya = koren.tag.rsplit("}", 1)[-1]
    locs = [el.text.strip() for el in koren.iter() if el.tag.rsplit("}", 1)[-1] == "loc" and el.text]
    if imya == "sitemapindex" and glubina < 3:
        vse = []
        for vlozhennyy in locs:
            vse.extend(adresa_iz_sitemap(vlozhennyy, timeout, glubina + 1, predel))
            if len(vse) >= predel:
                break
        return vse[:predel]
    return locs[:predel]


def prochitat_tsv(put):
    with open(put, encoding="utf-8", newline="") as f:
        return {s["url"]: s for s in csv.DictReader(f, delimiter="\t")}


KRASNOE, ZHELTOE, SVEDENIYA = "красное", "жёлтое", "сведения"


def _zapret_indeksa(robots):
    return bool(re.search(r"noindex|:\s*none", robots or ""))


def _kod(s):
    """Итоговый код ответа; в таблицах 1.x его нет, тогда первый."""
    return str(s.get("itog_kod") or s.get("kod") or "")


def _chislo(x):
    """Число из ячейки таблицы; пусто (столбца не было) -> None, а не ноль."""
    if x is None or str(x).strip() == "":
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _canonical(s):
    c = (s.get("canonical") or "").strip()
    if not c:
        return ""
    return bez_slesha(adres(s.get("itog_url") or s.get("url") or "", c))


def propavshie_podzagolovki(st, s):
    """Подзаголовки прошлой сверки, которых на странице больше нет -> (пропавшие, сколько было)."""
    bylo = [x for x in str(st.get("podzagolovki") or "").split(MEZHDU) if x]
    stalo = {x.lower() for x in str(s.get("podzagolovki") or "").split(MEZHDU)}
    return [x for x in bylo if x.lower() not in stalo], len(bylo)


def drejf(novye, starye):
    """Дрейф между двумя сверками: список {uroven, url, pole, bylo, stalo}."""
    izm = []

    def dob(uroven, url, pole, bylo="", stalo=""):
        izm.append({"uroven": uroven, "url": url, "pole": pole, "bylo": str(bylo), "stalo": str(stalo)})

    novye_po_url = {s["url"]: s for s in novye}
    for url in sorted(set(novye_po_url) - set(starye)):
        dob(SVEDENIYA, url, "новый адрес")
    for url in sorted(set(starye) - set(novye_po_url)):
        dob(ZHELTOE, url, "адрес пропал из списка")
    for url, s in novye_po_url.items():
        st = starye.get(url)
        if not st:
            continue
        kb, ks = _kod(st), _kod(s)
        if kb != ks:
            if ks != "200":
                dob(KRASNOE, url, "код ответа", kb, ks)
            else:
                dob(SVEDENIYA, url, "код ответа снова 200", kb, ks)
        if (st.get("itog_url") or "") != (s.get("itog_url") or "") and (st.get("itog_url") or s.get("itog_url")):
            dob(KRASNOE, url, "редирект", st.get("itog_url"), s.get("itog_url"))
        zb, zs = _zapret_indeksa(st.get("robots")), _zapret_indeksa(s.get("robots"))
        if zs and not zb:
            dob(KRASNOE, url, "noindex", st.get("robots"), s.get("robots"))
        elif zb and not zs:
            dob(SVEDENIYA, url, "noindex снят", st.get("robots"), s.get("robots"))
        for imya, pole in ROBOTS_POLYA.items():
            bylo, stalo = str(st.get(pole) or ""), str(s.get(pole) or "")
            if not bylo or bylo == stalo:
                continue  # в таблицах 1.x столбца нет: сравнивать не с чем
            if stalo.startswith("запрет"):
                dob(KRASNOE, url, "robots.txt " + imya, bylo, stalo)
            elif bylo.startswith("запрет") and stalo == "можно":
                dob(SVEDENIYA, url, "robots.txt " + imya + " открыт", bylo, stalo)
            else:
                dob(ZHELTOE, url, "robots.txt " + imya, bylo, stalo)
        cb, cs = _canonical(st), _canonical(s)
        if cb != cs:
            if cs and cs != bez_slesha(s.get("itog_url") or ""):
                dob(KRASNOE, url, "canonical", st.get("canonical"), s.get("canonical"))
            else:
                dob(ZHELTOE, url, "canonical", st.get("canonical"), s.get("canonical"))
        otvechaet = ks == "200" and kb == "200"
        for pole, imya in (("title", "title"), ("h1", "H1"), ("description", "description")):
            bylo, stalo = str(st.get(pole, "")), str(s.get(pole, ""))
            if bylo != stalo:
                if pole == "h1" and bylo and not stalo and otvechaet:
                    dob(KRASNOE, url, "H1 пропал", bylo, stalo)
                else:
                    dob(ZHELTOE, url, imya, bylo, stalo)
        if not otvechaet:
            continue
        for pole, imya, dolya in (("slov", "слов в тексте", DREJF_SLOV), ("ssylok", "внутренних ссылок", DREJF_SSYLOK)):
            bylo, stalo = _chislo(st.get(pole)), _chislo(s.get(pole))
            if bylo and stalo is not None and abs(stalo - bylo) > dolya * bylo:
                dob(ZHELTOE, url, "%s %+.0f%%" % (imya, 100 * (stalo - bylo) / bylo), "%g" % bylo, "%g" % stalo)
        for pole, imya in (("ceny", "цены пропали"), ("formy", "форма пропала")):
            bylo, stalo = _chislo(st.get(pole)), _chislo(s.get(pole))
            if bylo and stalo == 0:
                dob(KRASNOE, url, imya, "%g" % bylo, "0")
        propali, bylo = propavshie_podzagolovki(st, s)
        if len(propali) >= max(DREJF_PODZAGOLOVKOV_OT, DREJF_PODZAGOLOVKOV * bylo):
            dob(ZHELTOE, url, "пропали подзаголовки, %d из %d" % (len(propali), bylo), "; ".join(propali)[:300])
    poryadok = {KRASNOE: 0, ZHELTOE: 1, SVEDENIYA: 2}
    izm.sort(key=lambda x: (poryadok[x["uroven"]], x["url"]))
    return izm


def drejf_robots(novye, starye):
    """Сравнение robots.txt по сайтам: {сайт: (добавлено, убрано)}; только изменившиеся."""
    rez = {}
    for sayt, r in (novye or {}).items():
        if sayt not in (starye or {}):
            continue
        dob, ubr = robots_txt.raznica(starye[sayt].get("tekst", ""), r.get("tekst", ""))
        if dob or ubr:
            rez[sayt] = (dob, ubr)
    return rez


def tekst_drejfa(x):
    if x["pole"] in ("новый адрес", "адрес пропал из списка"):
        return "[%s] %s: %s" % (x["uroven"], x["pole"], x["url"])
    return "[%s] %s | %s: «%s» -> «%s»" % (x["uroven"], x["url"], x["pole"], x["bylo"][:90], x["stalo"][:90])


def sravnit(novye, starye):
    """Список строк «что изменилось» между двумя сверками (с уровнем дрейфа)."""
    return [tekst_drejfa(x) for x in drejf(novye, starye)]


def obhod_nepolnyy(stroki):
    """Доля страниц без ответа (5xx, 403, 401, 429, ошибка) и признак «обход неполный»."""
    if not stroki:
        return 0.0, False
    plohie = 0
    for s in stroki:
        k = _kod(s)
        if k == "oshibka" or k in ("401", "403", "429") or k.startswith("5"):
            plohie += 1
    dolya = plohie / len(stroki)
    return dolya, dolya > NEPOLNYY_OBHOD


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Сверка страниц живого сайта (только чтение).")
    ap.add_argument("urls", nargs="*", help="адреса страниц")
    ap.add_argument("--file", help="файл со списком адресов, по одному в строке")
    ap.add_argument("--sitemap", help="адрес sitemap.xml: проверить все страницы из него")
    ap.add_argument("--max", type=int, default=300, help="не больше стольких страниц (по умолчанию 300)")
    ap.add_argument("--out", help="куда положить TSV (по умолчанию cache/sverka-<дата>.tsv)")
    ap.add_argument("--sravnit", help="TSV прошлой сверки: дрейф красный, жёлтый и сведения")
    ap.add_argument("--bez-robots", action="store_true", help="не читать robots.txt (быстрее, но без проверки запретов)")
    ap.add_argument("--delay", type=float, default=0.5, help="пауза между запросами, секунд")
    ap.add_argument("--timeout", type=float, default=20)
    a = ap.parse_args(argv)

    adresa = list(a.urls)
    if a.file:
        for stroka in Path(a.file).read_text(encoding="utf-8").splitlines():
            stroka = stroka.strip()
            if stroka and not stroka.startswith("#"):
                adresa.append(stroka)
    if a.sitemap:
        adresa.extend(adresa_iz_sitemap(a.sitemap, a.timeout))
    vidennye, spisok = set(), []
    for u in adresa:
        if u not in vidennye:
            vidennye.add(u)
            spisok.append(u)
    if not spisok:
        ap.error("нет адресов: укажи адреса, --file или --sitemap")
    if len(spisok) > a.max:
        print("Адресов %d, проверяю первые %d (--max)." % (len(spisok), a.max))
        spisok = spisok[:a.max]

    robots_kesh = None if a.bez_robots else {}
    stroki = []
    for i, url in enumerate(spisok):
        if i:
            time.sleep(a.delay)
        stroki.append(proverit(url, a.timeout, robots_kesh=robots_kesh))
    otvety = otmetit_podlozhnye(stroki, a.timeout)

    if a.out:
        vyhod = Path(a.out)
    else:
        vyhod = Path(__file__).resolve().parent.parent / "cache" / ("sverka-%s.tsv" % datetime.now().strftime("%Y%m%d-%H%M%S"))
    vyhod.parent.mkdir(parents=True, exist_ok=True)
    with open(vyhod, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=POLYA, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(stroki)
    put_robots = vyhod.with_suffix(".robots.json")
    if robots_kesh is not None:
        with open(put_robots, "w", encoding="utf-8") as f:
            json.dump({sayt: {"kod": r["kod"], "status": r["status"], "tekst": r["tekst"]}
                       for sayt, r in robots_kesh.items()}, f, ensure_ascii=False, indent=1)

    s_zamechaniyami = [s for s in stroki if s["zamechaniya"]]
    print("Страниц: %d. С ответом 200: %d. С замечаниями: %d." % (
        len(stroki), sum(1 for s in stroki if _kod(s) == "200" and not s["redirektov"]), len(s_zamechaniyami)))
    if len(stroki) <= 8:
        for s in stroki:
            print("\n%s\n  код %s%s\n  title (%s): %s\n  description (%s): %s\n  H1 (%s шт.): %s\n  canonical: %s\n  директивы роботам: %s\n  robots.txt: %s\n  замечания: %s" % (
                s["url"], s["kod"], (" -> %s (%s)" % (s["itog_url"], s["itog_kod"])) if s["redirektov"] else "",
                s["title_dlina"], s["title"], s["description_dlina"], s["description"],
                s["h1_shtuk"], s["h1"], s["canonical"] or "нет", s["robots"] or "нет",
                "; ".join("%s %s" % (imya, s[pole]) for imya, pole in ROBOTS_POLYA.items() if s.get(pole)) or "не проверялся",
                s["zamechaniya"] or "нет"))
    else:
        for s in s_zamechaniyami[:22]:
            print("  %s | %s" % (s["url"], s["zamechaniya"]))
        if len(s_zamechaniyami) > 22:
            print("  … ещё %d, все в таблице" % (len(s_zamechaniyami) - 22))
    for sayt, r in sorted((robots_kesh or {}).items()):
        if r["status"] != "ok":
            print("robots.txt %s: %s" % (sayt, "нет (ответ %s), ограничений нет" % r["kod"] if r["status"] == "net"
                                          else "не прочитан (ответ %s): что видит робот, неизвестно" % r["kod"]))
    for s in tekst_podlozhnyh(otvety):
        print(s)
    dolya, nepolnyy = obhod_nepolnyy(stroki)
    if nepolnyy:
        print("Обход неполный: %.0f%% страниц без ответа (5xx, 403, 429, ошибка). Выводы по сайту черновые." % (100 * dolya))
    if a.sravnit:
        izm = drejf(stroki, prochitat_tsv(a.sravnit))
        krasnoe = sum(1 for x in izm if x["uroven"] == KRASNOE)
        zheltoe = sum(1 for x in izm if x["uroven"] == ZHELTOE)
        print("\nДрейф с прошлой сверки: красное %d, жёлтое %d, сведения %d" % (
            krasnoe, zheltoe, len(izm) - krasnoe - zheltoe))
        for x in izm[:20]:
            print("  " + tekst_drejfa(x))
        if len(izm) > 20:
            print("  … ещё %d, все в %s" % (len(izm) - 20, vyhod.with_suffix(".drejf.tsv").name))
        staryy_robots = Path(a.sravnit).with_suffix(".robots.json")
        if robots_kesh is not None and staryy_robots.exists():
            with open(staryy_robots, encoding="utf-8") as f:
                for sayt, (dob, ubr) in drejf_robots(robots_kesh, json.load(f)).items():
                    print("  [%s] robots.txt %s изменился: %s" % (ZHELTOE, sayt, "; ".join(
                        ["+ " + s for s in dob] + ["- " + s for s in ubr])[:300]))
        with open(vyhod.with_suffix(".drejf.tsv"), "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["uroven", "url", "pole", "bylo", "stalo"], delimiter="\t")
            w.writeheader()
            w.writerows(izm)
        if krasnoe:
            print("Красное: ремонт вне очереди, руководителю сразу (компас 3, «Сразу звать руководителя»).")
    print("\nТаблица: %s" % vyhod)
    return 0


if __name__ == "__main__":
    sys.exit(main())
