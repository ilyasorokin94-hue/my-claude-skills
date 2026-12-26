#!/usr/bin/env python3
"""Проверка отчёта разбора: одна команда на Яндекс, Google и ответы нейросетей.

Сначала смотрит сам отчёт: цифры с источником и периодом, нет роста внутри шума
и обещаний. Потом сама запускает google/scripts/proverka_otcheta.py: дата, город,
сбои и обновления Google, ответы нейросетей, таблица работ, непроверенное.

Формальная проверка отчёта (shablony/otchet.md) перед выдачей, по каталогу
spravochnik/oshibki-modeli.md. Находка: «нарушение» (отчёт не уходит) или
«флаг» (проверить глазами), с номером строки, фрагментом и номером ошибки О-N.

Нарушения:
- нет строки «Период:» в шапке или периоды «против» разной длины (О-06, О-32);
- нет обязательных разделов: «Как поднять позиции», «Цель клиники»,
  «Что прочитано» (или «Статус данных»), «Проверки» со списком О-N,
  «Как улучшить скилл» (О-07, каталог «Как пользоваться»);
- «выросло», «упало», «сигнал» при сдвиге «A → B» кликов или показов
  внутри коридора шума 2√(A + B) или при |z| < 2 (О-06);
- прогноз в кликах одной цифрой, а не диапазоном (О-02);
- частота или спрос числом без источника (Вордстат, показы) (О-02);
- обещания: «гарантируем», «выведем в топ», трафик или заявки из Алисы
  в прогнозе, выручка и прибыль в прогнозе;
- рост приписан мифу или гипотезе базы: llms.txt, ИКС, Турбо, разметка,
  скорость (О-26);
- доля Алисы или раздел «0» там, где данные не сняты; раздел manifest.json
  не «ок», а в отчёте ни слова о неполных данных (О-07);
- пустой заголовок столбца таблицы (О-32).
Флаги: число кликов или показов не найдено в выгрузках (--dannye) (О-02),
процент без базы (О-32), сдвиг в таблице без оценки «шум или сигнал»,
раздел manifest.json не «ок» не назван по имени.

Код возврата 3, если нарушение нашла хотя бы одна из двух проверок.

Примеры:
  python lint_otcheta.py <база>/seo/razbory/2026-12-14/otchet.md
  python lint_otcheta.py otchet.md --dannye <база>/seo/dannye/2026-12 --manifest <база>/seo/dannye/2026-12/api-14/manifest.json
  python lint_otcheta.py <база>/seo/razbory/2026-12-14/korotko.md --korotko [--dannye <база>/seo/dannye/2026-12]
  python lint_otcheta.py <база>/seo/otchety/2026-12-28.md --klinike
"""
import argparse
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import zamer  # noqa: E402

NARUSHENIE, FLAG = "нарушение", "флаг"
CHISLO = r"(?:\d{1,3}(?:[  ]\d{3})+|\d+)(?:[.,]\d+)?"
PARA = re.compile(r"(?<![\d.,])(" + CHISLO + r")\s*(?:→|->|=>)\s*(" + CHISLO + r")(?![\d.,]*\d)")
PARA_S_DO = re.compile(r"\bс\s+(" + CHISLO + r")\s+до\s+(" + CHISLO + r")(?![\d.,]*\d)")
DIAPAZON = re.compile(r"\d\s*(?:–|-|\u2014|\.\.)\s*\+?\d")
RAZNICA = re.compile(r"(?:^|\s)(?:\+|−|-)\s?\d")
UTVERZHDENIE = re.compile(r"вырос|выросл|\bрост\b|растут|раст[её]т|упал|снизил|просел|падени|прирост|увеличил|уменьшил|"
                          r"\bсигнал\b", re.I)
SHUM = re.compile(r"шум|не\s+отличить|внутри\s+коридор|в\s+пределах\s+(?:коридор|разброс)|не\s+сигнал|\|z\|\s*<\s*2|"
                  r"не\s+измерим|рано\s+судить|мало\s+данных", re.I)
SCHETNYE = re.compile(r"клик|показ|визит|переход|заявк|сеанс|звонк", re.I)
NE_SCHETNYE = re.compile(r"позици|мест[оае]|ctr|доля|%|икс|страниц\w*\s+в\s+поиск", re.I)
Z_YAVNO = re.compile(r"\bz\s*=\s*(−|-)?\s*(\d+(?:[.,]\d+)?)", re.I)
PROGNOZ = re.compile(r"прогноз|ожида\w*|жд[её]м\s+\+|прирост\s+\+", re.I)
KLIKI_CHISLO = re.compile(r"(\+?\s*" + CHISLO + r")(\s*(?:–|-|\u2014)\s*\+?" + CHISLO + r")?\s*(?:клик|переход|заяв)", re.I)
CHASTOTA = re.compile(r"\b(частот\w*|спрос(?:а|у|ом|е)?\b)[^.|;]{0,30}?\d", re.I)  # «спросили 05.12» это не спрос
KONEC_FRAZY = re.compile(r"[.;!?](?:\s|$)")
ODNO_CHISLO = re.compile(r"^[+−-]?\s*\d[\d \u00a0]*(?:[.,]\d+)?$")
ISTOCHNIK_CHASTOTY = re.compile(r"вордстат|wordstat|показ|вебмастер|search\s+console|метрик", re.I)
OBESHCHANIYA = re.compile(r"(?<!не\s)(?<!не )\b(гарантир\w*|выведем\s+в\s+топ\w*|точно\s+(?:вырастет|поднимется|будет\s+в\s+топ)|"
                          r"обещаем\s+(?:рост|топ|позици\w*|клик\w*))", re.I)
ALISA_OBESHCHANIE = re.compile(r"(прогноз|ожида\w*|получим|принес\w*|даст|дадут|вырастет|прирост)", re.I)
ALISA_TRAFIK = re.compile(r"(трафик\w*|клик\w*|переход\w*|заявк\w*)[^.]{0,30}(из|от|через)\s+алис", re.I)
DENGI = re.compile(r"выручк\w*|прибыл\w*|окупаемост\w*|окупит\w*|\bROI\b", re.I)
MIFY = re.compile(r"llms\.txt|\bИКС\b|турбо|микроразметк\w*|разметк\w*|schema\.org|faqpage|скорост\w*\s+(?:сайта|загрузк)|"
                  r"pagespeed|lighthouse|w3c|уникальност\w*", re.I)
PRICHINA = re.compile(r"благодаря|за\s+сч[её]т|из-за|потому\s+что|\bдал[аи]?\b|принес\w*|принёс|привел\w*|привёл|"
                      r"сработал\w*|поднял\w*|помог\w*", re.I)
ROST = re.compile(r"вырос|выросл|\bрост\w*|подн\w*|прибав\w*|больше\s+клик", re.I)
ALISA_NOL = re.compile(r"алис", re.I)
NOL = re.compile(r"(?<![\d.,])0(?:[.,]0+)?\s*(?:%|п\.\s*п\.|раз|запрос)|доля\s+0\b|\b0\s+из\b", re.I)
NE_SNYATO = re.compile(r"не\s+снят|недостаточно\s+данных|нет\s+данных|не\s+загруж|нет\s+доступа", re.I)
NEPOLNO_SLOVA = re.compile(r"не\s+загруж|нет\s+доступа|пуст|неполн|ошибк|нет\s+файла|пропущен|не\s+снят|нет\s+данных", re.I)
PROCENT = re.compile(r"(?<![\d.,])(" + CHISLO + r")\s*%")
PERIOD = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?\s*(?:–|-|\u2014|\.\.)\s*(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?(?![\d])"
                    r"|(\d{4})-(\d{2})-(\d{2})\s*(?:–|\u2014|\.\.|\s-\s)\s*(\d{4})-(\d{2})-(\d{2})")
DNEY = re.compile(r"\((\d+)\s*(?:дн|дней|день)")
OBYAZATELNYE = (
    ("Как поднять позиции", r"как\s+поднять\s+позиции", "сразу после «Вывода»"),
    ("Цель клиники", r"цель\s+клиники", ""),
    ("Что прочитано", r"что\s+прочитано|статус\s+данных", "О-07"),
    ("Проверки", r"^проверки\b", "О-N по каталогу"),
    ("Как улучшить скилл", r"как\s+улучшить\s+скилл", "последним разделом"),
)
RAZDELY_KLINIKE = ("Коротко", "Цифры", "Что сделали", "Что это дало", "Что дальше", "Что нужно от вас", "Чего пока не знаем")
NACHALO = re.compile(r"когда\s+начали|точк\w*\s+отсч[её]та|в\s+начале\s+работы|начали\s+работу", re.I)
VNUTRENNEE = re.compile(r"\bскилл\w*|\bгейт\w*|\bлинтер\w*|\bпакет\w*\s+(?:правок|№)|\bТЗ\b|\bO-\d\d|\bО-\d\d", re.I)
SOSEDI = re.compile(r"конкурент\w*|соперник\w*|соседн\w+\s+клиник\w*|лидер\w*\s+выдач\w*", re.I)
TERMINY = re.compile(r"\bCTR\b|сниппет\w*|индексац\w*|каннибал\w*|кластер\w*|семантич\w*|canonical|редирект\w*|robots|органическ\w*|"
                     r"небренд\w*|\bLCP\b|\bИКС\b|ссылочн\w*|конверси\w*|средн\w+\s+позици\w*", re.I)
ZVONOK = re.compile(r"звон(?:ок|к|ил)", re.I)
NAZHATIE = re.compile(r"нажа|нажим|подменн|коллтрек|отслеживани\w*\s+звонк", re.I)
DLINA_KLINIKE = 3500
NEZAPOLNENO = re.compile(r"\[[^\]\n]+\](?!\()|\bДД\.ММ\b|\bГГГГ\b")   # скобки и даты бланка; ссылка [текст](адрес) не в счёт
# Короткий ответ руководителю: прогноз в кликах и внутренние номера остаются в журнале правок.
PROGNOZ_SLOVOM = re.compile(r"(?:прогноз|ожида|жд[её]м|принес[её]т|\bдаст\b|\bдадут\b)[^.,;!?\n]{0,60}?\d[\d \u00a0]*"
                            r"(?:(?:–|-|\u2014)\s*\d[\d \u00a0]*)?\s*(?:клик|переход|заяв)", re.I)
NOMER_VNUTRI = re.compile(r"\b(?:ПК|П|Р|О)-\d+\b|\bD\+\d+\b|\bz\s*=|(?:шаг\w*|дальше)\s+\d{1,2}\.\d\b", re.I)
STROK_KOROTKO = 7        # пять строк ответа, строка периода и ссылка
DLINA_KOROTKO = 1500     # длиннее человек не дочитывает: подробности лежат в отчёте
RASSHIRENIYA = (".tsv", ".csv", ".json", ".md", ".txt")
MAKS_FAYL = 20 * 1024 * 1024


def _n(uroven, pravilo, oshibka, i, fragment):
    return {"uroven": uroven, "pravilo": pravilo, "oshibka": oshibka, "stroka": i, "fragment": fragment.strip()[:160]}


def chislo(tekst):
    t = re.sub(r"[  ]", "", tekst.strip().lstrip("+")).replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def varianty(x):
    """Число -> строки, под которыми оно может стоять в выгрузке (округления)."""
    rez = {("%d" % x) if float(x).is_integer() else ("%g" % x)}
    for k in (0, 1, 2):
        rez.add(("%." + str(k) + "f") % x)
    return rez


def chisla_dannyh(puti):
    """Файлы и папки выгрузок -> множество чисел строкой (и с округлениями)."""
    rez, faylov = set(), 0
    for put in puti:
        put = Path(put)
        spisok = [put] if put.is_file() else sorted(p for p in put.rglob("*") if p.is_file()) if put.is_dir() else []
        for f in spisok:
            if f.suffix.lower() not in RASSHIRENIYA or f.stat().st_size > MAKS_FAYL:
                continue
            faylov += 1
            tekst = f.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(r"-?\d+(?:\.\d+)?", tekst):
                try:
                    x = float(m.group(0))
                except ValueError:
                    continue
                rez.add(("%d" % x) if x.is_integer() else m.group(0))
                if not x.is_integer():
                    for k in (0, 1, 2):
                        rez.add(("%." + str(k) + "f") % x)
    return rez, faylov


METRIKA = r"(?:клик\w*|показ\w*|визит\w*|переход\w*|заяв\w*)"
CHISLO_POSLE = re.compile(r"(?<![\d.,+−-])(" + CHISLO + r")\s*" + METRIKA, re.I)
CHISLO_PERED = re.compile(METRIKA + r"[^\d\n|.;]{0,15}?(?<![\d.,+−-])(" + CHISLO + r")(?:\s*(?:→|->)\s*(" + CHISLO + r"))?(?![\d.,]*\d)", re.I)


def chisla_metrik(s):
    """Числа кликов, показов, визитов и заявок в строке: «300 кликов», «клики 300 → 450»."""
    rez = [m.group(1) for m in CHISLO_POSLE.finditer(s)]
    for m in CHISLO_PERED.finditer(s):
        rez += [g for g in m.groups() if g]
    return list(dict.fromkeys(rez))


def odna_cifra(yacheyka):
    """Ячейка прогноза -> True, если в ней одно число без диапазона («+15», «+1 к D+56», «20 кликов (грубо)»)."""
    t = re.sub(r"\([^)]*\)", " ", yacheyka)
    t = re.sub(r"\bк\s+D\+\d+|\bD\+\d+|клик\w*|в\s+месяц|за\s+месяц|/\s*мес\w*", " ", t, flags=re.I)
    return bool(ODNO_CHISLO.match(t.strip()))


def vnutri_shuma(a, b):
    """Пара «до → после» счётной цифры -> итог zamer.shum, если это не сигнал, иначе None."""
    if a is None or b is None or a < 0 or b < 0:
        return None
    r = zamer.shum(a, b)
    return r if r["kod"] in ("shum", "ne_izmerimo") else None


def data_otcheta(put, tekst):
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", Path(put).parent.name) or re.search(r"(\d{4})-(\d{2})-(\d{2})", tekst[:300])
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    return date.today()


def periody(stroka, segodnya):
    """Строка -> список (начало, конец) периодов «ДД.ММ–ДД.ММ» или «ГГГГ-ММ-ДД..ГГГГ-ММ-ДД»."""
    rez = []
    for m in PERIOD.finditer(stroka):
        try:
            if m.group(7):
                s = date(int(m.group(7)), int(m.group(8)), int(m.group(9)))
                po = date(int(m.group(10)), int(m.group(11)), int(m.group(12)))
            else:
                d1, m1, d2, m2 = int(m.group(1)), int(m.group(2)), int(m.group(4)), int(m.group(5))
                g2 = m.group(6) or m.group(3)
                g2 = int(g2) if g2 else (segodnya.year if (m2, d2) <= (segodnya.month, segodnya.day) else segodnya.year - 1)
                g2 = g2 + 2000 if g2 < 100 else g2
                g1 = m.group(3)
                g1 = (int(g1) + 2000 if int(g1) < 100 else int(g1)) if g1 else (g2 if (m1, d1) <= (m2, d2) else g2 - 1)
                s, po = date(g1, m1, d1), date(g2, m2, d2)
        except ValueError:
            continue
        if po >= s:
            rez.append((s, po))
    return rez


def tablicy(stroki):
    """Таблицы markdown -> список (номер строки заголовка, заголовки, [(номер, ячейки)])."""
    rez, i = [], 0
    while i < len(stroki):
        s = stroki[i]
        if s.strip().startswith("|") and i + 1 < len(stroki) and re.match(r"^\s*\|?\s*:?-{3,}", stroki[i + 1]):
            zag = [c.strip() for c in s.strip().strip("|").split("|")]
            ryady, j = [], i + 2
            while j < len(stroki) and stroki[j].strip().startswith("|"):
                ryady.append((j + 1, [c.strip() for c in stroki[j].strip().strip("|").split("|")]))
                j += 1
            rez.append((i + 1, zag, ryady))
            i = j
            continue
        i += 1
    return rez


NET_V_VYGRUZKAH = "не найдено в выгрузках"


def proverit(tekst, put="otchet.md", dannye=None, manifest=None, struktura=True):
    """Текст отчёта -> список находок. dannye: множество чисел из выгрузок или None."""
    nah = []
    stroki = tekst.splitlines()
    segodnya = data_otcheta(put, tekst)
    v_kode = False
    zagolovki = []
    for i, s in enumerate(stroki, start=1):
        if s.strip().startswith("```"):
            v_kode = not v_kode
        elif not v_kode and s.startswith("## "):
            zagolovki.append((i, s[3:].strip()))

    if struktura:
        shapka = "\n".join(stroki[:8])
        if not re.search(r"^Период:", shapka, re.M):
            nah.append(_n(NARUSHENIE, "нет строки «Период:» в шапке: у цифр отчёта нет периода", "О-32", 1, stroki[0] if stroki else ""))
        if not re.search(r"[Цц]ифры:|Источник", shapka):
            nah.append(_n(FLAG, "в шапке не сказано, откуда цифры («Цифры: сбор из облака от … / API / Chrome»)", "О-02", 1,
                          stroki[0] if stroki else ""))
        for imya, shablon, primechanie in OBYAZATELNYE:
            nayden = [(i, z) for i, z in zagolovki if re.search(shablon, z, re.I)]
            if not nayden:
                nah.append(_n(NARUSHENIE, "нет раздела «%s»%s" % (imya, " (%s)" % primechanie if primechanie else ""),
                              "О-07" if "прочитано" in imya else "", 1, ""))
                continue
            pervye = [i for i, z in zagolovki if not re.match(r"вывод\b", z, re.I)][:1]
            if imya == "Как поднять позиции" and [nayden[0][0]] != pervye:
                nah.append(_n(FLAG, "«Как поднять позиции» не сразу после «Вывода»", "", nayden[0][0], nayden[0][1]))
            if imya == "Как улучшить скилл" and zagolovki and nayden[-1][0] != zagolovki[-1][0]:
                nah.append(_n(FLAG, "«Как улучшить скилл» не последним разделом", "", nayden[0][0], nayden[0][1]))
            if imya == "Проверки":
                n0 = nayden[0][0]
                konec = next((i for i, _ in zagolovki if i > n0), len(stroki) + 1)
                telo = "\n".join(stroki[n0:konec - 1])
                if not re.search(r"О-\d{2}", telo):
                    nah.append(_n(NARUSHENIE, "блок «Проверки» без номеров О-N: пройденные, неприменимые и сработавшие по каталогу",
                                  "О-22", n0, telo[:100] or "пусто"))

    v_kode = False
    for i, s in enumerate(stroki, start=1):
        if s.strip().startswith("```"):
            v_kode = not v_kode
            continue
        if v_kode or not s.strip():
            continue
        nizh = s.lower().replace("ё", "е")

        # Периоды «против» одной длины.
        if re.search(r"против|vs\.?|сравнен", nizh) or s.startswith("Период:"):
            pp = periody(s, segodnya)
            if len(pp) >= 2:
                d1, d2 = (pp[0][1] - pp[0][0]).days + 1, (pp[1][1] - pp[1][0]).days + 1
                if d1 != d2:
                    nah.append(_n(NARUSHENIE, "периоды разной длины: %d и %d дней" % (d1, d2), "О-06", i, s))
            m_d = DNEY.search(s)
            if pp and m_d and int(m_d.group(1)) != (pp[0][1] - pp[0][0]).days + 1:
                nah.append(_n(NARUSHENIE, "в скобках %s дней, а период %d дней" % (m_d.group(1), (pp[0][1] - pp[0][0]).days + 1),
                              "О-06", i, s))

        # «Выросло» внутри шума.
        if UTVERZHDENIE.search(s) and not SHUM.search(s):
            for m in list(PARA.finditer(s)) + list(PARA_S_DO.finditer(s)):
                okrug = s[max(0, m.start() - 40):m.end() + 30]
                if not SCHETNYE.search(okrug) or NE_SCHETNYE.search(s[max(0, m.start() - 25):m.end() + 3]):
                    continue
                r = vnutri_shuma(chislo(m.group(1)), chislo(m.group(2)))
                if r:
                    nah.append(_n(NARUSHENIE, "сдвиг %s → %s: %s; писать «%s»" % (m.group(1), m.group(2), r["prichina"], r["vyvod"]),
                                  "О-06", i, s))
            for m in Z_YAVNO.finditer(s):
                z = chislo(m.group(2))
                if z is not None and z < zamer.Z_POROG:
                    nah.append(_n(NARUSHENIE, "рост или «сигнал» при |z| = %s < 2" % m.group(2), "О-06", i, s))

        # Прогноз диапазоном.
        if not s.strip().startswith("|"):
            for m_p in PROGNOZ.finditer(s):
                konec = KONEC_FRAZY.search(s, m_p.end())
                fraza = s[m_p.end():konec.start() if konec else len(s)]
                for m in KLIKI_CHISLO.finditer(fraza):
                    if not m.group(2) and not DIAPAZON.search(fraza[max(0, m.start() - 3):m.end()]):
                        nah.append(_n(NARUSHENIE, "прогноз одной цифрой «%s»: писать диапазоном «X–Y кликов» с силой оценки"
                                      % m.group(0).strip(), "О-02", i, s))

        # Частота без источника.
        m = CHASTOTA.search(s)
        if m and not ISTOCHNIK_CHASTOTY.search(s) and not s.strip().startswith("|"):
            nah.append(_n(NARUSHENIE, "частота или спрос числом без источника (Вордстат, показы Вебмастера)", "О-02", i, s))

        # Обещания и деньги.
        for m in OBESHCHANIYA.finditer(s):
            nah.append(_n(NARUSHENIE, "обещание «%s»: позиции и клики не обещаем, только прогноз диапазоном с силой" % m.group(0),
                          "", i, s))
        if ALISA_TRAFIK.search(s) and ALISA_OBESHCHANIE.search(s):
            nah.append(_n(NARUSHENIE, "трафик или заявки из Алисы в прогнозе: переходы из Алисы не измеряются, не обещаем",
                          "О-25", i, s))
        if DENGI.search(s) and (PROGNOZ.search(s) or re.search(r"вырастет|увелич|принес|даст|дадут", s, re.I)):
            nah.append(_n(NARUSHENIE, "выручка или прибыль в прогнозе: деньги не прогнозируем (решает руководитель)", "", i, s))

        # Рост приписан мифу.
        m_mif = MIFY.search(s)
        if m_mif and ROST.search(s) and PRICHINA.search(s) and not re.search(r"\bмиф|не\s+влия|не\s+причин|гипотез", nizh):
            nah.append(_n(NARUSHENIE, "рост приписан «%s»: в базе это миф или гипотеза (M-01 ИКС, M-06 llms.txt, M-07 Турбо, "
                          "M-14 разметка, Z-04 скорость); причину роста даёт только замер против контрольных" % m_mif.group(0),
                          "О-26", i, s))

        # Ноль вместо «не снято».
        if ALISA_NOL.search(s) and NOL.search(s) and not NE_SNYATO.search(s):
            nah.append(_n(NARUSHENIE, "ноль в данных Алисы: «Пока недостаточно данных» и пропуск снятия пишутся «не снято», а не 0",
                          "О-07", i, s))

        # Процент без базы.
        if UTVERZHDENIE.search(s) and PROCENT.search(s) and not PARA.search(s) and not PARA_S_DO.search(s):
            bez_procentov = PROCENT.sub("", s)
            bez_procentov = re.sub(r"\d{1,2}\.\d{1,2}(?:\.\d{2,4})?|\d{4}-\d{2}-\d{2}|[ОПКHMQZVIT]+-\d+|D\+\d+", "", bez_procentov)
            if not re.search(r"\d", bez_procentov):
                nah.append(_n(FLAG, "процент без базы: рядом нужны абсолютные цифры «было → стало»", "О-32", i, s))

        # Числа против выгрузок.
        if dannye is not None and not s.startswith("Период:") and not PROGNOZ.search(s):
            for chto in chisla_metrik(s):
                x = chislo(chto)
                if x is None or x < 10:
                    continue
                if not (varianty(x) & dannye):
                    nah.append(_n(FLAG, "«%s» %s: откуда цифра (сумма, расчёт, память)?" % (chto.strip(), NET_V_VYGRUZKAH),
                                  "О-02", i, s))

    # Таблицы.
    for n, zag, ryady in tablicy(stroki):
        if any(not z for z in zag):
            nah.append(_n(NARUSHENIE, "столбец таблицы без заголовка", "О-32", n, stroki[n - 1]))
        nizh_zag = [z.lower() for z in zag]
        k_progn = [k for k, z in enumerate(nizh_zag) if "прогноз" in z]
        k_shum = [k for k, z in enumerate(nizh_zag) if "шум" in z]
        k_izm = [k for k, z in enumerate(nizh_zag) if "изменени" in z]
        for nr, yach in ryady:
            for k in k_progn:
                if k < len(yach) and odna_cifra(yach[k]):
                    nah.append(_n(NARUSHENIE, "прогноз в таблице одной цифрой «%s»: нужен диапазон" % yach[k], "О-02", nr, stroki[nr - 1]))
            for k in k_shum:
                est_sdvig = any(k2 < len(yach) and re.search(r"\d", yach[k2]) for k2 in k_izm)
                if k < len(yach) and est_sdvig and not yach[k].strip():
                    nah.append(_n(FLAG, "сдвиг без оценки «шум или сигнал»", "О-06", nr, stroki[nr - 1]))
                if k < len(yach) and re.search(r"\bсигнал\b", yach[k], re.I) and not re.search(r"не\s+сигнал", yach[k], re.I):
                    for m in PARA.finditer(stroki[nr - 1]):
                        r = vnutri_shuma(chislo(m.group(1)), chislo(m.group(2)))
                        if r:
                            nah.append(_n(NARUSHENIE, "«сигнал» при %s → %s: %s" % (m.group(1), m.group(2), r["prichina"]),
                                          "О-06", nr, stroki[nr - 1]))

    # Manifest: неполные разделы названы в отчёте.
    if manifest:
        ne_ok = [r for r in manifest.get("razdely", []) if r.get("status") != "ok"]
        if ne_ok and not NEPOLNO_SLOVA.search(tekst):
            nah.append(_n(NARUSHENIE, "в manifest.json разделы не «ок» (%s), а в отчёте ни слова о неполных данных"
                          % ", ".join("%s: %s" % (r.get("razdel"), r.get("status_tekst") or r.get("status")) for r in ne_ok[:5]),
                          "О-07", 1, ""))
        else:
            for r in ne_ok:
                if r.get("razdel") and r["razdel"].lower() not in tekst.lower() and \
                        not (r.get("istochnik") and r["istochnik"].split(":")[0].strip().lower() in tekst.lower()):
                    nah.append(_n(FLAG, "раздел «%s» (%s) не назван в «Что прочитано» или «Не проверено»"
                                  % (r["razdel"], r.get("status_tekst") or r.get("status")), "О-07", 1, ""))
    return nah


def proverit_klinike(tekst):
    """Отчёт клинике: одна страница обычными словами, рост виден против начала работы."""
    nah = [n for n in proverit(tekst, struktura=False) if n["uroven"] == NARUSHENIE]
    stroki = tekst.splitlines()
    zagolovki = [re.sub(r"^#+\s*", "", s).strip().lower() for s in stroki if s.startswith("#")]
    for r in RAZDELY_KLINIKE:
        if not any(z.startswith(r.lower()) for z in zagolovki):
            nah.append(_n(NARUSHENIE, "нет раздела «%s»: сказать нечего, значит, одна честная строка" % r, "О-07", 1, ""))
    period = next((s for s in stroki if s.lower().startswith("период:")), "")
    if len(PERIOD.findall(period)) < 2:
        nah.append(_n(NARUSHENIE, "нет строки «Период: … против …» с датами", "О-06", 1, period))
    tablica = [s for s in stroki if s.startswith("|")]
    if tablica and not NACHALO.search(tablica[0]):
        nah.append(_n(NARUSHENIE, "в таблице нет столбца «Когда начали»: рост виден только против начала работы", "О-32",
                      stroki.index(tablica[0]) + 1, tablica[0]))
    if not tablica:
        nah.append(_n(NARUSHENIE, "нет таблицы цифр", "О-32", 1, ""))
    for i, s in enumerate(stroki, 1):
        if NEZAPOLNENO.search(s):
            nah.append(_n(NARUSHENIE, "строка бланка не заполнена: «%s»" % NEZAPOLNENO.search(s).group(0)[:60], "О-06", i, s))
        if VNUTRENNEE.search(s):
            nah.append(_n(NARUSHENIE, "внутреннее слово «%s»: клиника его не знает" % VNUTRENNEE.search(s).group(0), "О-32", i, s))
        if s.startswith("|") and ZVONOK.search(s) and re.search(r"Метрик", s) and not NAZHATIE.search(s):
            nah.append(_n(NARUSHENIE, "Метрика видит нажатие на номер, а не звонок: так и назвать; звонки и записи "
                                      "называет клиника", "О-32", i, s))
        if SOSEDI.search(s):
            nah.append(_n(NARUSHENIE, "оценка соседей: она остаётся в разборе", "О-32", i, s))
        if PROGNOZ.search(s) and re.search(r"\d", s) and KLIKI_CHISLO.search(s):
            nah.append(_n(NARUSHENIE, "прогноз в цифрах клинике не пишем", "О-02", i, s))
        t = TERMINY.search(s)
        if t and "(" not in s[t.end():t.end() + 3]:
            nah.append(_n(FLAG, "термин «%s»: заменить обычными словами или объяснить в скобках" % t.group(0), "О-32", i, s))
    dlina = len(re.sub(r"[|\-\s]+", " ", tekst))
    if dlina > DLINA_KLINIKE:
        nah.append(_n(FLAG, "длиннее одной страницы: %d знаков при пределе %d" % (dlina, DLINA_KLINIKE), "О-32", 1, ""))
    return nah


def proverit_korotko(tekst):
    """Ответ руководителю: пять строк простыми словами, без прогноза в кликах, внутренних номеров и голых терминов."""
    nah = [n for n in proverit(tekst, struktura=False) if n["uroven"] == NARUSHENIE]
    stroki = tekst.splitlines()
    for i, s in enumerate(stroki, 1):
        if PROGNOZ_SLOVOM.search(s):
            nah.append(_n(NARUSHENIE, "прогноз в цифрах руководителю не пишем: он живёт в журнале правок", "О-02", i, s))
        for t in TERMINY.finditer(s):
            if "то есть" not in s[t.end():t.end() + 12] and "(" not in s[t.end():t.end() + 3]:
                nah.append(_n(FLAG, "термин «%s»: заменить обычными словами или сразу объяснить" % t.group(0), "О-32", i, s))
        for m in NOMER_VNUTRI.finditer(s):
            nah.append(_n(FLAG, "внутренний номер «%s»: назвать правку словами и адресом" % m.group(0), "О-32", i, s))
    polnyh = [s for s in stroki if s.strip()]
    if len(polnyh) > STROK_KOROTKO:
        nah.append(_n(FLAG, "строк %d, а в ответе до пяти и строка периода" % len(polnyh), "О-32", 1, ""))
    dlina = len(re.sub(r"\]\([^)\s]*\)", "]", " ".join(polnyh)))   # адреса ссылок человек не читает
    if dlina > DLINA_KOROTKO:
        nah.append(_n(FLAG, "длина %d знаков при пределе %d: оставить главное, остальное в отчёт" % (dlina, DLINA_KOROTKO), "О-32", 1, ""))
    return nah


def sverit_s_vygruzkami(tekst, puti):
    """--dannye у короткого ответа и отчёта клинике -> флаги о переходах, показах и заявках, которых в выгрузках нет."""
    dannye, faylov = chisla_dannyh(puti)
    if not faylov:
        return [_n(FLAG, "по этому пути выгрузок нет: числа не сверены", "О-02", 1, " ".join(str(p) for p in puti))]
    return [n for n in proverit(tekst, dannye=dannye, struktura=False) if NET_V_VYGRUZKAH in n["pravilo"]]


def pechat_nahodok(nah):
    for n in sorted(nah, key=lambda x: (x["uroven"] != NARUSHENIE, x["stroka"])):
        print("  [%s] стр. %d%s: %s" % (n["uroven"], n["stroka"], " (%s)" % n["oshibka"] if n["oshibka"] else "", n["pravilo"]))
        if n["fragment"]:
            print("      %s" % n["fragment"])


def vtoraya_proverka(put, dannye=None, korotko=False):
    """Проверка части про Google и ответы нейросетей. Отдельным процессом: у папок свои модули lib."""
    skript = Path(__file__).resolve().parent.parent / "google" / "scripts" / "proverka_otcheta.py"
    if not skript.exists():
        return 0, "Проверка части Google не запускалась: нет %s." % skript
    komanda = [sys.executable, str(skript), str(put)] + (["--korotko"] if korotko else [])
    if dannye and not korotko:
        komanda += ["--dannye"] + [str(d) for d in dannye]
    r = subprocess.run(komanda, capture_output=True, text=True, encoding="utf-8")
    return r.returncode, (r.stdout + r.stderr).strip()


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Линтер отчёта разбора: источник и период цифр, шум, обещания.")
    ap.add_argument("otchet", help="seo/razbory/ГГГГ-ММ-ДД/otchet.md")
    ap.add_argument("--dannye", nargs="+", help="папки или файлы выгрузок для сверки чисел "
                    "(по умолчанию seo/dannye/ГГГГ-ММ месяца отчёта и прошлого, seo/zamery и папка разбора; "
                    "с --korotko и --klinike сверяем, только если ключ указан)")
    ap.add_argument("--bez-sverki", action="store_true", help="не сверять числа с выгрузками")
    ap.add_argument("--manifest", nargs="+", help="manifest.json выгрузок (по умолчанию все в seo/dannye/ГГГГ-ММ месяца отчёта)")
    ap.add_argument("--bez-struktury", action="store_true", help="не проверять разделы (для записки и других текстов)")
    ap.add_argument("--korotko", action="store_true", help="короткий ответ руководителю: без шапки, разделов и таблиц")
    ap.add_argument("--klinike", action="store_true", help="отчёт клинике: seo/otchety/ГГГГ-ММ-ДД.md по бланку otchet-klinike.md")
    ap.add_argument("--json", action="store_true", help="только первая проверка, в JSON")
    a = ap.parse_args(argv)
    put = Path(a.otchet)
    tekst = put.read_text(encoding="utf-8")
    if a.korotko:
        nah = proverit_korotko(tekst) + (sverit_s_vygruzkami(tekst, a.dannye) if a.dannye else [])
        narusheniy = sum(1 for n in nah if n["uroven"] == NARUSHENIE)
        print("Ответ руководителю %s: нарушений %d, флагов %d." % (put, narusheniy, len(nah) - narusheniy))
        pechat_nahodok(nah)
        kod, vyvod = vtoraya_proverka(put, korotko=True)
        print("\n" + vyvod)
        return 3 if narusheniy or kod else 0
    if a.klinike:
        nah = proverit_klinike(tekst) + (sverit_s_vygruzkami(tekst, a.dannye) if a.dannye else [])
        narusheniy = sum(1 for n in nah if n["uroven"] == NARUSHENIE)
        print("Отчёт клинике %s: нарушений %d, флагов %d." % (put, narusheniy, len(nah) - narusheniy))
        pechat_nahodok(nah)
        kod, vyvod = vtoraya_proverka(put, korotko=True)
        print("\n" + vyvod)
        return 3 if narusheniy or kod else 0
    segodnya = data_otcheta(put, tekst)
    seo = put.resolve().parent.parent.parent
    mesyacy = [segodnya.strftime("%Y-%m"), date(segodnya.year - (segodnya.month == 1), (segodnya.month - 2) % 12 + 1, 1).strftime("%Y-%m")]

    dannye, faylov, puti = None, 0, []
    if not a.bez_sverki:
        puti = a.dannye or [p for p in [seo / "dannye" / m for m in mesyacy] + [seo / "zamery"] if p.exists()]
        if not a.dannye and put.resolve().parent.name[:4].isdigit():
            puti += [p for p in put.resolve().parent.iterdir() if p.is_file() and p.resolve() != put.resolve()]
        if puti:
            dannye, faylov = chisla_dannyh(puti)
    manifest = None
    m_puti = a.manifest or sorted(str(p) for p in (seo / "dannye" / mesyacy[0]).rglob("manifest.json")) \
        if (a.manifest or (seo / "dannye" / mesyacy[0]).exists()) else []
    if m_puti:
        manifest = {"razdely": []}
        for mp in m_puti:
            try:
                manifest["razdely"] += json.loads(Path(mp).read_text(encoding="utf-8")).get("razdely", [])
            except (OSError, ValueError):
                pass
    nah = proverit(tekst, put, dannye, manifest, struktura=not a.bez_struktury)
    if dannye is None and not a.bez_sverki:
        nah.append(_n(FLAG, "выгрузок не найдено: числа не сверены (--dannye)", "О-02", 1, ""))
    narusheniy = sum(1 for n in nah if n["uroven"] == NARUSHENIE)
    if a.json:
        print(json.dumps({"otchet": str(put), "nahodki": nah, "narusheniy": narusheniy, "faylov_dannyh": faylov,
                          "manifestov": len(m_puti)}, ensure_ascii=False, indent=1))
    else:
        print("Линтер %s: нарушений %d, флагов %d (числа сверены с %d файлами выгрузок, manifest: %d)."
              % (put, narusheniy, len(nah) - narusheniy, faylov, len(m_puti)))
        pechat_nahodok(nah)
        if narusheniy:
            print("Отчёт не уходит: поправить нарушения (spravochnik/oshibki-modeli.md).")
        if not a.bez_struktury:
            kod, vyvod = vtoraya_proverka(put, puti)
            print("\n" + vyvod)
            return 3 if narusheniy or kod else 0
    return 3 if narusheniy else 0


if __name__ == "__main__":
    sys.exit(main())
