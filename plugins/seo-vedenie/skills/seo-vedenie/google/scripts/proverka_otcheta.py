#!/usr/bin/env python3
"""Проверка отчёта по Google и ответам нейросетей перед тем, как его увидит человек.

Ловит то, на чём чаще всего ошибается модель. «Стоп»: отчёт не отдаём, пока не
исправлено. «Внимание»: посмотреть глазами. Правила (полный каталог лежит в
spravochnik/oshibki-modeli.md):

  П-01 стоп      нет даты, города или периода; периоды разной длины
  П-02 стоп      сравнение задел сбой счёта или обновление Google, а в отчёте ни слова
  П-03 стоп      процент без «сколько из скольких» или при базе меньше десяти
  П-04 стоп      «выросло» или «упало» внутри обычного разброса двух чисел
  П-05 стоп      «не проверено» пропало или названо «хорошо»
  П-06 стоп      ответы нейросетей: нет числа вопросов и проб, ноль без замера, системы смешаны
  П-07 стоп      обещание места, роста, попадания в ответ, срока раньше четырёх недель
  П-08 стоп      рост приписан мифу или миф стоит в плане
  П-09 внимание  средняя позиция подана как результат
  П-10 внимание  числа нет в выгрузках; у заявок не назван источник
  П-11 внимание  у столбца таблицы нет подписи
  П-12 стоп      строка плана без адреса, действия, причины, проверки, срока или строки о Яндексе
  П-13 стоп      «Google говорит», «исследования показывают» без ссылки
  П-14 внимание  рост рядом с обновлением назван успехом без слова «предварительно»

Скрипт не проверяет, верен ли вывод: это задача второго взгляда.

Примеры:
  python proverka_otcheta.py <база>/seo/razbory/2027-01-20/otchet.md
  python proverka_otcheta.py razbory/2027-01-20/otchet.md --dannye <база>/seo/google/vygruzka-2027-01-20
  python proverka_otcheta.py razbory/2027-01-20/korotko.md --korotko

Код возврата: 0 чисто, 2 файл не прочитан, 3 есть «стоп».
"""
import argparse
import json
import re
import sys
from datetime import date, timedelta
from math import sqrt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import sosedi  # noqa: E402

STOP, VNIMANIE = "стоп", "внимание"
NEDEL_DO_SUDA = 28          # раньше четырёх недель о результате не судим
MALO = 10                   # при такой базе проценты не пишем
RABOT_V_PLANE = 7
REMONT = re.compile(r".*ремонт|[рp]\s?\d")
PROBEL = "[ \u00a0\u202f]"
CHISLO = r"(?:\d{1,3}(?:" + PROBEL + r"\d{3})+|\d+)(?:[.,]\d+)?"
PARA = re.compile(r"(?<![\d.,])(" + CHISLO + r")\s*(?:→|->)\s*(" + CHISLO + r")(?![.,]?\d)")
S_DO = re.compile(r"\bс\s+(" + CHISLO + r")\s+до\s+(" + CHISLO + r")(?![.,]?\d)")
IZ = re.compile(r"(?<![\d.,])(\d+)\s+из\s+(\d+)(?![.,]?\d)")
PROCENT = re.compile(r"(?<![\d.,])[+−-]?\s?" + CHISLO + r"\s*%")
PERIOD = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4})\s*(?:–|-|\u2014)\s*(\d{1,2})\.(\d{1,2})\.(\d{4})"
                    r"|(\d{4})-(\d{2})-(\d{2})\s*(?:–|\u2014|\.\.|\s-\s)\s*(\d{4})-(\d{2})-(\d{2})")
DATA_RU = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4})(?!\d)")
DATA_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
SSYLKA = re.compile(r"https?://|\bT[1-6]-\d\d\b", re.I)
MESYACY = ("январ", "феврал", "март", "апрел", "ма[йя]", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")

# Все шаблоны ниже смотрят на строку в нижнем регистре, где «ё» заменена на «е».
SDVIG = re.compile(r"\bвырос|\bрост\b|\bрастет|\bрастут|\bупал|\bупали|снизил|просел|\bпадени|прирос|увеличил|уменьшил|\bизменение\b|"
                   r"\bбольше\b|\bменьше\b")
ROST = re.compile(r"\bвырос|\bрост\b|\bрастет|\bрастут|прирос|увеличил|поднял[аио]?с|прибавил")
RAZBROS = re.compile(r"разброс|в пределах|шум|данных мало|мало данных|рано судить|не судим|ничего не произошло|без изменений")
SCHETNOE = re.compile(r"клик|показ|переход|визит|заявк|запис|звонк|страниц")
NE_SCHETNOE = re.compile(r"позици|мест[оае]\b|ctr|доля|%|секунд|балл|оценк")
NEYROSET = re.compile(r"нейросет|ответ\w* ии|ии-ответ|ai overview|ai mode|обзор\w* ии|chatgpt|gemini|perplexity|алис|claude|deepseek")
SISTEMY = {"Google": r"google|ai overview|ai mode|обзор\w* ии", "ChatGPT": r"chatgpt", "Gemini": r"gemini", "Алиса": r"алис",
           "Perplexity": r"perplexity"}
NE_SNYATO = re.compile(r"не снят|не снима|не снима[лю]|снимка нет|снимков нет|замера нет|нет снимк|не замер|не проверя|не проверен|"
                       r"нет данных|нет доступа|доступ\w* нет|доступ не открыт")
NE_PROVERENO = re.compile(r"не проверен|не проверя|нет доступа|доступ\w* нет|доступ не открыт|не снят|не снима|не откры|не удалось|не смогли")
VSE_HOROSHO = re.compile(r"(?:ошибок|проблем|замечаний|нарушений) (?:нет|не найдено|не обнаружено)|все (?:в порядке|хорошо|чисто|отлично)|"
                         r"без (?:ошибок|проблем)|критичных ошибок нет")
SKOLKO_PROVERENO = re.compile(r"\bиз \d+|\d+ (?:страниц|адрес)|провер\w+ \d+|\d+ провер")
VSE_PROVERENO = re.compile(r"^[-*\s]*(?:нет|ничего|все проверено|все проверили)\W*$")
OBESHCHANIE = re.compile(r"(?<!не )(?<!нельзя )(?<!никто не )(?:гарантир\w*|гарантия (?:роста|места|попадания)|обеща(?:ем|ю|ть)\b)"
                         r"(?!,? (?:только )?(?:замер|проверк))|вывед(?:ем|у|ет)\b[^.;|]{0,40}\b(?:топ|перв\w+|ответ\w*)")
BUDET = re.compile(r"\b(?:попад(?:ем|ет|ете|ут)|войд(?:ем|ет|ете|ут)|появи(?:мся|тся|тесь)|займ(?:ем|ет|ете|ут)|выйд(?:ем|ет|ете|ут)|стан(?:ем|ет|ете|ут) перв\w+|"
                   r"поднимем\w*|поднимется|вырастет|вырастут|увеличится|увеличатся|удво(?:им|ится|ятся)|подрастет)\b")
TOCHNO = re.compile(r"\b(?:в|на) (?:топ|ответ\w*|перв\w+)|\bтоп[- ]?\d|\bна \d|\d\s*%|\bв \d+ раз|\bвдвое\b|\bчерез \w+|\bза \d+ (?:дн|недел|месяц)")
OGOVORKA = re.compile(r"\bмож(?:ет|ем|но)\b|возможн|вероятн|\bесли\b|гипотез|не обеща|не гарантир|надеемся|предполаг|проверим,? ")
SKORO = re.compile(r"(?:через|за) (?:(\d+)(?:\s*[–-]\s*(\d+))? (дн|недел)\w*|(неделю|две недели|пару недель|три недели|несколько дней))")
SLOVA_SROKA = {"неделю": 7, "две недели": 14, "пару недель": 14, "три недели": 21, "несколько дней": 5}
REZULTAT = re.compile(r"результат|эффект|вырас|рост|позици|\bмест|переход|заявк|показ|дол[яюи]\b|в ответ|трафик|нажат|клик")
VNEDRENO = re.compile(r"в индекс|индексац|код ответа|открывается|стоит на|видна? на|робот|внесен|опубликован|отвечает 200|ошибк")
MIF = re.compile(r"llms\.txt|e-?e-?a-?t|балл\w* (?:готовности|e-?e-?a-?t)|(?<!\w)(?:da|dr)(?= ?\d|\b)(?! ?/)|domain (?:authority|rating)|"
                 r"микроразметк|разметк\w*|schema\.org|faqpage|lsi|плотност\w* (?:ключ|слов)|ключев\w+ слов|длин\w+ текст|объем\w* текст|"
                 r"количеств\w+ (?:знаков|слов)|уникальност|антиплагиат")
PRICHINA = re.compile(r"благодаря|за счет|из-за|потому что|\bдал[аио]?\b|принес|привел|сработал|помог|после (?:добавлени|внедрени|увеличени|установк)")
MIF_V_PLANE = re.compile(r"llms\.txt|балл\w* (?:готовности|e-?e-?a-?t)|(?:поднять|повысить|нарастить) (?:da|dr|e-?e-?a-?t|уникальност)|"
                         r"плотност\w* (?:ключ|слов)|lsi|(?:добавить|вписать|больше) ключев|(?:увеличить|довести|нарастить) (?:объем|длину|текст)|"
                         r"разметк\w*[^|.]{0,30}(?:для|ради) (?:ии|нейросет)")
NE_MIF = re.compile(r"\bмиф|не влия|не причин|гипотез|не доказан|не помога|не делаем|не нуж|убрать|удалить")
SREDNYAYA = re.compile(r"средн\w+ (?:позици\w*|мест\w*)")
GOVORYAT = re.compile(r"google (?:говорит|пишет|советует|рекомендует|подтверди\w+|заяви\w+|требует)|по словам google|"
                      r"исследовани[еяй] (?:показ|подтвер|говор|доказ)|по данным исследован|доказано, что|эксперты (?:счита|говор)|"
                      r"специалисты (?:счита|говор)|известно, что")
ZAYAVKI = re.compile(r"(?:\d\s*(?:новых )?(?:заяв|запис(?:ей|и|ь)|пациент|звонк))|(?:заяв\w*|запис(?:ей|и|ь)|звонк\w*)[^|.\d]{0,20}\d")
ISTOCHNIK_ZAYAVOK = re.compile(r"счетчик|метрик|клиник\w* (?:сообщ|дал|прислал)|по словам клиники|crm|коллтрекинг|журнал\w* запис|ga4|аналитикс")
PREDVARITELNO = re.compile(r"предварительн|наблюдени|рано судить|не судим|судить (?:будем|рано)|обновлени")
KORIDOR = re.compile(r"коридор|разброс")
CENA = re.compile(r"скидк|рассрочк|предоплат|кредит|наценк")
ADRES = re.compile(r"/|\b[\w-]+\.(?:ru|рф|com|clinic|dental|example)\b|весь сайт|все страниц|хостинг|главная|вне сайта|профил|новая страница")

PLAN = (("адрес", r"страниц|адрес|где"), ("действие", r"действи|что сделать|что делаем|правк"), ("причина", r"почему|причин|зачем"),
        ("проверка", r"как провер|проверк|как увидим"), ("срок", r"когда|срок"), ("Яндекс", r"яндекс"))
PUSTO = re.compile(r"^[\s–—\u2014.?…-]*$")
RASSHIRENIYA = (".tsv", ".csv", ".json", ".md", ".txt")
MAKS_FAYL = 20 * 1024 * 1024


def nizh(s):
    return s.lower().replace("ё", "е")


def chislo(s):
    try:
        return float(re.sub(PROBEL + r"|[+−]", "", s).replace(",", "."))
    except ValueError:
        return None


def razbros(a, b):
    """Обычный разброс разницы двух счётных чисел: до 2√(было + стало) изменения нет."""
    return 2 * sqrt(a + b)


def den(g, m, d):
    try:
        return date(int(g), int(m), int(d))
    except ValueError:
        return None


def periody(s):
    rez = []
    for m in PERIOD.finditer(s):
        g = m.groups()
        a, b = (den(g[2], g[1], g[0]), den(g[5], g[4], g[3])) if g[0] else (den(*g[6:9]), den(*g[9:12]))
        if a and b and a <= b:
            rez.append((a, b))
    return rez


def pervaya_data(s):
    m = DATA_ISO.search(s)
    if m:
        return den(*m.groups())
    m = DATA_RU.search(s)
    return den(m.group(3), m.group(2), m.group(1)) if m else None


class Stroka:
    """Строка отчёта: номер, текст, раздел и, если это таблица, заголовки и ячейки."""
    __slots__ = ("n", "t", "z", "razdel", "zag", "yach")

    def __init__(self, n, t, razdel, zag=None, yach=None):
        self.n, self.t, self.z, self.razdel, self.zag, self.yach = n, t, nizh(t), razdel, zag, yach

    def yacheyka(self, shablon):
        """Ячейка под заголовком, который подходит шаблону, или None."""
        for k, h in enumerate(self.zag or []):
            if re.search(shablon, nizh(h)) and k < len(self.yach):
                return self.yach[k]
        return None


class Otchet:
    def __init__(self, tekst):
        self.tekst, self.z = tekst, nizh(tekst)
        self.stroki, self.shapka, self.razdely, self.tablicy = [], [], {}, []
        syrye, razdel, v_kode, zag = tekst.splitlines(), None, False, None
        for i, s in enumerate(syrye):
            if s.strip().startswith("```"):
                v_kode, zag = not v_kode, None
                continue
            if v_kode or not s.strip():
                zag = None if not s.strip() else zag
                continue
            if s.startswith("## "):
                razdel, zag = nizh(s[3:].strip()), None
                self.razdely.setdefault(razdel, i + 1)
                continue
            if s.lstrip().startswith("|"):
                yach = [c.strip() for c in s.strip().strip("|").split("|")]
                if zag is None:
                    if i + 1 < len(syrye) and re.match(r"^\s*\|?\s*:?-{2,}", syrye[i + 1]):
                        zag = yach
                        self.tablicy.append((i + 1, zag, razdel))
                    continue
                if all(re.fullmatch(r":?-{2,}:?", c) for c in yach):
                    continue
                self.stroki.append(Stroka(i + 1, s, razdel, zag, yach))
                continue
            zag = None
            st = Stroka(i + 1, s, razdel)
            (self.shapka if razdel is None else self.stroki).append(st)
        self.data = next((pervaya_data(s.t) for s in self.shapka if s.z.startswith("дата:")), None)
        pole = next((s.t for s in self.shapka if s.z.startswith("период:")), "")
        self.periody = periody(pole)

    def pole(self, imya):
        """Значение строки шапки «Имя: …» или None."""
        for s in self.shapka:
            if s.z.startswith(imya + ":"):
                return s.t.split(":", 1)[1].strip()
        return None

    def v_razdele(self, *slova):
        return [s for s in self.stroki if s.razdel and any(x in s.razdel for x in slova)]


def _n(pravilo, uroven, n, chto, fragment=""):
    return {"pravilo": pravilo, "uroven": uroven, "stroka": n, "chto": chto, "fragment": fragment.strip()[:170]}


# ---------------------------------------------------------------- правила

def p01(o):
    rez = []
    for imya in ("дата", "город", "период"):
        v = o.pole(imya)
        if not v or PUSTO.match(v) or v.startswith("["):
            rez.append(_n("П-01", STOP, 1, "в шапке нет строки «%s:»" % imya.capitalize()))
    if o.pole("дата") and not o.data:
        rez.append(_n("П-01", STOP, 1, "дата отчёта не читается, нужна ГГГГ-ММ-ДД или ДД.ММ.ГГГГ", o.pole("дата")))
    period = o.pole("период")
    if period and not o.periody and not NE_SNYATO.search(nizh(period)) and not period.startswith("["):
        rez.append(_n("П-01", STOP, 1, "период без точных дат: ДД.ММ.ГГГГ–ДД.ММ.ГГГГ", period))
    if not o.periody and any(PARA.search(s.t) or s.yacheyka(r"^было") for s in o.v_razdele("цифры")):
        rez.append(_n("П-01", STOP, 1, "в «Цифрах» есть сравнение, а периода нет"))
    if len(o.periody) >= 2:
        d = [(b - a).days + 1 for a, b in o.periody[:2]]
        if d[0] != d[1]:
            rez.append(_n("П-01", STOP, 1, "периоды разной длины: %d и %d дней" % tuple(d), period))
    return rez


def _zadelo(o, kalendar):
    """События Google, которые задели сравнение: [(событие, куда попало)]."""
    if not kalendar or not o.periody:
        return []
    m, sobytiya = kalendar
    posle, do = max(o.periody[:2]), min(o.periody[:2]) if len(o.periody) > 1 else None
    nuzhno = {k for k, r in (("pokazy", r"показ|средн\w+ (?:позици|мест)"), ("ctr", r"\bctr\b|процент нажат"),
                             ("ai", r"показ\w* в ответ|отчет\w* (?:об ответах )?ии|переход\w* из ответ"), ("brend", r"имен\w* клиник|бренд")) if re.search(r, o.z)}
    rez = []
    for sob in sobytiya:
        o_chem = sob.get("kasaetsya")
        if (o_chem and not nuzhno & set(o_chem)) or (sob.get("strany") and "rus" not in sob["strany"]):
            continue
        kuda = m.kuda_popalo(sob, do, posle, o.data or date.today())
        if kuda:
            rez.append((sob, kuda))
    return rez


def _nazvano(sob, z):
    """Событие названо в отчёте: датой начала или конца либо «обновление» рядом с месяцем."""
    for klyuch in ("s", "po"):
        if sob.get(klyuch):
            g, m, d = sob[klyuch][:10].split("-")
            if re.search(r"(?<!\d)0?%d\.%s(?!\d)|%s-%s-%s" % (int(d), m, g, m, d), z):
                return True
    m = int(sob["s"][5:7])
    return sob["vid"] == "obnovlenie" and bool(re.search(r"обновлени[^\n]{0,60}" + MESYACY[m - 1] + "|" + MESYACY[m - 1] +
                                                         r"[^\n]{0,60}обновлени", z))


def p02(o, kalendar):
    if o.periody and not kalendar:
        return [_n("П-02", VNIMANIE, 1, "календаря событий нет (скилл google-search-console не установлен): помехи периода не проверены")]
    propalo = ["%s (%s), %s" % (sob["tekst"], sob["s"], kuda) for sob, kuda in _zadelo(o, kalendar) if not _nazvano(sob, o.z)]
    if propalo:
        return [_n("П-02", STOP, 1, "сравнение задето, а в отчёте этого нет: %s. Впишите строку «Помехи периода»" % "; ".join(propalo[:6]))]
    return []


NE_CIFRY = ("что делаем", "не делаем", "не проверено")


def p03(o):
    rez = []
    for s in o.shapka + o.stroki:
        if s.razdel and any(x in s.razdel for x in NE_CIFRY):
            continue
        # «гарантия 100 %» в кавычках это слова сайта или нейросети, а не наша цифра
        if not PROCENT.search(re.sub(r"«[^»]*»", "«»", s.t)) or SSYLKA.search(s.t) or CENA.search(s.z) or \
                KORIDOR.search(s.z) and not SDVIG.search(s.z):
            continue
        m = PARA.search(s.t) or S_DO.search(s.z)
        iz = IZ.search(s.t)
        baza = chislo(iz.group(2)) if iz else chislo(m.group(1)) if m else None
        if baza is None and s.zag:
            for h, c in zip(s.zag, s.yach):
                if re.search(r"было|ответов|вопросов|всего|показ|переход", nizh(h)) and re.fullmatch(CHISLO, c):
                    baza = chislo(c)
                    break
        if baza is None:
            rez.append(_n("П-03", STOP, s.n, "процент без «сколько из скольких»", s.t))
        elif baza < MALO:
            rez.append(_n("П-03", STOP, s.n, "проценты при базе %g: напишите сами числа" % baza, s.t))
    return rez


def _pary(s):
    """Пары «было, стало» счётных чисел в строке или в строке таблицы."""
    if s.zag:
        a, b = s.yacheyka(r"^было"), s.yacheyka(r"^стало")
        if a and b and re.fullmatch(CHISLO, a) and re.fullmatch(CHISLO, b) and not NE_SCHETNOE.search(nizh(s.yach[0])):
            return [(chislo(a), chislo(b))]
    rez = []
    for m in list(PARA.finditer(s.t)) + list(S_DO.finditer(s.t)):
        okrug = nizh(s.t[max(0, m.start() - 45):m.end() + 30])
        if SCHETNOE.search(okrug) and not NE_SCHETNOE.search(nizh(s.t[max(0, m.start() - 25):m.end() + 3])):
            rez.append((chislo(m.group(1)), chislo(m.group(2))))
    return rez


def p04(o):
    rez = []
    for s in o.stroki:
        for a, b in _pary(s):
            if a is None or b is None:
                continue
            bolshe = abs(a - b) > razbros(a, b)
            tekst = " ".join(s.yach[1:]) if s.zag else s.t
            z = nizh(tekst)
            if not bolshe and SDVIG.search(z) and not RAZBROS.search(z):
                rez.append(_n("П-04", STOP, s.n, "%g и %g: разница %g, обычный разброс около %.0f. Это «внутри разброса»"
                              % (a, b, abs(a - b), razbros(a, b)), s.t))
            elif bolshe and re.search(r"внутри (?:обычного )?разброс|в пределах разброс|без изменений|ничего не произошло", z):
                rez.append(_n("П-04", STOP, s.n, "%g и %g: разница больше обычного разброса (%.0f), а написано, что изменения нет"
                              % (a, b, razbros(a, b)), s.t))
    return rez


def p05(o):
    rez = []
    skryto = [s for s in o.shapka + o.stroki if NE_PROVERENO.search(s.z) and not (s.razdel and "не проверено" in s.razdel)]
    if not any("не проверено" in r for r in o.razdely):
        rez.append(_n("П-05", STOP, 1, "нет раздела «Не проверено»: перечислите, до чего не дошли, или напишите «Всё проверено»"))
    else:
        spisok = o.v_razdele("не проверено")
        pusto = not spisok or all(VSE_PROVERENO.match(s.z) for s in spisok)
        if pusto and skryto:
            rez.append(_n("П-05", STOP, skryto[0].n, "в «Не проверено» пусто, а в отчёте есть непроверенное", skryto[0].t))
        elif not spisok:
            rez.append(_n("П-05", STOP, o.razdely[next(r for r in o.razdely if "не проверено" in r)], "раздел «Не проверено» пустой"))
    return rez + vse_horosho(o)


def vse_horosho(o):
    return [_n("П-05", STOP, s.n, "«всё хорошо» без числа проверенного: сколько страниц смотрели", s.t)
            for s in o.stroki if VSE_HOROSHO.search(s.z) and not SKOLKO_PROVERENO.search(s.z)]


def p06(o, korotko=False):
    rez = []
    razdel = o.v_razdele("нейросет", "ответы ии")
    if not korotko:
        z = "\n".join(s.z for s in razdel)
        if not razdel:
            if not any("нейросет" in r or "ответы ии" in r for r in o.razdely):
                rez.append(_n("П-06", STOP, 1, "нет раздела «Ответы нейросетей»: замер или одна строка «не снимали»"))
            else:
                rez.append(_n("П-06", STOP, 1, "раздел «Ответы нейросетей» пустой: напишите «не снимали»"))
        elif not NE_SNYATO.search(z) or IZ.search(z):
            for chego, r in (("вопросов", r"вопрос\w*:? *\d|\d+ вопрос"), ("проб", r"проб\w*:? *\d|\d+ проб|по одной пробе|одна проба"),
                             ("даты снимка", r"\d{1,2}\.\d{2}|\d{4}-\d{2}-\d{2}")):
                if not re.search(r, z):
                    rez.append(_n("П-06", STOP, razdel[0].n, "в «Ответах нейросетей» нет числа: %s" % chego
                                  if chego != "даты снимка" else "в «Ответах нейросетей» нет даты снимка", razdel[0].t))
    for s in o.shapka + o.stroki:
        if not NEYROSET.search(s.z) or s.razdel and any(x in s.razdel for x in ("что делаем", "не делаем")):
            continue
        if re.search(r"(?<![\d.,])0\s*%|\bноль\b|нигде (?:нас )?нет|не упоминает(?:ся)? нигде|нас там нет|полностью отсутств", s.z) and \
                not re.search(r"\b0 из \d+|\bноль из \d+", s.z) and not NE_SNYATO.search(s.z):
            rez.append(_n("П-06", STOP, s.n, "ноль без замера: напишите «0 из N вопросов» или «не снимали»", s.t))
        if IZ.search(s.t) or PROCENT.search(s.t):
            if s.zag is None:
                chasti = [c for c in re.split(r"[;.]\s|, а |, но ", s.z) if IZ.search(c) or PROCENT.search(c)]
                for c in chasti:
                    v_nem = [k for k, r in SISTEMY.items() if re.search(r, c)]
                    if len(v_nem) > 1 and len(IZ.findall(c)) + len(PROCENT.findall(c)) < len(v_nem):
                        rez.append(_n("П-06", STOP, s.n, "одно число на несколько систем (%s): считайте каждую отдельно" % ", ".join(v_nem), s.t))
                        break
            if re.search(r"\bapi\b", s.z) and re.search(r"\bокн\w*|вручную|руками|в браузере", s.z) and len(IZ.findall(s.t)) < 2:
                rez.append(_n("П-06", STOP, s.n, "ответы из окна и из API сложены в одно число", s.t))
    return rez


def _dney(m):
    if m.group(4):
        return SLOVA_SROKA[m.group(4)]
    return int(m.group(2) or m.group(1)) * (7 if m.group(3) == "недел" else 1)


def p07(o):
    rez = []
    for s in o.shapka + o.stroki:
        if s.razdel and "не делаем" in s.razdel:
            continue
        m = OBESHCHANIE.search(s.z)
        if m:
            rez.append(_n("П-07", STOP, s.n, "обещание «%s»: обещаем только правки и замер" % m.group(0), s.t))
            continue
        nayden = False
        for fraza in re.split(r"(?<=[.;!?])\s+|\s*\|\s*", s.z):
            if BUDET.search(fraza) and TOCHNO.search(fraza) and not OGOVORKA.search(fraza):
                rez.append(_n("П-07", STOP, s.n, "обещание роста, места или попадания в ответ", s.t))
                nayden = True
                break
            m = SKORO.search(fraza)
            if m and _dney(m) < NEDEL_DO_SUDA and REZULTAT.search(fraza) and re.search(r"увид|будет|\bдаст|дадут|ждем|ждать|получим|замер|оцени|суди", fraza) \
                    and not VNEDRENO.search(fraza) and not re.search(r"\bне\b|нельзя|рано", fraza):
                rez.append(_n("П-07", STOP, s.n, "результат раньше четырёх недель: «%s»" % m.group(0), s.t))
                nayden = True
                break
        if not nayden and s.zag and s.razdel and "что делаем" in s.razdel:
            kogda, kak = s.yacheyka(r"когда|срок") or "", nizh(s.yacheyka(r"как провер|проверк|как увидим") or "")
            d = pervaya_data(kogda)
            plyus = re.search(r"d\s*\+\s*(\d+)|через (\d+) дн", nizh(kogda))
            dney = (d - o.data).days if d and o.data else int(plyus.group(1) or plyus.group(2)) if plyus else None
            if dney is not None and dney < NEDEL_DO_SUDA and REZULTAT.search(kak) and not VNEDRENO.search(kak):
                rez.append(_n("П-07", STOP, s.n, "результат судят через %d дней: раньше четырёх недель можно проверить только, что правка стоит"
                              % dney, s.t))
    return rez


def p08(o):
    rez = []
    for s in o.shapka + o.stroki:
        if s.razdel and "не делаем" in s.razdel or NE_MIF.search(s.z):
            continue
        m = MIF.search(s.z)
        if m and ROST.search(s.z) and PRICHINA.search(s.z):
            rez.append(_n("П-08", STOP, s.n, "рост приписан «%s»: это миф или не доказано, причину даёт только сравнение с нетронутыми страницами"
                          % m.group(0), s.t))
        elif s.razdel and "что делаем" in s.razdel:
            m = MIF_V_PLANE.search(s.z)
            if m:
                rez.append(_n("П-08", STOP, s.n, "в плане то, что не работает: «%s»" % m.group(0), s.t))
    return rez


def p09(o):
    return [_n("П-09", VNIMANIE, s.n, "средняя позиция как результат: её двигает состав запросов, смотрите переходы", s.t)
            for s in o.shapka + o.stroki if SREDNYAYA.search(s.z) and (SDVIG.search(s.z) or PARA.search(s.t) or s.yacheyka(r"^стало"))]


def chisla_dannyh(puti):
    """Файлы и папки выгрузок → (множество чисел строкой с округлениями, сколько файлов)."""
    rez, faylov = set(), 0
    for put in map(Path, puti):
        for f in [put] if put.is_file() else sorted(p for p in put.rglob("*") if p.is_file()) if put.is_dir() else []:
            if f.suffix.lower() not in RASSHIRENIYA or f.stat().st_size > MAKS_FAYL:
                continue
            faylov += 1
            for m in re.finditer(r"\d+(?:\.\d+)?", f.read_text(encoding="utf-8", errors="replace")):
                rez |= vidy(float(m.group(0)))
    return rez, faylov


def vidy(x):
    """Число → как оно может быть записано после округления."""
    return {"%g" % x if x < 1e6 else "%d" % x} | {"%.*f" % (k, x) for k in (0, 1, 2)}


def p10(o, dannye):
    rez = []
    otkuda = nizh(o.pole("откуда цифры") or "")
    for s in o.stroki:
        if s.razdel and any(x in s.razdel for x in NE_CIFRY):
            continue
        yacheyki = [c for c in s.yach[1:] if re.fullmatch(CHISLO, c)] if s.zag else []
        if (ZAYAVKI.search(s.z) or yacheyki and re.search(r"заяв|запис|звонк", nizh(s.yach[0]))) and \
                not ISTOCHNIK_ZAYAVOK.search(s.z) and not ISTOCHNIK_ZAYAVOK.search(otkuda):
            rez.append(_n("П-10", VNIMANIE, s.n, "число заявок без источника: счётчик или слова клиники, иначе «неизвестно»", s.t))
        if dannye is None or SSYLKA.search(s.t):
            continue
        chisla = yacheyki if s.zag else [m.group(1) for m in re.finditer(
            r"(?<![\d.,])(" + CHISLO + r")\s*(?:→|->|(?:клик|показ|переход|визит|заяв))", s.t)]
        for c in dict.fromkeys(chisla):
            x = chislo(c)
            if x is not None and x >= MALO and not vidy(x) & dannye:
                rez.append(_n("П-10", VNIMANIE, s.n, "«%s» нет в выгрузках: это сумма, расчёт или память?" % c, s.t))
    return rez


def p11(o):
    return [_n("П-11", VNIMANIE, n, "у столбца таблицы нет подписи", " | ".join(zag))
            for n, zag, _ in o.tablicy if any(not h for h in zag)]


def p12(o):
    plan = [s for s in o.v_razdele("что делаем") if s.zag]
    if not any("что делаем" in r and "не делаем" not in r for r in o.razdely):
        return [_n("П-12", STOP, 1, "нет раздела «Что делаем» с таблицей работ")]
    if not plan:
        return [_n("П-12", STOP, next(n for r, n in o.razdely.items() if "что делаем" in r), "в «Что делаем» нет таблицы работ")]
    rez = []
    net = [imya for imya, r in PLAN if not any(re.search(r, nizh(h)) for h in plan[0].zag)]
    if net:
        rez.append(_n("П-12", STOP, plan[0].n, "в таблице работ нет столбцов: %s" % ", ".join(net), " | ".join(plan[0].zag)))
    for s in plan:
        pusto = [imya for imya, r in PLAN if imya not in net and PUSTO.match(s.yacheyka(r) or "")]
        if pusto:
            rez.append(_n("П-12", STOP, s.n, "в строке работ не заполнено: %s" % ", ".join(pusto), s.t))
        adres = s.yacheyka(PLAN[0][1])
        if adres and "адрес" not in pusto and not ADRES.search(nizh(adres)):
            rez.append(_n("П-12", STOP, s.n, "«%s» не адрес: укажите страницу" % adres, s.t))
    raboty = [s for s in plan if not REMONT.match(nizh(s.yacheyka("№") or ""))]      # «П-2, ремонт»: срочный ремонт сверх счёта
    if len(raboty) > RABOT_V_PLANE:
        rez.append(_n("П-12", VNIMANIE, raboty[RABOT_V_PLANE].n, "работ %d: больше семи за круг не вносят, оставьте главное" % len(raboty)))
    return rez


def p13(o):
    return [_n("П-13", STOP, s.n, "«%s» без ссылки" % GOVORYAT.search(s.z).group(0), s.t)
            for s in o.shapka + o.stroki if GOVORYAT.search(s.z) and not SSYLKA.search(s.t)]


def p14(o, kalendar):
    if not kalendar or not o.periody:
        return []
    posle = max(o.periody[:2])
    ryadom = []
    for sob in kalendar[1]:
        if sob["vid"] != "obnovlenie" or "discover" in sob.get("kasaetsya", []):
            continue
        s, po = date.fromisoformat(sob["s"]), date.fromisoformat(sob["po"]) if sob.get("po") else o.data or date.today()
        if s <= posle[1] and po + timedelta(days=7) >= posle[0]:
            ryadom.append(sob["tekst"])
    if not ryadom:
        return []
    for s in o.stroki:
        if s.razdel and any(x in s.razdel for x in NE_CIFRY):
            continue
        z = nizh(" ".join(s.yach[1:])) if s.zag else s.z
        if ROST.search(z) and not PREDVARITELNO.search(z) and not RAZBROS.search(z):
            return [_n("П-14", VNIMANIE, s.n, "рост рядом с обновлением (%s): добавьте «предварительно»" % ryadom[-1], s.t)]
    return []


def kalendar_google():
    """(модуль sobytiya, список событий) из скилла google-search-console или None."""
    m = sosedi.modul("google-search-console", "sobytiya")
    if not m:
        return None
    return m, json.loads(Path(m.SPISOK).read_text(encoding="utf-8"))["sobytiya"]


def proverit(tekst, dannye=None, kalendar=None, korotko=False):
    """Текст отчёта → находки. korotko: сообщение руководителю, без шапки, разделов и плана."""
    o = Otchet(tekst)
    if korotko:
        for s in o.shapka:
            s.razdel = "сообщение"
        o.stroki, o.shapka = sorted(o.shapka + o.stroki, key=lambda s: s.n), []
        nah = p03(o) + p04(o) + vse_horosho(o) + p06(o, True) + p07(o) + p08(o) + p09(o) + p13(o)
    else:
        nah = p01(o) + p02(o, kalendar) + p03(o) + p04(o) + p05(o) + p06(o) + p07(o) + p08(o) + p09(o) + p10(o, dannye) + p11(o) \
            + p12(o) + p13(o) + p14(o, kalendar)
    return sorted(nah, key=lambda n: (n["uroven"] != STOP, n["stroka"], n["pravilo"]))


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Проверка отчёта по Google и ответам нейросетей.")
    ap.add_argument("otchet", help="файл отчёта")
    ap.add_argument("--dannye", nargs="+", help="файлы и папки выгрузок, с которыми сверить числа")
    ap.add_argument("--korotko", action="store_true", help="короткое сообщение руководителю: без шапки, разделов и плана")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        tekst = Path(a.otchet).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        print("Отчёт не прочитан: %s" % e, file=sys.stderr)
        return 2
    dannye, faylov = chisla_dannyh(a.dannye) if a.dannye else (None, 0)
    nah = proverit(tekst, dannye, None if a.korotko else kalendar_google(), a.korotko)
    stop = sum(n["uroven"] == STOP for n in nah)
    if a.json:
        print(json.dumps({"stop": stop, "nahodki": nah, "faylov": faylov}, ensure_ascii=False, indent=1))
        return 3 if stop else 0
    sverka = "числа сверены с файлами: %d" % faylov if a.dannye else "числа с выгрузками не сверены, есть ключ --dannye"
    print("Проверка отчёта: стоп %d, внимание %d; %s." % (stop, len(nah) - stop, sverka))
    for n in nah:
        print("  [%s] %s, строка %d: %s" % (n["uroven"], n["pravilo"], n["stroka"], n["chto"]))
        if n["fragment"]:
            print("      %s" % n["fragment"])
    if stop:
        print("Отчёт не отдаём: исправьте «стоп» и запустите ещё раз.")
    return 3 if stop else 0


if __name__ == "__main__":
    sys.exit(main())
