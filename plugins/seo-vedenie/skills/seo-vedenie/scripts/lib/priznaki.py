"""Признаки приёмки правки: что должно быть видно на странице после выкладки.

Поле «Признаки» в ТЗ и журнале правок пишется для скрипта, а «Как
проверить» для человека. Признаки через точку с запятой:

  Признаки: title «Имплантация зубов в Городе: цена от 30 000 ₽»; h1 «Имплантация зубов»;
            текст «Что входит в цену»; нет «Акция до 1 марта»; ссылка /ceny/; код 200

Виды:
  title «…», h1 «…», description «…»   совпадает целиком (регистр, ё и пробелы не важны);
  title содержит «…» (и для h1, description)   содержит фрагмент;
  текст «…»          фрагмент есть в тексте страницы;
  нет «…»            фрагмента в тексте страницы нет (старый текст убран);
  ссылка /адрес/     на странице есть ссылка на этот адрес;
  canonical /адрес/  canonical ведёт на этот адрес;
  код 200            итоговый код ответа.

Монитор внедрения ставит «Выложено», когда сошлись все признаки; «робот
увидел» берёт из признака title ожидаемый заголовок в индексе.
"""
import re

from . import tablicy

VIDY = {
    "title": "title", "h1": "h1", "description": "description",
    "текст": "tekst", "нет": "net", "нет текста": "net",
    "ссылка": "ssylka", "ссылка на": "ssylka", "canonical": "canonical", "код": "kod",
}
SHABLON = re.compile(
    r"^\s*(title|h1|description|текст|нет\s+текста|нет|ссылка(?:\s+на)?|canonical|код)\b\s*"
    r"(=|:|содержит)?\s*(.*?)\s*$", re.I)
KAVYCHKI = re.compile(r"^[«\"“„']\s*(.*?)\s*[»\"”']$", re.S)


def norm(tekst):
    """Текст для сравнения: нижний регистр, ё как е, один пробел, без кавычек по краям."""
    t = (tekst or "").replace(" ", " ").replace("ё", "е").replace("Ё", "Е").lower()
    t = re.sub(r"\s+", " ", t).strip()
    return t.strip("«»\"“”„' ")


def razbit(tekst):
    """Строку признаков -> куски по «;» вне кавычек."""
    kuski, tek, v_kav = [], [], None
    pary = {"«": "»", '"': '"', "“": "”", "„": "“"}
    for ch in tekst or "":
        if v_kav:
            tek.append(ch)
            if ch == v_kav:
                v_kav = None
            continue
        if ch in pary:
            v_kav = pary[ch]
            tek.append(ch)
            continue
        if ch == ";":
            kuski.append("".join(tek))
            tek = []
            continue
        tek.append(ch)
    kuski.append("".join(tek))
    return [k.strip() for k in kuski if k.strip()]


def razobrat(tekst):
    """Поле «Признаки» -> (список признаков, непонятые куски).

    Признак: {"vid", "rezhim" (ravno | soderzhit), "znachenie", "ishodnik"}.
    """
    priznaki, oshibki = [], []
    for kusok in razbit(tekst):
        m = SHABLON.match(kusok)
        if not m:
            oshibki.append(kusok)
            continue
        slovo = re.sub(r"\s+", " ", m.group(1).lower())
        vid = VIDY[slovo]
        znach = m.group(3).strip()
        mk = KAVYCHKI.match(znach)
        if mk:
            znach = mk.group(1)
        if not znach:
            oshibki.append(kusok)
            continue
        rezhim = "soderzhit" if (m.group(2) or "").lower() == "содержит" or vid in ("tekst", "net") else "ravno"
        if vid == "kod" and not re.fullmatch(r"\d{3}", znach):
            oshibki.append(kusok)
            continue
        priznaki.append({"vid": vid, "rezhim": rezhim, "znachenie": znach, "ishodnik": kusok})
    return priznaki, oshibki


def ozhidaemyy_title(priznaki):
    """Заголовок, который должен оказаться в индексе после правки, или None."""
    for p in priznaki:
        if p["vid"] == "title" and p["rezhim"] == "ravno":
            return p["znachenie"]
    return None


def fragmenty_teksta(priznaki):
    return [p["znachenie"] for p in priznaki if p["vid"] == "tekst"]


def proverit(priznaki, stranica):
    """Признаки против страницы (строка sverka_stranic.proverit с текстом).

    Возвращает список {"priznak", "ok" (True, False или None, если проверить
    нечем), "fakt"}. None не равно «нет»: страница не открылась или текста нет.
    """
    rez = []
    kod = str(stranica.get("itog_kod") or stranica.get("kod") or "")
    otkrylas = kod == "200"
    tekst = stranica.get("_tekst")
    ssylki = stranica.get("_ssylki")
    for p in priznaki:
        vid, znach = p["vid"], p["znachenie"]
        ok, fakt = None, ""
        if vid == "kod":
            ok, fakt = (kod == znach), "код %s" % (kod or "?")
        elif not otkrylas:
            fakt = "страница не открылась (код %s)" % (kod or "?")
        elif vid in ("title", "h1", "description"):
            est = stranica.get(vid) or ""
            fakt = "%s «%s»" % (vid, est[:120])
            ok = norm(znach) in norm(est) if p["rezhim"] == "soderzhit" else norm(znach) == norm(est)
        elif vid in ("tekst", "net"):
            if tekst is None:
                fakt = "текст страницы не снят"
            else:
                est = norm(znach) in norm(tekst)
                ok = est if vid == "tekst" else not est
                fakt = "фрагмент %s" % ("есть" if est else "не найден")
        elif vid == "ssylka":
            if ssylki is None:
                fakt = "ссылки страницы не сняты"
            else:
                cel = tablicy.klyuch_adresa(znach)
                ok = any(tablicy.klyuch_adresa(s) == cel for s in ssylki)
                fakt = "ссылка %s" % ("есть" if ok else "не найдена")
        elif vid == "canonical":
            est = stranica.get("canonical") or ""
            ok = bool(est) and tablicy.klyuch_adresa(est) == tablicy.klyuch_adresa(znach)
            fakt = "canonical «%s»" % est
        rez.append({"priznak": p["ishodnik"], "ok": ok, "fakt": fakt})
    return rez
