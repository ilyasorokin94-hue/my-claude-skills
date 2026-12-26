"""Признаки приёмки правки: что должно быть видно на странице после выкладки.

Поле «Признаки» в ТЗ и журнале правок пишется для скрипта, а «Как
проверить» для человека. Признаки через точку с запятой:

  Признаки: title «Имплантация зубов в Городе: цена от 30 000 ₽»; h1 «Имплантация зубов»;
            текст «Что входит в цену»; нет «Акция до 1 марта»; ссылка в тексте /ceny/

Каждый признак до правки неверен, иначе по нему не узнать, что её внесли.
«код 200» и «показ в поиске разрешён» нужны, когда чиним закрытую страницу.

Виды:
  title «…», h1 «…», description «…»   совпадает целиком (регистр, ё и пробелы не важны);
  title содержит «…» (и для h1, description)   содержит фрагмент;
  текст «…»          фрагмент есть в тексте страницы;
  нет «…»            фрагмента в тексте страницы нет (старый текст убран);
  ссылка /адрес/     на странице есть ссылка на этот адрес, меню тоже считается;
  ссылка в тексте /адрес/   ссылка стоит в самом тексте, не в меню, шапке и подвале;
  телефон ссылкой +7 495 000-00-00   номер нажимается (tel:); без номера: любой телефон;
  показ в поиске разрешён   в коде и ответе сервера нет noindex;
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
    "ссылка": "ssylka", "ссылка на": "ssylka", "ссылка в тексте": "ssylka_teksta",
    "телефон": "telefon", "телефон ссылкой": "telefon", "показ в поиске": "pokaz", "показ в поиске разрешен": "pokaz",
    "canonical": "canonical", "код": "kod",
}
BEZ_ZNACHENIYA = ("telefon", "pokaz")
ZAPRET_POKAZA = re.compile(r"\bno(?:index|ne)\b")
SHABLON = re.compile(
    r"^\s*(title|h1|description|текст|нет\s+текста|нет|ссылка(?:\s+(?:на|в\s+тексте))?|"
    r"телефон(?:\s+ссылкой)?|показ\s+в\s+поиске(?:\s+разреш[её]н)?|canonical|код)\b\s*"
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
        slovo = re.sub(r"\s+", " ", m.group(1).lower().replace("ё", "е"))
        vid = VIDY[slovo]
        znach = m.group(3).strip()
        mk = KAVYCHKI.match(znach)
        if mk:
            znach = mk.group(1)
        if not znach and vid not in BEZ_ZNACHENIYA or vid == "pokaz" and znach:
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


def _nomer(tekst):
    """Последние десять цифр номера: +7 и 8 впереди это один и тот же телефон."""
    return re.sub(r"\D", "", tekst or "")[-10:]


def fragmenty_teksta(priznaki):
    return [p["znachenie"] for p in priznaki if p["vid"] == "tekst"]


# Заглушка «Подождите» или пустой ответ: старого текста там нет, но и правка не внесена. Нашли новый текст: страница настоящая.
SLOV_ZAGLUSHKI = 50
SODERZHANIE = ("title", "h1", "description", "tekst")


def proverit(priznaki, stranica):
    """Признаки против страницы (строка sverka_stranic.proverit с текстом).

    Возвращает список {"priznak", "ok" (True, False или None, если проверить
    нечем), "fakt"}. None не равно «нет»: страница не открылась или текста нет.
    """
    rez = []
    kod = str(stranica.get("itog_kod") or stranica.get("kod") or "")
    otkrylas = kod == "200"
    tekst = stranica.get("_tekst")
    for p in priznaki:
        ssylki = stranica.get("_ssylki")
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
        elif vid == "pokaz":
            zapret = stranica.get("robots") or ""
            ok = not ZAPRET_POKAZA.search(zapret.lower())
            fakt = "запрета нет" if ok else "запрет: %s" % zapret
        elif vid == "telefon":
            nomera = stranica.get("_telefony")
            if nomera is None:
                fakt = "ссылки страницы не сняты"
            else:
                ok = any(_nomer(n) == _nomer(znach) for n in nomera) if znach else bool(nomera)
                fakt = "телефон ссылкой %s" % ("есть" if ok else "не найден")
        elif vid in ("ssylka", "ssylka_teksta"):
            if vid == "ssylka_teksta":
                ssylki = stranica.get("_ssylki_teksta")
            if ssylki is None:
                fakt = "ссылки страницы не сняты"
            else:
                cel = tablicy.klyuch_adresa(znach)
                ok = any(tablicy.klyuch_adresa(s) == cel for s in ssylki)
                fakt = "ссылка%s %s" % (" в тексте" if vid == "ssylka_teksta" else "", "есть" if ok else "не найдена")
        elif vid == "canonical":
            est = stranica.get("canonical") or ""
            ok = bool(est) and tablicy.klyuch_adresa(est) == tablicy.klyuch_adresa(znach)
            fakt = "canonical «%s»" % est
        rez.append({"priznak": p["ishodnik"], "ok": ok, "fakt": fakt})
    slov = len(re.findall(r"\w+", tekst or ""))
    if slov < SLOV_ZAGLUSHKI and not any(p["vid"] in SODERZHANIE and x["ok"] for p, x in zip(priznaki, rez)):
        for p, x in zip(priznaki, rez):
            if p["vid"] == "net" and x["ok"]:
                x.update(ok=None, fakt="на странице слов %d, похоже на заглушку: открой её глазами" % slov)
    return rez
