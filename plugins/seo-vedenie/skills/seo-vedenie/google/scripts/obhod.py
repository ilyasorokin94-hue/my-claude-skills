#!/usr/bin/env python3
"""Обход сайта клиники: то, что разбор обязан заметить, одним списком по страницам.

  python obhod.py https://klinika.example/ --spisok adresa.txt --vyhod seo/google/obhod.tsv

Идёт по карте сайта, по ссылкам и по своему списку (--spisok: страницы из Search
Console, Вебмастера и админки, адрес в начале строки). Показывает: битые ссылки,
запреты, страницы без ссылок и дальше трёх нажатий от главной, две страницы под
один запрос, почти одинаковые тексты, спрятанное, разные цены, телефоны и адреса,
услугу из прайса без страницы, призыв оставить заявку без формы. С ключом --fakty
сверяет цены страниц с листом фактов клиники и для услуги без страницы пробует
адреса, похожие на соседние: страница бывает на месте, а ссылок на неё нет.

Программа находит повод посмотреть, а решает человек или агент: по каждой строке
в отчёте стоит ответ. Чего она не видит, пишет сама в конце.

Только чтение. Выход: 0 обход сделан, 3 есть битое, закрытое или спрятанное, 2 ошибка.
"""
import argparse
import csv
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import urljoin, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dostup_robotov as dr  # noqa: E402
from lib import slova as sl, stranica as st, zagruzka as zg  # noqa: E402

PREDEL = 150
NAZHATIY = 3          # дальше человек до страницы не доходит; до услуги цель два
CENA_OT = 300         # меньше: «0 ₽ за осмотр» и рассрочка, а не цена услуги
STROKA_PRAYSA = 10    # слов: в короткой строке прайса цена у той услуги, что названа первой
ZAYAVKA = re.compile(r"остав(?:ьте|ить)\s+(?:\w+\s+)?заявк|заполни(?:те|ть)\s+(?:\w+\s+)?форм|форм[аеуы]\s+(?:записи|ниже|заявки)|"
                     r"закажите\s+(?:обратный\s+)?звонок", re.I)
FAYL = re.compile(r"\.(?:jpe?g|png|webp|gif|svg|pdf|docx?|xlsx?|zip|rar|mp4|webm|ico|css|js|xml|txt)$", re.I)
TELEFON = re.compile(r"(?:\+7|(?<!\d)8)[\s(–-]*\d{3}[\s)–-]*\d{3}[\s–-]*\d{2}[\s–-]*\d{2}(?!\d)")
ULICA = re.compile(r"(?:ул\.|улица|пр-т|просп\.|проспект|пер\.|переулок|наб\.|набережная|шоссе|бульвар|б-р)\s+"
                   r"[А-ЯЁ0-9][\w-]*(?:\s+[А-ЯЁ][\w-]*)?,?\s*(?:д\.|дом)?\s*\d+[А-Яа-я]?(?:/\d+)?")
ULICA_SLOVO = re.compile(r"улица|проспект|просп|переулок|набережная|дом")
CHASY = re.compile(r"(?<!\d)\d{1,2}[:.]00\s*(?:–|-|до)\s*\d{1,2}[:.]\d{2}")
VRACH_BEZ_IMENI = re.compile(r"(?:[Пп]роверил[аи]?|[Пп]роверено|[Оо]добрено)\s+(?:врач\w*|стоматолог\w*|специалист\w*)"
                             r"(?![\w\s,:–-]{0,30}?[А-ЯЁ][а-яё]+\s+[А-ЯЁ])")
REKVIZITY = re.compile(r"\bООО\b|\bИНН\b|\bОГРН|лицензи|противопоказан|cookie|персональн", re.I)
NE_KARTINKOY = re.compile(r"цен[аыу]|прайс|лиценз|price|prays|licen[sz]", re.I)
# Слова, которые стоят почти в каждом заголовке стоматологии и сами запрос не различают.
OBSHCHIE = {sl.semya(x) for x in sl.osnovy("зуб зубы лечение установка цена стоимость врач клиника стоматология стоматолог "
                                           "услуги запись город недорого москва")}
# Слова про ту же услугу с другой стороны: «имплантация» и «имплантация: этапы и сроки» спорят за один запрос.
STORONY = {sl.semya(x) for x in sl.osnovy("срок этап вид гарантия отзыв выбор фото рассрочка процесс показания особенности акция скидка")}
USLUGI = {"имплант": "имплантация", "коронка": "коронки", "брекеты": "брекеты", "элайнер": "элайнеры",
          "отбеливание": "отбеливание", "удаление": "удаление"}
USLUGI.update({sl.semya(sl.osnova(x)): x for x in ("виниры", "кариес", "протезирование", "пульпит", "гигиена", "чистка")})
# Как услугу пишут в адресе: по этим словам обход ищет страницу, на которую никто не ссылается.
V_ADRESE = {
    "имплантация": "implantaciya implantatsiya implantaciya-zubov implantatsiya-zubov implantacija", "коронки": "koronki zubnye-koronki koronki-na-zuby",
    "брекеты": "brekety ustanovka-breketov breket-sistemy", "элайнеры": "elaynery elajnery elainery eliners",
    "отбеливание": "otbelivanie otbelivanie-zubov", "удаление": "udalenie-zubov udalenie udalenie-zuba", "виниры": "viniry ustanovka-vinirov",
    "кариес": "lechenie-kariesa karies", "протезирование": "protezirovanie protezirovanie-zubov", "пульпит": "lechenie-pulpita pulpit",
    "гигиена": "professionalnaya-gigiena gigiena gigiena-polosti-rta", "чистка": "chistka-zubov chistka professionalnaya-chistka-zubov"}
PROB = 40             # больше адресов за один обход не пробуем
NE_USLUGA = re.compile(r"/(?:blog|stat|articl|news|novost|vopros|faq|akci|vrach|doctor|otzyv)", re.I)


def imya(url):
    ch = urlsplit(url)
    return zg.urllib.parse.unquote(ch.path or "/") + ("?" + ch.query if ch.query else "")


def vnutr(url, href, koren):
    """Ссылка страницы -> адрес своей страницы или ""."""
    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "whatsapp:", "tg:", "viber:")):
        return ""
    a = zg.normalizovat(urljoin(url, href).split("#")[0])
    return a if zg.hozyain(a) == zg.hozyain(koren) and urlsplit(a).netloc == urlsplit(koren).netloc \
        and not FAYL.search(urlsplit(a).path) else ""


def temy(tekst):
    return {sl.semya(x) for x in sl.osnovy(tekst, chisla=False)} - OBSHCHIE


def oboyti(nachalo, spisok, otkryt, predel, pauza):
    """[страница], карта. Страница: url, kod, kuda, d (разбор), otkuda {карта, ссылка, список}."""
    pervaya = otkryt(nachalo, zg.UA_BRAUZER)
    if not pervaya.kod:
        raise SystemExit("Сайт не открылся: %s" % pervaya.oshibka)
    koren = zg.sayt(pervaya.url)
    karta = dr.prochitat_karty(koren, dr.prochitat_robots(koren, otkryt), otkryt)["adresa"]
    otkuda, ochered = defaultdict(set), [pervaya.url]
    otkuda[dr.klyuch(pervaya.url)].add("начало")
    for metka, adresa in (("список", spisok), ("карта", karta)):
        for a in adresa:
            a = zg.normalizovat(urljoin(koren + "/", a))
            otkuda[dr.klyuch(a)].add(metka)
            ochered.append(a)
    stranicy, vidno = [], set()
    while ochered and len(stranicy) < predel:
        a = ochered.pop(0)
        k = dr.klyuch(a)
        if k in vidno:
            continue
        vidno.add(k)
        o = pervaya if a == pervaya.url else otkryt(a, zg.UA_BRAUZER)
        if a != pervaya.url:
            time.sleep(pauza)
        x = {"url": a, "k": k, "kod": o.kod, "kuda": o.url if o.put else "", "otkuda": otkuda[k], "d": None}
        stranicy.append(x)
        if o.kod != 200 or dr.klyuch(o.url) != k and dr.klyuch(o.url) in vidno:
            continue
        if o.put:
            vidno.add(dr.klyuch(o.url))
        for b in _prochitat(x, o, koren):
            otkuda[dr.klyuch(b)].add("ссылка")
            ochered.append(b)
    ne_doshli = len({dr.klyuch(a) for a in ochered} - vidno)
    return stranicy, karta, ne_doshli


def _prochitat(x, o, koren):
    """Разобрать открытую страницу: текст, запрет, ссылки на свои страницы. Отдаёт адреса этих ссылок."""
    d = x["d"] = st.razobrat(zg.raskodirovat(o.telo, o.zagolovki))
    x["noindex"] = dr.zaprety_stranicy(d, o.zagolovki)["noindex"]
    svoi = [(vnutr(o.url, href, koren), menyu, tekst) for href, tekst, menyu in d["ssylki"]]
    svoi = [(b, menyu, tekst) for b, menyu, tekst in svoi if b and dr.klyuch(b) != x["k"]]
    x["iz"] = [(dr.klyuch(b), menyu, tekst) for b, menyu, tekst in svoi]
    return [b for b, _, _ in svoi]


def _nazvany(x):
    """Услуги, которые страница называет в H1 и title."""
    return {sl.semya(s) for s in sl.osnovy(" ".join(x["d"]["h1"]) + " " + x["d"]["title"], chisla=False)} & set(USLUGI)


def proba_adresov(stranicy, fakty, otkryt, pauza):
    """Услуга есть, а страницы не видно: открыть адреса по образцу соседних. ([найденные страницы], сколько открыли)."""
    zhivye = [x for x in stranicy if x["d"]]
    est = set().union(*[_nazvany(x) for x in zhivye]) if zhivye else set()
    net = [u for u in dict.fromkeys(list(fakty) + [u for x in zhivye for u in _uslugi_s_cenoy(x)]) if u not in est]
    slova = sorted({s for v in V_ADRESE.values() for s in v.split()}, key=len, reverse=True)
    papki = defaultdict(int)
    for x in zhivye:
        m = re.match(r"(.*/)([^/]+?)(\.\w+|/|)$", urlsplit(x["kuda"] or x["url"]).path)
        if m and not NE_USLUGA.search(m.group(1)) and any(m.group(2).startswith(s) for s in slova):
            papki[(m.group(1), m.group(3))] += 1
    if not net or not papki:
        return [], 0
    papka, konec = max(papki, key=lambda p: (papki[p], -len(p[0])))
    koren = zg.sayt(zhivye[0]["kuda"] or zhivye[0]["url"])
    vidno, nashli, prob = {x["k"] for x in stranicy} | {dr.klyuch(x["kuda"]) for x in stranicy if x["kuda"]}, [], 0
    for u in net:
        for slovo in V_ADRESE[USLUGI[u]].split():
            a = zg.normalizovat(koren + papka + slovo + konec)
            if dr.klyuch(a) in vidno or prob >= PROB:
                continue
            time.sleep(pauza if prob else 0)
            prob += 1
            o = otkryt(a, zg.UA_BRAUZER)
            if o.kod != 200 or dr.klyuch(o.url) in vidno:
                continue
            x = {"url": a, "k": dr.klyuch(a), "kod": 200, "kuda": o.url if o.put else "", "otkuda": {"проба адреса"}, "d": None}
            _prochitat(x, o, koren)
            if u in _nazvany(x):                 # сайт, который на любой адрес отвечает 200, услугу в заголовке не назовёт
                vidno |= {x["k"], dr.klyuch(o.url)}
                nashli.append(x)
                break
    return nashli, prob


def nazhatiya(zhivye):
    """{ключ: сколько нажатий от главной}. Меню считается: человек им ходит. Нет ключа: от главной не дойти."""
    if not zhivye:
        return {}
    kto = {}
    for x in zhivye:
        kto.setdefault(x["k"], x)
        kto.setdefault(dr.klyuch(x["kuda"] or x["url"]), x)
    put, ochered = {zhivye[0]["k"]: 0}, [zhivye[0]]
    while ochered:
        x = ochered.pop(0)
        for k, _, _ in x["iz"]:
            y = kto.get(k)
            if y and y["k"] not in put:
                put[y["k"]] = put[x["k"]] + 1
                ochered.append(y)
    return put


def nahodki(stranicy, karta, est_spisok, fakty=None):
    """[(раздел, важное, [строки])] в том порядке, в каком их читать."""
    zhivye = [x for x in stranicy if x["d"]]
    vhod, vhod_tekst = defaultdict(set), defaultdict(set)
    for x in zhivye:
        for k, menyu, _ in x["iz"]:
            vhod[k].add(imya(x["url"]))
            if not menyu:
                vhod_tekst[k].add(imya(x["url"]))
    rez = []

    def raz(imya_razdela, stroki, vazhno=False):
        rez.append((imya_razdela, vazhno, stroki))

    raz("Не открывается, а ссылка или карта туда ведёт", ["%s: ответ %s, %s" % (
        imya(x["url"]), x["kod"] or "не получен", "стоит на " + ", ".join(sorted(vhod[x["k"]])[:3]) if vhod[x["k"]] else
        "взят: " + ", ".join(sorted(x["otkuda"]))) for x in stranicy if x["kod"] != 200], True)
    raz("Закрыто от поиска (noindex)", [imya(x["url"]) for x in zhivye if x["noindex"]], True)
    raz("Спрятанный текст или просьба к нейросети", ["%s: %s: «%s»" % (imya(x["url"]), chem, t[:140])
                                                     for x in zhivye for chem, t, _ in x["d"]["skrytoe"]], True)
    raz("Canonical ведёт на другую страницу", ["%s: %s" % (imya(x["url"]), c) for x in zhivye for c in x["d"]["canonical"][:1]
        if dr.klyuch(urljoin(x["url"], c)) not in (x["k"], dr.klyuch(x["kuda"] or x["url"]))], True)
    glavnaya = zhivye[0]["k"] if zhivye else ""
    raz("Страница есть, а ссылок на неё нет", ["%s (взята: %s)" % (imya(x["url"]), ", ".join(sorted(x["otkuda"])))
                                               for x in zhivye if x["k"] != glavnaya and not vhod[x["k"]]])
    put = nazhatiya(zhivye)
    raz("Дальше трёх нажатий от главной", ["%s: %s" % (imya(x["url"]), "нажатий %d" % put[x["k"]] if x["k"] in put else
        "от главной по ссылкам не дойти") for x in zhivye if vhod[x["k"]] and put.get(x["k"], NAZHATIY + 1) > NAZHATIY])
    raz("Ссылки только из меню и подвала, из текста ни одной", [imya(x["url"]) for x in zhivye
        if x["k"] != glavnaya and vhod[x["k"]] and not vhod_tekst[x["k"]]])
    v_karte = {dr.klyuch(a) for a in karta}
    raz("Нет в карте сайта", [imya(x["url"]) for x in zhivye if karta and x["k"] not in v_karte and not x["noindex"]])

    # Две страницы под один запрос: по H1 без общих слов, без имени клиники и города (они стоят в title главной).
    svoi = temy(zhivye[0]["d"]["title"] + " " + " ".join(zhivye[0]["d"]["h1"])) - set(USLUGI) if zhivye else set()
    for x in zhivye:
        x["tema"] = set() if x["k"] == glavnaya else temy((x["d"]["h1"] or [x["d"]["title"]])[0]) - svoi - STORONY
    pary, blizkie = [], []
    for i, a in enumerate(zhivye):
        for b in zhivye[i + 1:]:
            sa, sb = _kuski(a), _kuski(b)
            obshchee = a["tema"] & b["tema"]
            if min(len(sa), len(sb)) >= 60 and len(sa & sb) / min(len(sa), len(sb)) >= 0.6:
                blizkie.append((a["k"], b["k"]))
            elif obshchee and len(obshchee) / len(a["tema"] | b["tema"]) >= 0.5:
                pary.append((a["k"], b["k"]))
    po_k = {x["k"]: x for x in zhivye}

    def gruppoy(spisok, s_h1):
        """Пары -> группы: десять похожих страниц это одна строка, а не сорок пять."""
        vsego = _gruppy(spisok)
        return ["%s%s" % ("страниц %d: " % len(g) if len(g) > 2 else "", "; ".join(
            imya(po_k[k]["url"]) + (" «%s»" % (po_k[k]["d"]["h1"] or ["без H1"])[0][:60] if s_h1 else "") for k in g[:4])
            + ("…" if len(g) > 4 else "")) for g in vsego]

    raz("Похоже на две страницы под один запрос", gruppoy(pary, True))
    raz("Почти одинаковый текст", gruppoy(blizkie, False))

    povtor = defaultdict(set)
    for x in zhivye:
        for s in x["d"]["stroki"]:
            if st.slov(s) >= 12 and not REKVIZITY.search(s):
                povtor[s].add(imya(x["url"]))
    raz("Один и тот же кусок на трёх страницах и больше", ["страниц %d: «%s»" % (len(v), s[:110]) for s, v in
        sorted(povtor.items(), key=lambda p: -len(p[1])) if len(v) >= 3])

    raz("Title и H1", ["%s: %s" % (imya(x["url"]), p) for x in zhivye for p in [_title_h1(x["d"])] if p])
    odin = defaultdict(list)
    for x in zhivye:
        odin[x["d"]["title"]].append(imya(x["url"]))
    raz("Один title на нескольких страницах", ["«%s»: %s" % (t[:70] or "пустой", ", ".join(v[:4])) for t, v in odin.items() if len(v) > 1])

    raz("Одна услуга, разные цены", _ceny_vroz(zhivye, fakty or {}))
    raz("Услуга с ценой есть, а страницы по ссылкам, карте и списку не нашли", _bez_stranicy(zhivye, fakty or {}))
    raz("Разные телефоны, адреса и часы", _raznoe(zhivye))
    bez_tel = [imya(x["url"]) for x in zhivye if TELEFON.search(x["d"]["ves_tekst"]) and
               not any(h.lower().startswith("tel:") for h, _, _ in x["d"]["ssylki"])]
    raz("Телефон написан, но не нажимается", _korotko(bez_tel, len(zhivye)))
    raz("Зовёт оставить заявку, а формы в коде нет (её мог нарисовать скрипт: открой и проверь)", _korotko(_bez_formy(zhivye), len(zhivye)))
    raz("Нет метатега viewport (мелко на телефоне)", _korotko([imya(x["url"]) for x in zhivye if not x["d"]["viewport"]], len(zhivye)))
    raz("Врач подписан без имени", ["%s: «%s»" % (imya(x["url"]), x["d"]["ves_tekst"][m.start():m.end() + 40].strip())
                                    for x in zhivye for m in [VRACH_BEZ_IMENI.search(x["d"]["ves_tekst"])] if m])
    raz("Похоже на цены или лицензию картинкой", ["%s: %s" % (imya(x["url"]), (alt or src)[:80]) for x in zhivye
                                                  for src, alt in x["d"]["kartinki"] if NE_KARTINKOY.search(src + " " + alt)])
    return rez


def _gruppy(pary):
    """Пары ключей -> группы связанных, большие первыми."""
    gde = {}
    for a, b in pary:
        ga, gb = gde.get(a, [a]), gde.get(b, [b])
        if ga is not gb:
            ga = ga + [k for k in gb if k not in ga]
        for k in ga:
            gde[k] = ga
    raznye = {id(g): g for g in gde.values()}
    return sorted(raznye.values(), key=lambda g: -len(g))


def _kuski(x):
    if "kuski" not in x:
        o = sl.osnovy(x["d"]["tekst"])
        x["kuski"] = {tuple(o[i:i + 4]) for i in range(len(o) - 3)}
    return x["kuski"]


def _title_h1(d):
    if not d["h1"]:
        return "H1 нет"
    if not d["title"]:
        return "title пустой"
    a, b = ({sl.semya(x) for x in sl.osnovy(t, chisla=False)} for t in (d["title"], d["h1"][0]))
    if a and b and not a & b:
        return "говорят о разном: «%s» и «%s»" % (d["title"][:60], d["h1"][0][:60])
    return "H1 несколько: %d" % len(d["h1"]) if len(d["h1"]) > 1 else ""


def _uslugi_stroki(s):
    """Услуги, о которых строка. В короткой строке прайса только первая: «имплант с коронкой» это цена импланта."""
    est = [o for o in (sl.semya(o) for o in sl.osnovy(s, chisla=False)) if o in USLUGI]
    return set(est[:1]) if len(s.split()) <= STROKA_PRAYSA else set(est)


def _uslugi_s_cenoy(x):
    """{услуга: [(число, строка)]}, от меньшей цены к большей. Цена без названия это цена услуги из H1."""
    rez, stroki = defaultdict(set), x["d"]["stroki"]
    iz_h1 = {sl.semya(o) for o in sl.osnovy(" ".join(x["d"]["h1"]), chisla=False)} & set(USLUGI)
    for i, s in enumerate(stroki):
        c = st.ceny(s)
        if not c:
            continue
        slova = _uslugi_stroki(s)
        if not slova and i:                      # в таблице название и цена стоят в соседних ячейках
            slova = _uslugi_stroki(stroki[i - 1])
            s = stroki[i - 1] + " " + s
        slova = slova or iz_h1
        if len(slova) == 1:                      # строка о двух услугах сразу: чья цена, не понять
            for t, _ in c:
                n = int(re.sub(r"\D", "", t)[:9] or 0)
                if n >= CENA_OT:
                    rez[next(iter(slova))].add((n, s))
    return {u: sorted(v) for u, v in rez.items()}


def ceny_faktov(tekst):
    """Лист фактов клиники -> {услуга: [(число, строка)]}. Название стоит в usluga, цена в cena, cena_ot или cena_do."""
    rez, nazvanie = defaultdict(set), ""
    for s in tekst.splitlines():
        m = re.match(r"\s*(?:-\s*)?(usluga|cena\w*)\s*:\s*(.+)", s)
        if m and m.group(1) == "usluga":
            nazvanie = m.group(2).strip(" \"'")
        elif m and nazvanie:
            n = re.search(r"\d[\d\s\u00a0]*", m.group(2))
            n = int(re.sub(r"\D", "", n.group(0))[:9]) if n else 0
            for u in _uslugi_stroki(nazvanie) if n >= CENA_OT else ():
                rez[u].add((n, "%s %s" % (nazvanie, m.group(2).split("#")[0].strip(" \"'"))))
    return {u: sorted(v) for u, v in rez.items()}


def _po_nazvaniyu(ceny):
    rez = defaultdict(set)
    for n, s in ceny:
        rez[frozenset(sl.semya(o) for o in sl.osnovy(s, chisla=False))].add(n)
    return rez


def _sporyat(a, b):
    """Две страницы об одной услуге: ни одной общей цены или названное одинаково стоит по-разному."""
    if not {n for n, _ in a} & {n for n, _ in b}:
        return True
    a, b = _po_nazvaniyu(a), _po_nazvaniyu(b)
    return any(len(k) > 1 and not a[k] & b[k] for k in a.keys() & b.keys())


def _ceny_vroz(zhivye, fakty):
    po = defaultdict(list)
    for otkuda, ceny in [(imya(x["url"]), _uslugi_s_cenoy(x)) for x in zhivye] + [("лист фактов", fakty)]:
        for u, v in ceny.items():
            po[u].append((v, otkuda))
    return ["%s: %s" % (USLUGI[u], "; ".join("%s «%s»" % (otkuda, c[0][1][:70]) for c, otkuda in sorted(v)[:5]))
            for u, v in po.items() if any(_sporyat(a, b) for i, (a, _) in enumerate(v) for b, _ in v[i + 1:])]


def _bez_formy(zhivye):
    rez = []
    for x in zhivye:
        m = ZAYAVKA.search(x["d"]["ves_tekst"])
        if m and not x["d"]["form"]:
            rez.append("%s: «%s»" % (imya(x["url"]), m.group(0)))
    return rez


def _bez_stranicy(zhivye, fakty):
    s_cenoy = defaultdict(list)
    for otkuda, ceny in [(imya(x["url"]), _uslugi_s_cenoy(x)) for x in zhivye] + [("лист фактов", fakty)]:
        for u, v in ceny.items():
            s_cenoy[u].append("%s «%s»" % (otkuda, v[0][1][:60]))
    est = set().union(*[_nazvany(x) for x in zhivye]) if zhivye else set()
    return ["%s: %s" % (USLUGI[u], v[0]) for u, v in s_cenoy.items() if u not in est]


def _raznoe(zhivye):
    rez = []
    for nazvanie, vid, vychistit in (("телефоны", TELEFON, lambda t: re.sub(r"\D", "", t)[-10:]),
                                     ("адреса", ULICA, lambda t: " ".join(re.findall(r"[а-я]{4,}|\d+", ULICA_SLOVO.sub(" ", t.lower())))),
                                     ("часы", CHASY, lambda t: " ".join(str(int(n)) for n in re.findall(r"\d+", t)))):
        po, vid_kak = defaultdict(set), {}
        for x in zhivye:
            for m in vid.finditer(x["d"]["ves_tekst"]):
                k = vychistit(m.group(0))
                vid_kak.setdefault(k, st.szhat(m.group(0)))
                po[k].add(imya(x["url"]))
        if len(po) > 1:
            rez.append("%s: %s" % (nazvanie, "; ".join("%s (%s)" % (vid_kak[k], _gde(v)) for k, v in
                                                       sorted(po.items(), key=lambda p: -len(p[1]))[:6])))
    return rez


def _gde(v):
    v = sorted(v)
    return ", ".join(v[:2]) + (" и ещё %d" % (len(v) - 2) if len(v) > 2 else "")


def _korotko(spisok, vsego):
    if not spisok:
        return []
    return ["на всех %d страницах" % vsego] if len(spisok) == vsego and vsego > 3 else spisok


def main(argv=None, otkryt=zg.otkryt, vyvod=print):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("sayt", help="главная страница клиники")
    p.add_argument("--spisok", help="страницы из Search Console, Вебмастера и админки: файл, адрес в начале строки")
    p.add_argument("--fakty", help="лист фактов клиники (seo/fakty-kliniki.yaml): сверить с ним цены страниц")
    p.add_argument("--predel", type=int, default=PREDEL, help="сколько адресов открыть (по умолчанию %d)" % PREDEL)
    p.add_argument("--pauza", type=float, default=0.3, help="пауза между страницами, секунд")
    p.add_argument("--strok", type=int, default=8, help="сколько строк печатать в разделе; в таблице все")
    p.add_argument("--vyhod", help="куда сложить таблицу TSV")
    a = p.parse_args(argv)
    spisok = []
    if a.spisok:
        spisok = [re.split(r"[\t,; ]", x.strip().strip('"'))[0].strip('"') for x in
                  Path(a.spisok).read_text(encoding="utf-8-sig").splitlines()]
        spisok = [x for x in spisok if x.startswith(("http", "/"))]
    fakty = ceny_faktov(Path(a.fakty).read_text(encoding="utf-8-sig")) if a.fakty else {}
    stranicy, karta, ne_doshli = oboyti(a.sayt, spisok, otkryt, a.predel, a.pauza)
    nashli, prob = proba_adresov(stranicy, fakty, otkryt, a.pauza) if fakty and not ne_doshli else ([], 0)
    stranicy += nashli
    zhivye = [x for x in stranicy if x["d"]]
    vyvod("Обход %s: открыто %d, из них страниц %d; в карте сайта %d, в списке %d" % (
        zg.sayt(stranicy[0]["url"]), len(stranicy), len(zhivye), len(karta), len(spisok)))
    if prob:
        vyvod("Услуги без страницы искал по адресам, похожим на соседние: открыл адресов %d, нашёл страниц %d%s" % (
            prob, len(nashli), ": " + ", ".join(imya(x["url"]) for x in nashli) if nashli else ""))
    put = nazhatiya(zhivye)
    skolko = defaultdict(int)
    for n in put.values():
        skolko[n] += 1
    vyvod("Нажатий от главной: %s%s" % ("; ".join("%d: страниц %d" % (n, skolko[n]) for n in sorted(skolko) if n) or "ссылок нет",
                                        " (предел обхода мал, часть путей не видна)" if ne_doshli else ""))
    chisto, vazhnoe, tablica = [], False, []
    for razdel, vazhno, stroki in nahodki(stranicy, karta, bool(spisok), fakty):
        tablica += [(razdel, s) for s in stroki]
        if not stroki:
            chisto.append(razdel[:1].lower() + razdel[1:])
            continue
        vazhnoe |= vazhno
        vyvod("%s (%d):" % (razdel, len(stroki)))
        for s in stroki[:a.strok]:
            vyvod("  - %s" % s)
        if len(stroki) > a.strok:
            vyvod("  и ещё %d%s" % (len(stroki) - a.strok, ", все в таблице" if a.vyhod else ": добавь --vyhod"))
    if chisto:
        vyvod("Не нашёл: %s." % "; ".join(chisto))
    if ne_doshli:
        vyvod("Не открыто из-за предела: %d адресов, добавь --predel." % ne_doshli)
    vyvod("Чего обход не видит: блок, скрытый стилями на телефоне; врача с чужой специальностью; второй сайт клиники"
          + ("." if spisok else "; страницу без ссылок и вне карты: дай --spisok из Search Console, Вебмастера и админки."))
    if a.vyhod:
        with open(a.vyhod, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, delimiter="\t", lineterminator="\n")
            w.writerow(("chto", "gde"))
            w.writerows(tablica)
        vyvod("Таблица: %s" % a.vyhod)
    return 3 if vazhnoe else 0


if __name__ == "__main__":
    sys.exit(main())
