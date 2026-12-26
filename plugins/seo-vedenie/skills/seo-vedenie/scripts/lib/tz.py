"""Разбор ТЗ на правки (seo/razbory/ГГГГ-ММ-ДД/tz.md, формат shablony/tz.md).

Пункт ТЗ начинается заголовком второго уровня: «## П-12 (главная) · /адрес/»
(старый вид «## Правка 1 (главная) · П-12 · /адрес/» тоже читается), «##
Срочный ремонт …», «## После выкладки: IndexNow».
Поля пункта: строки «Имя: значение»; строки под полем, начатые с «>»,
и строки-продолжения без своего имени относятся к нему же («Было:»,
«Должно стать:» с цитатой ниже).
"""
import re
from pathlib import Path

POLE = re.compile(r"^([А-ЯЁA-Z][^:\n>]{0,40}):\s*(.*)$")
# Поля бланка shablony/tz.md и прежних заданий. В «Было» и «Должно стать» другая строка с двоеточием
# («Цена импланта: 99 000 ₽») это текст сайта. Тот же список в scripts/proverka_teksta.py; одинаковость держит тест.
POLYA = frozenset((
    "Что", "Зачем", "Пациенту", "Другой поисковик", "Нужен ок", "Нужен ок руководителя", "Блок по библиотеке", "Было",
    "Должно стать", "Где", "Где правим", "Не трогать", "Откуда данные", "Запасной ход", "Как проверить", "Признаки",
    "Вычитал врач", "Справка", "Прогон", "Отметка человека", "Отметка проекта", "Срок", "Тип и срок", "Кто вносит", "Внести до",
    "Статус", "Страница", "Адрес", "Пакет", "ТЗ", "Прогноз", "Группа и поиск", "Цифра до", "Цифра «до»", "Условие отката",
    "Контрольные URL", "Контрольные страницы"))
NOMER = re.compile(r"\b(П-\d+)\b")
ADRES = re.compile(r"https?://[^\s·,;()]+|(?<![\w.])/[^\s·,;()«»]*")
NOMER_V_TZ = re.compile(r"правк[аи]\s*(\d+)", re.I)


def _vid(zagolovok):
    z = zagolovok.lower()
    if "indexnow" in z:
        return "indexnow"
    if "ремонт" in z:
        return "remont"
    if z.startswith("правка") or re.match(r"п-\d+\b", z):
        return "pravka"
    return "drugoe"


def razobrat(tekst):
    """Текст ТЗ -> список пунктов.

    Пункт: {"zagolovok", "vid" (pravka | remont | indexnow | drugoe),
    "nomer_v_tz" (число или None), "pravka" (П-N или None), "adres",
    "polya" {имя: значение}, "stroka" (номер строки заголовка)}.
    """
    punkty, tek, pole_tek, v_kode = [], None, None, False
    for i, s in enumerate(tekst.splitlines(), start=1):
        if s.strip().startswith("```"):
            v_kode = not v_kode
            continue
        if v_kode:
            continue
        if s.startswith("## "):
            zag = s[3:].strip()
            m_n = NOMER.search(zag)
            m_v = NOMER_V_TZ.search(zag)
            chasti = [c.strip() for c in zag.split("·")]
            adres = ""
            for c in chasti[1:]:
                m_a = ADRES.search(c)
                if m_a and not NOMER.fullmatch(c):
                    adres = m_a.group(0)
                    break
            tek = {"zagolovok": zag, "vid": _vid(zag), "nomer_v_tz": int(m_v.group(1)) if m_v else None,
                   "pravka": m_n.group(1) if m_n else None, "adres": adres, "polya": {}, "stroka": i}
            punkty.append(tek)
            pole_tek = None
            continue
        if s.startswith("#"):
            tek, pole_tek = None, None
            continue
        if tek is None:
            continue
        m = POLE.match(s)
        if m and (pole_tek not in ("Было", "Должно стать") or m.group(1).strip() in POLYA):
            pole_tek = m.group(1).strip()
            tek["polya"][pole_tek] = m.group(2).strip()
            continue
        if not s.strip():
            continue
        if pole_tek is not None:
            dob = s.lstrip(">").strip() if s.startswith(">") else s.strip()
            bylo = tek["polya"].get(pole_tek, "")
            tek["polya"][pole_tek] = (bylo + "\n" + dob) if bylo else dob
    return punkty


def najti(punkty, pravka=None, nomer_v_tz=None):
    """Пункт ТЗ по номеру правки П-N, в старых ТЗ ещё и по номеру «Правка N»."""
    for p in punkty:
        if pravka and p["pravka"] == pravka:
            return p
    for p in punkty:
        if nomer_v_tz is not None and p["nomer_v_tz"] == nomer_v_tz:
            return p
    return None


def punkt_po_ssylke(ssylka, seo, pravka=None):
    """Поле журнала «ТЗ: razbory/2026-12-01/tz.md, правка 1» -> (пункт или None, путь к ТЗ или None)."""
    m = re.search(r"[\w./\\-]*tz[\w-]*\.md", ssylka or "")
    if not m:
        return None, None
    put = Path(m.group(0).replace("\\", "/"))
    if not put.is_absolute():
        put = Path(seo) / put
    if not put.exists():
        return None, put
    punkty = razobrat(put.read_text(encoding="utf-8"))
    m_v = NOMER_V_TZ.search(ssylka)
    return najti(punkty, pravka, int(m_v.group(1)) if m_v else None), put
