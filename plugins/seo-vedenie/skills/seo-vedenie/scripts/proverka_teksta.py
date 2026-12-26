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
  внести в реестр с источником. Файла фактов нет: флаг «не сверено»;
- плейсхолдеры: [цена], {город}, XXX, TODO, «N ₽», «???». «[уточнить]» в
  черновике норма, в ТЗ и на сайте значит «не готово»;
- суммы цен («итого», «в сумме», «под ключ за»): флаг, складывать цены
  можно, только если клиника так продаёт;
- стоп-лист клиники (--stop-list, слово или фраза в строке);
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
import json
import re
import sys
from pathlib import Path

BLOK, FLAG_YURISTU, FLAG, MOZHNO = "блок", "флаг юристу", "флаг", "можно с подтверждением"
TITLE_MAX, DESCRIPTION_MAX = 70, 160
# Пороги повторов сняты 26.12.2026 с 79 страниц стоматологий (данные PR-CY, CC BY 4.0, https://pr-cy.ru/news/p/10760-ai-citations-alice-google-research). Это не норма поисковика.
POVTOR_SLOV, POVTOR_DOLYA, GOROD_DOLYA, GOROD_RAZ = 200, 0.07, 0.01, 4

# (метка, регулярное выражение, статья, основа для подтверждения фактами или None)
ZAKON = (
    ("«лучший»", r"\bлучш(?:ий|ая|ее|ие|его|ей|их|им|ими|ую)\b", "ст. 5", None),
    ("«№ 1», «первый»", r"№\s*1\b|номер\s+(?:один|1)\b|\bпервы[йея]\s+в\s+(?:город|регион|росси|област)", "ст. 5", None),
    ("превосходная степень", r"\bсам(?:ый|ая|ое|ые|ого|ой|ых)\s+(?:эффективн|безопасн|над[её]жн|современн|лучш|"
                             r"качественн|опытн|известн|низк|доступн|выгодн)", "ст. 5", None),
    ("«гарантия»", r"\bгарант(?:ия|ии|ию|ией|ируем|ирует|ированн\w*|ировать)\b", "ст. 5, для медизделий ст. 24", "гарант"),
    ("«100 %»", r"\b100\s*%|стопроцентн", "ст. 5, для медизделий ст. 24", None),
    ("«без боли»", r"\bбез\s+боли\b|безболезненн\w*", "ст. 5 и 24", None),
    ("«бесплатно»", r"\bбесплатн\w*", "ст. 5", "бесплатн"),
    ("«вылечим», излечение", r"\bвылеч(?:им|ат|у|ит)\b|\bизлечени\w*|\bизлеч(?:им|ат|ит)\b|навсегда\s+избав|избави\w*\s+навсегда",
     "ст. 24", None),
    ("«безопасно»", r"\bбезопасн(?:ый|ая|ое|о|а|ы|ые|ого|ой|ых)\b|\bабсолютно\s+безопасн", "ст. 5, для медизделий ст. 24", "безопасн"),
    ("без противопоказаний и побочных", r"\bбез\s+(?:противопоказ|побочн|осложнен|риск)\w*", "ст. 5, для медизделий ст. 24", None),
    ("исключительность", r"\bуникальн\w+\s+(?:метод|методик|технолог|подход)|не\s+имеет\s+аналог|\bединственн\w+\s+в\s+(?:город|регион)",
     "ст. 5", None),
    ("благодарности пациентов", r"благодар\w*\s+(?:наш\w*\s+)?пациент|пациенты\s+благодар", "ст. 24", None),
)
PLACEHOLDER = re.compile(
    r"\[(?!уточнить\])[^\]\n]{1,40}\](?!\()|\{[^}\n]{1,40}\}|\b(?:XX+|ХХ+|NN+|TODO|TBD)\b|lorem\s+ipsum|"
    r"\bN\s*(?:₽|руб)|\?{2,}", re.I)
UTOCHNIT = re.compile(r"\[уточнить\]", re.I)
SUMMA = re.compile(r"\bитого\b|\bв\s+сумме\b|общая\s+стоимость|всего\s+за\b|в\s+общей\s+сложности|под\s+ключ\s+за", re.I)
CHISLO = re.compile(r"(?<![\w.,/-])(\d{1,3}(?:[  ]\d{3})+|\d+)(?:[.,](\d+))?(?![\w.]*\d)")
EDINICA = re.compile(r"^\s*(?:₽|руб|р\.|%|лет|год|мес|дн|день|дней|недел|час|мин|шт|раз|сеанс|процедур|визит|"
                     r"имплант|зуб|см|мм|мл|мг|°)", re.I)
PERED = re.compile(r"(?:\bот|\bдо|\bза|\bстаж\w*|\bцен\w*|\bстоимост\w*|\bскидк\w*)\s*$", re.I)
EMODZI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐⬆✅❌✔✨]")
META_LISHNEE = re.compile(r"рейтинг|\d+\s*отзыв|\bакци[яи]\b.{0,40}\bдо\s+\d|\bмин\w*\s+от\s+метро", re.I)
MESYAC = re.compile(r"^\s*(?:январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|октябр|ноябр|декабр)", re.I)
POLE_TZ = re.compile(r"^([А-ЯЁA-Z][^:\n>]{0,40}):\s*(.*)$")


def norm_chislo(celoe, drob=None):
    """«30 000», «1,5» -> каноническая строка числа (30000, 1.5)."""
    c = re.sub(r"[  ]", "", celoe)
    if drob and drob.strip("0"):
        return "%s.%s" % (int(c), drob.rstrip("0"))
    return str(int(c))


def chisla_faktov(tekst):
    """Все числа файла фактов (любой формат: YAML, MD, CSV) -> множество канонических строк."""
    return {norm_chislo(m.group(1), m.group(2)) for m in CHISLO.finditer(tekst or "")}


def kuski_dlya_proverki(tekst):
    """ТЗ -> только «Должно стать» (то, что пойдёт на сайт); иначе весь текст. -> [(номер строки, текст)]."""
    stroki = tekst.splitlines()
    if not any(s.startswith("Должно стать:") for s in stroki):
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
            if s.startswith("#") or (POLE_TZ.match(s) and not s.startswith(">")):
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


def proverit_kuski(kuski, rezhim="tz", fakty=None, stop_list=()):
    """Куски текста -> находки. fakty: текст файла фактов или None."""
    nahodki = []
    chisla_f = chisla_faktov(fakty) if fakty is not None else None
    fakty_n = (fakty or "").lower().replace("ё", "е")
    zakon_uroven = FLAG_YURISTU if rezhim == "sayt" else BLOK
    obshchiy = FLAG if rezhim == "sayt" else BLOK
    bez_faktov = []
    for i, s in kuski:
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
                                    "подставить факт клиники или «[уточнить]» и вопрос клинике"))
        for m in smes_alfavitov(s):
            nahodki.append(_naydeno(obshchiy, "латинские буквы в русском слове «%s»: %s" % (
                m.group(0), ", ".join(sorted(set(LATINICA.findall(m.group(0)))))), i, okno(s, m),
                "набрать слово заново русскими буквами: поиск его не узнаёт"))
        n_utochnit = len(UTOCHNIT.findall(s))
        if n_utochnit and rezhim != "chernovik":
            nahodki.append(_naydeno(obshchiy, "«[уточнить]» %d шт.: текст не готов к выкладке" % n_utochnit, i, s,
                                    "получить факт у клиники, внести в реестр фактов"))
        if SUMMA.search(s):
            nahodki.append(_naydeno(FLAG, "сумма цен", i, s,
                                    "складывать цены можно, только если клиника так продаёт (комплекс в прайсе)"))
        for slovo in stop_list:
            if slovo and slovo.lower().replace("ё", "е") in nizh:
                nahodki.append(_naydeno(obshchiy, "стоп-лист клиники: «%s»" % slovo, i, s, "убрать"))
        for m in CHISLO.finditer(s):
            do = s[:m.start()]
            posle = s[m.end():]
            if re.search(r"\d[.:/-]$", do) or re.match(r"^[.:/-]\d", posle) or re.search(r"[ПКHОRУЭТ]-$", do):
                continue  # даты, время, номера П-N, H-02
            if not (EDINICA.match(posle) or PERED.search(do)):
                continue
            if re.match(r"^\s*год", posle, re.I) and 1900 <= int(re.sub(r"\D", "", m.group(1))) <= 2100:
                continue  # «в 2026 году»: это год, а не факт клиники
            if MESYAC.match(posle):
                continue  # «до 1 марта»: дата
            kanon = norm_chislo(m.group(1), m.group(2))
            if chisla_f is None:
                bez_faktov.append((i, m.group(0)))
            elif kanon not in chisla_f:
                nahodki.append(_naydeno(obshchiy, "число «%s» не из фактов клиники" % m.group(0).strip(), i, okno(s, m),
                                        "заменить на «[уточнить]» или внести в реестр фактов с источником и датой"))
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
        for n in proverit_kuski(kuski, a.rezhim, fakty, stop) + proverit_povtory(kuski, fakty):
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
