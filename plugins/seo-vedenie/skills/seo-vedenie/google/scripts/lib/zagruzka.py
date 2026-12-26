"""Загрузка страниц: только чтение, без cookies и без выполнения скриптов.

Сеть отделена от проверок: скрипты принимают функцию otkryt(url, ua) и в
тестах получают подставную.
"""
import gzip
import http.client
import re
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections import namedtuple

UA_BRAUZER = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")
UA_SVOY = "Mozilla/5.0 (compatible; seo-vedenie-proverka/1.0; read-only site check)"
REDIREKTY = (301, 302, 303, 307, 308)
PREDEL = 12 * 1024 * 1024

# kod: код ответа или 0, если ответа нет; url: конечный адрес; put: список
# (код, куда) по перенаправлениям; oshibka: почему нет ответа.
Otvet = namedtuple("Otvet", "kod url put zagolovki telo oshibka")


def normalizovat(url):
    """Кириллический домен и путь -> адрес, который примет urllib."""
    url = (url or "").strip()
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


def adres(osnova, ssylka):
    """Ссылка со страницы -> полный адрес или "": не веб-адрес (skype:, sms:) либо записан с ошибкой («http://tel:+7…»)."""
    try:
        polnyy = urllib.parse.urljoin(osnova, (ssylka or "").strip())
        return normalizovat(polnyy) if re.match(r"https?://", polnyy, re.I) else ""
    except ValueError:
        return ""


def sayt(url):
    ch = urllib.parse.urlsplit(url)
    return "%s://%s" % (ch.scheme, ch.netloc)


def hozyain(url):
    """Имя сайта без www, для сравнения «свой или чужой»."""
    h = (urllib.parse.urlsplit(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


class _BezRedirekta(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OTKRYVATEL = urllib.request.build_opener(_BezRedirekta)


def _raspakovat(telo, zagolovki):
    vid = (zagolovki.get("Content-Encoding") or "").lower()
    try:
        if vid == "gzip":
            return gzip.decompress(telo)
        if vid == "deflate":
            return zlib.decompress(telo)
    except (OSError, EOFError, zlib.error):
        pass
    return telo


def _odin(url, ua, timeout):
    req = urllib.request.Request(url, headers={
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Encoding": "gzip",
        "Accept-Language": "ru,en;q=0.8",
    })
    try:
        with _OTKRYVATEL.open(req, timeout=timeout) as otvet:
            return otvet.status, otvet.headers, _raspakovat(otvet.read(PREDEL), otvet.headers)
    except urllib.error.HTTPError as e:
        try:
            telo = _raspakovat(e.read(PREDEL), e.headers)
        except Exception:  # тело ошибки не обязательно
            telo = b""
        return e.code, e.headers, telo


def otkryt(url, ua=UA_BRAUZER, timeout=20, max_redirektov=5):
    """Адрес -> Otvet. Сетевая ошибка не исключение, а Otvet с kod=0."""
    tek, put = url, []
    try:
        tek = normalizovat(url)
        while True:
            kod, zagolovki, telo = _odin(tek, ua, timeout)
            kuda = zagolovki.get("Location")
            if kod in REDIREKTY and kuda and len(put) < max_redirektov:
                tek = normalizovat(urllib.parse.urljoin(tek, kuda))
                put.append((kod, tek))
                continue
            return Otvet(kod, tek, put, zagolovki, telo, "")
    except (OSError, http.client.HTTPException, ValueError) as e:
        prichina = getattr(e, "reason", None) or e
        return Otvet(0, tek, put, {}, b"", re.sub(r"\s+", " ", str(prichina)).strip()[:140] or "нет ответа")


def raskodirovat(telo, zagolovki):
    """Байты ответа -> текст: кодировка из заголовка, из meta, потом utf-8 и cp1251."""
    kodirovka = None
    m = re.search(r"charset=[\"']?([\w-]+)", zagolovki.get("Content-Type") or "", re.I)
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
