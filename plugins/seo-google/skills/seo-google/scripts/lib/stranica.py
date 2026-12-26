"""Разбор HTML так, как его видит робот без выполнения скриптов.

razobrat(html) возвращает словарь: заголовки, описания, запреты для роботов,
canonical, видимый текст целиком и текст без меню и подвала, подзаголовки,
картинки, ссылки, типы разметки, адреса стилей и скриптов.

Меню и подвал ищутся по тегам (nav, header, footer) и по именам классов.
На сайтах, где в «header» или «menu» обёрнуто само содержание, такой поиск
съедает текст; тогда он мягко отключается (см. razobrat).
"""
import json
import re
from html.parser import HTMLParser

ODINOCHNYE = {"br", "img", "input", "meta", "link", "hr", "source", "wbr", "area", "base", "col", "embed", "track"}
NEVIDNO = {"script", "style", "noscript", "svg", "template", "iframe"}
OBOLOCHKA = {"nav", "header", "footer", "aside", "form", "button", "select"}
OBOLOCHKA_UZKAYA = {"nav", "form", "button", "select"}
ABZAC = {"p", "div", "li", "h1", "h2", "h3", "h4", "tr", "td", "th", "section", "article", "dt", "dd", "summary"}
METKA = "\x02"      # начало заголовка в потоке текста: по ней отличаем раздел от оглавления
KLASS_OBOLOCHKI = re.compile(
    r"(^|[\s_-])(menu|nav|navbar|footer|header|sidebar|breadcrumbs?|cookie|popup|modal|topbar|submenu|"
    r"offcanvas|mobile-menu)([\s_-]|$)")
MALO_SLOV = 150     # меньше: страница короткая или текст рисуют скрипты
PUSTO_SLOV = 20     # меньше двадцати слов вместе с меню, и есть скрипты: почти точно пустая оболочка
SBORKA = re.compile(           # сборка на скриптах: текст появляется только в браузере
    r"""<(?:div|main|section|app-root)[^>]*\bid\s*=\s*["']?(?:root|app|__next|__nuxt|q-app)\b|__NEXT_DATA__|<app-root|\bng-app\b""", re.I)
ZAGLUSHKA = re.compile(
    r"just a moment|attention required|ddos-guard|captcha|капч|я не робот|проверка браузера|проверяем ваш браузер|"
    r"checking your browser|access denied|доступ (?:запрещ|ограничен)|включите javascript и cookies", re.I)
VIDEO = re.compile(r"youtube|youtu\.be|rutube|vk\.com/video|vkvideo|vimeo|kinescope|dzen", re.I)
VOPROS = re.compile(r"^(как|что|почему|зачем|сколько|когда|какие|какой|какая|какое|можно ли|нужно ли|больно ли|"
                    r"кому|кто|чем|где|куда)\b", re.I)
# Цена: число от трёх цифр рядом с рублями. «2 тыс.» считается, «5 руб» нет.
CENA = re.compile(r"\d[\d\s\u00a0\u202f]*(?:[.,]\d+)?\s*(?:₽|руб(?:\.|лей|ля|ль)?\b|р\.|"
                  r"тыс(?:яч[аиу]?|\.)?\s*(?:₽|руб|р\.))", re.I)
ROBOTY_META = ("robots", "googlebot", "yandex", "bingbot", "otherbots")


def szhat(tekst):
    return re.sub(r"[\s\u00a0\u202f]+", " ", tekst or "").strip()


def slov(tekst):
    return len(re.findall(r"\w+", tekst or ""))


class _Razbor(HTMLParser):
    def __init__(self, obolochka, po_klassam):
        super().__init__(convert_charrefs=True)
        self.obolochka, self.po_klassam = obolochka, po_klassam
        self.stek = []            # (тег, это оболочка, внутри data-nosnippet)
        self.title = ""
        self.meta, self.meta_roboty = {}, {}
        self.canonical, self.yazyk, self.bazovyy = [], "", ""
        self.zagolovki = []       # (h1..h4, текст, в оболочке)
        self.kartinki, self.ssylki = [], []
        self.stili, self.skripty, self.razmetka, self.tipy = [], [], [], set()
        self.tablic = self.spiskov = self.video = self.form = 0
        self.kuski, self.vse, self.bez_snippeta = [], [], []
        self._zag = self._ssylka = self._json = None
        self._v_title = False

    def _v_obolochke(self):
        return any(x[1] for x in self.stek)

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        obol = self._v_obolochke()
        if tag == "html":
            self.yazyk = a.get("lang", "")
        elif tag == "base" and a.get("href"):
            self.bazovyy = a["href"]
        elif tag == "meta":
            imya = (a.get("name") or a.get("property") or "").lower().strip()
            if imya:
                self.meta.setdefault(imya, a.get("content", ""))
            if imya and a.get("content"):
                self.meta_roboty.setdefault(imya, []).append(a["content"])
        elif tag == "link":
            rel = a.get("rel", "").lower().split()
            if "canonical" in rel and a.get("href", "").strip():
                self.canonical.append(a["href"].strip())
            if "stylesheet" in rel and a.get("href"):
                self.stili.append(a["href"].strip())
        elif tag == "title" and not self.title and "svg" not in [x[0] for x in self.stek]:
            self._v_title = True
        elif tag == "script":
            if "ld+json" in a.get("type", "").lower():
                self._json = ""
            elif a.get("src"):
                self.skripty.append(a["src"].strip())
        elif tag == "iframe" and VIDEO.search(a.get("src", "") + a.get("data-src", "")):
            self.video += 1
        elif tag == "video":
            self.video += 1
        elif tag == "form":
            self.form += 1
        elif tag == "img" and not obol:
            self.kartinki.append((a.get("src") or a.get("data-src") or a.get("data-original") or "", a.get("alt", "")))
        elif tag == "a" and a.get("href"):
            self._ssylka = [a["href"].strip(), "", obol]
            self.ssylki.append(self._ssylka)
        elif tag == "table" and not obol:
            self.tablic += 1
        elif tag in ("ul", "ol") and not obol:
            self.spiskov += 1
        if a.get("itemtype"):
            self.tipy.add(a["itemtype"].rstrip("/").split("/")[-1])
        if tag in ODINOCHNYE:
            if tag == "br":
                self.kuski.append("\n")
            return
        imena = (a.get("class", "") + " " + a.get("id", "")).lower()
        eto_obol = tag in self.obolochka or bool(
            self.po_klassam and tag in ("div", "section", "ul") and KLASS_OBOLOCHKI.search(imena))
        self.stek.append((tag, eto_obol, "data-nosnippet" in a))
        if tag in ("h1", "h2", "h3", "h4"):
            self._zag = [tag, "", obol or eto_obol]
        if tag in ABZAC:
            self.kuski.append("\n")
        if self._zag and tag == self._zag[0]:
            self.kuski.append(METKA)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in ODINOCHNYE:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "title":
            self._v_title = False
        elif tag == "a":
            self._ssylka = None
        elif tag == "script" and self._json is not None:
            self.razmetka.append(self._json)
            self._json = None
        elif tag in ("h1", "h2", "h3", "h4") and self._zag:
            self.zagolovki.append((self._zag[0], szhat(self._zag[1]), self._zag[2]))
            self._zag = None
        for i in range(len(self.stek) - 1, -1, -1):
            if self.stek[i][0] == tag:
                del self.stek[i:]
                break
        if tag in ABZAC:
            self.kuski.append("\n")

    def handle_data(self, data):
        if self._json is not None:
            self._json += data
            return
        if self._v_title:
            self.title += data
            return
        if any(x[0] in NEVIDNO for x in self.stek):
            return
        self.vse.append(data)
        if any(x[2] for x in self.stek):
            self.bez_snippeta.append(data)
        if self._zag:
            self._zag[1] += data
        if self._ssylka:
            self._ssylka[1] += data
        if not self._v_obolochke():
            # Перенос строки в исходном коде это пробел, а не новый абзац.
            self.kuski.append(re.sub(r"[\n%s]" % METKA, " ", data))


def _tipy_razmetki(obj, kuda):
    if isinstance(obj, dict):
        t = obj.get("@type")
        for x in (t if isinstance(t, list) else [t]):
            if x:
                kuda.add(str(x))
        for v in obj.values():
            _tipy_razmetki(v, kuda)
    elif isinstance(obj, list):
        for v in obj:
            _tipy_razmetki(v, kuda)


def _prohod(html, obolochka, po_klassam):
    p = _Razbor(obolochka, po_klassam)
    try:
        p.feed(html)
        p.close()
    except Exception:  # битая вёрстка не должна ронять проверку
        pass
    return p


def zaprety(spiski):
    """Содержимое meta robots или X-Robots-Tag -> {"noindex", "nosnippet", "max_snippet", "vse"}.

    При споре действует строгое правило, «none» значит noindex и nofollow,
    max-snippet:0 равен nosnippet.
    """
    rez = {"noindex": False, "nosnippet": False, "max_snippet": None, "vse": []}
    for tekst in spiski:
        for chast in re.split(r"[,;]", tekst.lower()):
            chast = chast.strip()
            if not chast:
                continue
            rez["vse"].append(chast)
            if chast in ("noindex", "none"):
                rez["noindex"] = True
            elif chast == "nosnippet":
                rez["nosnippet"] = True
            else:
                m = re.match(r"max-snippet\s*:\s*(-?\d+)", chast)
                if m:
                    n = int(m.group(1))
                    if n == 0:
                        rez["nosnippet"] = True
                    elif n > 0 and (rez["max_snippet"] is None or n < rez["max_snippet"]):
                        rez["max_snippet"] = n
    return rez


def risuyut_skripty(html, slov_vsego):
    """Мало слов само по себе не поломка: контакты и короткая услуга тоже короткие."""
    if slov_vsego >= MALO_SLOV:
        return False
    return bool(SBORKA.search(html)) or (slov_vsego < PUSTO_SLOV and "<script" in html.lower())


def zaglushka(html, slov_vsego):
    """Страница проверки вместо содержания: ответ защиты с кодом 200 или 403."""
    return slov_vsego < MALO_SLOV * 2 and bool(ZAGLUSHKA.search(html[:20000]))


def razobrat(html):
    """HTML -> словарь признаков страницы."""
    p = _prohod(html, OBOLOCHKA, True)
    vsego = slov(" ".join(p.vse))
    # Съело больше 60 % слов, значит оболочка определена неверно: смягчаем поиск.
    if slov("".join(p.kuski)) < 0.4 * vsego:
        p = _prohod(html, OBOLOCHKA, False)
    if slov("".join(p.kuski)) < 0.4 * vsego:
        p = _prohod(html, OBOLOCHKA_UZKAYA, False)
    stroki, zagolovki = [], []
    for s in "".join(p.kuski).split("\n"):
        tekst = szhat(s.replace(METKA, " "))
        if tekst:
            if METKA in s:
                zagolovki.append(len(stroki))
            stroki.append(tekst)
    tipy, bityh = set(p.tipy), 0
    for kusok in p.razmetka:
        try:
            _tipy_razmetki(json.loads(kusok.strip(), strict=False), tipy)
        except ValueError:
            bityh += 1
            tipy |= set(re.findall(r'"@type"\s*:\s*"([^"]+)"', kusok))
    svoi = [z for z in p.zagolovki if not z[2]] or p.zagolovki
    return {
        "title": szhat(p.title), "description": szhat(p.meta.get("description")),
        "meta_roboty": p.meta_roboty, "canonical": p.canonical, "yazyk": p.yazyk, "bazovyy": p.bazovyy,
        "h1": [z[1] for z in p.zagolovki if z[0] == "h1" and z[1]],
        "podzagolovki": [(z[0], z[1]) for z in svoi if z[0] in ("h2", "h3") and z[1]],
        "stroki": stroki, "stroki_zagolovkov": zagolovki, "tekst": "\n".join(stroki), "ves_tekst": szhat(" ".join(p.vse)),
        "slov": slov(" ".join(stroki)), "slov_vsego": vsego,
        "slov_bez_snippeta": slov(" ".join(p.bez_snippeta)),
        "kartinki": p.kartinki, "ssylki": [(h, szhat(t), o) for h, t, o in p.ssylki],
        "stili": p.stili, "skripty": p.skripty, "tablic": p.tablic, "spiskov": p.spiskov,
        "video": p.video, "form": p.form, "tipy": sorted(tipy), "razmetka_bitaya": bityh,
    }


def ceny(tekst):
    """Цены в тексте: [(значение строкой, позиция)], только числа от трёх цифр или тысячи."""
    rez = []
    for m in CENA.finditer(tekst or ""):
        cifry = re.sub(r"\D", "", re.split(r"(?:₽|руб|р\.|тыс)", m.group(0), flags=re.I)[0])
        if len(cifry) >= 3 or "тыс" in m.group(0).lower():
            rez.append((szhat(m.group(0)), m.start()))
    return rez


def voprosy(podzagolovki):
    return [t for _, t in podzagolovki if "?" in t or VOPROS.match(t)]
