#!/usr/bin/env python3
"""Проверка текста перед ТЗ и на сайте: закон, числа, плейсхолдеры, мета (минимум).

Минимум сборки 2.0 (шаг 2); словари «медицина» и «врачебная тайна», сверка
цен с прайсом по услугам и --stary-prays придут на шаге 6.

Что ловит:
- закон: стоп-слова ФЗ «О рекламе», ст. 5 и 24 («лучший», «№ 1», «самый
  эффективный», «гарантия», «100 %», «без боли», «бесплатно», «вылечим»,
  «случаи излечения», «безопасно», «без противопоказаний», «уникальная
  методика», благодарности пациентов). Слово, подтверждённое файлом фактов
  клиники (например, бесплатная консультация есть в реестре), идёт как
  «можно с подтверждением»;
- числа: каждое число с единицей (₽, %, лет, мин, дней…) или после «от»,
  «до», «стаж» должно быть в файле фактов клиники (--fakty, например
  seo/fakty-kliniki.yaml). Нет в фактах: заменить на «[уточнить]» или
  внести в реестр с источником. Файла фактов нет: флаг «не сверено».
  Комментарии листа фактов и вопросы клинике без ответа фактами не считаются.
  Общее медицинское число берём из раздела medicina, если у записи есть ссылка
  на документ (рекомендации, инструкция): без неё число ниоткуда;
- плейсхолдеры: [цена], {город}, XXX, TODO, «N ₽», «???». «[уточнить: что
  именно]» в черновике норма, до пяти мест на страницу: больше значит анкета, а
  не текст. В ТЗ и на сайте любое такое место значит «не готово»;
- у файла статьи по бланку проверяем только саму статью, без задания и галочек;
- суммы цен («итого», «в сумме», «под ключ за»): флаг, складывать цены
  можно, только если клиника так продаёт;
- слова, от которых клиника отказалась: поле chego_ne_govorim листа фактов, с
  окончаниями («пожизненная гарантия» ловит и «пожизненную гарантию»); тот же
  список можно дать файлом (--stop-list, слово или фраза в строке);
- повторы: в тексте от 200 слов одно слово с его формами занимает больше 7 %
  (так у трёх из 79 страниц клиник, на которых снимали порог) или город
  стоит чаще, чем раз в сто слов (у четырёх из 79). Это флаг «перечитать»,
  а не нарушение: нормы частоты у поисковиков нет;
- латинские буквы внутри русского слова («cтoматология»): глаз их не видит,
  а поиск такое слово не узнаёт. Бренды латиницей не трогает;
- --meta: title до 70 знаков, description до 160, без эмодзи и
  плейсхолдеров, маркеры группы (--marker), без рейтинга, числа отзывов и
  акций со сроком.

Режимы (--rezhim): tz (по умолчанию) нарушение закона, плейсхолдер, число
не из фактов и «[уточнить]» блокируют ТЗ; sayt даёт «флаг юристу» и флаги;
chernovik как tz, но «[уточнить]» норма. В ТЗ проверяется только то, что
пойдёт на сайт: блоки «Должно стать:» (если их нет, весь файл).

Код возврата 3, если есть «блок».

Примеры:
  python proverka_teksta.py razbory/2026-12-14/tz.md --fakty seo/fakty-kliniki.yaml
  python proverka_teksta.py chernovik.md --rezhim chernovik --fakty seo/fakty-kliniki.yaml
  python proverka_teksta.py --meta --title "Имплантация зубов в Городе от 30 000 ₽" --marker имплантац --marker город
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

BLOK, FLAG_YURISTU, FLAG, MOZHNO = "блок", "флаг юристу", "флаг", "можно с подтверждением"
TITLE_MAX, DESCRIPTION_MAX = 70, 160
# Пороги повторов сняты 26.12.2026 с 79 страниц стоматологий (данные PR-CY, CC BY 4.0, https://pr-cy.ru/news/p/10760-ai-citations-alice-google-research). Это не норма поисковика.
POVTOR_SLOV, POVTOR_DOLYA, GOROD_DOLYA, GOROD_RAZ = 200, 0.07, 0.01, 4

# «Система № 1» в прайсе, «кабинет № 1», «поликлиника № 1»: это номер, а не первое место в городе.
PROSTO_NOMER = "".join(r"(?<!%s\s)" % s for s in (
    r"систем\w", "кабинет", r"кабинет\w", "корпус", r"корпус\w", r"поликлиник\w", r"больниц\w", "филиал", r"филиал\w",
    "этап", r"этап\w", "шаг", r"приложени\w", r"таблиц\w", "пункт", r"пункт\w", "вариант", "вопрос", r"школ\w"))
# (метка, регулярное выражение, статья, основа для подтверждения фактами или None)
ZAKON = (
    ("«лучший»", r"\bлучш(?:ий|ая|ее|ие|его|ей|их|им|ими|ую)\b", "ст. 5", None),
    ("«№ 1», «первый»", PROSTO_NOMER + r"№\s*1\b|\bномер\s+(?:один|1)\b|\bпервы[йея]\s+в\s+(?:город|регион|росси|област)", "ст. 5", None),
    ("превосходная степень", r"\bсам(?:ый|ая|ое|ые|ого|ой|ых)\s+(?:эффективн|безопасн|над[её]жн|современн|лучш|"
                             r"качественн|опытн|известн|низк|доступн|выгодн)", "ст. 5", None),
    ("«гарантия»", r"\bгарант(?:ия|ии|ию|ией|ируем|ирует|ированн\w*|ировать)\b", "ст. 5, для медизделий ст. 24", "гарант"),
    ("«100 %»", r"\b100\s*%|стопроцентн", "ст. 5, для медизделий ст. 24", None),
    ("«без боли»", r"\bбез\s+боли\b|безболезненн\w*", "ст. 5 и 24", None),
    ("«бесплатно»", r"\bбесплатн\w*", "ст. 5", "бесплатн"),
    ("«вылечим», излечение", r"\bвылеч(?:им|ат|у|ит)\b|\bизлечени\w*|\bизлеч(?:им|ат|ит)\b|навсегда\s+избав|избави\w*\s+навсегда",
     "ст. 24", None),
    ("«навсегда», «пожизненно»", r"\bпожизненн\w*|\bна\s+всю\s+жизнь\b|\bнавсегда\s+(?:забуд|реш|сохран|верн|останет)\w*|"
                                 r"\b(?:забуд|реш|сохран|верн|улыбк|результат)\w*\s+(?:\w+\s+){0,3}навсегда\b",
     "ст. 5, для медизделий ст. 24", "пожизненн"),
    ("«безопасно»", r"\bбезопасн(?:ый|ая|ое|о|а|ы|ые|ого|ой|ых)\b|\bабсолютно\s+безопасн", "ст. 5, для медизделий ст. 24", "безопасн"),
    ("без противопоказаний и побочных", r"\bбез\s+(?:противопоказ|побочн|осложнен|риск)\w*", "ст. 5, для медизделий ст. 24", None),
    ("исключительность", r"\bуникальн\w+\s+(?:метод|методик|технолог|подход)|не\s+имеет\s+аналог|\bединственн\w+\s+в\s+(?:город|регион)",
     "ст. 5", None),
    ("благодарности пациентов", r"благодар\w*\s+(?:наш\w*\s+)?пациент|пациенты\s+благодар", "ст. 24", None),
)
PLACEHOLDER = re.compile(
    r"\[(?!уточнить\b)[^\]\n]{1,40}\](?!\()|\{[^}\n]{1,40}\}|\b(?:XX+|ХХ+|NN+|TODO|TBD)\b|lorem\s+ipsum|"
    r"\bN\s*(?:₽|руб)|\?{2,}", re.I)
UTOCHNIT = re.compile(r"\[уточнить\b[^\]\n]*\]?", re.I)      # и «[уточнить: сколько приёмов]», и перенос строки внутри
PROPUSKOV = 5                                                # больше на странице: это анкета врачу, а не текст
GALOCHKA = re.compile(r"^\s*[-*]\s*\[[ xXхХ]\]")
SUMMA = re.compile(r"\bитого\b|\bв\s+сумме\b|общая\s+стоимость|всего\s+за\b|в\s+общей\s+сложности|под\s+ключ\s+за", re.I)
ODNO = r"(\d{1,3}(?:[  ]\d{3})+|\d+)(?:[.,](\d+))?"
CHISLO = re.compile(r"(?<![\w.,/-])" + ODNO + r"(?![\w.]*\d)")
# «4-6 месяцев», «1,5–2 мм», «27 900-35 000 ₽»: проверяем оба конца. Даты, время и телефоны сюда не попадают.
DIAPAZON = re.compile(r"(?<![\w.,:/–—-])" + ODNO + r"\s?[-–—]\s?" + ODNO + r"(?![\w.:/–—-]*\d)")
CHASY = re.compile(r"(?<![\d:])(\d{1,2}):[0-5]\d(?![\d:])")
EDINICA = re.compile(r"^\s*(?:₽|руб|р\b|%|процент|тыс|млн|миллион|лет|год|мес|дн|день|дней|недел|сут|час|мин|шт|раз|сеанс|процедур|визит|при[её]м|"
                     r"имплант|зуб|см|мм|мл|мг|°)", re.I)
PERED = re.compile(r"(?:\bот|\bдо|\bза|\bстаж\w*|\bцен\w*|\bстоимост\w*|\bскидк\w*)\s*[:–—-]?\s*$", re.I)
# «Цена импланта Osstem: 39900» без знака рубля: слово о цене стоит раньше в той же фразе
O_CENE = re.compile(r"(?:\bцен\w*|\bстоимост\w*|\bстоит|\bстоят|\bобойд[её]тся)[^\d.;!?|]{0,40}$", re.I)
MNOZHITEL = re.compile(r"\s*((?:до|и|или|[-–—])\s*\d[\d ,.]*)?\s*(тыс|млн|миллион)", re.I)   # «25 до 40 тысяч», «29,9 тыс.»
TEG = re.compile(r"</?[a-z][^<>\n]{0,300}>", re.I)
RAZMETKA = re.compile(r"\*+|~~|`|(?<!\w)_+(?=\S)|(?<=\S)_+(?!\w)")
PROBELY = {0xA0: " ", 0x2007: " ", 0x2009: " ", 0x202F: " ", 0xAD: None, 0x200B: None}
EMODZI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐⬆✅❌✔✨]")
META_LISHNEE = re.compile(r"рейтинг|\d+\s*отзыв|\bакци[яи]\b.{0,40}\bдо\s+\d|\bмин\w*\s+от\s+метро", re.I)
MESYAC = re.compile(r"^\s*(?:январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|октябр|ноябр|декабр)", re.I)
POLE_TZ = re.compile(r"^([А-ЯЁA-Z][^:\n>]{0,40}):\s*(.*)$")
# Поля бланка задания. Внутри «Должно стать» любая другая строка с двоеточием («Цена импланта: 99 000 ₽») это текст сайта.
# Тот же список в scripts/lib/tz.py; одинаковость держит тест.
POLYA_TZ = frozenset((
    "Что", "Зачем", "Пациенту", "Другой поисковик", "Нужен ок", "Нужен ок руководителя", "Блок по библиотеке", "Было",
    "Должно стать", "Где", "Где правим", "Не трогать", "Откуда данные", "Запасной ход", "Как проверить", "Признаки",
    "Вычитал врач", "Справка", "Прогон", "Отметка человека", "Отметка проекта", "Срок", "Тип и срок", "Кто вносит", "Внести до",
    "Статус", "Страница", "Адрес", "Пакет", "ТЗ", "Прогноз", "Группа и поиск", "Цифра до", "Цифра «до»", "Условие отката",
    "Контрольные URL", "Контрольные страницы"))


def norm_chislo(celoe, drob=None):
    """«30 000», «1,5» -> каноническая строка числа (30000, 1.5)."""
    c = re.sub(r"[  ]", "", celoe)
    if drob and drob.strip("0"):
        return "%s.%s" % (int(c), drob.rstrip("0"))
    return str(int(c))


def bez_razmetki(s):
    """Строка, какой её увидит человек: «от **39 900** ₽», «<b>39 900</b>&nbsp;&#8381;» -> «от 39 900 ₽»."""
    return RAZMETKA.sub("", html.unescape(TEG.sub(" ", s)).translate(PROBELY))


def umnozhit(celoe, drob, slovo):
    """«29,9» и «тыс» -> «29900»."""
    return str(int(round(float(norm_chislo(celoe, drob)) * (1000 if slovo.lower() == "тыс" else 1000000))))


def chisla_faktov(tekst):
    """Все числа файла фактов (любой формат: YAML, MD, CSV) -> множество канонических строк."""
    tekst = html.unescape(tekst or "").translate(PROBELY)
    rez = {norm_chislo(m.group(1)) for m in CHASY.finditer(tekst)}
    for m in CHISLO.finditer(tekst):
        rez.add(norm_chislo(m.group(1), m.group(2)))
        mn = MNOZHITEL.match(tekst, m.end())
        if mn:
            rez.add(umnozhit(m.group(1), m.group(2), mn.group(2)))
    for m in DIAPAZON.finditer(tekst):
        mn = MNOZHITEL.match(tekst, m.end())
        for celoe, drob in (m.group(1, 2), m.group(3, 4)):
            rez.add(norm_chislo(celoe, drob))
            if mn:
                rez.add(umnozhit(celoe, drob, mn.group(2)))
    return rez


def chisla_teksta(s):
    """Числа строки, которые что-то утверждают: с единицей или после «от», «стаж» -> [(как написано, варианты, место)]."""
    rez, zanyato = [], []
    for m in DIAPAZON.finditer(s):
        zanyato.append(m.span())
        rez += [(m, m.group(1), m.group(2)), (m, m.group(3), m.group(4))]
    for m in CHISLO.finditer(s):
        if not any(a <= m.start() < b for a, b in zanyato):
            rez.append((m, m.group(1), m.group(2)))
    itog = []
    for m, celoe, drob in sorted(rez, key=lambda x: x[0].start()):
        do, posle = s[:m.start()], s[m.end():]
        if re.search(r"\d[.:/-]$", do) or re.match(r"^[.:/-]\d", posle) or re.search(r"[ПКHОRУЭТ]-$", do):
            continue  # даты, время, номера П-N, H-02
        razryady = not celoe.isdigit()      # «39 900» и без «₽» цена или счёт; «8 800 555 35 35» телефон
        if razryady and (re.search(r"\+\s*$", do) or re.match(r"\s?\d", posle)):
            continue
        god = not razryady and not drob and 1900 <= int(celoe) <= 2100
        if not (razryady or EDINICA.match(posle) or PERED.search(do) or (len(celoe) > 2 and not god and O_CENE.search(do))):
            continue
        if god and (re.match(r"^\s*год", posle, re.I) or (2020 <= int(celoe) < 2040 and not EDINICA.match(posle)
                                                         and re.search(r"(?:цен|стоимост)\w*\W*$", do, re.I))):
            continue  # «в 2026 году», «Цены 2026»: это год, а не факт клиники
        if MESYAC.match(posle):
            continue  # «до 1 марта»: дата
        varianty, mn = {norm_chislo(celoe, drob)}, MNOZHITEL.match(posle)
        if mn:                              # «40 тысяч» это 40 000; в «от 25 до 40 тысяч» первое число бывает и просто 25
            varianty = {umnozhit(celoe, drob, mn.group(2))} | (varianty if mn.group(1) else set())
        itog.append((celoe + ("," + drob if drob else ""), varianty, m))
    return itog


def edinicy_stolbcov(shapka):
    """Шапка таблицы -> единица каждого столбца: «Цена» и «Стоимость, ₽» -> «₽», «Срок, мес.» -> «мес.», иначе пусто."""
    rez = []
    for c in shapka.split("|"):
        hvost = re.split(r"[,(]", c)[-1].strip(" )") if re.search(r"[,(]", c) else ""
        rez.append("₽" if re.search(r"₽|\bруб|\bцен|\bстоимост|\bпрайс", c, re.I) else hvost if EDINICA.match(hvost) else "")
    return rez


def s_edinicami(stroka, edinicy):
    """Строка таблицы с единицами из шапки: «| Имплант | 39900 |» под «Цена, ₽» читаем как «39900 ₽»."""
    yach = stroka.split("|")
    return "|".join("%s %s " % (c.rstrip(), e) if e and re.search(r"\d\s*$", c) else c
                    for c, e in zip(yach, edinicy + [""] * len(yach)))


YAML_FAKTY = re.compile(r"^(?:klinika|filialy|prays|pod_klyuch|vrachi|usloviya|medicina|voprosy|chego_ne_\w+)\s*:", re.M)


def _bez_kommentariya(s):
    """Строка YAML без хвоста «# …»; решётку внутри кавычек не трогаем."""
    for m in re.finditer(r"(?:^|\s)#", s):
        if s[:m.start()].count('"') % 2 == 0:
            return s[:m.start()]
    return s


def _zaprety(tekst):
    """Поле chego_ne_govorim -> слова и фразы без кавычек и пояснений: «- "без боли" (закон), лучший» -> 2 шт."""
    rez = []
    for s in re.split(r"[,;\n]", re.sub(r"\([^)\n]*\)", "", tekst)):
        klyuch, dvoetochie, hvost = s.partition(":")
        s = hvost if dvoetochie and re.fullmatch(r"[\s\-]*[a-z_]+\s*", klyuch) else klyuch
        s = s.strip(" \t-\"'«»[].")
        if re.search(r"[A-Za-zА-Яа-яЁё%№]", s):
            rez.append(s)
    return rez


def _medicina(stroki):
    """Раздел medicina -> факты, у которых записан документ. Без него число ниоткуда, и мы его не принимаем."""
    zapisi, pole = [], None
    for s in stroki:
        k = re.match(r"\s*(-\s*)?([a-z_]+)\s*:(?!//)(.*)$", s)
        if k:
            if k.group(1) or not zapisi:
                zapisi.append({})
            pole = k.group(2)
            zapisi[-1][pole] = k.group(3)
        elif pole:
            zapisi[-1][pole] += " " + s.strip()
    return [z["fakt"] for z in zapisi if z.get("fakt") and re.search(r"\w{3,}", z.get("istochnik", ""))]


def chasti_faktov(tekst):
    """Лист фактов -> (где искать условия, где искать числа, запретные слова). Файл не по бланку берём целиком."""
    if not YAML_FAKTY.search(tekst or ""):
        return tekst or "", tekst or "", []
    usloviya, chisla, nelzya, medicina, blok, otvet = [], [], [], [], "", False
    for s in map(_bez_kommentariya, tekst.splitlines()):
        m = re.match(r"([A-Za-z_]+)\s*:(.*)$", s)
        if m:
            blok = m.group(1)
        if blok == "chego_ne_govorim":
            nelzya.append(m.group(2) if m else s)
        elif blok == "voprosy":     # вопрос не факт, ответ клиники факт
            k = re.match(r"\s*(?:-\s*)?([a-z_]+)\s*:(.*)$", s)
            otvet = k.group(1) == "otvet" if k else otvet
            chisla.append((k.group(2) if k else s) if otvet else "")
        elif blok == "medicina":    # общее из документов: числа годятся, условий клиники тут нет
            medicina.append("" if m else s)
        else:
            chisla.append(s)
            usloviya.append("" if blok == "chego_ne_delaem" else s)
    return "\n".join(usloviya), "\n".join(chisla + _medicina(medicina)), _zaprety("\n".join(nelzya))


def shablon_zapreta(slovo):
    """«пожизненная гарантия» -> шаблон, который ловит и «пожизненную гарантию»; «100 %» ловит и «100%»."""
    chasti = [re.escape(w[:-2]) + "[а-яa-z]*" if len(w) >= 6 and w.isalpha() else re.escape(w)
              for w in re.findall(r"[0-9]+|[a-zа-я]+|[%№]", slovo.lower().replace("ё", "е"))]
    return r"(?<![0-9a-zа-я])" + r"[^0-9a-zа-я%№]*".join(chasti) + r"(?![0-9a-zа-я])"


def _eto_tz(stroki):
    return any(s.startswith("Должно стать:") for s in stroki)


def kuski_dlya_proverki(tekst):
    """То, что пойдёт на сайт -> [(номер строки, текст)]: из ТЗ «Должно стать», из файла статьи сама статья, иначе всё."""
    stroki = tekst.splitlines()
    if not _eto_tz(stroki):
        # бланк статьи: задание, вопросы врачу, таблица фактов и галочки на сайт не идут
        ot = [i for i, s in enumerate(stroki, 1) if re.match(r"##\s*\d*\.?\s*Верх статьи", s)]
        do = [i for i, s in enumerate(stroki, 1) if re.match(r"##\s*\d*\.?\s*Откуда каждый факт", s)]
        if ot and do and ot[0] < do[0]:
            return [(i, s) for i, s in enumerate(stroki, 1) if ot[0] < i < do[0]]
        return [(i, s) for i, s in enumerate(stroki, 1)]
    rez, v_bloke = [], False
    for i, s in enumerate(stroki, 1):
        if s.startswith("Должно стать:"):
            v_bloke = True
            ostatok = s.split(":", 1)[1].strip()
            if ostatok:
                rez.append((i, ostatok))
            continue
        if v_bloke:
            pole = POLE_TZ.match(s)
            if s.startswith("#") or (pole and pole.group(1).strip() in POLYA_TZ):
                v_bloke = False
                continue
            if s.strip():
                rez.append((i, s.lstrip("> ").rstrip()))
    return rez


BUKVY = re.compile(r"[A-Za-zА-Яа-яЁё]{3,}")
KIRILLICA, LATINICA = re.compile(r"[А-Яа-яЁё]"), re.compile(r"[A-Za-z]")
POHOZHIE = set("aceopxykmthbuABCEHKMOPTXY")


def smes_alfavitov(s):
    """Русские слова, в которые попали похожие латинские буквы -> [совпадение]. «Invisalignом» сюда не входит."""
    return [m for m in BUKVY.finditer(s)
            if KIRILLICA.search(m.group(0)) and LATINICA.search(m.group(0))
            and set(LATINICA.findall(m.group(0))) <= POHOZHIE]


def okno(s, m, shirina=45):
    """Фрагмент строки вокруг совпадения, чтобы было видно, что нашлось."""
    nachalo, konec = max(0, m.start() - shirina), min(len(s), m.end() + shirina)
    return ("…" if nachalo else "") + s[nachalo:konec] + ("…" if konec < len(s) else "")


def _naydeno(uroven, pravilo, i, fragment, chto):
    return {"uroven": uroven, "pravilo": pravilo, "stroka": i, "fragment": fragment.strip()[:140], "chto_delat": chto}


def proverit_propuski(tekst, kuski):
    """Черновик, где «[уточнить]» больше пяти на страницу -> блок. В ТЗ страницы и правки считаем по отдельности."""
    stroki = tekst.splitlines()
    granicy = [i for i, s in enumerate(stroki, 1) if s.startswith("## ")] if _eto_tz(stroki) else []
    schet = {}
    for i, s in kuski:
        n = len(UTOCHNIT.findall(s))
        if n:
            nachalo = max([g for g in granicy if g < i], default=0)
            schet[nachalo] = schet.get(nachalo, 0) + n
    return [_naydeno(BLOK, "«[уточнить]» %d шт.: это анкета, а не текст" % n, g or 1, stroki[g - 1] if g else "весь текст",
                     "общую медицину взять из рекомендаций (scripts/dokument.py), врачу оставить до %d мест" % PROPUSKOV)
            for g, n in sorted(schet.items()) if n > PROPUSKOV]


def proverit_kuski(kuski, rezhim="tz", fakty=None, stop_list=()):
    """Куски текста -> находки. fakty: текст файла фактов или None."""
    nahodki = []
    usloviya, chisla_t, nelzya = chasti_faktov(fakty)
    chisla_f = chisla_faktov(chisla_t) if fakty is not None else None
    fakty_n = usloviya.lower().replace("ё", "е")
    zaprety = [(slovo, shablon_zapreta(slovo)) for slovo in dict.fromkeys(nelzya)]
    zakon_uroven = FLAG_YURISTU if rezhim == "sayt" else BLOK
    obshchiy = FLAG if rezhim == "sayt" else BLOK
    bez_faktov, edinicy = [], None
    for i, s in kuski:
        s = bez_razmetki(GALOCHKA.sub("", s))
        n_utochnit = len(UTOCHNIT.findall(s))
        if n_utochnit and rezhim != "chernovik":
            nahodki.append(_naydeno(obshchiy, "«[уточнить]» %d шт.: текст не готов к выкладке" % n_utochnit, i, s,
                                    "получить факт у клиники, внести в реестр фактов"))
        s = UTOCHNIT.sub(" ", s)        # слова и числа внутри вопроса врачу ещё не утверждение
        nizh = s.lower().replace("ё", "е")
        for metka, shablon, statya, osnova in ZAKON:
            for m in re.finditer(shablon, nizh, re.I):
                if osnova and fakty is not None and re.search(osnova, fakty_n):
                    nahodki.append(_naydeno(MOZHNO, "закон: %s (%s ФЗ «О рекламе»)" % (metka, statya), i, okno(s, m),
                                            "есть в фактах клиники: только как там, с условиями; юрист клиники подтверждает"))
                else:
                    nahodki.append(_naydeno(zakon_uroven, "закон: %s (%s ФЗ «О рекламе»)" % (metka, statya), i, okno(s, m),
                                            "убрать или переписать без обещания и сравнения"))
                break
        for m in PLACEHOLDER.finditer(s):
            nahodki.append(_naydeno(obshchiy, "плейсхолдер «%s»" % m.group(0), i, okno(s, m),
                                    "подставить факт клиники или «[уточнить: что именно]» и вопрос клинике"))
        for m in smes_alfavitov(s):
            nahodki.append(_naydeno(obshchiy, "латинские буквы в русском слове «%s»: %s" % (
                m.group(0), ", ".join(sorted(set(LATINICA.findall(m.group(0)))))), i, okno(s, m),
                "набрать слово заново русскими буквами: поиск его не узнаёт"))
        if SUMMA.search(s):
            nahodki.append(_naydeno(FLAG, "сумма цен", i, s,
                                    "складывать цены можно, только если клиника так продаёт (комплекс в прайсе)"))
        for slovo in stop_list:
            if slovo and slovo.lower().replace("ё", "е") in nizh:
                nahodki.append(_naydeno(obshchiy, "стоп-лист клиники: «%s»" % slovo, i, s, "убрать"))
        for slovo, shablon in zaprety:
            m = re.search(shablon, nizh)
            if m:
                nahodki.append(_naydeno(obshchiy, "клиника так не говорит: «%s»" % slovo, i, okno(s, m),
                                        "убрать: слово стоит в chego_ne_govorim листа фактов"))
        v_tablice = s.lstrip("> ").startswith("|")
        edinicy = None if not v_tablice else edinicy_stolbcov(s) if edinicy is None else edinicy
        s = s_edinicami(s, edinicy) if v_tablice else s
        for chislo, varianty, m in chisla_teksta(s):
            if chisla_f is None:
                bez_faktov.append((i, chislo))
            elif not varianty & chisla_f:
                nahodki.append(_naydeno(obshchiy, "число «%s» не из фактов клиники" % chislo, i, okno(s, m),
                                        "внести в реестр фактов с источником и датой или заменить на «[уточнить: что именно]»; "
                                        "общее медицинское число: раздел medicina со ссылкой на документ"))
    if bez_faktov:
        nahodki.append(_naydeno(FLAG, "чисел не сверено: %d (файла фактов нет)" % len(bez_faktov), bez_faktov[0][0],
                                ", ".join(c for _, c in bez_faktov[:8]),
                                "передать --fakty seo/fakty-kliniki.yaml; без него числа сверяет человек"))
    return nahodki


def proverit_meta(vid, tekst, rezhim="tz", markery=(), i=0):
    """Одна строка мета (title, description, h1) -> находки."""
    nahodki = []
    obshchiy = FLAG if rezhim == "sayt" else BLOK
    predel = {"title": TITLE_MAX, "description": DESCRIPTION_MAX}.get(vid)
    if predel and len(tekst) > predel:
        nahodki.append(_naydeno(obshchiy, "%s длиннее %d знаков (%d)" % (vid, predel, len(tekst)), i, tekst, "сократить"))
    if EMODZI.search(tekst):
        nahodki.append(_naydeno(obshchiy, "%s с эмодзи" % vid, i, tekst, "убрать эмодзи"))
    for m in smes_alfavitov(tekst):
        nahodki.append(_naydeno(obshchiy, "%s: латинские буквы в русском слове «%s»" % (vid, m.group(0)), i, tekst,
                                "набрать слово заново русскими буквами"))
    if META_LISHNEE.search(tekst):
        nahodki.append(_naydeno(FLAG, "%s: рейтинг, число отзывов, акция со сроком или время до метро" % vid, i, tekst,
                                "убрать: быстро устаревает (компас 3)"))
    nizh = tekst.lower().replace("ё", "е")
    netu = [m for m in markery if m and m.lower().replace("ё", "е") not in nizh]
    if netu:
        nahodki.append(_naydeno(FLAG, "%s без маркера группы: %s" % (vid, ", ".join(netu)), i, tekst,
                                "маркер группы (услуга, город) в title и H1"))
    return nahodki


SLOVO = re.compile(r"[а-яa-z]{2,}")
OBYCHNYE = set("""более менее также можно нужно только после через этого этому этот эта эти этих чтобы когда если всего
очень между перед каждый каждая каждое другой другая другие своей своего себя который которая которое которые которых
может могут будет будут такой такая такие поэтому""".split())
GOROD_FAKT = re.compile(r"^\s*gorod\s*:\s*[\"'«]?([А-ЯЁ][а-яё-]{2,})", re.M)


def povtory(tekst, gorod=None):
    """Слово или город, которые стоят в тексте непривычно часто -> [(что, раз, всего слов)]. Короткий текст не судим."""
    slova = SLOVO.findall(tekst.lower().replace("ё", "е"))
    if len(slova) < POVTOR_SLOV:
        return []
    schet, primer = {}, {}
    for w in slova:
        if len(w) >= 5 and w not in OBYCHNYE:
            schet[w[:6]] = schet.get(w[:6], 0) + 1
            primer.setdefault(w[:6], w)
    rez = [("слово «%s»" % primer[o], n, len(slova)) for o, n in schet.items() if n > len(slova) * POVTOR_DOLYA]
    if gorod:
        osnova = gorod.lower().replace("ё", "е")[:max(4, len(gorod) - 2)]
        n = sum(1 for w in slova if w.startswith(osnova))
        if n >= GOROD_RAZ and n > len(slova) * GOROD_DOLYA:
            rez.append(("город «%s»" % gorod, n, len(slova)))
    return sorted(rez, key=lambda x: -x[1])


def proverit_povtory(kuski, fakty=None):
    """Куски текста -> флаги о повторах."""
    m = GOROD_FAKT.search(fakty or "")
    return [_naydeno(FLAG, "повторы: %s %d раз на %d слов" % (chto, n, vsego), kuski[0][0], chto,
                     "перечитать вслух: где слово стоит ради робота, убрать или сказать иначе")
            for chto, n, vsego in povtory("\n".join(s for _, s in kuski), m.group(1) if m else None)] if kuski else []


META_STROKA = re.compile(r"^\s*(?:>\s*)?(title|description|h1)\s*[:=]\s*[«\"]?(.+?)[»\"]?\s*$", re.I)


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Проверка текста: закон, числа против фактов, плейсхолдеры, мета.")
    ap.add_argument("fayly", nargs="*", help="ТЗ, черновик текста, ответ на отзыв")
    ap.add_argument("--rezhim", choices=("tz", "sayt", "chernovik"), default="tz")
    ap.add_argument("--fakty", help="файл фактов клиники (seo/fakty-kliniki.yaml)")
    ap.add_argument("--stop-list", help="стоп-лист клиники: слово или фраза в строке")
    ap.add_argument("--meta", action="store_true", help="проверить строки «title:», «description:», «h1:»")
    ap.add_argument("--title", help="title для проверки")
    ap.add_argument("--description", help="description для проверки")
    ap.add_argument("--marker", action="append", default=[], help="маркер группы (основа слова), можно несколько")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not a.fayly and not a.title and not a.description:
        ap.error("нужен файл, --title или --description")
    fakty = Path(a.fakty).read_text(encoding="utf-8") if a.fakty else None
    stop = []
    if a.stop_list:
        stop = [s.strip() for s in Path(a.stop_list).read_text(encoding="utf-8").splitlines()
                if s.strip() and not s.strip().startswith("#")]
    vse = []
    for put in a.fayly:
        tekst = Path(put).read_text(encoding="utf-8")
        kuski = kuski_dlya_proverki(tekst)
        propuski = proverit_propuski(tekst, kuski) if a.rezhim == "chernovik" else []
        for n in proverit_kuski(kuski, a.rezhim, fakty, stop) + propuski + proverit_povtory(kuski, fakty):
            n["fayl"] = put
            vse.append(n)
        if a.meta:
            for i, s in kuski:
                m = META_STROKA.match(s)
                if m:
                    for n in proverit_meta(m.group(1).lower(), m.group(2), a.rezhim, a.marker, i):
                        n["fayl"] = put
                        vse.append(n)
    for vid, tekst in (("title", a.title), ("description", a.description)):
        if tekst:
            for n in proverit_kuski([(0, tekst)], a.rezhim, fakty, stop) + proverit_meta(vid, tekst, a.rezhim, a.marker):
                n["fayl"] = "--" + vid
                vse.append(n)
    bloki = [n for n in vse if n["uroven"] == BLOK]
    if a.json:
        print(json.dumps({"rezhim": a.rezhim, "nahodki": vse, "blokov": len(bloki)}, ensure_ascii=False, indent=1))
    else:
        print("Проверка текста (%s): блок %d, флаг юристу %d, флаг %d, можно с подтверждением %d." % (
            a.rezhim, len(bloki), sum(1 for n in vse if n["uroven"] == FLAG_YURISTU),
            sum(1 for n in vse if n["uroven"] == FLAG), sum(1 for n in vse if n["uroven"] == MOZHNO)))
        for n in sorted(vse, key=lambda x: ({BLOK: 0, FLAG_YURISTU: 1, FLAG: 2, MOZHNO: 3}[x["uroven"]], x["fayl"], x["stroka"])):
            print("  [%s] %s:%s %s: «%s» -> %s" % (n["uroven"], n["fayl"], n["stroka"], n["pravilo"], n["fragment"], n["chto_delat"]))
        if not vse:
            print("  Нарушений не найдено. Медицину проверяет врач клиники, закон в спорных местах юрист.")
    return 3 if bloki else 0


if __name__ == "__main__":
    sys.exit(main())
