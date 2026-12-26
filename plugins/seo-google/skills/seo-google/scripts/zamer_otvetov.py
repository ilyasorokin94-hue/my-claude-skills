#!/usr/bin/env python3
"""Как часто нейросети называют клинику и ссылаются на её сайт: честный счёт.

Сам ответы не собирает. Человек или агент задаёт вопросы в обычном окне и
вносит ответ в таблицу, скрипт готовит эту таблицу и считает по ней.

  plan    из списка вопросов делает пустую таблицу снимка и проверяет сам список
  schet   считает один снимок: где назвали, где дали ссылку, кого взяли вместо нас,
          и печатает готовую строку для таблицы отчёта
  sravni  сравнивает два снимка по одним и тем же вопросам

Правила счёта:
- вопросы с названием клиники считаются отдельно и в главную цифру не входят;
- нет ответа нейросети в выдаче: вопрос уходит из знаменателя, а не в «нас нет»;
- пустая клетка значит «не проверено», а не «нет»;
- рядом с каждой долей число вопросов и коридор, меньше 10 вопросов: без процентов;
- тридцать разных вопросов по одной пробе точнее, чем десять по три; три пробы
  нужны только для вывода об одном отдельном вопросе;
- главная доля берётся среди ответов, где нейросеть вообще назвала хоть одну клинику;
- внешних сайтов в ответе стало меньше у всех: поменялась система, а не страница;
- название ищется в тексте ответа, найденные фразы печатаются: бывают тёзки;
- окно и API, разные города и устройства вместе не складываются.

Список вопросов, TSV: вопрос, группа, страница клиники, которая должна отвечать.
Группы: цена, услуга, услуга и место, вопрос, симптом, выбор клиники, имя.
Столбцы снимка: дата, система, способ, город, устройство, группа, вопрос, проба,
ответ (есть / нет / ошибка), текст или файл с текстом, источники через пробел
(ссылок в ответе нет: написать «нет»). Необязательные столбцы: модель, искала
(да / нет: ходила ли в сеть), клиники (кого назвала, через запятую, или «нет»),
как названа (посоветовали / просто назвали / с оговоркой).

Примеры:
  python zamer_otvetov.py plan voprosy.tsv --sistemy "Google обзор,ChatGPT,Алиса" --gorod Казань --vyhod 2026-12-23.tsv
  python zamer_otvetov.py schet 2026-12-23.tsv --nazvanie "Белая Лилия" --domen lilia.example --sosed dentx.example
  python zamer_otvetov.py sravni 2026-12-23.tsv 2027-02-03.tsv --nazvanie "Белая Лилия" --domen lilia.example

Код возврата: 0 посчитано, 2 считать нечего или файл с ошибкой, 3 дороже потолка.
"""
import argparse
import csv
import re
import sys
from collections import Counter, defaultdict, namedtuple
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import slova as sl  # noqa: E402
from lib import stranica as st  # noqa: E402
from lib import zagruzka as zg  # noqa: E402
from lib.statistika import sluchayno, wilson  # noqa: E402
from lib.tipy import tip_stranicy  # noqa: E402

POLYA = ("дата", "система", "модель", "способ", "город", "устройство", "группа", "вопрос", "проба", "ответ", "искала",
         "клиники", "как названа", "текст", "файл", "источники", "примечание")
GRUPPY = ("цена", "услуга", "услуга и место", "вопрос", "симптом", "выбор клиники")
IMYA = "имя"
PROB = 1                    # запусков на вопрос: доля точнее от новых вопросов, а не от повторов
PROB_OB_ODNOM = 3           # столько нужно, чтобы судить об одном отдельном вопросе
MALO_VOPROSOV = 10          # меньше: только «3 из 8», без процентов
NUZHNO_VOPROSOV, LUCHSHE_VOPROSOV = 20, 30
VNESHNIH_SDVIG = 0.25       # внешних сайтов в ответах стало на четверть меньше или больше: это уже перемена у системы
MALO_PEREMEN = 6            # меньше перемен в одну сторону случайность не исключают
RANO_DNEY, PRAVKI_DNEY = 7, 28
TELEFON = re.compile(r"(?:\+7|\b8)[\s(-]*\d{3}[\s)-]*\d{3}[\s-]?\d{2}[\s-]?\d{2}")
# Конец фразы, но не сокращение: «20–40 тыс. руб.»
FRAZ = 25  # столько фраз о клинике печатаем: сначала те, где есть что сверить
FRAZA = re.compile(r"(?<=[.!?…])(?<!тыс\.)(?<!млн\.)(?<!руб\.)(?<!\bг\.)(?<!\bул\.)(?<!\bд\.)(?<!\s[А-ЯЁA-Z]\.)\s+|\n+")
SSYLKA = re.compile(r"\[([^\]]*)\]\((https?://[^\s)]+)\)|(https?://[^\s<>()\"'»]+)")
IMYA_SAYTA = re.compile(r"(?:www\.)?[\w-]+(?:\.[\w-]+)+/?$")
NE_ZNAET = re.compile(r"не (?:удалось )?на(?:ш[её]л|шла|йти|йден)|нет (?:данных|информации|сведений)|не могу подтвердить", re.I)

SVOI_PLOSHCHADKI = {"google", "googleusercontent", "yandex"}
SVOI_KOROTKIE = {"ya.ru", "g.co", "goo.gl", "share.google"}

Proba = namedtuple("Proba", "data razrez gruppa vopros nomer otvet tekst istochniki iz_teksta model iskala kliniki kak")
Razrez = namedtuple("Razrez", "sistema sposob gorod ustroystvo")


# ---------- чтение ----------

def _tablica(put):
    with open(put, encoding="utf-8-sig", newline="") as f:
        stroki = [r for r in csv.reader(f, delimiter="\t") if any(x.strip() for x in r)]
    stroki = [r for r in stroki if not r[0].lstrip().startswith("#")]
    if not stroki:
        raise ValueError("%s: таблица пустая" % put)
    shapka = [x.strip().lower() for x in stroki[0]]
    return shapka, [dict(zip(shapka, [x.strip() for x in r] + [""] * len(shapka))) for r in stroki[1:]]


def klyuch(vopros):
    return re.sub(r"[\s?!.«»\"]+", " ", vopros.lower().replace("ё", "е")).strip()


def razdelit(tekst):
    """Ответ -> (текст без адресов, ссылки из него). Подпись «klinika.ru» под фразой это источник, а не рассказ."""
    adresa = [(m.group(2) or m.group(3)).rstrip(".,;") for m in SSYLKA.finditer(tekst)]
    chisto = SSYLKA.sub(lambda m: " " if not m.group(1) or IMYA_SAYTA.match(m.group(1).strip()) else m.group(1), tekst)
    return chisto.strip(), adresa


def prochitat_snimok(put):
    """Снимок -> (пробы, замечания). Пустой «ответ» при заполненном тексте или источниках значит «есть»."""
    shapka, stroki = _tablica(put)
    net = [p for p in ("система", "вопрос", "ответ") if p not in shapka]
    if net:
        raise ValueError("%s: нет столбцов %s" % (put, ", ".join(net)))
    proby, zam, pusto, iz_teksta = [], [], 0, 0
    for r in stroki:
        tekst = r.get("текст", "")
        if r.get("файл"):
            f = Path(r["файл"])
            try:
                tekst = (f if f.is_absolute() else Path(put).parent / f).read_text(encoding="utf-8-sig")
            except OSError as e:
                zam.append("файл с ответом не открылся: %s (%s)" % (r["файл"], e.strerror or e))
        otvet = r["ответ"].lower() or ("есть" if tekst or r.get("источники") else "")
        if otvet not in ("есть", "нет", "ошибка"):
            pusto += 1
            continue
        ist = r.get("источники", "")
        tekst, adresa = razdelit(tekst)
        svoi_ssylki = bool(adresa and not ist)
        if svoi_ssylki:
            ist, iz_teksta = " ".join(adresa), iz_teksta + 1
        ist = None if not ist else [] if ist.lower() == "нет" else [x for x in re.split(r"[\s,;]+", ist) if "." in x]
        razrez = Razrez(r["система"], r.get("способ") or "окно", r.get("город", ""), r.get("устройство", ""))
        kto = r.get("клиники", "")
        kto = None if not kto else [] if kto.lower() == "нет" else [x.strip() for x in re.split(r"[,;]", kto) if x.strip()]
        proby.append(Proba(r.get("дата", ""), razrez, r.get("группа", "").lower() or "без группы", r["вопрос"],
                           r.get("проба", ""), otvet, tekst or None, ist, svoi_ssylki, r.get("модель", ""),
                           r.get("искала", "").lower(), kto, r.get("как названа", "").lower()))
    if pusto:
        zam.append("не заполнено строк: %d, в счёт не вошли" % pusto)
    if iz_teksta:
        zam.append("столбец «источники» пустой, взяты ссылки из текста ответа: строк %d" % iz_teksta)
    return proby, zam


# ---------- клиника в ответе ----------

def shablon_imeni(nazvaniya):
    """Названия через запятую -> поиск целым словом, регистр, ё и кавычки не важны."""
    chasti = [re.sub(r"[«»\"“”]", "", n).strip().lower().replace("ё", "е") for n in nazvaniya]
    chasti = [r"[\s-]+".join(map(re.escape, re.split(r"[\s-]+", n))) for n in chasti if n]
    return re.compile(r"(?<!\w)(?:%s)(?!\w)" % "|".join(chasti)) if chasti else None


def _gladko(tekst):
    return re.sub(r"[«»\"“”*_`]", "", tekst.lower().replace("ё", "е"))


def domen(adres):
    return zg.hozyain(adres if "//" in adres else "https://" + adres)


def nash(adres, nashi):
    h = domen(adres)
    return any(h == d or h.endswith("." + d) for d in nashi)


def nazvana(proba, imya):
    """True, False или None, если нет ни текста ответа, ни списка названных клиник."""
    if imya is None or proba.tekst is None and proba.kliniki is None:
        return None
    return bool(imya.search(_gladko("%s\n%s" % (proba.tekst or "", "\n".join(proba.kliniki or [])))))


def sredi_nazvannyh(proba, imya):
    """Названа ли наша там, где нейросеть вообще назвала хоть одну клинику; иначе None."""
    return nazvana(proba, imya) if proba.kliniki else None


def svoya_ploshchadka(adres):
    """Карты, поиск и справка самой системы: это не внешний сайт."""
    h = domen(adres)
    return h in SVOI_KOROTKIE or h.endswith(".goo.gl") or bool(SVOI_PLOSHCHADKI & set(h.split(".")[:-1]))


def vneshnie(proba):
    """Сколько разных внешних сайтов в ответе; None, если источники не записаны."""
    if proba.otvet != "есть" or proba.istochniki is None:
        return None
    return len({domen(a) for a in proba.istochniki if not svoya_ploshchadka(a)})


def srednee(proby):
    chisla = [v for v in map(vneshnie, proby) if v is not None]
    return (sum(chisla) / len(chisla), len(chisla)) if chisla else (None, 0)


def procitirovana(proba, nashi):
    return None if proba.istochniki is None or not nashi else any(nash(a, nashi) for a in proba.istochniki)


def po_voprosam(proby, chto):
    """{вопрос: (проб с ответом да, проверенных проб)}; вопросы без проверенных проб не входят."""
    rez = defaultdict(lambda: [0, 0])
    for p in proby:
        v = chto(p) if p.otvet == "есть" else None
        if v is not None:
            rez[klyuch(p.vopros)][0] += v
            rez[klyuch(p.vopros)][1] += 1
    return {k: tuple(v) for k, v in rez.items()}


def dolya(k, n):
    """«3 из 24 вопросов, 13 % (от 4 до 31 %)» или без процентов, если вопросов мало."""
    if not n:
        return "не проверено"
    if n < MALO_VOPROSOV:
        return "%d из %d вопросов" % (k, n)
    niz, verh = wilson(k, n)
    return "%d из %d вопросов, %.0f %% (коридор %.0f…%.0f %%)" % (k, n, 100 * k / n, 100 * niz, 100 * verh)


def hot_raz(tab):
    return sum(1 for k, _ in tab.values() if k), len(tab)


# ---------- план ----------

def plan(voprosy, sistemy, gorod, ustroystvo, prob, data, imya):
    """(строки снимка, замечания к списку)."""
    pusto = [r["вопрос"] for r in voprosy if re.search(r"[{\[][^}\]]*[}\]]", r.get("вопрос", ""))]
    if pusto:
        raise ValueError("в вопросах остались места для подстановки, впиши город, район и название: %s" % "; ".join(pusto[:3]))
    zam, vidno, gotovo = [], {}, []
    for r in voprosy:
        v, g = r.get("вопрос", ""), r.get("группа", "").lower().replace("+", " и ").replace("  ", " ")
        if not v:
            continue
        if klyuch(v) in vidno:
            zam.append("повтор вопроса, второй раз не берём: %s" % v)
            continue
        vidno[klyuch(v)] = 1
        if imya is not None and imya.search(_gladko(v)) and g != IMYA:
            zam.append("в вопросе есть название клиники, группа изменена на «имя»: %s" % v)
            g = IMYA
        if g not in GRUPPY + (IMYA,):
            zam.append("неизвестная группа «%s»: %s" % (g or "пусто", v))
        gotovo.append((g, v))
    bez = [x for x in gotovo if x[0] != IMYA]
    if len(bez) < NUZHNO_VOPROSOV:
        zam.append("вопросов без названия %d, нужно %d–%d: на меньшем числе коридор широкий" % (
            len(bez), NUZHNO_VOPROSOV, LUCHSHE_VOPROSOV))
    if prob > 1 and len(bez) < LUCHSHE_VOPROSOV:
        zam.append("проб на вопрос %d при %d вопросах: сначала доведи список до %d, новые вопросы уточняют долю лучше повторов" % (
            prob, len(bez), LUCHSHE_VOPROSOV))
    if len(gotovo) - len(bez) < 3:
        zam.append("вопросов с названием клиники %d, добавь до пяти: что нейросеть знает о клинике" % (len(gotovo) - len(bez)))
    net = [g for g in GRUPPY if g not in {x[0] for x in gotovo}]
    if net:
        zam.append("нет групп: %s" % ", ".join(net))
    pohozhie = []
    for i, (_, a) in enumerate(bez):
        sa = {sl.semya(o) for o in sl.osnovy(a)}
        for _, b in bez[i + 1:]:
            sb = {sl.semya(o) for o in sl.osnovy(b)}
            if sa and sa == sb:
                pohozhie.append("«%s» и «%s»" % (a, b))
    if pohozhie:
        zam.append("вопросы об одном и том же: %s" % "; ".join(pohozhie[:5]))
    stroki = [{"дата": data, "система": s, "способ": "окно", "город": gorod, "устройство": ustroystvo, "группа": g,
               "вопрос": v, "проба": n + 1} for s in sistemy for g, v in gotovo for n in range(prob)]
    return stroki, zam


def zapisat(put, polya, stroki):
    with open(put, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, polya, delimiter="\t", lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(stroki)


# ---------- один снимок ----------

def schet(proby, imya, nashi, sosedi, vyvod):
    """Отчёт по снимку; возвращает строки для таблицы."""
    svod = []
    for razrez in sorted({p.razrez for p in proby}):
        svoi = [p for p in proby if p.razrez == razrez]
        bez, po_imeni = [p for p in svoi if p.gruppa != IMYA], [p for p in svoi if p.gruppa == IMYA]
        vyvod("\n%s" % _imya_razreza(razrez))
        vseh = {klyuch(p.vopros) for p in bez if p.otvet != "ошибка"}
        s_otvetom = {klyuch(p.vopros) for p in bez if p.otvet == "есть"}
        oshibok = sum(p.otvet == "ошибка" for p in svoi)
        naz = po_voprosam(bez, lambda p: nazvana(p, imya))
        cit = po_voprosam(bez, lambda p: procitirovana(p, nashi))
        prob = Counter(klyuch(p.vopros) for p in bez if p.otvet == "есть")
        vyvod("  Вопросов без названия клиники: %d, ответ нейросети есть в %d%s." % (
            len(vseh), len(s_otvetom), ", сбоев %d" % oshibok if oshibok else ""))
        svod += _glavnaya(bez, razrez, imya, vyvod)
        for chto, tab in (("Сайт клиники в источниках", cit), ("Клиника названа в ответе", naz)):
            k, n = hot_raz(tab)
            vyvod("  %s хотя бы раз: %s; проб %d из %d." % (
                chto, dolya(k, n), sum(a for a, _ in tab.values()), sum(b for _, b in tab.values())))
            ne_provereno = len(s_otvetom) - n
            if ne_provereno:
                vyvod("    не проверено вопросов: %d (пустая клетка, а не «нет»)" % ne_provereno)
            svod.append({"разрез": _imya_razreza(razrez), "что": chto, "группа": "без названия", "да": k,
                         "вопросов": n})
        if prob and len(prob) < NUZHNO_VOPROSOV:
            vyvod("  Вопросов с ответом %d: добавь разные вопросы до %d, это точнее повторов." % (len(prob), LUCHSHE_VOPROSOV))
        if prob and min(prob.values()) < PROB_OB_ODNOM:
            vyvod("  Проб на вопрос от %d: общая доля годится, об одном отдельном вопросе судить рано, нужно %d в разные дни." % (
                min(prob.values()), PROB_OB_ODNOM))
        _pro_otvety(svoi, bez, vyvod)
        for g in sorted({p.gruppa for p in bez}):
            k, n = hot_raz(po_voprosam([p for p in bez if p.gruppa == g], lambda p: procitirovana(p, nashi)))
            if n:
                vyvod("    %s: сайт в источниках %d из %d" % (g, k, n))
                svod.append({"разрез": _imya_razreza(razrez), "что": "Сайт клиники в источниках", "группа": g,
                             "да": k, "вопросов": n})
        for s in sosedi:
            k, n = hot_raz(po_voprosam(bez, lambda p: procitirovana(p, [domen(s)])))
            vyvod("  Сосед %s в источниках: %s." % (domen(s), dolya(k, n)))
        if po_imeni:
            k, n = hot_raz(po_voprosam(po_imeni, lambda p: nazvana(p, imya)))
            k2, n2 = hot_raz(po_voprosam(po_imeni, lambda p: procitirovana(p, nashi)))
            vyvod("  Вопросы с названием клиники, отдельно: узнали %s, сайт в источниках %s." % (dolya(k, n), dolya(k2, n2)))
    _kogo_berut(proby, nashi, vyvod)
    _frazy(proby, imya, vyvod)
    _dlya_otcheta(proby, imya, nashi, vyvod)
    return svod


def _imya_razreza(razrez):
    return " · ".join(x for x in razrez if x)


def _glavnaya(bez, razrez, imya, vyvod):
    """Главная доля: наша клиника среди ответов, где вообще назвали хоть одну."""
    zapisano = po_voprosam(bez, lambda p: None if p.kliniki is None else bool(p.kliniki))
    if not zapisano:
        vyvod("  Каких клиник назвали, не записано (столбец «клиники»): главную долю посчитать не из чего.")
        return []
    zovut, vsego = hot_raz(zapisano)
    vyvod("  Клиники вообще названы: %s." % dolya(zovut, vsego))
    sporno = sum(1 for p in bez if p.otvet == "есть" and p.kliniki == [] and nazvana(p, imya))
    if sporno:
        vyvod("    проверь строк %d: в столбце «клиники» стоит «нет», а название нашей в тексте есть" % sporno)
    k, n = hot_raz(po_voprosam(bez, lambda p: sredi_nazvannyh(p, imya)))
    if not n:
        return []
    vyvod("  Главная доля, наша среди них: %s." % dolya(k, n))
    kogo, kak_pishut = defaultdict(set), {}
    for p in bez:
        for x in p.kliniki or [] if p.otvet == "есть" else []:
            if imya is None or not imya.search(_gladko(x)):
                kogo[_gladko(x).strip()].add(klyuch(p.vopros))
                kak_pishut.setdefault(_gladko(x).strip(), x.strip("«»\"“” "))
    if kogo:
        pervye = sorted(kogo.items(), key=lambda x: (-len(x[1]), x[0]))[:10]
        vyvod("    кого зовут вместо нас, в скольких вопросах: " + ", ".join(
            "%s %d" % (kak_pishut[x], len(v)) for x, v in pervye))
    return [{"разрез": _imya_razreza(razrez), "что": "Названа среди названных клиник", "группа": "без названия", "да": k,
             "вопросов": n}]


def _pro_otvety(svoi, bez, vyvod):
    """Чем был сам ответ: модель, ходила ли в сеть, сколько внешних сайтов, как назвали нашу."""
    modeli = sorted({p.model for p in svoi if p.model})
    if len(modeli) > 1:
        vyvod("  Разные модели в одном снимке: %s. Считать лучше по одной." % ", ".join(modeli))
    bez_seti = sum(1 for p in bez if p.otvet == "есть" and p.iskala == "нет")
    if bez_seti:
        vyvod("  Ответов без поиска в сети: %d. Это память модели, страница сайта туда попасть не могла." % bez_seti)
    skolko, prob = srednee(bez)
    if prob:
        vyvod("  Внешних сайтов в ответе в среднем: %s (проб %d)." % (_ch(skolko), prob))
    kak = Counter(p.kak for p in svoi if p.kak)
    if kak:
        vyvod("  Как назвали нашу, по пробам: %s." % ", ".join("%s %d" % x for x in kak.most_common()))


def _ch(x):
    return ("%.1f" % x).replace(".", ",")


def sostoyanie(naz, cit):
    """(проб с «да», проверено) по имени и по источникам -> одно из четырёх слов таблицы отчёта."""
    if naz is None or not naz[0] and cit is None:
        return "не проверено"
    if naz[0]:
        return "названа"
    return "только в источниках" if cit[0] else "нет"


def _dlya_otcheta(proby, imya, nashi, vyvod):
    """Готовые строки таблицы «Ответы нейросетей» для отчёта: чтобы цифры не переписывали руками."""
    if imya is None or not nashi:
        return
    vyvod("\nВ отчёт, вопросы без названия клиники:")
    vyvod("| Система | Ответов | Названа | Только в источниках | Нет | Кого берут вместо нас |")
    vyvod("|---|---|---|---|---|---|")
    ne_provereno = 0
    for razrez in sorted({p.razrez for p in proby}):
        bez = [p for p in proby if p.razrez == razrez and p.gruppa != IMYA and p.otvet == "есть"]
        naz = po_voprosam(bez, lambda p: nazvana(p, imya))
        cit = po_voprosam(bez, lambda p: procitirovana(p, nashi))
        itog = Counter(sostoyanie(naz.get(k), cit.get(k)) for k in {klyuch(p.vopros) for p in bez})
        kogo = defaultdict(set)
        for p in bez:
            for a in p.istochniki or []:
                if not nash(a, nashi) and not svoya_ploshchadka(a):
                    kogo[domen(a)].add(klyuch(p.vopros))
        pervye = sorted(kogo.items(), key=lambda x: (-len(x[1]), x[0]))[:3]
        vyvod("| %s | %d | %d | %d | %d | %s |" % (
            _imya_razreza(razrez), sum(itog.values()), itog["названа"], itog["только в источниках"], itog["нет"],
            ", ".join("%s %d" % (d, len(v)) for d, v in pervye) or "нет данных"))
        ne_provereno += itog["не проверено"]
    if ne_provereno:
        vyvod("Не проверено до конца вопросов: %d (нет текста или источников), в три столбца они не вошли." % ne_provereno)


def _kogo_berut(proby, nashi, vyvod):
    """Наши страницы и чужие сайты в источниках, по каждой системе отдельно."""
    for razrez in sorted({p.razrez for p in proby}):
        chuzhie, nashi_str, tipy, sebe = defaultdict(set), defaultdict(set), Counter(), set()
        for p in proby:
            if p.razrez != razrez or p.gruppa == IMYA or p.otvet != "есть":
                continue
            for a in set(p.istochniki or []):
                url = a if "//" in a else "https://" + a
                if nash(a, nashi):
                    nashi_str[url.split("#")[0]].add(klyuch(p.vopros))
                elif svoya_ploshchadka(a):
                    sebe.add(klyuch(p.vopros))
                else:
                    chuzhie[domen(a)].add(klyuch(p.vopros))
                    tipy[tip_stranicy(url)] += 1
        if not nashi_str and not chuzhie and not sebe:
            continue
        vyvod("\nОткуда берут ответ: %s (в скольких вопросах)" % _imya_razreza(razrez))
        for u, v in sorted(nashi_str.items(), key=lambda p: (-len(p[1]), p[0]))[:7]:
            vyvod("  наша %s: %d" % (u, len(v)))
        if chuzhie:
            pervye = sorted(chuzhie.items(), key=lambda p: (-len(p[1]), p[0]))[:10]
            vyvod("  чужие: " + ", ".join("%s %d" % (d, len(v)) for d, v in pervye))
            vyvod("  типы чужих страниц: " + ", ".join("%s %d" % t for t in tipy.most_common()))
        if sebe:
            vyvod("  на площадки самой системы, карты и поиск: %d" % len(sebe))


def _frazy(proby, imya, vyvod):
    """Фразы с названием: тёзка, пустое упоминание, цена и телефон для сверки с фактами клиники."""
    nashlos = []
    for p in proby:
        if p.otvet != "есть" or p.tekst is None or not nazvana(p, imya):
            continue
        # Спросили о самой клинике: весь ответ о ней, и цена с часами работы стоят в соседних фразах.
        o_nas = bool(imya.search(_gladko(p.vopros)))
        for f in FRAZA.split(p.tekst):
            if f.strip() and (o_nas or imya.search(_gladko(f))):
                fakty = [x for x, _ in st.ceny(f)] + TELEFON.findall(f)
                pometka = " [ничего не знает]" if NE_ZNAET.search(f) else " [сверь: %s]" % ", ".join(fakty) if fakty else ""
                nashlos.append("%s, «%s»: %s%s" % (p.razrez.sistema, p.vopros, st.szhat(f)[:260], pometka))
    nashlos = sorted(dict.fromkeys(nashlos), key=lambda x: "[сверь" not in x)
    if nashlos:
        vyvod("\nЧто именно сказано о клинике (прочитай: бывают тёзки, старые цены и телефоны)")
        for f in nashlos[:FRAZ]:
            vyvod("  " + f)
        if len(nashlos) > FRAZ:
            vyvod("  и ещё фраз: %d, смотри сам снимок" % (len(nashlos) - FRAZ))


# ---------- два снимка ----------

def _uravnyat(a, b):
    """Одинаковое число проб на вопрос с обеих сторон: больше проб, больше шансов попасться.

    Ссылки из столбца «источники» и ссылки, найденные в тексте, разной полноты: такая пара источников не сравнивается."""
    def gruppy(proby):
        r = defaultdict(list)
        for p in proby:
            if p.otvet == "есть":
                r[klyuch(p.vopros)].append(p)
        return r
    ga, gb = gruppy(a), gruppy(b)
    ra, rb, srezano, raznye = [], [], 0, 0
    for k in ga.keys() & gb.keys():
        n = min(len(ga[k]), len(gb[k]))
        srezano += len(ga[k]) + len(gb[k]) - 2 * n
        x, y = ga[k][:n], gb[k][:n]
        if len({p.iz_teksta for p in x + y if p.istochniki}) > 1:
            raznye += 1
            x, y = ([p._replace(istochniki=None) for p in t] for t in (x, y))
        ra += x
        rb += y
    return ra, rb, srezano, raznye, len(ga.keys() - gb.keys()), len(gb.keys() - ga.keys())


def peremeny(do, posle, chto):
    """(появилось, пропало, общих вопросов) по вопросам, проверенным с обеих сторон."""
    a, b = po_voprosam(do, chto), po_voprosam(posle, chto)
    obshchie = a.keys() & b.keys()
    est = lambda t, k: t[k][0] > 0  # noqa: E731
    return (sum(not est(a, k) and est(b, k) for k in obshchie), sum(est(a, k) and not est(b, k) for k in obshchie),
            len(obshchie))


def sud(poyavilos, propalo):
    p = sluchayno(poyavilos, propalo)
    if not poyavilos + propalo:
        return "без перемен"
    if p < 0.05:
        return "больше случайного разброса (случайно так бывает в %.0f %% случаев)" % max(1, 100 * p)
    return "может быть случайностью (так бывает в %.0f %% случаев)" % (100 * p)


def sravni(do, posle, imya, nashi, vyvod):
    dni = _dney(do, posle)
    if dni is None:
        vyvod("Дат нет, срок между снимками не проверен.")
    elif dni < RANO_DNEY:
        vyvod("Между снимками %d дн.: рано, ответы меняются сами каждые два дня." % dni)
    elif dni < PRAVKI_DNEY:
        vyvod("Между снимками %d дн.: для правок на сайте рано, обычно ждут 4–6 недель." % dni)
    else:
        vyvod("Между снимками %d дн." % dni)
    obshchie = sorted({p.razrez for p in do} & {p.razrez for p in posle})
    for r in sorted({p.razrez for p in do} ^ {p.razrez for p in posle}):
        vyvod("Только в одном снимке, не сравнивается: %s" % " · ".join(x for x in r if x))
    for razrez in obshchie:
        a = [p for p in do if p.razrez == razrez and p.gruppa != IMYA]
        b = [p for p in posle if p.razrez == razrez and p.gruppa != IMYA]
        ra, rb, srezano, raznye, bylo, stalo = _uravnyat(a, b)
        vyvod("\n%s: общих вопросов с ответом %d" % (_imya_razreza(razrez), len({klyuch(p.vopros) for p in ra})))
        novye = {klyuch(p.vopros) for p in b} ^ {klyuch(p.vopros) for p in a}
        if novye:
            vyvod("  Список вопросов менялся: различий %d, они не вошли." % len(novye))
        if bylo or stalo:
            vyvod("  Ответ или вопрос только с одной стороны: было %d, стало %d." % (bylo, stalo))
        if srezano:
            vyvod("  Число проб уравнено, лишних убрано %d." % srezano)
        if raznye:
            vyvod("  Источники записаны по-разному (столбец и ссылки из текста), не сравниваю: вопросов %d." % raznye)
        for chto, f in (("Сайт в источниках", lambda p: procitirovana(p, nashi)),
                        ("Клиника названа", lambda p: nazvana(p, imya)),
                        ("Названа среди названных клиник", lambda p: sredi_nazvannyh(p, imya))):
            plus, minus, n = peremeny(ra, rb, f)
            if not n and chto.startswith("Названа"):
                continue
            if not n:
                vyvod("  %s: не проверено" % chto)
                continue
            vyvod("  %s: появились в %d вопросах, пропали в %d из %d. Вывод: %s." % (chto, plus, minus, n, sud(plus, minus)))
            if 0 < max(plus, minus) < MALO_PEREMEN:
                vyvod("    меньше %d перемен в одну сторону ничего не доказывают" % MALO_PEREMEN)
        _fon(ra, rb, nashi, vyvod)
        _sistema(ra, rb, vyvod)
    vyvod("\nПеред выводом о правках: gsc.py events (обновления Google в этом окне) и такие же страницы, которые не трогали.")
    return bool(obshchie)


def _fon(ra, rb, nashi, vyvod):
    """Как за то же время изменились соседи: если все вместе, причина в самой системе."""
    vazhnye = Counter()
    for p in ra + rb:
        for d in {domen(x) for x in p.istochniki or [] if not nash(x, nashi)}:
            vazhnye[d] += 1
    stroki, provereno = [], 0
    for d, _ in vazhnye.most_common(5):
        plus, minus, n = peremeny(ra, rb, lambda p: procitirovana(p, [d]))
        provereno += n
        if plus or minus:
            stroki.append("%s +%d −%d" % (d, plus, minus))
    if provereno:
        vyvod("  Соседи за то же время: %s." % (", ".join(stroki) or "без перемен"))


def _sistema(ra, rb, vyvod):
    """Перемена у самой системы: другая модель или другое число внешних сайтов во всех ответах."""
    byla, stala = (sorted({p.model for p in t if p.model}) for t in (ra, rb))
    if byla and stala and byla != stala:
        vyvod("  Модель сменилась: было %s, стало %s. Перемена может быть от неё, а не от правок." % (
            ", ".join(byla), ", ".join(stala)))
    (a, na), (b, nb) = srednee(ra), srednee(rb)
    if not na or not nb:
        return
    if b < a * (1 - VNESHNIH_SDVIG):
        vyvod_ = "убавилось у всех: поменялась система, страницу из-за этого не чиним"
    elif b > a * (1 + VNESHNIH_SDVIG):
        vyvod_ = "прибавилось у всех: рост может быть от этого, а не от правок"
    else:
        vyvod_ = "почти столько же: если доля упала, разбираем страницу и соседей"
    vyvod("  Внешних сайтов в ответе: было %s, стало %s, %s." % (_ch(a), _ch(b), vyvod_))


def _dney(do, posle):
    def daty(proby):
        r = []
        for p in proby:
            try:
                r.append(date.fromisoformat(p.data))
            except ValueError:
                pass
        return r
    a, b = daty(do), daty(posle)
    return (min(b) - max(a)).days if a and b else None


# ---------- запуск ----------

def _imena(args):
    imya = shablon_imeni(re.split(r"[,|]", args.nazvanie or ""))
    return imya, [domen(d.strip()) for d in (args.domen or "").split(",") if d.strip()]


def main(argv=None, vyvod=print, segodnya=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    kom = ap.add_subparsers(dest="komanda", required=True)
    a = kom.add_parser("plan", help="пустая таблица снимка из списка вопросов")
    a.add_argument("voprosy")
    a.add_argument("--sistemy", required=True, help="через запятую: Google обзор, Google режим ИИ, ChatGPT, Алиса")
    a.add_argument("--gorod", required=True)
    a.add_argument("--ustroystvo", default="компьютер")
    a.add_argument("--proby", type=int, default=PROB)
    a.add_argument("--data", help="дата снимка, иначе сегодня")
    a.add_argument("--cena", type=float, default=0, help="цена одной пробы в рублях, если сервис платный")
    a.add_argument("--potolok", type=float, help="сколько рублей разрешено потратить")
    a.add_argument("--nazvanie", default="")
    a.add_argument("--vyhod", required=True)
    for imya_kom, skolko in (("schet", 1), ("sravni", 2)):
        a = kom.add_parser(imya_kom)
        a.add_argument("snimki", nargs=skolko)
        a.add_argument("--nazvanie", default="", help="название и его варианты через запятую или |")
        a.add_argument("--domen", default="", help="сайт клиники, несколько через запятую")
        if skolko == 1:
            a.add_argument("--sosed", action="append", default=[], help="сайт соседа для сравнения, можно несколько раз")
            a.add_argument("--vyhod", help="куда положить сводную таблицу")
    args = ap.parse_args(argv)
    imya, nashi = (shablon_imeni(re.split(r"[,|]", args.nazvanie)), []) if args.komanda == "plan" else _imena(args)
    try:
        if args.komanda == "plan":
            _, voprosy = _tablica(args.voprosy)
            stroki, zam = plan(voprosy, [s.strip() for s in args.sistemy.split(",") if s.strip()], args.gorod,
                               args.ustroystvo, args.proby, args.data or str(segodnya or date.today()), imya)
            cena = args.cena * len(stroki)
            if not stroki:
                vyvod("Вопросов нет: проверь столбец «вопрос».")
                return 2
            for z in zam:
                vyvod("Проверь: " + z)
            if args.cena and args.potolok is None:
                vyvod("Проб %d, это %.0f ₽. Назови потолок ключом --potolok, без него таблицу не делаю." % (len(stroki), cena))
                return 3
            if args.potolok is not None and cena > args.potolok:
                vyvod("Проб %d, это %.0f ₽, дороже потолка %.0f ₽: сократи системы или вопросы." % (len(stroki), cena, args.potolok))
                return 3
            if Path(args.vyhod).exists():
                vyvod("Файл уже есть, не перезаписываю: %s" % args.vyhod)
                return 2
            zapisat(args.vyhod, POLYA, stroki)
            vyvod("Таблица: %s, проб %d%s. Каждая проба в новом разговоре, слова вопроса не менять." % (
                args.vyhod, len(stroki), ", это %.0f ₽" % cena if cena else ""))
            return 0
        if imya is None and not nashi:
            vyvod("Назови клинику: --nazvanie, --domen или оба.")
            return 2
        snimki = []
        for put in args.snimki:
            proby, zam = prochitat_snimok(put)
            for z in zam:
                vyvod("%s: %s" % (Path(put).name, z))
            if not proby:
                vyvod("%s: считать нечего, ни одной заполненной пробы." % Path(put).name)
                return 2
            snimki.append(proby)
    except (ValueError, OSError) as e:
        vyvod("Не прочитано: %s" % e)
        return 2
    if args.komanda == "sravni":
        return 0 if sravni(snimki[0], snimki[1], imya, nashi, vyvod) else 2
    svod = schet(snimki[0], imya, nashi, args.sosed, vyvod)
    if args.vyhod:
        zapisat(args.vyhod, ("разрез", "что", "группа", "да", "вопросов"), svod)
        vyvod("\nТаблица: %s" % args.vyhod)
    return 0


if __name__ == "__main__":
    sys.exit(main())
