"""robots.txt по правилам Google и список роботов по назначению.

Как Google читает файл (RFC 9309 и страница «How Google interprets the
robots.txt specification», редакция 02.12.2026):
- робот берёт одну группу: самую точную со своим именем, одноимённые группы
  складываются; своей группы нет, тогда действует «*»;
- имя сравнивается без регистра и без хвоста: «GPTBot/1.4» и «GPTBot*» это
  тоже GPTBot;
- группу закрывает только Allow или Disallow: строки Sitemap, Crawl-delay и
  прочие между двумя User-agent их не разделяют;
- действует самое длинное совпавшее правило, при равной длине главнее Allow;
- «*» значит любые символы, «$» в конце значит конец адреса;
- пустой Disallow ничего не запрещает, /robots.txt разрешён всегда;
- всё после первых 500 КБ не читается.

Разбор и сверка адреса выросли из lib/robots.py соседнего скилла seo-vedenie.
"""
import re
import urllib.parse
from collections import namedtuple

PREDEL_BAYT = 500 * 1024

POISK = "поиск"
OTVETY = "ответы нейросетей"
PO_PROSBE = "по просьбе человека"
OBUCHENIE = "обучение"
NAZNACHENIYA = (POISK, OTVETY, PO_PROSBE, OBUCHENIE)

# imya: имя робота; gruppy: имена групп от точной к общей (без «*»);
# daet: что клиника теряет, если робот закрыт; ua: чем представляется (None:
# своего захода нет, имя живёт только в robots.txt); slushaet: смотрит ли он
# на robots.txt; vazhnyy: закрыт по ошибке, значит чинить первым делом.
Robot = namedtuple("Robot", "imya gruppy naznachenie daet ua slushaet vazhnyy")

_CHROME = "Chrome/131.0.0.0"
ROBOTY = (
    Robot("Googlebot", ("googlebot",), POISK, "поиск Google, ответы ИИ и режим ИИ",
          "Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) AppleWebKit/537.36 (KHTML, like Gecko) "
          + _CHROME + " Mobile Safari/537.36 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
          True, True),
    Robot("Bingbot", ("bingbot",), POISK, "Bing и Copilot",
          "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; bingbot/2.0; "
          "+http://www.bing.com/bingbot.htm) " + _CHROME + " Safari/537.36", True, False),
    Robot("YandexBot", ("yandexbot", "yandex"), POISK, "поиск Яндекса",
          "Mozilla/5.0 (compatible; YandexBot/3.0; +http://yandex.com/bots)", True, True),
    Robot("OAI-SearchBot", ("oai-searchbot",), OTVETY, "ответы ChatGPT с поиском",
          "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
          + _CHROME + " Safari/537.36; compatible; OAI-SearchBot/1.4; +https://openai.com/searchbot", True, True),
    Robot("YandexAdditional", ("yandexadditionalbot", "yandexadditional", "yandex"), OTVETY,
          "ответы Алисы и быстрые ответы Яндекса",
          "Mozilla/5.0 (compatible; YandexAdditional/3.0; +http://yandex.com/bots)", True, True),
    Robot("PerplexityBot", ("perplexitybot",), OTVETY, "ответы Perplexity",
          "Mozilla/5.0 (compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)", True, False),
    Robot("Claude-SearchBot", ("claude-searchbot",), OTVETY, "ответы Claude с поиском",
          "Mozilla/5.0 (compatible; Claude-SearchBot/1.0)", True, False),
    Robot("ChatGPT-User", ("chatgpt-user",), PO_PROSBE, "ChatGPT открывает страницу для человека",
          "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; ChatGPT-User/1.0; "
          "+https://openai.com/bot", False, False),
    Robot("Google-Agent", ("google-agent",), PO_PROSBE, "помощник Google открывает страницу для человека",
          "Mozilla/5.0 (compatible; Google-Agent)", False, False),
    Robot("Perplexity-User", ("perplexity-user",), PO_PROSBE, "Perplexity открывает страницу для человека",
          "Mozilla/5.0 (compatible; Perplexity-User/1.0; +https://perplexity.ai/perplexity-user)", False, False),
    Robot("Claude-User", ("claude-user",), PO_PROSBE, "Claude открывает страницу для человека",
          "Mozilla/5.0 (compatible; Claude-User/1.0)", True, False),
    Robot("Google-Extended", ("google-extended",), OBUCHENIE,
          "обучение моделей Google и ответы приложения Gemini; на поиск не влияет", None, True, False),
    Robot("GPTBot", ("gptbot",), OBUCHENIE, "обучение моделей OpenAI",
          "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; GPTBot/1.4; "
          "+https://openai.com/gptbot", True, False),
    Robot("ClaudeBot", ("claudebot",), OBUCHENIE, "обучение моделей Anthropic",
          "Mozilla/5.0 (compatible; ClaudeBot/1.0)", True, False),
)
PO_IMENI = {r.imya: r for r in ROBOTY}
# Общие знаки «для нейросетей» прямо в robots.txt (черновик IETF и вариант Cloudflare).
ZNAKI_II = ("content-usage", "content-signal", "content-signals")


def imya_gruppy(znachenie):
    """«GPTBot/1.4» -> «gptbot», «googlebot*» -> «googlebot», «*» остаётся «*»."""
    z = (znachenie or "").strip().lower()
    if z.startswith("*"):
        return "*"
    m = re.match(r"[a-z_-]+", z)
    return m.group(0) if m else z


def razobrat(tekst):
    """Текст robots.txt -> {"gruppy", "sitemap", "znaki_ii", "strok", "ponyatnyh", "obrezan"}."""
    tekst = (tekst or "").lstrip("\ufeff")
    bayty = tekst.encode("utf-8")
    obrezan = len(bayty) > PREDEL_BAYT
    if obrezan:
        tekst = bayty[:PREDEL_BAYT].decode("utf-8", "ignore")
    gruppy, sitemap, znaki_ii = [], [], []
    tek, podryad_agenty = None, False
    strok = ponyatnyh = 0
    for stroka in tekst.splitlines():
        stroka = stroka.split("#", 1)[0].strip()
        if not stroka:
            continue
        strok += 1
        if ":" not in stroka:
            continue
        klyuch, znach = stroka.split(":", 1)
        klyuch, znach = klyuch.strip().lower(), znach.strip()
        if klyuch in ("user-agent", "useragent", "user agent"):
            ponyatnyh += 1
            if tek is None or not podryad_agenty:
                tek = {"agenty": [], "pravila": []}
                gruppy.append(tek)
            tek["agenty"].append(imya_gruppy(znach))
            podryad_agenty = True
        elif klyuch in ("allow", "disallow"):
            ponyatnyh += 1
            podryad_agenty = False
            if tek is not None:
                tek["pravila"].append((klyuch, znach))
        elif klyuch == "sitemap":
            ponyatnyh += 1
            sitemap.append(znach)
        elif klyuch in ZNAKI_II:
            ponyatnyh += 1
            znaki_ii.append("%s: %s" % (klyuch, znach))
        elif klyuch in ("crawl-delay", "clean-param", "host"):
            ponyatnyh += 1
    return {"gruppy": gruppy, "sitemap": sitemap, "znaki_ii": znaki_ii,
            "strok": strok, "ponyatnyh": ponyatnyh, "obrezan": obrezan}


def pravila_robota(razbor, gruppy):
    """Правила для робота: (имя сработавшей группы или None, список правил)."""
    for imya in tuple(gruppy) + ("*",):
        pravila, nashli = [], False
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
    return re.match(rx + ("$" if yakor else ""), _norm(put), re.S) is not None


def proverit_put(pravila, put):
    """Путь с запросом (/a/b?x=1) -> (разрешено, сработавшее правило или "")."""
    if put.split("?", 1)[0] == "/robots.txt":
        return True, ""
    luchshee = None
    for tip, shablon in pravila:
        if not shablon or not _sovpadaet(shablon, put):
            continue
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


def proverit(razbor, url, robot):
    """Адрес и робот -> {"mozhno": bool, "pravilo": str, "gruppa": str или None}."""
    if isinstance(robot, str):
        robot = PO_IMENI[robot]
    gruppa, pravila = pravila_robota(razbor, robot.gruppy)
    mozhno, pravilo = proverit_put(pravila, put_iz_url(url))
    return {"mozhno": mozhno, "pravilo": pravilo, "gruppa": gruppa}
