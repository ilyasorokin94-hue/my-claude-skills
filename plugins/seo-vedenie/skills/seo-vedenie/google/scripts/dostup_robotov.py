#!/usr/bin/env python3
"""Пускает ли сайт роботов Google и нейросетей: семь проверок до любых работ.

1. robots.txt по правилам Google, с кодом ответа самого файла; тот же файл под
   именем каждого робота: защита может закрыть и его, тогда правок никто не увидит.
2. Роботы по назначению: поиск, ответы нейросетей, заход по просьбе человека,
   обучение. Запрет на обучение не ошибка, это решение владельца.
3. Не закрыты ли от Googlebot стили и скрипты самого сайта.
4. Что получает робот: страница под именем робота против обычного браузера,
   и не показан ли запрет noindex только ему: в коде, который видит человек,
   такого запрета нет.
5. Карта сайта: открывается ли, есть ли в ней страница, честные ли даты.
6. Запреты на странице: noindex (общий, для Google, для Яндекса), nosnippet,
   max-snippet, X-Robots-Tag, canonical.
7. Текст без скриптов: слова, H1, цены в исходном коде, вес страницы.

Итог каждой проверки «да», «нет» или «не проверено». «Не проверено» никогда не
значит «хорошо». Ответ 200 под именем робота говорит только о том, что сайт не
режет само имя: настоящий робот приходит со своих адресов, и его может
остановить защита хостинга. Окончательно: «Проверка URL» в Search Console и
журнал сервера.

Под именами роботов запрашивай только сайт клиента. Для чужого сайта --bez-imen.

Примеры:
  python dostup_robotov.py https://example.ru/ https://example.ru/implantaciya/
  python dostup_robotov.py https://example.ru/ceny/ --est "35 000" --est "Иванов"
  python dostup_robotov.py --spisok adresa.txt --vyhod dostup.tsv
  python dostup_robotov.py https://konkurent.ru/ --bez-imen

В консоль идёт сводка до 30 строк, все проверки построчно в TSV.
Код возврата: 0 помех нет, 3 есть помехи, 2 нечего проверять или хотя бы одна
страница не прочитана (вывода по ней нет).
"""
import argparse
import csv
import re
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import robots as rb  # noqa: E402
from lib import stranica as st  # noqa: E402
from lib import zagruzka as zg  # noqa: E402

DA, NET, NEIZV = "да", "нет", "не проверено"
KRASNOE, ZHELTOE, SVEDENIE = "мешает", "проверить", "сведение"
POLYA = ["adres", "proverka", "robot", "naznachenie", "itog", "podrobno"]
GOOGLE_HTML = 2 * 1024 * 1024      # Googlebot берёт первые 2 МБ несжатого HTML
MALO_SLOV = st.MALO_SLOV           # меньше слов в исходном коде: короткая страница или пустая оболочка
DOLYA_TEKSTA = 0.7                 # робот получил меньше 70 % текста браузера: ответ другой
KOROTKIY_SNIPPET = 160
KART_NE_BOLSHE = 6


class Itog:
    """Копит строки таблицы и список помех."""

    def __init__(self):
        self.stroki, self.pomehi = [], []

    def stroka(self, adres, proverka, itog, podrobno="", robot="", naznachenie=""):
        self.stroki.append(dict(zip(POLYA, (adres, proverka, robot, naznachenie, itog, podrobno))))

    def pomeha(self, vazhnost, chto, delat):
        if (vazhnost, chto, delat) not in self.pomehi:
            self.pomehi.append((vazhnost, chto, delat))


def sklonenie(n, odin, dva, pyat):
    if n % 10 == 1 and n % 100 != 11:
        return odin
    return dva if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else pyat


# 1. robots.txt

def prochitat_robots(koren, otkryt, ua=zg.UA_SVOY):
    """Сайт -> {"status", "kod", "razbor", "pochemu"}.

    status: ok (прочитан); net (4xx, ограничений нет); oshibka (429 и 5xx: Google
    сначала останавливает обход, потом до 30 дней живёт по последней удачной
    копии); neizvestno (ответа нет: сеть, сертификат, наш адрес не пускают).
    """
    o = otkryt(koren + "/robots.txt", ua)
    if o.kod == 0:
        return {"status": "neizvestno", "kod": 0, "razbor": None, "pochemu": o.oshibka}
    if o.kod == 200:
        razbor = rb.razobrat(zg.raskodirovat(o.telo, o.zagolovki))
        pochemu = ""
        if razbor["strok"] and not razbor["ponyatnyh"]:
            pochemu = "по адресу /robots.txt отдаётся не robots.txt, а обычная страница"
        return {"status": "ok", "kod": 200, "razbor": razbor, "pochemu": pochemu}
    if o.kod == 429 or o.kod >= 500:
        return {"status": "oshibka", "kod": o.kod, "razbor": None, "pochemu": "ответ %d" % o.kod}
    return {"status": "net", "kod": o.kod, "razbor": rb.razobrat(""), "pochemu": "ответ %d" % o.kod}


def robots_pod_imenami(koren, robots, otkryt, itog, roboty, pauza):
    """Какой robots.txt получает каждый робот -> {имя: ответ как у prochitat_robots}.

    Хуже нашего ответа только три случая: связь оборвана дважды, ошибка сервера,
    отказ 4xx при живом файле. Причина почти всегда защита хостинга.
    """
    svoi, huzhe = {}, {}
    if robots["status"] in ("neizvestno", "oshibka"):
        return svoi                                  # файл не открылся и нам, сравнивать не с чем
    adres = koren + "/robots.txt"
    for r in roboty:
        if r.ua is None:
            continue
        x = prochitat_robots(koren, otkryt, r.ua)
        if x["status"] == "neizvestno":              # один обрыв бывает случайным
            x = prochitat_robots(koren, otkryt, r.ua)
        if x["status"] == "neizvestno":
            chto = "сервер дважды оборвал связь"
        elif x["status"] == "oshibka" or (x["status"] == "net" and robots["status"] == "ok"):
            chto = "ответ %d" % x["kod"]
        else:
            chto, svoi[r.imya] = "", x
        itog.stroka(adres, "robots.txt под именем робота", NET if chto else DA, chto or "файл открыт",
                    r.imya, r.naznachenie)
        if chto:
            vazhnost = (SVEDENIE if r.naznachenie == rb.OBUCHENIE else
                        KRASNOE if r.vazhnyy and not chto.startswith("ответ 4") else ZHELTOE)
            huzhe.setdefault((vazhnost, chto), []).append(r.imya)
        if pauza:
            time.sleep(pauza)
    for (vazhnost, chto), imena in huzhe.items():
        itog.pomeha(vazhnost, "сам robots.txt закрыт от %s: %s" % (", ".join(imena), chto),
                    "снять в защите хостинга или CDN: пока файл закрыт, робот не видит в нём ни запретов, ни разрешений")
    return svoi


def itog_robots(robots, url, robot):
    """(да | нет | не проверено, пояснение) по robots.txt для одного робота."""
    if robots["status"] == "neizvestno":
        return NEIZV, "robots.txt не открылся: " + robots["pochemu"]
    if robots["status"] == "oshibka":
        return NEIZV, "robots.txt отдаёт ошибку: " + robots["pochemu"]
    v = rb.proverit(robots["razbor"], url, robot)
    if v["mozhno"]:
        return DA, v["pravilo"] or ("файла нет, ограничений нет" if robots["status"] == "net" else "запрета нет")
    gde = "для всех роботов" if v["gruppa"] == "*" else "для «%s»" % v["gruppa"]
    return NET, "%s (%s)" % (v["pravilo"], gde)


def proverit_robots(url, robots, itog, svoi=None):
    """svoi: robots.txt, который отдали самому роботу (robots_pod_imenami)."""
    zakryty = {}
    for r in rb.ROBOTY:
        vyvod, pochemu = itog_robots((svoi or {}).get(r.imya, robots), url, r)
        itog.stroka(url, "robots.txt", vyvod, pochemu, r.imya, r.naznachenie)
        if vyvod == NET:
            zakryty[r.imya] = pochemu
    for imya, pochemu in zakryty.items():
        r = rb.PO_IMENI[imya]
        gde = put(url)
        if imya == "Google-Extended":
            itog.pomeha(SVEDENIE, "%s: закрыт Google-Extended" % gde,
                        "на поиск не влияет, но убирает сайт из ответов приложения Gemini: решает владелец")
        elif r.naznachenie == rb.OBUCHENIE:
            itog.pomeha(SVEDENIE, "%s: закрыт робот обучения %s" % (gde, imya),
                        "не ошибка: на ответы с поиском не влияет, решает владелец")
        elif r.vazhnyy:
            itog.pomeha(KRASNOE, "%s: закрыт %s, %s" % (gde, imya, pochemu),
                        "снять запрет: теряем %s" % r.daet)
        else:
            itog.pomeha(ZHELTOE, "%s: закрыт %s, %s" % (gde, imya, pochemu),
                        "открыть, если запрет случайный: %s" % r.daet)
    return zakryty


def zamechaniya_robots(robots, itog):
    if robots["status"] == "oshibka":
        itog.pomeha(KRASNOE, "robots.txt отвечает ошибкой %d" % robots["kod"],
                    "починить сразу: Google останавливает обход и до 30 дней живёт по старой копии файла")
    if robots["status"] == "ok" and robots["pochemu"]:
        itog.pomeha(ZHELTOE, robots["pochemu"], "положить настоящий robots.txt со строкой Sitemap")
    razbor = robots["razbor"] or {}
    for znak in razbor.get("znaki_ii", ()):
        itog.pomeha(SVEDENIE, "в robots.txt есть общий знак для нейросетей «%s»" % znak,
                    "запрет обучения Google обещает считать запретом Google-Extended: решает владелец")
    if razbor.get("obrezan"):
        itog.pomeha(ZHELTOE, "robots.txt больше 500 КБ", "сократить: дальше Google не читает")


# 3. стили и скрипты

def proverit_resursy(url, s, robots, itog):
    if robots["razbor"] is None:
        itog.stroka(url, "стили и скрипты", NEIZV, "нет разобранного robots.txt", "Googlebot", rb.POISK)
        return
    osnova = s["bazovyy"] and zg.adres(url, s["bazovyy"]) or url
    svoi, chuzhih, zakryto = 0, 0, []
    for a in dict.fromkeys(s["stili"] + s["skripty"]):
        polnyy = zg.adres(osnova, a)
        if not polnyy:
            continue
        if zg.hozyain(polnyy) != zg.hozyain(url):
            chuzhih += 1
            continue
        svoi += 1
        v = rb.proverit(robots["razbor"], polnyy, "Googlebot")
        if not v["mozhno"]:
            zakryto.append((urlsplit(polnyy).path, v["pravilo"]))
    if zakryto:
        pravila = ", ".join(sorted({p for _, p in zakryto}))
        itog.stroka(url, "стили и скрипты", NET, "закрыто %d из %d: %s" % (len(zakryto), svoi, zakryto[0][0]),
                    "Googlebot", rb.POISK)
        itog.pomeha(ZHELTOE, "от Googlebot закрыты стили или скрипты: %s" % pravila,
                    "открыть: без них Google видит страницу не так, как человек")
    else:
        itog.stroka(url, "стили и скрипты", DA, "своих %d открыто, с чужих сайтов %d не проверяем" % (svoi, chuzhih),
                    "Googlebot", rb.POISK)


# 4. страница под именем робота

def zaglushka(o, slov):
    """Страница проверки вместо содержания: ответ защиты с кодом 200 или 403."""
    return st.zaglushka(zg.raskodirovat(o.telo[:20000], o.zagolovki), slov)


SKRYTYY_ZAPRET = "запрет noindex показан только роботу, в браузере его нет"


def proverit_imya(url, r, obychnaya, otkryt):
    """(да | нет | не проверено, пояснение): что отдаёт сайт на имя робота.

    Обрыв связи бывает и случайным, и нарочным: часть хостингов молча закрывает
    соединение по имени робота. Поэтому после обрыва тут же проверяем браузером
    и повторяем имя: браузеру отвечает, имени снова нет, значит режут имя.
    """
    if r.ua is None:
        return NEIZV, "своего захода нет, имя работает только в robots.txt"
    o = otkryt(url, r.ua)
    if o.kod == 0:
        if otkryt(url, zg.UA_BRAUZER).kod != 200:
            return NEIZV, "нет ответа ни роботу, ни браузеру: " + o.oshibka
        o = otkryt(url, r.ua)
        if o.kod == 0:
            return NET, "сервер дважды оборвал связь на это имя, браузеру отвечает 200"
    kopiya = st.razobrat(zg.raskodirovat(o.telo, o.zagolovki))
    s = kopiya["slov_vsego"]
    if o.kod != 200:
        return NET, "ответ %d, браузеру 200" % o.kod
    if zaglushka(o, s):
        return NET, "вместо страницы проверка «вы человек?»"
    if obychnaya["slov_vsego"] and s < DOLYA_TEKSTA * obychnaya["slov_vsego"]:
        return NET, "текста меньше: %d слов против %d у браузера" % (s, obychnaya["slov_vsego"])
    if (zaprety_stranicy(kopiya, o.zagolovki, r.gruppy)["noindex"]
            and not zaprety_stranicy(obychnaya, obychnaya.get("zagolovki") or {}, r.gruppy)["noindex"]):
        return NET, SKRYTYY_ZAPRET
    return DA, "ответ 200, текст тот же"


def proverit_imena(url, obychnaya, otkryt, itog, roboty, pauza):
    ne_puskaet = []
    for r in roboty:
        vyvod, pochemu = proverit_imya(url, r, obychnaya, otkryt)
        itog.stroka(url, "страница под именем робота", vyvod, pochemu, r.imya, r.naznachenie)
        if vyvod == NET:
            ne_puskaet.append((r, pochemu))
        if pauza and r.ua:
            time.sleep(pauza)
    for r, pochemu in ne_puskaet:
        if r.naznachenie == rb.OBUCHENIE:
            itog.pomeha(SVEDENIE, "сайт не пускает %s: %s" % (r.imya, pochemu),
                        "робот обучения, на ответы с поиском не влияет: решает владелец")
        elif pochemu == SKRYTYY_ZAPRET:
            itog.pomeha(KRASNOE if r.vazhnyy else ZHELTOE, "%s: %s" % (r.imya, pochemu),
                        "найти, что его добавляет: сборка страниц для роботов, кеш или модуль сайта")
        else:
            itog.pomeha(KRASNOE if r.vazhnyy else ZHELTOE, "сайт не пускает %s: %s" % (r.imya, pochemu),
                        "снять в защите хостинга или CDN: %s" % r.daet)


# 5. карта сайта

def _xml(telo):
    if telo[:2] == b"\x1f\x8b":
        import gzip
        telo = gzip.decompress(telo)
    return ElementTree.fromstring(telo)


def _imya_tega(el):
    return el.tag.rsplit("}", 1)[-1].lower()


def prochitat_karty(koren, robots, otkryt):
    """Сайт -> {"adresa": {адрес: lastmod}, "karty": [(адрес, что вышло)], "iz_robots": [адреса карт из robots.txt]}.

    Карта из robots.txt пуста, не открылась или вся про другой сайт: пробуем свою /sitemap.xml, она часто лежит рядом."""
    svoya = koren + "/sitemap.xml"
    iz_robots = [zg.adres(koren + "/", a) or a for a in (robots["razbor"] or {}).get("sitemap", ())]
    ochered = list(iz_robots) or [svoya]
    adresa, karty, videli = {}, [], set()
    while len(karty) < KART_NE_BOLSHE:
        if not ochered and svoya not in videli and len(chuzhie_v_karte(koren, adresa)) == len(adresa):
            ochered = [svoya]
        if not ochered:
            break
        a = ochered.pop(0)
        if a in videli:
            continue
        videli.add(a)
        o = otkryt(a, zg.UA_SVOY)
        if o.kod != 200:
            karty.append((a, "нет ответа: " + o.oshibka if o.kod == 0 else "ответ %d" % o.kod))
            continue
        try:
            koren_xml = _xml(o.telo)
        except (ElementTree.ParseError, OSError, ValueError):
            karty.append((a, "не читается как XML"))
            continue
        shtuk = 0
        for el in koren_xml:
            polya = {_imya_tega(x): (x.text or "").strip() for x in el}
            if not polya.get("loc"):
                continue
            shtuk += 1
            polnyy = zg.adres(koren + "/", polya["loc"])
            if _imya_tega(koren_xml) == "sitemapindex":
                ochered.append(polnyy or polya["loc"])
            else:
                adresa[polnyy or polya["loc"]] = polya.get("lastmod", "")
        karty.append((a, "%d %s" % (shtuk, sklonenie(shtuk, "адрес", "адреса", "адресов"))))
    return {"adresa": adresa, "karty": karty, "iz_robots": iz_robots, "ostalos": len(ochered)}


def chuzhie_v_karte(koren, adresa):
    """Адреса карты, которые ведут на другой сайт или записаны с ошибкой: поисковик в карте этого сайта их не примет."""
    return [a for a in adresa if zg.hozyain(zg.adres(koren + "/", a)) != zg.hozyain(koren)]


def klyuch(url):
    """Адрес для сравнения: без схемы, www и завершающего слеша. Адрес с ошибкой остаётся как есть."""
    try:
        url = zg.normalizovat(url)
    except ValueError:
        return url
    ch = urlsplit(url)
    return zg.hozyain(url) + (ch.path.rstrip("/") or "/") + ("?" + ch.query if ch.query else "")


def proverit_kartu(koren, karta, adresa, segodnya, itog):
    otkrytye = [k for k in karta["karty"] if k[1][:1].isdigit()]
    for a, chto in karta["karty"]:
        itog.stroka(a, "карта сайта", DA if chto[:1].isdigit() else NET, chto)
    if not otkrytye:
        itog.pomeha(ZHELTOE, "карта сайта не открывается: %s" % "; ".join(c for _, c in karta["karty"][:2]),
                    "дать рабочую карту и вписать её в robots.txt")
        return
    bitye = [k for k in karta["karty"] if k not in otkrytye]
    v_robots = [k for k in bitye if k[0] in karta["iz_robots"]]
    if not karta["iz_robots"]:
        itog.pomeha(ZHELTOE, "в robots.txt нет строки Sitemap", "дописать адрес карты")
    elif v_robots:
        itog.pomeha(ZHELTOE, "карта из robots.txt не открывается: %s" % "; ".join("%s, %s" % k for k in v_robots)[:200],
                    "вписать рабочую: %s" % otkrytye[0][0])
    for a, chto in bitye:
        if (a, chto) not in v_robots and a != koren + "/sitemap.xml":     # свою карту мы только попробовали открыть
            itog.pomeha(SVEDENIE, "часть карты сайта %s: %s" % (a, chto), "убрать её из общей карты или починить")
    chuzhie = chuzhie_v_karte(koren, karta["adresa"])
    if chuzhie:
        itog.stroka(koren, "карта сайта", NET, "адреса не этого сайта: %d, первый %s" % (len(chuzhie), chuzhie[0]))
        itog.pomeha(ZHELTOE, "в карте сайта адреса не этого сайта: %d, первый %s" % (len(chuzhie), chuzhie[0]),
                    "собрать карту из своих страниц и вписать её в robots.txt")
    est = {klyuch(a) for a in karta["adresa"]}
    for a in adresa:
        vnutri = klyuch(a) in est
        polnaya = not karta["ostalos"]
        itog.stroka(a, "страница в карте сайта", DA if vnutri else (NET if polnaya else NEIZV),
                    "" if vnutri else ("нет в карте" if polnaya else "прочитаны не все части карты"))
        if not vnutri and polnaya:
            itog.pomeha(ZHELTOE, "%s: страницы нет в карте сайта" % put(a), "добавить")
    daty = [d[:10] for d in karta["adresa"].values() if d]
    if len(daty) >= 5:
        data, skolko = Counter(daty).most_common(1)[0]
        if skolko >= 0.9 * len(daty):
            itog.stroka(koren, "даты в карте сайта", NET, "у %d из %d страниц одна дата %s" % (skolko, len(daty), data))
            itog.pomeha(ZHELTOE, "в карте сайта почти у всех страниц одна дата %s%s" % (
                data, " (сегодня)" if data == segodnya.isoformat() else ""),
                "ставить дату настоящей правки или не ставить совсем: иначе Google ей не верит")
        else:
            itog.stroka(koren, "даты в карте сайта", DA, "даты разные")
    else:
        itog.stroka(koren, "даты в карте сайта", NEIZV, "дат мало или нет")


# 6. запреты на странице

YANDEKS = ("yandex", "yandexbot")


def zaprety_stranicy(s, zagolovki, svoi=("googlebot",)):
    """Запреты для робота: общие (robots) и свои (по умолчанию googlebot), из кода и из заголовка ответа."""
    iz_koda = [x for imya in ("robots",) + tuple(svoi) for x in s["meta_roboty"].get(imya, ())]
    iz_zagolovka = []
    for z in (zagolovki.get_all("X-Robots-Tag") or [] if hasattr(zagolovki, "get_all")
              else [zagolovki.get("X-Robots-Tag")]):
        if not z:
            continue
        m = re.match(r"\s*([\w-]+)\s*:\s*(.+)", z)
        if m and m.group(1).lower() not in ("max-snippet", "max-image-preview", "max-video-preview", "unavailable_after"):
            if m.group(1).lower() not in svoi:
                continue
            z = m.group(2)
        iz_zagolovka.append(z)
    return st.zaprety(iz_koda + iz_zagolovka)


def proverit_zaprety(url, o, s, itog):
    z = zaprety_stranicy(s, o.zagolovki)
    spisok = ", ".join(dict.fromkeys(z["vse"])) or "запретов нет"
    ya = zaprety_stranicy(s, o.zagolovki, YANDEKS)
    if z["noindex"] or ya["noindex"]:
        komu = "" if z["noindex"] and ya["noindex"] else (" только для Google" if z["noindex"] else " только для Яндекса")
        itog.pomeha(KRASNOE, "%s: noindex%s" % (put(url), komu),
                    "снять, если страница нужна в поиске: в ответы ИИ она тоже не попадёт")
    if z["nosnippet"]:
        itog.pomeha(KRASNOE, "%s: nosnippet или max-snippet:0" % put(url),
                    "снять: запрещает и текст в выдаче, и ответы ИИ")
    if z["max_snippet"] is not None and z["max_snippet"] < KOROTKIY_SNIPPET:
        itog.pomeha(ZHELTOE, "%s: max-snippet:%d" % (put(url), z["max_snippet"]),
                    "убрать или поставить -1: режет текст для выдачи и ответов ИИ")
    if s["slov_bez_snippeta"] and s["slov_vsego"] and s["slov_bez_snippeta"] > 0.2 * s["slov_vsego"]:
        itog.pomeha(ZHELTOE, "%s: под data-nosnippet %d из %d слов" % (
            put(url), s["slov_bez_snippeta"], s["slov_vsego"]), "оставить знак только на служебном тексте")
    itog.stroka(url, "запреты на странице", NET if z["noindex"] or z["nosnippet"] else DA, spisok, "Googlebot", rb.POISK)
    itog.stroka(url, "запреты на странице", NET if ya["noindex"] else DA,
                ", ".join(dict.fromkeys(ya["vse"])) or "запретов нет", "YandexBot", rb.POISK)
    kanon = list(dict.fromkeys(zg.adres(url, c) or c for c in s["canonical"]))
    if not kanon:
        itog.stroka(url, "canonical", NEIZV, "не указан")
    elif len(kanon) > 1:
        itog.stroka(url, "canonical", NET, "несколько разных: " + ", ".join(kanon[:3]))
        itog.pomeha(ZHELTOE, "%s: несколько разных canonical" % put(url), "оставить один")
    elif klyuch(kanon[0]) != klyuch(url):
        itog.stroka(url, "canonical", NET, "ведёт на " + kanon[0])
        chuzhoy = zg.hozyain(kanon[0]) != zg.hozyain(url)
        itog.pomeha(KRASNOE, "%s: canonical ведёт на %s %s" % (
            put(url), "чужой сайт" if chuzhoy else "другую страницу", kanon[0] if chuzhoy else put(kanon[0])),
                    "указать саму страницу, если она нужна в поиске")
    else:
        itog.stroka(url, "canonical", DA, "на саму страницу")


# 7. текст без скриптов

def normalizovat_tekst(t):
    return re.sub(r"[\s\u00a0\u202f]+", "", (t or "").lower().replace("ё", "е"))


def proverit_tekst(url, o, s, itog, est):
    cen = st.ceny(s["ves_tekst"])
    pusto = st.risuyut_skripty(zg.raskodirovat(o.telo, o.zagolovki), s["slov_vsego"])
    itog.stroka(url, "текст без скриптов", NET if pusto else DA, "%d слов, H1 «%s», цен %d" % (
        s["slov_vsego"], (s["h1"][0] if s["h1"] else "нет")[:80], len(cen)))
    if pusto:
        itog.pomeha(KRASNOE, "%s: в исходном коде всего %d слов" % (put(url), s["slov_vsego"]),
                    "отдавать текст сразу с сервера: нейросети скрипты обычно не выполняют")
    elif s["slov_vsego"] < MALO_SLOV:
        itog.pomeha(SVEDENIE, "%s: коротко, %d слов" % (put(url), s["slov_vsego"]),
                    "сверить с экраном: если там текста больше, его подставляет скрипт")
    if not s["h1"]:
        itog.pomeha(ZHELTOE, "%s: нет H1" % put(url), "поставить один H1 с названием услуги")
    itog.stroka(url, "метатег viewport", DA if s["viewport"] else NET)
    if not s["viewport"]:
        itog.pomeha(ZHELTOE, "%s: нет метатега viewport" % put(url),
                    "добавить: без него телефон показывает страницу мелко, как на компьютере")
    for chem, tekst, prosba in s["skrytoe"]:
        itog.stroka(url, "просьба к нейросети в коде" if prosba else "спрятанный текст", NET, "%s: %s" % (chem, tekst[:200]))
        itog.pomeha(KRASNOE if prosba else ZHELTOE, "%s: %s (%s): «%s»" % (
            put(url), "просьба к нейросети" if prosba else "спрятанный текст", chem, tekst[:90]),
            "убрать: Google считает это спамом" if prosba else "показать людям или убрать")
    vidimoe = normalizovat_tekst(s["ves_tekst"])
    for frag in est:
        nashli = normalizovat_tekst(frag) in vidimoe
        itog.stroka(url, "есть в исходном коде: «%s»" % frag, DA if nashli else NET)
        if not nashli:
            itog.pomeha(KRASNOE, "%s: «%s» нет в исходном коде" % (put(url), frag),
                        "вывести текстом с сервера, а не скриптом или картинкой")
    ves = len(o.telo)
    if ves > GOOGLE_HTML:
        itog.pomeha(KRASNOE, "%s: код страницы %.1f МБ" % (put(url), ves / 1048576),
                    "сократить: Googlebot читает первые 2 МБ, чаще всего мешают картинки внутри кода")
    itog.stroka(url, "вес кода", NET if ves > GOOGLE_HTML else DA, "%d КБ, граница 2 МБ" % (ves // 1024))
    return cen


def put(url):
    ch = urlsplit(url)
    return (ch.path or "/") + ("?" + ch.query if ch.query else "")


def proverit_adres(url, robots, otkryt, itog, est, roboty, pauza, svoi=None):
    """Все проверки одной страницы. Возвращает краткие сведения или None."""
    o = otkryt(url, zg.UA_BRAUZER)
    if o.kod == 0:
        itog.stroka(url, "страница", NEIZV, "нет ответа: " + o.oshibka)
        itog.pomeha(ZHELTOE, "%s: страница не открылась с нашего адреса" % put(url), "проверить в браузере: %s" % o.oshibka)
        return None
    s = st.razobrat(zg.raskodirovat(o.telo, o.zagolovki))
    s["zagolovki"] = o.zagolovki
    if o.kod in (401, 403, 429) or (zaglushka(o, s["slov_vsego"]) and o.kod in (200, 503)):
        itog.stroka(url, "страница", NEIZV, "сайт не пускает нашу проверку: ответ %d" % o.kod)
        itog.pomeha(ZHELTOE, "%s: сайт не пустил проверку (ответ %d)" % (put(url), o.kod),
                    "вывод о роботах сделать нельзя: смотреть «Проверку URL» в Search Console и журнал сервера")
        return None
    if o.kod != 200:
        itog.stroka(url, "страница", NET, "ответ %d" % o.kod)
        itog.pomeha(KRASNOE, "%s: ответ %d" % (put(url), o.kod), "вернуть страницу или поставить 301 на близкую по смыслу")
        return None
    itog.stroka(url, "страница", DA, "ответ 200" + (", перенаправлений %d" % len(o.put) if o.put else ""))
    if o.put and klyuch(o.url) != klyuch(url):
        itog.pomeha(SVEDENIE, "%s ведёт на %s" % (put(url), put(o.url)), "проверяем конечную страницу")
    konec = o.url
    proverit_robots(konec, robots, itog, svoi)
    proverit_resursy(konec, s, robots, itog)
    proverit_zaprety(konec, o, s, itog)
    cen = proverit_tekst(konec, o, s, itog, est)
    if roboty:
        proverit_imena(konec, s, otkryt, itog, roboty, pauza)
    return {"url": konec, "slov": s["slov_vsego"], "cen": len(cen), "title": s["title"]}


def tablica_robotov(itog, url):
    """Строки «робот: robots.txt / под его именем» для первой проверенной страницы."""
    po = {}
    for x in itog.stroki:
        if x["adres"] == url and x["robot"] and x["proverka"] in ("robots.txt", "страница под именем робота"):
            po.setdefault(x["robot"], {})[x["proverka"]] = x["itog"]
    stroki = []
    for n in rb.NAZNACHENIYA:
        chasti = []
        for r in rb.ROBOTY:
            if r.naznachenie == n and r.imya in po:
                v = po[r.imya]
                a, b = v.get("robots.txt", NEIZV), v.get("страница под именем робота")
                chasti.append("%s %s" % (r.imya, a if b is None or r.ua is None or a == b else "%s/%s" % (a, b)))
        if chasti:
            stroki.append("  %s: %s" % (n, ", ".join(chasti)))
    return stroki


def napechatat(koren, segodnya, robots, karta, stranicy, itog, vyhod, s_imenami, vyvod=print, vse=False):
    sost = {"ok": "прочитан", "net": "нет файла, ограничений нет", "oshibka": "отдаёт ошибку",
            "neizvestno": "не открылся"}[robots["status"]]
    vyvod("Доступ роботов: %s, %s" % (koren, segodnya.strftime("%d.%m.%Y")))
    kart = "%d %s" % (len(karta["adresa"]), sklonenie(len(karta["adresa"]), "адрес", "адреса", "адресов"))
    vyvod("robots.txt %s; карта сайта: %s" % (sost, kart if karta["adresa"] else "не прочитана"))
    if stranicy:
        vyvod("Пускает ли (robots.txt%s), страница %s:" % (
            " / под именем робота" if s_imenami else "", put(stranicy[0]["url"])))
        for x in tablica_robotov(itog, stranicy[0]["url"]):
            vyvod(x)
        if s_imenami and not vse and len(stranicy) > 1:
            vyvod("  На остальных страницах (%d) под своим именем зашли только Googlebot и OAI-SearchBot. Все роботы на всех: ключ --vse." %
                  (len(stranicy) - 1))
        vyvod("Без скриптов: " + "; ".join("%s %d слов, цен %d" % (put(x["url"]), x["slov"], x["cen"]) for x in stranicy[:4])
              + ("; ещё %d в таблице" % (len(stranicy) - 4) if len(stranicy) > 4 else ""))
    mesta = {KRASNOE: 8, ZHELTOE: 7, SVEDENIE: 3}
    for vazhnost, nazvanie in ((KRASNOE, "Мешает, чинить первым"), (ZHELTOE, "Проверить или поправить"), (SVEDENIE, "К сведению")):
        spisok = [p for p in itog.pomehi if p[0] == vazhnost]
        if not spisok:
            continue
        vyvod("%s (%d):" % (nazvanie, len(spisok)))
        for _, chto, delat in spisok[:mesta[vazhnost]]:
            vyvod("  - %s. %s" % (chto, delat[:1].upper() + delat[1:]))
        if len(spisok) > mesta[vazhnost]:
            vyvod("  и ещё %d, все в таблице" % (len(spisok) - mesta[vazhnost]))
    if not any(p[0] == KRASNOE for p in itog.pomehi):
        vyvod("Явных помех не нашёл." if stranicy else "Страницы не прочитаны, вывода о доступе нет.")
    nepr = sum(1 for x in itog.stroki if x["itog"] == NEIZV and "своего захода нет" not in x["podrobno"])
    if nepr:
        vyvod("Не проверено: %d %s, это не «хорошо»." % (nepr, sklonenie(nepr, "строка", "строки", "строк")))
    vyvod("Ответ 200 под чужим именем не доказывает, что настоящий робот проходит: сверить «Проверкой URL» и журналом сервера.")
    if vyhod:
        vyvod("Таблица: %s" % vyhod)


def zapisat(vyhod, itog):
    with open(vyhod, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, POLYA, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(itog.stroki)
        for vazhnost, chto, delat in itog.pomehi:
            w.writerow({"adres": "", "proverka": vazhnost, "robot": "", "naznachenie": "", "itog": chto, "podrobno": delat})


def main(argv=None, otkryt=zg.otkryt, segodnya=None, vyvod=print):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("adresa", nargs="*", help="страницы одного сайта: главная, услуга, цены, врач")
    p.add_argument("--spisok", help="файл с адресами, по одному в строке")
    p.add_argument("--est", action="append", default=[], metavar="ТЕКСТ",
                   help="что обязано быть в исходном коде: цена, врач, адрес (можно несколько раз)")
    p.add_argument("--vse", action="store_true", help="каждую страницу открыть под именем каждого робота (дольше)")
    p.add_argument("--bez-imen", action="store_true", help="не представляться роботами (чужой сайт)")
    p.add_argument("--pauza", type=float, default=0.5, help="пауза между запросами под именами роботов, секунд")
    p.add_argument("--vyhod", help="куда сложить таблицу TSV")
    a = p.parse_args(argv)
    adresa = list(a.adresa)
    if a.spisok:
        adresa += [x.split("\t")[0].strip() for x in Path(a.spisok).read_text(encoding="utf-8").splitlines()
                   if x.strip() and not x.startswith("#")]
    adresa = list(dict.fromkeys(zg.normalizovat(x) for x in adresa))
    if not adresa:
        p.error("дай хотя бы один адрес")
    if len({zg.hozyain(x) for x in adresa}) > 1:
        p.error("адреса с разных сайтов: проверяй сайты по одному")
    segodnya = segodnya or date.today()
    itog = Itog()
    # robots.txt берём у того зеркала, куда ведёт первая страница.
    pervaya = otkryt(adresa[0], zg.UA_BRAUZER)
    koren = zg.sayt(pervaya.url if pervaya.kod else adresa[0])
    robots = prochitat_robots(koren, otkryt)
    itog.stroka(koren + "/robots.txt", "robots.txt открывается",
                {"ok": DA, "net": DA, "oshibka": NET, "neizvestno": NEIZV}[robots["status"]],
                robots["pochemu"] or "ответ 200")
    zamechaniya_robots(robots, itog)
    svoi = {} if a.bez_imen else robots_pod_imenami(koren, robots, otkryt, itog, rb.ROBOTY, a.pauza)
    stranicy = []
    for i, url in enumerate(adresa):
        if a.bez_imen:
            roboty = ()
        elif i == 0 or a.vse:
            roboty = rb.ROBOTY
        else:
            roboty = (rb.PO_IMENI["Googlebot"], rb.PO_IMENI["OAI-SearchBot"])
        x = proverit_adres(url, robots, otkryt, itog, a.est if i == 0 else (), roboty, a.pauza, svoi)
        if x:
            stranicy.append(x)
    karta = prochitat_karty(koren, robots, otkryt)
    proverit_kartu(koren, karta, [x["url"] for x in stranicy], segodnya, itog)
    if a.vyhod:
        zapisat(a.vyhod, itog)
    napechatat(koren, segodnya, robots, karta, stranicy, itog, a.vyhod, not a.bez_imen, vyvod, a.vse)
    if any(x[0] == KRASNOE for x in itog.pomehi):
        return 3
    return 2 if len(stranicy) < len(adresa) else 0          # не прочитали: это не «помех нет»


if __name__ == "__main__":
    sys.exit(main())
