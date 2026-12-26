#!/usr/bin/env python3
"""Гейты ТЗ перед выдачей проекту клиники: «проходит / не проходит / флаг» с доказательством.

Каждый пункт ТЗ (shablony/tz.md) сверяется с журналом правок (поля правки и
карточки пакета ПК-N) и со списком страниц топ-5:

1. Признаки приёмки: поле «Признаки» в ТЗ или журнале, разбирается
   скриптом (lib/priznaki.py). Без них монитор не поставит «Выложено».
2. Условие отката: записано до выкладки (ТЗ, правка или карточка пакета).
3. Контрольные страницы: адреса в карточке пакета или в правке; меньше
   трёх: флаг (суд пакета даст «мало данных»), нет: не проходит.
4. Правка в журнале, один адрес страницы в её заголовке и «Цифра «до»»:
   без них правку не найдут скрипты и замер не с чем сравнить (О-28);
   «Тип и срок» не записан: флаг (сроки по умолчанию).
5. Окна: две правки на одну страницу или на одну группу запросов и
   поисковик в одном окне (в этом ТЗ, кроме правок одного пакета, или
   против открытого окна в журнале); правка страницы пакета до даты
   открытия. Правка контрольной страницы открытого пакета: флаг, на
   маленьком сайте очередь услуг суда не ждёт.
6. Топ-5: на странице топ-5 нельзя менять title, H1, адрес и
   переписывать существующий текст; можно добавить блок ниже первого
   экрана, обновить факты («Тип и срок: факты») и чинить (ремонт).
7. Технические директивы (robots.txt, noindex, X-Robots-Tag, canonical,
   Clean-param, nosnippet, переадресация): только с полями «Справка», «Прогон» и
   «Отметка человека» с датой (предохранитель директив, компас 3).
8. Текст «Должно стать»: proverka_teksta.py (закон, числа против фактов,
   плейсхолдеры); «блок» оттуда не проходит.
Ремонт (раздел «Срочный ремонт» или «Тип и срок: ремонт») не судится
замером: пункты 2–3 и окна для него «не применимо».

Код возврата 3, если хоть один пункт не проходит или в файле не распознано ни
одной правки (тогда ничего и не проверено): ТЗ возвращается автору.

Примеры:
  python proverka_tz.py <база>/seo/razbory/2026-12-14/tz.md
  python proverka_tz.py tz.md --zhurnal zhurnal-pravok.md --top5 yandex-stranicy-14dn.tsv --fakty fakty-kliniki.yaml
"""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import proverka_teksta  # noqa: E402
import sroki_zamerov  # noqa: E402
from lib import priznaki as pr  # noqa: E402
from lib import tablicy  # noqa: E402
from lib import tz as tz_lib  # noqa: E402
from lib import zamer  # noqa: E402

PROHODIT, NE_PROHODIT, FLAG, NE_PRIMENIMO = "проходит", "не проходит", "флаг", "не применимо"
DIREKTIVY = re.compile(r"robots\.txt|\bnoindex\b|\bnofollow\b|x-robots-tag|\bcanonical\b|clean-param|\bdisallow\b|"
                       r"редирект|переадрес|\b30[12]\b|meta\s+robots|склейк|nosnippet|max-snippet|google-extended", re.I)
POLYA_DIREKTIV = ("Что", "Где", "Должно стать", "Блок по библиотеке")
SMENA_ZAGOLOVKA = re.compile(r"\btitle\b|заголов\w*\s+(?:страниц|в\s+поиск|окна)|\bh1\b|адрес\s+страниц|\burl\b|"
                             r"редирект|переезд|смен\w*\s+адрес", re.I)
PUSTO_BYLO = re.compile(r"^\s*[«\"]?\s*(?:блока\s+нет|нет|\u2014|-|пусто|нет\s+блока)\s*[»\"]?\s*\.?\s*$", re.I)
OTMETKA = re.compile(r"\d{4}-\d{2}-\d{2}|\b\d{1,2}\.\d{1,2}\.\d{2,4}\b")
MEDICINA = re.compile(r"показан|противопоказ|осложнен|диагноз|симптом|побочн|реабилитац|анестез|наркоз|"
                      r"заболеван|болезн|воспален|инфекц|беременн|дозировк|препарат", re.I)
V_TZ = sroki_zamerov.V_TZ


def _g(uroven, gate, dokaz):
    return {"uroven": uroven, "geyt": gate, "dokaz": dokaz}


def pole_punkta(punkt, pravka, imya):
    """Поле пункта ТЗ, иначе правки журнала, иначе карточки пакета."""
    znach = (punkt["polya"].get(imya) or "").strip()
    if not znach and pravka is not None:
        znach = sroki_zamerov.pole(pravka, imya)
    return znach


def gruppa(pravka):
    """«Группа и поиск» правки -> (группа, поисковики) или None."""
    if pravka is None:
        return None
    t = pravka["polya"].get("Группа и поиск", "")
    m = re.search(r"«([^»]+)»", t)
    if not m:
        return None
    return m.group(1).strip().lower(), tuple(sroki_zamerov.poiskoviki_v(t) or sroki_zamerov.POISKOVIKI)


def otkrytye_okna(pravki, sost, segodnya, svoi):
    """Журнал -> страницы в открытом окне, группы открытых окон, контрольные страницы открытых пакетов.

    Страницы и группы: ключ -> [(пояснение, пакет)]; правки того же пакета
    друг другу не мешают (пакет судится целиком).

    Окно открыто у правки, которая уже в ТЗ и ещё не выложена, и у выложенной
    правки до даты открытия (28 дней от «робот увидел», не дольше 42 от выкладки).
    Правки этого ТЗ (svoi) не считаются.
    """
    stranicy, gruppy, kontrol = {}, {}, {}
    pakety_otkryty = set()
    for p, s in zip(pravki, sost):
        if p["nomer"] in svoi or s["zakryta"] or s["bez_zamera"]:
            continue
        if s["vylozheno"] and s["otkryta_s"] and s["otkryta_s"] > segodnya:
            pochemu = "на замере до %s" % s["otkryta_s"].isoformat()
        elif not s["vylozheno"] and V_TZ.search(s["status"]):
            pochemu = "в прошлом ТЗ, ещё не выложена"
        else:
            continue
        metka = "%s%s %s" % (s["nomer"], " (" + s["paket"] + ")" if s["paket"] else "", pochemu)
        for a in s["adresa"] + sroki_zamerov.adresa_iz(sroki_zamerov.pole(p, "Страницы пакета")):
            stranicy.setdefault(tablicy.klyuch_adresa(a), []).append((metka, s["paket"]))
        g = gruppa(p)
        if g:
            for pk in g[1]:
                gruppy.setdefault((g[0], pk), []).append((metka, s["paket"]))
        if s["paket"]:
            pakety_otkryty.add(s["paket"])
    for p, s in zip(pravki, sost):
        if s["paket"] in pakety_otkryty:
            tekst = sroki_zamerov.pole(p, "Контрольные страницы") or sroki_zamerov.pole(p, "Контрольные URL")
            for a in sroki_zamerov.adresa_iz(tekst):
                kontrol.setdefault(tablicy.klyuch_adresa(a), s["paket"])
    return stranicy, gruppy, kontrol


def proverit_punkt(punkt, pravka, ctx):
    """Один пункт ТЗ -> список гейтов."""
    g = []
    remont = punkt["vid"] == "remont" or "ремонт" in pole_punkta(punkt, pravka, "Тип и срок").lower()
    v_zhurnale = sroki_zamerov.adres_zagolovka(pravka["nazvanie"]) if pravka else ""
    stranica = punkt["adres"] or v_zhurnale
    klyuch = tablicy.klyuch_adresa(stranica)
    if remont and not stranica:
        g.append(_g(NE_PRIMENIMO, "адрес страницы", "ремонт без страницы"))
    elif not stranica or (pravka and not v_zhurnale and not remont):
        g.append(_g(NE_PROHODIT, "адрес страницы", "в заголовке %s нет одного адреса страницы: монитор и замер правку не найдут"
                    % ("правки %s в журнале" % pravka["nomer"] if stranica else "пункта")))
    else:
        g.append(_g(PROHODIT, "адрес страницы", stranica))

    tekst_pr = pole_punkta(punkt, pravka, "Признаки")
    if not tekst_pr:
        kak = punkt["polya"].get("Как проверить", "").strip()
        g.append(_g(NE_PROHODIT, "признаки приёмки",
                    "нет поля «Признаки»%s: монитор не поставит «Выложено»" % (
                        " (есть «Как проверить» словами: переведи в признаки)" if kak else "")))
    else:
        spisok, oshibki = pr.razobrat(tekst_pr)
        if oshibki or not spisok:
            g.append(_g(NE_PROHODIT, "признаки приёмки", "непонятно скрипту: %s" % "; ".join(oshibki or [tekst_pr])[:200]))
        else:
            g.append(_g(PROHODIT, "признаки приёмки", "%d: %s" % (len(spisok), "; ".join(p["ishodnik"] for p in spisok)[:200])))

    if pravka is None and remont:
        g.append(_g(FLAG, "правка в журнале", "ремонт без блока в журнале: запиши, чтобы монитор и замеры его видели"))
    elif pravka is None:
        g.append(_g(NE_PROHODIT, "правка в журнале",
                    ("%s нет в журнале" % punkt["pravka"] if punkt["pravka"] else "в заголовке нет номера П-N")
                    + ": правку записывают в журнал до выдачи ТЗ"))
    else:
        g.append(_g(PROHODIT, "правка в журнале", pravka["nomer"]))
        cifra = pravka["polya"].get("Цифра «до»", "") or pravka["polya"].get("Цифра до", "")
        if remont:
            g.append(_g(NE_PRIMENIMO, "цифра «до»", "ремонт"))
        elif cifra.strip():
            g.append(_g(PROHODIT, "цифра «до»", cifra[:120]))
        else:
            g.append(_g(NE_PROHODIT, "цифра «до»", "поле «Цифра «до»» пустое: замер не с чем сравнить (О-28)"))
    tip = pole_punkta(punkt, pravka, "Тип и срок")
    if remont:
        g.append(_g(NE_PRIMENIMO, "тип и срок", "ремонт"))
    else:
        g.append(_g(PROHODIT if tip else FLAG, "тип и срок", tip or "не записан: сроки по умолчанию D+14, D+28, D+56"))

    if remont:
        g.append(_g(NE_PRIMENIMO, "условие отката", "ремонт"))
        g.append(_g(NE_PRIMENIMO, "контрольные страницы", "ремонт"))
    else:
        otkat = pole_punkta(punkt, pravka, "Условие отката")
        g.append(_g(PROHODIT if otkat else NE_PROHODIT, "условие отката",
                    otkat[:160] if otkat else "не записано: записывается до выкладки"))
        kontr = pole_punkta(punkt, pravka, "Контрольные страницы") or pole_punkta(punkt, pravka, "Контрольные URL")
        n = len(set(tablicy.klyuch_adresa(a) for a in sroki_zamerov.adresa_iz(kontr)))
        if n >= zamer.MIN_KONTROL:
            g.append(_g(PROHODIT, "контрольные страницы", "%d адресов" % n))
        elif n:
            g.append(_g(FLAG, "контрольные страницы", "%d адресов, нужно %d+: суд пакета даст «мало данных»" % (n, zamer.MIN_KONTROL)))
        else:
            g.append(_g(NE_PROHODIT, "контрольные страницы",
                        "нет адресов контрольных страниц" + (" (есть текст: %s)" % kontr[:80] if kontr else "")))

    if not remont and klyuch:
        konflikty = []
        moy_paket = pravka.get("paket") if pravka else None
        for metka, paket in ctx["na_zamere"].get(klyuch, []):
            if not (paket and paket == moy_paket):
                konflikty.append("страница в открытом окне: %s" % metka)
        if klyuch in ctx["kontrol"]:
            g.append(_g(FLAG, "контроль", "с этой страницей сравнивают пакет %s. Маленький сайт: очередь не ждёт, "
                        "берём, суд сам перестанет с ней сравнивать. Сайт больше: возьми другую услугу или "
                        "дождись суда" % ctx["kontrol"][klyuch]))
        gr = gruppa(pravka)
        if gr:
            for pk in gr[1]:
                for metka, paket in ctx["gruppy"].get((gr[0], pk), []):
                    if not (paket and paket == moy_paket):
                        konflikty.append("группа «%s» %s в открытом окне %s" % (gr[0], pk, metka))
        for drugoy in ctx["punkty"]:
            if drugoy is punkt or drugoy["vid"] not in ("pravka",):
                continue
            dp = ctx["pravki"].get(drugoy["pravka"])
            odin_paket = bool(pravka and dp and pravka.get("paket") and pravka.get("paket") == dp.get("paket"))
            d_klyuch = tablicy.klyuch_adresa(drugoy["adres"] or (sroki_zamerov.adres_zagolovka(dp["nazvanie"]) if dp else ""))
            if d_klyuch and d_klyuch == klyuch and not odin_paket:
                konflikty.append("ещё одна правка этой страницы в ТЗ: %s" % (drugoy["pravka"] or drugoy["zagolovok"][:40]))
            elif gr and not odin_paket and gruppa(dp) and gruppa(dp)[0] == gr[0] and set(gruppa(dp)[1]) & set(gr[1]):
                konflikty.append("группа «%s» и в правке %s (другой пакет)" % (gr[0], drugoy["pravka"]))
        g.append(_g(NE_PROHODIT if konflikty else PROHODIT, "окна", "; ".join(konflikty) or "пересечений нет"))
    elif remont:
        g.append(_g(NE_PRIMENIMO, "окна", "ремонт идёт вне очереди"))

    if ctx["top5"] is None:
        g.append(_g(FLAG, "топ-5", "не проверено: нет списка топ-5 (--top5)"))
    elif klyuch in ctx["top5"]:
        tekst_smeny = " ".join([punkt["polya"].get(x, "") for x in ("Что", "Где")] + [punkt["zagolovok"]])
        bylo = punkt["polya"].get("Было", "")
        meta = [s for s in punkt["polya"].get("Должно стать", "").splitlines()
                if proverka_teksta.META_STROKA.match(s) and proverka_teksta.META_STROKA.match(s).group(1).lower() != "description"]
        menyaet = bool(SMENA_ZAGOLOVKA.search(tekst_smeny) or meta)
        if meta and not SMENA_ZAGOLOVKA.search(tekst_smeny):
            tekst_smeny = meta[0]
        perepis = bool(bylo.strip()) and not PUSTO_BYLO.match(bylo.splitlines()[0] if bylo else "")
        if remont:
            g.append(_g(NE_PRIMENIMO, "топ-5", "страница топ-5, но это ремонт"))
        elif menyaet:
            g.append(_g(NE_PROHODIT, "топ-5", "страница в топ-5: title, H1 и адрес не меняем (%s)" % tekst_smeny.strip()[:100]))
        elif perepis and "факт" not in tip.lower():
            g.append(_g(NE_PROHODIT, "топ-5", "страница в топ-5: существующий текст не переписываем (было: %s)" % bylo[:80]))
        else:
            g.append(_g(PROHODIT, "топ-5", "страница в топ-5, правка добавляет блок или обновляет факты"))
    else:
        g.append(_g(PROHODIT, "топ-5", "страница не в топ-5"))

    tekst_dir = " ".join(punkt["polya"].get(x, "") for x in POLYA_DIREKTIV) + " " + punkt["zagolovok"]
    m = DIREKTIVY.search(tekst_dir)
    if m:
        nedostayet = []
        spravka = punkt["polya"].get("Справка", "").strip()
        if not spravka or not re.search(r"https?://|справк", spravka, re.I):
            nedostayet.append("«Справка» со ссылкой")
        if not punkt["polya"].get("Прогон", "").strip():
            nedostayet.append("«Прогон» по эталонным страницам")
        otm = punkt["polya"].get("Отметка человека", "").strip()
        if not otm or not OTMETKA.search(otm):
            nedostayet.append("«Отметка человека» с именем и датой")
        g.append(_g(NE_PROHODIT if nedostayet else PROHODIT, "директивы",
                    ("директива («%s»), нет: %s" % (m.group(0), ", ".join(nedostayet))) if nedostayet
                    else "Справка, прогон и отметка человека есть"))
    else:
        g.append(_g(NE_PRIMENIMO, "директивы", "директив нет"))

    stalo = punkt["polya"].get("Должно стать", "")
    if stalo.strip():
        kuski = [(punkt["stroka"], s) for s in stalo.splitlines() if s.strip()]
        nah = proverka_teksta.proverit_kuski(kuski, "tz", ctx["fakty"], ctx["stop"])
        bloki = [n for n in nah if n["uroven"] == proverka_teksta.BLOK]
        flagi = [n for n in nah if n["uroven"] != proverka_teksta.BLOK]
        if bloki:
            g.append(_g(NE_PROHODIT, "текст", "; ".join("%s: «%s»" % (n["pravilo"], n["fragment"][:60]) for n in bloki)[:300]))
        elif flagi:
            g.append(_g(FLAG, "текст", "; ".join(n["pravilo"] for n in flagi)[:300]))
        else:
            g.append(_g(PROHODIT, "текст", "закон, плейсхолдеры, числа"))
    vrach = pole_punkta(punkt, pravka, "Вычитал врач")
    m_med = MEDICINA.search(stalo)
    if m_med:
        g.append(_g(PROHODIT if vrach else FLAG, "вычитал врач",
                    vrach or "в тексте медицинские утверждения («%s…»), поля «Вычитал врач» нет: до выкладки к врачу клиники"
                    % stalo[m_med.start():m_med.start() + 40].replace("\n", " ")))
    return g


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Гейты ТЗ перед выдачей проекту клиники.")
    ap.add_argument("tz", help="seo/razbory/ГГГГ-ММ-ДД/tz.md")
    ap.add_argument("--zhurnal", help="журнал правок (по умолчанию seo/zhurnal-pravok.md рядом с razbory/)")
    ap.add_argument("--top5", help="страницы топ-5: таблица с позицией или список адресов")
    ap.add_argument("--fakty", help="факты клиники для проверки чисел (по умолчанию seo/fakty-kliniki.yaml рядом с razbory/)")
    ap.add_argument("--stop-list", help="стоп-лист клиники: слово или фраза в строке")
    ap.add_argument("--segodnya", help="дата ГГГГ-ММ-ДД (по умолчанию дата папки ТЗ или сегодня)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    put_tz = Path(a.tz)
    segodnya = tablicy.data_iz(a.segodnya) if a.segodnya else (tablicy.data_iz(put_tz.parent.name) or date.today())
    seo = put_tz.resolve().parent.parent.parent
    put_zh = Path(a.zhurnal) if a.zhurnal else seo / "zhurnal-pravok.md"
    put_f = Path(a.fakty) if a.fakty else seo / "fakty-kliniki.yaml"
    pravki, _ = sroki_zamerov.razobrat_vse(put_zh.read_text(encoding="utf-8")) if put_zh.exists() else ([], {})
    sost = [sroki_zamerov.sostoyanie(p, segodnya) for p in pravki]
    punkty = tz_lib.razobrat(put_tz.read_text(encoding="utf-8"))
    po_nomeru = {p["nomer"]: p for p in pravki}
    svoi = {p["pravka"] for p in punkty if p["pravka"]}
    na_zamere, gruppy, kontrol = otkrytye_okna(pravki, sost, segodnya, svoi)
    ctx = {"segodnya": segodnya, "na_zamere": na_zamere, "gruppy": gruppy, "kontrol": kontrol,
           "top5": tablicy.top5(a.top5) if a.top5 else None, "punkty": punkty, "pravki": po_nomeru,
           "fakty": put_f.read_text(encoding="utf-8") if a.fakty or put_f.exists() else None,
           "stop": [s.strip() for s in Path(a.stop_list).read_text(encoding="utf-8").splitlines()
                    if s.strip() and not s.startswith("#")] if a.stop_list else []}
    rez = []
    for punkt in punkty:
        if punkt["vid"] not in ("pravka", "remont"):
            continue
        if punkt["vid"] == "remont" and not any(v.strip() for v in punkt["polya"].values()):
            continue  # пустой раздел ремонта из шаблона
        rez.append({"punkt": punkt["zagolovok"], "stroka": punkt["stroka"], "pravka": punkt["pravka"],
                    "geyty": proverit_punkt(punkt, po_nomeru.get(punkt["pravka"]), ctx)})
    ne_prohodyat = [r for r in rez if any(x["uroven"] == NE_PROHODIT for x in r["geyty"])]
    if a.json:
        print(json.dumps({"tz": str(put_tz), "zhurnal": str(put_zh), "punkty": rez,
                          "ne_prohodyat": len(ne_prohodyat), "ne_raspoznano": not rez}, ensure_ascii=False, indent=1))
    else:
        if not put_zh.exists():
            print("Журнала %s нет: правки и окна не проверены." % put_zh)
        print("Гейты ТЗ %s: пунктов %d, не проходят %d." % (put_tz, len(rez), len(ne_prohodyat)))
        for r in rez:
            plohie = [x for x in r["geyty"] if x["uroven"] in (NE_PROHODIT, FLAG)]
            itog = NE_PROHODIT if any(x["uroven"] == NE_PROHODIT for x in r["geyty"]) else PROHODIT
            print("  %s (стр. %d): %s" % (r["punkt"][:80], r["stroka"], itog))
            for x in plohie:
                print("    [%s] %s: %s" % (x["uroven"], x["geyt"], x["dokaz"]))
        if ne_prohodyat:
            print("ТЗ не уходит проекту: поправить пункты выше (модуль 04, «Перед тем как отдать»).")
        elif not rez:
            print("ТЗ не проверено: ни одной правки не распознано. Нужны заголовки «## П-N · /адрес/» "
                  "или «## Срочный ремонт» (shablony/tz.md).")
    return 3 if ne_prohodyat or not rez else 0


if __name__ == "__main__":
    sys.exit(main())
