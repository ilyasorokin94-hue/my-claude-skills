"""События Google, из-за которых цифры сдвигаются сами, без правок на сайте.

Виды событий:
  obnovlenie  обновление поиска; живая лента Google Search Status
  sboy        ошибка записи в Search Console или сбой поиска
  schet       с этого дня Google считает иначе
  vydacha     изменилась сама выдача, например в стране включились ответы нейросети
  anons       обновление объявлено, но ещё не началось

Постоянный список лежит рядом в sobytiya.json, он собран по справке Google
(адрес в поле "sboi"). Ленту обновлений скрипт читает сам и держит в кеше сутки.
Нет сети: работаем по списку и говорим, на какое число он верен.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, timedelta

SPISOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sobytiya.json")
LENTA = "https://status.search.google.com/incidents.json"
KESH = "google-lenta.json"
SUTKI = 86400
STAREET = 45                # через столько дней список сбоев пора сверить заново

_MES = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
        "October", "November", "December")
_PO_RUSSKI = ("январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь",
              "октябрь", "ноябрь", "декабрь")
_DATA = re.compile(r"\b(" + "|".join(_MES) + r") (\d{1,2}), (\d{4})\b")
_NAZVANIE = re.compile(r"^(" + "|".join(_MES) + r") (\d{4}) (.+?) update$", re.I)
_VIDY = {"core": "базовое обновление", "spam": "обновление против спама",
         "discover": "обновление рекомендаций Discover", "discover core": "обновление рекомендаций Discover"}
_SBOI = {"serving": "сбой показа выдачи", "indexing": "сбой индексации", "crawling": "сбой обхода",
         "ranking": "сбой ранжирования"}
_PORYADOK = {"sboy": 0, "obnovlenie": 1, "schet": 2, "vydacha": 3, "anons": 4}


def den(tekst: str) -> date:
    return date.fromisoformat(str(tekst)[:10])


def _data_v_tekste(tekst: str) -> str | None:
    m = _DATA.search(tekst)
    if not m:
        return None
    return date(int(m.group(3)), _MES.index(m.group(1)) + 1, int(m.group(2))).isoformat()


def nazvanie(opisanie: str, sluzhba: str = "") -> str:
    """«December 2026 core update» → «базовое обновление, декабрь 2026»."""
    m = _NAZVANIE.match(opisanie.strip())
    if not m:
        return _SBOI.get(sluzhba.lower(), "сбой поиска") if "update" not in opisanie.lower() else opisanie.strip()
    mesyac = _PO_RUSSKI[[x.lower() for x in _MES].index(m.group(1).lower())]
    vid = _VIDY.get(m.group(3).lower(), f"обновление {m.group(3)}")
    return f"{vid}, {mesyac} {m.group(2)}"


def iz_lenty(zapisi: list) -> list:
    """Записи Google Search Status → наши события.

    У обновления поле begin бывает датой анонса, поэтому началом считаем запись
    со словом Released: дату из её текста, а без даты время самой записи.
    """
    rez = []
    for z in zapisi:
        opisanie, sluzhba = z.get("external_desc") or "", z.get("service_name") or ""
        zametki = sorted(z.get("updates") or [], key=lambda u: u.get("when") or "")
        konec = z.get("end")
        for u in zametki:
            tekst = u.get("text") or ""
            if "rollout was complete" in tekst:
                konec = _data_v_tekste(tekst) or u.get("when")
        sob = {"vid": "obnovlenie", "s": None, "po": konec[:10] if konec else None,
               "tekst": nazvanie(opisanie, sluzhba)}
        if "update" in opisanie.lower():
            vyshlo = next((u for u in zametki if re.match(r"\s*(we )?released\b", u.get("text") or "", re.I)), None)
            if vyshlo:
                pervaya = re.split(r"\.\s", vyshlo["text"], maxsplit=1)[0]
                sob["s"] = _data_v_tekste(pervaya) or vyshlo["when"][:10]
            else:
                sob["vid"], sob["po"] = "anons", None
                sob["s"] = (z.get("begin") or (zametki[0]["when"] if zametki else ""))[:10]
            if "discover" in opisanie.lower():
                sob["kasaetsya"] = ["discover"]
        else:
            sob["vid"], sob["s"] = "sboy", (z.get("begin") or "")[:10]
        if sob["s"]:
            rez.append(sob)
    return rez


def vse(kesh: str, zagruzit=None, teper: float | None = None) -> tuple:
    """Все события по датам и строка о том, насколько список свежий.

    zagruzit(адрес) отдаёт разобранный JSON; None значит работать без сети.
    """
    teper = time.time() if teper is None else teper
    with open(SPISOK, encoding="utf-8") as fh:
        zhurnal = json.load(fh)
    sobytiya = [dict(s) for s in zhurnal["sobytiya"]]
    put = os.path.join(kesh, KESH)
    zapisi, kogda = None, None

    def iz_kesha():
        try:
            with open(put, encoding="utf-8") as fh:
                return json.load(fh), os.path.getmtime(put)
        except (OSError, ValueError):
            return None, None

    if os.path.isfile(put) and teper - os.path.getmtime(put) < SUTKI:
        zapisi, kogda = iz_kesha()
    if zapisi is None and zagruzit is not None:
        try:
            zapisi, kogda = zagruzit(LENTA), teper
            os.makedirs(kesh, exist_ok=True)
            with open(put, "w", encoding="utf-8") as fh:
                json.dump(zapisi, fh, ensure_ascii=False)
        except Exception:  # noqa: BLE001  лента не ответила: журнал не повод ронять отчёт
            zapisi, kogda = iz_kesha()
    if isinstance(zapisi, list):
        iz_seti = iz_lenty(zapisi)
        imena = {s["tekst"] for s in iz_seti}
        sobytiya = [s for s in sobytiya if s["tekst"] not in imena] + iz_seti
        svezhest = f"обновления: лента Google на {data_ru(date.fromtimestamp(kogda))}"
    else:
        svezhest = f"лента Google недоступна, обновления по списку на {data_ru(den(zhurnal['sverka']))}"
    vozrast = (date.fromtimestamp(teper) - den(zhurnal["sverka"])).days
    svezhest += f"; сбои счёта: справка Google на {data_ru(den(zhurnal['sverka']))}"
    if vozrast > STAREET:
        svezhest += f", это {vozrast} дн. назад, сверьте заново: {zhurnal['sboi']}"
    sobytiya.sort(key=lambda s: (s["s"], s["tekst"]))
    return sobytiya, svezhest


def data_ru(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def sroki(sob: dict) -> str:
    s = den(sob["s"])
    if sob["vid"] in ("schet", "vydacha"):
        return f"с {data_ru(s)}"
    if sob["vid"] == "anons":
        return f"объявлено {data_ru(s)}"
    if not sob.get("po"):
        return f"с {data_ru(s)}, ещё идёт"
    po = den(sob["po"])
    return data_ru(s) if po == s else f"{data_ru(s)}–{data_ru(po)}"


def dni(sob: dict, segodnya: date) -> tuple:
    """Дни, когда событие двигало цифры: у обновления и сбоя весь срок, у перемены её первый день."""
    s = den(sob["s"])
    if sob["vid"] in ("obnovlenie", "sboy"):
        return s, den(sob["po"]) if sob.get("po") else segodnya
    return s, s


def ryadom(sobytiya: list, nuzhno: set, s: date, po: date, zapas: int = 0, strana: str | None = None,
           segodnya: date | None = None) -> list:
    """События, чьи дни лежат не дальше zapas дней от отрезка s..po. Анонсы не считаем."""
    segodnya, sdvig, rez = segodnya or date.today(), timedelta(days=zapas), []
    for sob in sobytiya:
        o_chem = sob.get("kasaetsya")
        if sob["vid"] == "anons" or (o_chem and not nuzhno & set(o_chem)):
            continue
        if sob.get("strany") and strana and strana.lower() not in sob["strany"]:
            continue
        nachalo, konec = dni(sob, segodnya)
        if nachalo <= po + sdvig and konec >= s - sdvig:
            rez.append(sob)
    return rez


def kuda_popalo(sob: dict, do, posle, segodnya: date) -> str | None:
    """Как событие задело сравнение. do = None, когда период один.

    Перемена счёта или выдачи действует и дальше, поэтому мешает, только если
    случилась внутри: обе половины после неё сравнимы. Сбой и обновление мешают,
    когда их дни попали в любой из периодов.
    """
    s = den(sob["s"])
    if sob["vid"] == "anons":
        return None
    if sob["vid"] in ("schet", "vydacha"):
        nachalo = (do or posle)[0]
        if not nachalo < s <= posle[1]:
            return None
        if do is None:
            return "внутри периода"
        return "между периодами" if s == posle[0] else "внутри второго периода" if s > posle[0] else \
            "внутри первого периода"
    po = den(sob["po"]) if sob.get("po") else segodnya
    v_posle = s <= posle[1] and po >= posle[0]
    if do is None:
        return "попало в период" if v_posle else None
    v_do = s <= do[1] and po >= do[0]
    if v_do and v_posle:
        return "попало в оба периода"
    return "попало в первый период" if v_do else "попало во второй период" if v_posle else None


def preduprezhdeniya(sobytiya: list, do, posle, nuzhno: set, strana: str | None = None,
                     segodnya: date | None = None) -> list:
    """Строки «что могло сдвинуть цифры само», важное сверху.

    nuzhno: о чём отчёт (pokazy, kliki, ai, brend, ctr, discover). Событие без поля
    kasaetsya важно всегда.
    """
    segodnya = segodnya or date.today()
    naydeno = []
    for sob in sobytiya:
        o_chem = sob.get("kasaetsya")
        if o_chem and not nuzhno & set(o_chem):
            continue
        if sob.get("strany") and strana and strana.lower() not in sob["strany"]:
            continue
        kuda = kuda_popalo(sob, do, posle, segodnya)
        if kuda:
            naydeno.append((_PORYADOK[sob["vid"]], sob["s"], f"{sob['tekst']} ({sroki(sob)}), {kuda}"))
    naydeno.sort(key=lambda x: (x[0], x[1]))
    return [x[2] for x in naydeno]


def chistoe_okno(sobytiya: list, segodnya: date) -> tuple | None:
    """Последнее обновление и дни, которые Google советует сравнивать после него.

    Google: подождать минимум неделю после конца обновления и сравнить с
    периодом до его начала. Возвращает (событие, неделя до, неделя после).
    """
    idut = [s for s in sobytiya if s["vid"] == "obnovlenie" and "discover" not in s.get("kasaetsya", [])]
    if not idut:
        return None
    sob = max(idut, key=lambda s: s.get("po") or "9999")
    do = (den(sob["s"]) - timedelta(days=7), den(sob["s"]) - timedelta(days=1))
    if not sob.get("po"):
        return sob, do, None
    po = den(sob["po"])
    return sob, do, (po + timedelta(days=1), po + timedelta(days=7))
