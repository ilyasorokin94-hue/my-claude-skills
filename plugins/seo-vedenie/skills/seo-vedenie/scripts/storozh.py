#!/usr/bin/env python3
"""Сторож: что накопилось по сайту к запросу. Первый шаг любого запуска.

Сайт разбираем только по запросу, расписаний и уведомлений нет. Поэтому
сторож не считает опоздавших, а собирает дела, которые созрели, пока сайт не
открывали. По базе клиники он находит:
- замер D+N, который уже можно снять (срок и 3 дня, пока кабинеты догружают
  данные), а в журнале его нет;
- «Робот увидел» не записан: правка выложена 14 дней назад (новая
  страница 7) и робота нет: задача звену 2;
- правки в ТЗ, которые ждут выкладки дольше 14 дней;
- карточки журнала, которых скрипты не видят: в заголовке нет одного адреса,
  нет поля «Пакет» или «Цифры «до»» (модуль 03, «Карточки старого образца»);
- уроки без итога (seo/uroki-vhodyashchie.md, блок «### У-…» с пустым
  «Итог»): их забирает запрос «собери уроки»;
- красное или инцидент в последнем снимке монитора;
- путь сайта (seo/put.tsv, скрипт put_sayta.py): у шага прошёл срок или файл
  пути не читается;
- домен или хостинг, у которых по профилю кончается оплата: сайт исчезнет
  целиком, поэтому это дело, а не сведение.
Сведениями, не делами: сколько дней прошло с последнего разбора, снимка сайта
и отметки на пути, этап и следующий шаг, сколько правок проект вносит за
2 недели (медиана по журналу за 6 недель), что подошло по сроку (отчёт
клинике, пересмотр плана, ответы нейросетей и другое из таблицы «Что подошло
по сроку» в put/README.md; только то, что уже делали хотя бы раз). Что сайт
давно не открывали, не ошибка: так решено. Пометка «ждёт проекта» стоит,
когда дело за выкладкой.

Код возврата: 3 есть что сделать, 0 ничего не накопилось, 2 ошибка вызова.
Сам сторож ничего не отправляет и ничего не меняет.

Примеры:
  python storozh.py --baza <база клиники>
  python storozh.py --spisok <рабочая папка>/seo/spisok-klinik.md      «сводка по сайтам»
"""
import argparse
import json
import re
import statistics
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import put_sayta  # noqa: E402
import sroki_zamerov  # noqa: E402
from lib import tablicy  # noqa: E402

DOPUSK_ZAMERA = 3       # кабинеты догружают последние дни: замер снимаем не раньше срока и 3 дней
VYKLADKA_DNEY = 14      # правка в ТЗ дольше 14 дней: дело за выкладкой
OKNO_VNEDRENIYA = 14    # сколько правок проект вносит за столько дней
OPLATA_DNEY = 30        # домен или хостинг: за столько дней до конца оплаты это уже дело
POVTOR = (              # что повторяем, через сколько дней, какими словами просят
    ("отчёт клинике", 30, "отчёт клинике"),
    ("новая статья", 30, "напиши статью"),
    ("ответы нейросетей", 90, "замер ответов нейросетей"),
    ("ревизия статей", 90, "темы статей"),
    ("доля спроса", 90, "пересмотри план"),
    ("сверка закона", 90, "пересмотри план"),
    ("цифры спроса", 180, "пересмотри план"),
    ("пересмотр плана", 90, "пересмотри план"),
)
DATA_RU = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")
PAPKA_RAZBORA = re.compile(r"^(\d{4}-\d{2}-\d{2})")
PAPKA_MESYACA = re.compile(r"^(\d{4}-\d{2})$")
ITOG_KVARTALA = re.compile(r"^#+\s*Итог квартала", re.M)
ZAKON_SVEREN = re.compile(r"Закон сверен[^:\n]*:\s*(\d{4}-\d{2}-\d{2})")
OPLACHEN = re.compile(r"^\s*-\s*(Домен|Хостинг)[^:\n]*:.*?оплачен[^:\n]*:(.*)$", re.M)
UROK = re.compile(r"^###\s+(У-(\d{2})(\d{2})[-\w]*)\s*:?\s*(.*)$")


def spisok_klinik(put):
    """Таблица шаблона spisok-klinik.md -> [{klinika, baza, etap, otmetki, perenos}]."""
    put = Path(put)
    rez, zagolovok = [], None
    for s in put.read_text(encoding="utf-8").splitlines():
        s = s.strip()
        if not s.startswith("|"):
            zagolovok = None if not s else zagolovok
            continue
        yacheyki = [c.strip() for c in s.strip("|").split("|")]
        if zagolovok is None:
            if any(c.lower() == "база" for c in yacheyki):
                zagolovok = [c.lower() for c in yacheyki]
            continue
        if all(set(c) <= set("-: ") for c in yacheyki):
            continue
        r = dict(zip(zagolovok, yacheyki))
        baza = r.get("база", "").replace("\\", "/")
        if not baza or baza in ("…", "..."):
            continue
        put_bazy = Path(baza) if Path(baza).is_absolute() else put.parent / baza
        otmetki = r.get("отметки", "").strip("`")  # файл пути, который ещё не переехал в базу клиники
        rez.append({"klinika": r.get("клиника", "") or put_bazy.name, "baza": put_bazy, "etap": r.get("этап", ""),
                    "otmetki": put.parent / otmetki if otmetki.endswith(".tsv") else None,
                    "perenos": r.get("перенос", "").strip("`")})
    return rez


def poslednij_razbor(seo):
    papka = Path(seo) / "razbory"
    daty = []
    if papka.is_dir():
        for f in papka.iterdir():
            m = PAPKA_RAZBORA.match(f.name)
            if f.is_dir() and m:
                d = tablicy.data_iz(m.group(1))
                if d:
                    daty.append(d)
    return max(daty) if daty else None


def _pozdnyaya(daty):
    daty = [d for d in daty if d]
    return max(daty) if daty else None


def _iz_imen(papka, vid):
    """Самая поздняя дата ГГГГ-ММ-ДД в именах файлов папки."""
    papka = Path(papka)
    return _pozdnyaya(tablicy.data_iz(f.stem) for f in papka.glob(vid)) if papka.is_dir() else None


def _iz_tablicy(put, *stolbcy):
    """Самая поздняя дата строки, где заполнен хоть один из столбцов. Без столбцов: любая строка."""
    if not Path(put).is_file():
        return None
    _, ryady = tablicy.prochitat(put)
    daty = []
    for r in ryady:
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}
        if not stolbcy or any(r.get(s) for s in stolbcy):
            daty.append(tablicy.data_iz(r.get("data") or r.get("дата") or ""))
    return _pozdnyaya(daty)


def daty_povtora(seo):
    """Когда в последний раз делали то, что повторяется -> {дело: дата или None}."""
    seo = Path(seo)
    profil = seo / "profil.md"
    tekst_profilya = profil.read_text(encoding="utf-8", errors="replace") if profil.is_file() else ""
    zakon = [tablicy.data_iz(d) for d in ZAKON_SVEREN.findall(tekst_profilya)]
    razbory, peresmotry = [], []
    if (seo / "razbory").is_dir():
        for f in (seo / "razbory").iterdir():
            d = tablicy.data_iz(f.name) if f.is_dir() and PAPKA_RAZBORA.match(f.name) else None
            if d:
                razbory.append(d)
                otchet = f / "otchet.md"
                if otchet.is_file() and ITOG_KVARTALA.search(otchet.read_text(encoding="utf-8", errors="replace")):
                    peresmotry.append(d)
    zhurnal, stati, vylozheno = seo / "zhurnal-pravok.md", [], []
    if zhurnal.is_file():
        for p in sroki_zamerov.razobrat(zhurnal.read_text(encoding="utf-8", errors="replace")):
            d = tablicy.data_iz(sroki_zamerov.pole(p, "Выложено") or "")
            if d:
                (stati if (sroki_zamerov.pole(p, "Тип и срок") or "").strip().lower().startswith("статья") else vylozheno).append(d)
    pervaya = min(vylozheno) if vylozheno else None  # ни отчёта, ни статьи ещё не было: срок идёт от первой выкладки
    yadra = []
    if (seo / "dannye").is_dir():
        yadra = [tablicy.data_iz(f.name + "-01") for f in (seo / "dannye").iterdir()
                 if PAPKA_MESYACA.match(f.name) and (f / "yadro.tsv").is_file()]
    return {
        "отчёт клинике": _iz_imen(seo / "otchety", "*.md") or pervaya,
        "новая статья": _pozdnyaya(stati) or pervaya,
        "ответы нейросетей": _iz_imen(seo / "google" / "snimki-otvetov", "*.tsv"),
        "ревизия статей": _iz_tablicy(seo / "stati.tsv"),
        "доля спроса": _iz_tablicy(seo / "snimki.csv", "ya_dolya_10", "g_dolya_10"),
        "сверка закона": _pozdnyaya(zakon),
        "цифры спроса": _pozdnyaya(yadra),
        # пересмотра ещё не было: срок идёт от первого разбора
        "пересмотр плана": _pozdnyaya(peresmotry) or (min(razbory) if razbory else None),
    }


def podoshlo(seo, segodnya):
    """Что подошло по сроку -> [{delo, data, dney, prosyat}], самое давнее первым. Не делали ни разу: молчим."""
    daty = daty_povtora(seo)
    rez = [{"delo": delo, "data": daty[delo].isoformat(), "dney": (segodnya - daty[delo]).days, "prosyat": slova}
           for delo, srok, slova in POVTOR if daty.get(delo) and (segodnya - daty[delo]).days >= srok]
    return sorted(rez, key=lambda r: -r["dney"])


def _vse_daty(tekst):
    """Все даты строки: ГГГГ-ММ-ДД и ДД.ММ.ГГГГ."""
    troyki = [(g, m, d) for g, m, d in tablicy.DATA_ISO.findall(tekst)]
    troyki += [(g, m, d) for d, m, g in DATA_RU.findall(tekst)]
    daty = []
    for g, m, d in troyki:
        try:
            daty.append(date(int(g), int(m), int(d)))
        except ValueError:
            pass
    return daty


def oplata(seo, segodnya):
    """Конец оплаты домена и хостинга по профилю -> дела. Даты нет или она далеко: пусто."""
    profil = Path(seo) / "profil.md"
    if not profil.is_file():
        return []
    dela = []
    for chto, hvost in OPLACHEN.findall(profil.read_text(encoding="utf-8", errors="replace")):
        d = _pozdnyaya(_vse_daty(hvost))
        if not d or (d - segodnya).days > OPLATA_DNEY:
            continue
        ostalos = (d - segodnya).days
        dela.append({"vid": "оплата", "dney": -ostalos if ostalos < 0 else None, "derzhit": "клиника",
                     "tekst": "%s: оплачен до %s, %s" % (
                         chto.lower(), d.isoformat(),
                         "осталось %d дн.: напомнить клинике" % ostalos if ostalos >= 0
                         else "срок прошёл %d дн. назад: узнать новую дату и записать в профиль" % -ostalos)})
    return dela


def data_uroka(dd, mm, tekst, segodnya):
    """Дата урока: первая полная дата в тексте блока, иначе ДДММ из номера (год ближайший прошедший)."""
    m = DATA_RU.search(tekst)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    d = tablicy.data_iz(tekst)
    if d:
        return d
    try:
        d = date(segodnya.year, int(mm), int(dd))
    except ValueError:
        return None
    return d if d <= segodnya else date(segodnya.year - 1, int(mm), int(dd))


def uroki(seo, segodnya):
    """Блоки «### У-…» без итога -> [{nomer, nazvanie, data, dorozhka}]."""
    put = Path(seo) / "uroki-vhodyashchie.md"
    if not put.exists():
        return []
    rez, tek, telo = [], None, []

    def zakryt():
        if tek is None:
            return
        tekst = "\n".join(telo)
        itog = re.search(r"^Итог:\s*(.*)$", tekst, re.M)
        if itog and itog.group(1).strip():
            return
        dor = re.search(r"^Дорожка:\s*(.*)$", tekst, re.M)
        tek["data"] = data_uroka(tek["dd"], tek["mm"], tekst, segodnya)
        tek["dorozhka"] = "маршрут" if dor and "маршрут" in dor.group(1) else "знание"
        rez.append(tek)

    for s in put.read_text(encoding="utf-8").splitlines():
        m = UROK.match(s)
        if m:
            zakryt()
            tek, telo = {"nomer": m.group(1), "dd": m.group(2), "mm": m.group(3), "nazvanie": m.group(4)}, []
        elif s.startswith("#"):
            zakryt()
            tek = None
        elif tek is not None:
            telo.append(s)
    zakryt()
    return rez


def monitor(seo):
    """Последний снимок монитора -> (дата или None, тревога в нём, путь)."""
    papka = Path(seo) / "dannye" / "monitor"
    if not papka.is_dir():
        return None, False, None
    svodki = sorted(f for f in papka.glob("*.json") if re.match(r"^\d{4}-\d{2}-\d{2}\.json$", f.name))
    snimki = sorted(f for f in papka.glob("*.tsv") if re.match(r"^\d{4}-\d{2}-\d{2}\.tsv$", f.name))
    if not snimki:
        return None, False, None
    d = tablicy.data_iz(snimki[-1].name)
    trevoga = False
    if svodki and svodki[-1].stem == snimki[-1].stem:
        try:
            with open(svodki[-1], encoding="utf-8") as f:
                trevoga = bool(json.load(f).get("trevoga"))
        except (OSError, ValueError):
            pass
    return d, trevoga, snimki[-1]


def propusknaya(sost, segodnya, okon=3):
    """Выложенные правки за последние окна по 14 дней -> (медиана, по окнам от свежего)."""
    po_oknam = []
    for i in range(okon):
        konec = segodnya - timedelta(days=OKNO_VNEDRENIYA * i)
        nachalo = konec - timedelta(days=OKNO_VNEDRENIYA - 1)
        po_oknam.append(sum(1 for s in sost if s["vylozheno"] and nachalo <= s["vylozheno"] <= konec))
    return statistics.median(po_oknam), po_oknam


def do_otkrytiya(seo):
    """Новый сайт (вход «б»), шаг открытия ещё не закрыт: монитору не на что смотреть."""
    try:
        d = put_sayta.istochnik()
        shapka, ryady = put_sayta.prochitat_i_proverit(d, Path(seo) / "put.tsv")
    except (put_sayta.OshibkaPuti, UnicodeDecodeError, OSError):
        return False
    return shapka["вход"] == "б" and not put_sayta.zakryt_shag(d, ryady, "3.8")


def put_kliniki(seo, segodnya):
    """Путь сайта -> (дела, строки сведений). Файла пути нет: сведения об этом."""
    put = Path(seo) / "put.tsv"
    if not put.exists():
        uzhe = put_sayta.uzhe_vedyotsya(put)
        return ([{"vid": "путь", "dney": None, "derzhit": "агент", "tekst": uzhe}], []) if uzhe else (
            [], ["путь сайта не заведён (seo/put.tsv)"])
    d = put_sayta.istochnik()
    try:
        shapka, ryady = put_sayta.prochitat_i_proverit(d, put)
    except (put_sayta.OshibkaPuti, UnicodeDecodeError) as e:
        prichina = " ".join(str(e).split("\n")[1:]).strip(" -") or str(e)
        return [{"vid": "путь", "dney": None, "derzhit": "агент",
                 "tekst": "файл пути не читается: %s" % prichina[:200]}], []
    s = put_sayta.sostoyanie(d, shapka, ryady, segodnya)
    dela = [{"vid": "путь", "dney": k["prosrochen_dney"], "derzhit": k["derzhit"],
             "tekst": "шаг пути %s" % put_sayta.strokoy(k)} for k in s["prosrocheno"]]
    sled = s["sleduyushchiy"]
    sved = ["путь: этап %s «%s», следующий шаг %s" % (
        s["etap"]["kod"], s["etap"]["imya"], "%s %s" % (sled["shag"], sled["imya"]) if sled else "нет, ждём ответов")]
    if s["otmetka"]:
        sved.append("последняя отметка на пути %s, %d дн. назад" % (s["otmetka"], s["otmetka_dney"]))
    return dela, sved


def sozrevshie_zamery(sost, segodnya):
    """Замеры, которые можно снять -> {(n, поисковик): [(дата, «П-5 /a/» или «ПК-1 (П-1 /a/, П-2 /b/)»)]}.

    Пакет судим целиком: срок считаем от страницы, которую робот увидел последней.
    Одну из страниц робот ещё не видел: пакет не созрел.
    """
    otkrytye = [s for s in sost if s["vylozheno"] and not s["zakryta"] and not s["bez_zamera"]]
    gruppy = {}
    for s in otkrytye:
        gruppy.setdefault(s["paket"] or s["nomer"], []).append(s)
    rez = {}
    for imya, svoi in gruppy.items():
        for n, pk in sorted({(n, pk) for s in svoi for n, pk, _ in s["pora_po"]}):
            nuzhny = [s for s in svoi if pk in s["poiskoviki"] and n in s["dni"]]
            daty = [s["robot"].get(pk) for s in nuzhny]
            if None in daty:
                continue
            s_daty = max(daty) + timedelta(days=n + DOPUSK_ZAMERA)
            if s_daty <= segodnya:
                spisok = ", ".join("%s %s" % (s["nomer"], s["stranica"]) for s in nuzhny)
                rez.setdefault((n, pk), []).append((s_daty, "%s (%s)" % (imya, spisok) if svoi[0]["paket"] else spisok))
    return rez


def pravki_zhurnala(seo, segodnya):
    """Журнал правок -> (дела, строки сведений). Одинаковые дела собраны в одну строку с номерами правок."""
    put = Path(seo) / "zhurnal-pravok.md"
    if not put.exists():
        return [], []
    pravki = sroki_zamerov.razobrat(put.read_text(encoding="utf-8"))
    sost = [sroki_zamerov.sostoyanie(p, segodnya) for p in pravki]
    if not sost:
        return [], []
    robot, vykladka = [], []
    for s in sost:
        if s["zakryta"] or s["bez_zamera"]:
            continue
        if s["zveno2"] and s["adres"]:  # без адреса искать нечего: сначала карточка
            robot.append((max(s["zhdem_robota"].values()), s))
        if s["zhdet_dney"] is not None and s["zhdet_dney"] > VYKLADKA_DNEY:
            vykladka.append((s["zhdet_dney"], s))
    dela = []
    for (n, pk), ryad in sorted(sozrevshie_zamery(sost, segodnya).items()):
        dela.append({"vid": "замер", "dney": (segodnya - min(d for d, _ in ryad)).days, "derzhit": "агент",
                     "tekst": "замер D+%d %s можно снять: %s" % (
                         n, pk, "; ".join("%s с %s" % (chto, d.isoformat()) for d, chto in sorted(ryad)))})
    if robot:
        dela.append({"vid": "робот", "dney": max(d for d, _ in robot), "derzhit": "агент",
                     "tekst": "«Робот увидел» нет после выкладки, до %d дн.: %s: звено 2" % (
                         max(d for d, _ in robot), ", ".join("%s %s (%s)" % (
                             s["nomer"], s["stranica"], ", ".join(s["zhdem_robota"])) for _, s in robot))})
    if vykladka:
        dela.append({"vid": "выкладка", "dney": max(d for d, _ in vykladka), "derzhit": "проект",
                     "tekst": "в ТЗ и не выложено, до %d дн., правок %d: %s" % (
                         max(d for d, _ in vykladka), len(vykladka),
                         ", ".join("%s %s" % (s["nomer"], s["stranica"]) for _, s in vykladka))})
    probely = {}
    for p, s in zip(pravki, sost):
        net = sroki_zamerov.probely_kartochki(p, s)
        if net:
            probely.setdefault(", ".join(net), []).append(s["nomer"])
    if probely:
        dela.append({"vid": "карточки", "dney": None, "derzhit": "агент",
                     "tekst": "карточек журнала с пробелами %d, скрипты такие правки не находят или не судят. "
                              "Допиши: %s (модуль 03, «Карточки старого образца»)" % (
                         sum(len(n) for n in probely.values()),
                         "; ".join("%s: %s" % (", ".join(n), chego) for chego, n in probely.items()))})
    med, okna = propusknaya(sost, segodnya)
    return dela, ["проект вносит за 2 недели правок: медиана %g (по окнам от свежего: %s)" % (
        med, ", ".join(str(c) for c in okna))]


def proverit_kliniku(klinika, segodnya):
    """База клиники -> {klinika, nakopilos: [...], svedeniya: [...], zhdyot_proekta}."""
    seo = Path(klinika["baza"]) / "seo"
    rez = {"klinika": klinika["klinika"], "baza": str(klinika["baza"]), "nakopilos": [], "svedeniya": [],
           "zhdyot_proekta": False}
    dela, sv = rez["nakopilos"], rez["svedeniya"]
    pauza = (klinika.get("etap") or "").lower().startswith("пауза")
    if not seo.is_dir():
        dela.append({"vid": "база", "dney": None, "derzhit": "агент",
                     "tekst": "нет папки seo/ в %s: начни со знакомства; сайта ещё нет: первый день по "
                              "put/novyy-sayt.md" % klinika["baza"]})
        return rez
    if pauza:
        sv.append("клиника на паузе: путь не смотрим")

    d_mon, trevoga, put_mon = monitor(seo)
    if trevoga:
        dela.append({"vid": "красное", "dney": (segodnya - d_mon).days, "derzhit": "агент",
                     "tekst": "в снимке сайта %s красное или инцидент: %s" % (d_mon.isoformat(), put_mon.with_suffix(".json"))})
    dela += oplata(seo, segodnya)
    dela_zhurnala, sved_zhurnala = pravki_zhurnala(seo, segodnya)
    dela += dela_zhurnala
    otkrytye = uroki(seo, segodnya)
    if otkrytye:
        daty = [u["data"] for u in otkrytye if u["data"]]
        dney = (segodnya - min(daty)).days if daty else None
        marshrut = [u["nomer"] for u in otkrytye if u["dorozhka"] == "маршрут"]
        dela.append({"vid": "уроки", "dney": dney, "derzhit": "агент",
                     "tekst": "уроков без итога %d%s: запрос «собери уроки»%s" % (
                         len(otkrytye), ", старшему %d дн." % dney if dney is not None else "",
                         "; «ок» руководителя ждут %s" % ", ".join(marshrut) if marshrut else "")})
    if not pauza:
        dela_puti, sved_puti = put_kliniki(seo, segodnya)
        dela += dela_puti
        sv += sved_puti

    posledniy = poslednij_razbor(seo)
    sv.append("последний разбор %s, %d дн. назад" % (posledniy.isoformat(), (segodnya - posledniy).days)
              if posledniy else "разборов ещё не было")
    sv.append("снимок сайта от %s, %d дн. назад" % (d_mon.isoformat(), (segodnya - d_mon).days)
              if d_mon else "сайт ещё не открыт, снимать нечего" if do_otkrytiya(seo) else
              "снимка сайта ещё нет: запусти monitor_vnedreniya.py")
    sv += sved_zhurnala
    rez["podoshlo"] = podoshlo(seo, segodnya) if not pauza else []
    if rez["podoshlo"]:
        sv.append("подошло по сроку: " + ", ".join(
            "%s (%d дн. назад, запрос «%s»)" % (x["delo"], x["dney"], x["prosyat"]) for x in rez["podoshlo"]))
    rez["zhdyot_proekta"] = any(x["derzhit"] == "проект" for x in dela)
    return rez


def tekst(rezultaty, segodnya):
    s_delami = [r for r in rezultaty if r["nakopilos"]]
    vsego = sum(len(r["nakopilos"]) for r in rezultaty)
    odna = len(rezultaty) == 1
    stroki = ["Сторож, %s: %s." % (segodnya.isoformat(), "ничего не накопилось" if not vsego else
              "накопилось дел: %d%s" % (vsego, "" if odna else ", клиник с делами %d из %d" % (len(s_delami), len(rezultaty))))]
    for r in rezultaty:
        stroki.append("%s%s:" % (r["klinika"], " (ждёт проекта)" if r["zhdyot_proekta"] else ""))
        stroki += ["  - " + x["tekst"] for x in r["nakopilos"]]
        stroki += ["  (%s)" % s for s in r["svedeniya"]]
    return "\n".join(stroki)


def main(argv=None):
    for potok in (sys.stdout, sys.stderr):
        try:
            potok.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Сторож: замеры, «робот увидел», выкладка, уроки, путь: что накопилось к запросу.")
    ap.add_argument("--baza", nargs="+", help="папка базы клиники, которую разбираем")
    ap.add_argument("--spisok", help="список клиник агентства (shablony/spisok-klinik.md): сводка по всем")
    ap.add_argument("--segodnya", help="дата ГГГГ-ММ-ДД (по умолчанию сегодня)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not a.spisok and not a.baza:
        ap.error("нужен --baza или --spisok")
    segodnya = tablicy.data_iz(a.segodnya) if a.segodnya else date.today()
    if segodnya is None:
        ap.error("--segodnya: нужна дата ГГГГ-ММ-ДД")
    kliniki = spisok_klinik(a.spisok) if a.spisok else []
    kliniki += [{"klinika": Path(b).resolve().name, "baza": Path(b), "etap": ""} for b in a.baza or []]
    rezultaty = [proverit_kliniku(k, segodnya) for k in kliniki]
    if a.json:
        print(json.dumps({"segodnya": segodnya.isoformat(), "kliniki": rezultaty}, ensure_ascii=False, indent=1, default=str))
    else:
        print(tekst(rezultaty, segodnya))
    return 3 if any(r["nakopilos"] for r in rezultaty) else 0


if __name__ == "__main__":
    sys.exit(main())
