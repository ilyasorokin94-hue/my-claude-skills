"""Разбор robots.txt: группы User-agent, Allow и Disallow, проверка адреса.

По RFC 9309 и правилам Справки Яндекса:
- робот берёт самую точную группу со своим именем; группы с одинаковым
  именем складываются; нет своей группы, тогда общая «Yandex» (для роботов
  Яндекса), потом «*»;
- из правил группы действует самое длинное совпавшее; при равной длине
  Allow главнее Disallow; пустой Disallow ничего не запрещает;
- «*» в правиле значит любые символы, «$» в конце значит конец адреса;
- /robots.txt разрешён всегда.

Допущение: у YandexAdditional своей группы обычно нет, и тогда для него
действуют группы «Yandex» и «*». Поэтому «User-agent: *» с «Disallow: /»
закрывает и Алису (T1-12), и это видно в сверке.
"""
import re
import urllib.parse

# Имя в отчёте -> имена групп от самой точной к общей.
BOTY = {
    "Яндекс": ("yandexbot", "yandex", "*"),
    "YandexAdditional": ("yandexadditionalbot", "yandexadditional", "yandex", "*"),
    "Google": ("googlebot", "*"),
}


def razobrat(tekst):
    """Текст robots.txt -> {"gruppy": [{"agenty", "pravila"}], "sitemap", "clean_param"}."""
    gruppy, sitemap, clean_param = [], [], []
    tek, podryad_agenty = None, False
    for stroka in (tekst or "").splitlines():
        stroka = stroka.split("#", 1)[0].strip()
        if ":" not in stroka:
            continue
        klyuch, znach = stroka.split(":", 1)
        klyuch, znach = klyuch.strip().lower(), znach.strip()
        if klyuch == "user-agent":
            if tek is None or not podryad_agenty:
                tek = {"agenty": [], "pravila": []}
                gruppy.append(tek)
            tek["agenty"].append(znach.lower())
            podryad_agenty = True
            continue
        podryad_agenty = False
        if klyuch in ("allow", "disallow"):
            if tek is not None:
                tek["pravila"].append((klyuch, znach))
        elif klyuch == "sitemap":
            sitemap.append(znach)
        elif klyuch == "clean-param":
            clean_param.append(znach)
    return {"gruppy": gruppy, "sitemap": sitemap, "clean_param": clean_param}


def pravila_bota(razbor, imena):
    """Правила для робота: (имя сработавшей группы или None, список правил)."""
    for imya in imena:
        pravila = []
        nashli = False
        for g in razbor["gruppy"]:
            if imya in g["agenty"]:
                nashli = True
                pravila.extend(g["pravila"])
        if nashli:
            return imya, pravila
    return None, []


def _norm(put):
    return urllib.parse.unquote(put or "")


def _sovpadaet(shablon, put):
    yakor = shablon.endswith("$")
    telo = shablon[:-1] if yakor else shablon
    rx = "".join(".*" if ch == "*" else re.escape(ch) for ch in _norm(telo))
    return re.match(rx + ("$" if yakor else ""), _norm(put)) is not None


def proverit_put(pravila, put):
    """Путь с запросом (/a/b?x=1) -> (разрешено, сработавшее правило или "")."""
    if put.split("?", 1)[0] == "/robots.txt":
        return True, ""
    luchshee = None
    for tip, shablon in pravila:
        if not shablon:
            continue
        if _sovpadaet(shablon, put):
            dlina = len(_norm(shablon))
            if luchshee is None or dlina > luchshee[0] or (dlina == luchshee[0] and tip == "allow"):
                luchshee = (dlina, tip, shablon)
    if luchshee is None:
        return True, ""
    pravilo = "%s: %s" % ("Allow" if luchshee[1] == "allow" else "Disallow", luchshee[2])
    return luchshee[1] == "allow", pravilo


def put_iz_url(url):
    ch = urllib.parse.urlsplit(url)
    return (ch.path or "/") + ("?" + ch.query if ch.query else "")


def proverit_url(razbor, url, boty=None):
    """Адрес -> {имя робота: {"mozhno": bool, "pravilo": str, "gruppa": str|None}}."""
    put = put_iz_url(url)
    rez = {}
    for imya, imena in (boty or BOTY).items():
        gruppa, pravila = pravila_bota(razbor, imena)
        mozhno, pravilo = proverit_put(pravila, put)
        rez[imya] = {"mozhno": mozhno, "pravilo": pravilo, "gruppa": gruppa}
    return rez


def raznica(staryy, novyy):
    """Две версии robots.txt -> (добавленные строки, убранные строки) без пустых и комментариев."""
    def stroki(t):
        return [s.split("#", 1)[0].strip() for s in (t or "").splitlines() if s.split("#", 1)[0].strip()]
    a, b = stroki(staryy), stroki(novyy)
    return [s for s in b if s not in a], [s for s in a if s not in b]
