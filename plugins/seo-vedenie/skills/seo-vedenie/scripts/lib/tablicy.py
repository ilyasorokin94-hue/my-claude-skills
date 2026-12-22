"""Таблицы выгрузок: столбцы по синонимам, адреса страниц, список топ-5.

Выгрузки кабинетов называют одно и то же по-разному: clicks и kliki,
impressions и shows, page, url и text. Здесь один способ их читать, чтобы
скрипты без модели и замера не держали каждый свой.
"""
import csv
import re
import urllib.parse
from datetime import date
from pathlib import Path

SINONIMY = {
    "data": ("date", "дата", "data", "day", "день"),
    "url": ("url", "page", "path", "страница", "stranica", "adres", "адрес"),
    "kliki": ("clicks", "kliki", "клики"),
    "pokazy": ("impressions", "shows", "pokazy", "показы"),
    "poziciya": ("position", "avg_position", "poziciya", "позиция", "средняя позиция"),
    "zapros": ("query", "zapros", "запрос"),
    "title": ("title", "заголовок"),
}
DATA_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def prochitat(put):
    """TSV или CSV -> (заголовок, строки-словари). Разделитель угадывается по первой строке."""
    put = Path(put)
    with open(put, encoding="utf-8-sig", newline="") as f:
        tekst = f.read()
    stroki = [s for s in tekst.splitlines() if s.strip()]
    if not stroki:
        return [], []
    pervaya = stroki[0]
    if put.suffix.lower() == ".tsv" or "\t" in pervaya:
        razdel = "\t"
    elif pervaya.count(";") > pervaya.count(","):
        razdel = ";"
    else:
        razdel = ","
    chtenie = list(csv.reader(stroki, delimiter=razdel))
    zagolovok = [z.strip() for z in chtenie[0]]
    ryady = []
    for r in chtenie[1:]:
        if not any(x.strip() for x in r):
            continue
        ryady.append({zagolovok[i]: (r[i].strip() if i < len(r) else "") for i in range(len(zagolovok))})
    return zagolovok, ryady


def kolonka(zagolovok, klyuch, ryady=None):
    """Имя столбца для смысла klyuch (data, url, kliki…) или None.

    Столбец text у Вебмастера бывает и адресом страницы, и запросом: адрес,
    если значения начинаются с «/» или «http».
    """
    nizhnie = {z.lower(): z for z in zagolovok}
    for s in SINONIMY.get(klyuch, (klyuch,)):
        if s in nizhnie:
            return nizhnie[s]
    if klyuch in ("url", "zapros") and "text" in nizhnie and ryady is not None:
        proba = [r.get(nizhnie["text"], "") for r in ryady[:20] if r.get(nizhnie["text"])]
        pohozhe_na_adres = bool(proba) and all(p.startswith(("/", "http://", "https://")) for p in proba)
        if pohozhe_na_adres == (klyuch == "url"):
            return nizhnie["text"]
    return None


def chislo(x):
    """«1 479», «2,5», «17.0», «12%» -> число; «-», пусто -> None."""
    if x is None:
        return None
    t = str(x).replace(" ", "").replace(" ", "").replace("%", "").replace(",", ".").strip()
    if t in ("", "-", "\u2014", "?"):
        return None
    try:
        return float(t)
    except ValueError:
        return None


def data_iz(tekst):
    m = DATA_ISO.search(tekst or "")
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def klyuch_adresa(url):
    """Адрес или путь страницы -> ключ для сравнения: путь без хвостового «/», в нижнем регистре.

    https://example.ru/Services/a/ и /services/a совпадают; главная это «/».
    """
    url = (url or "").strip()
    if not url:
        return ""
    if not re.match(r"^[a-z]+://", url, re.I):
        if not url.startswith("/"):
            if "." in url.split("/", 1)[0]:  # «example.ru/a/» без схемы
                url = "https://" + url
            else:
                url = "/" + url
    ch = urllib.parse.urlsplit(url)
    put = urllib.parse.unquote(ch.path or "/").lower()
    put = put.rstrip("/") or "/"
    if ch.query:
        put += "?" + urllib.parse.unquote(ch.query).lower()
    return put


def polnyy_adres(url, sayt):
    """Путь из журнала (/services/a/) -> полный адрес по адресу сайта. Полный адрес не меняется."""
    url = (url or "").strip()
    if re.match(r"^https?://", url, re.I) or not sayt:
        return url
    if not re.match(r"^https?://", sayt, re.I):
        sayt = "https://" + sayt
    return urllib.parse.urljoin(sayt.rstrip("/") + "/", url.lstrip("/") if url != "/" else "")


def adresa_iz_spiska(put):
    """Файл со списком адресов: TSV или CSV со столбцом адреса, или по адресу в строке."""
    put = Path(put)
    tekst = put.read_text(encoding="utf-8-sig")
    pervaya = next((s for s in tekst.splitlines() if s.strip() and not s.startswith("#")), "")
    if "\t" in pervaya or "," in pervaya or ";" in pervaya:
        zagolovok, ryady = prochitat(put)
        k = kolonka(zagolovok, "url", ryady)
        if k:
            return [r[k] for r in ryady if r.get(k)], ryady, k
    adresa = [s.strip() for s in tekst.splitlines() if s.strip() and not s.strip().startswith("#")]
    if adresa and adresa[0].lower() in SINONIMY["url"]:  # один столбец с шапкой «url»
        adresa = adresa[1:]
    return adresa, [], None


def top5(put, porog=5):
    """Страницы топ-5 -> множество ключей адресов.

    Файл со столбцом позиции (выгрузка страниц Вебмастера или Search Console,
    своя таблица группа × страница): берутся строки с позицией не ниже porog.
    Файл без позиции: каждый адрес в нём считается страницей топ-5.
    Средняя позиция страницы только приближение «топ-5 по группе»; точнее даёт
    таблица групп (шаг 5 сборки, tochki_rosta.py).
    """
    put = Path(put)
    zagolovok, ryady = prochitat(put)
    k_url = kolonka(zagolovok, "url", ryady)
    k_poz = kolonka(zagolovok, "poziciya", ryady)
    if k_url and k_poz:
        rez = set()
        for r in ryady:
            p = chislo(r.get(k_poz))
            if p is not None and 0 < p <= porog:
                rez.add(klyuch_adresa(r[k_url]))
        return rez
    adresa, _, _ = adresa_iz_spiska(put)
    return {klyuch_adresa(a) for a in adresa}
