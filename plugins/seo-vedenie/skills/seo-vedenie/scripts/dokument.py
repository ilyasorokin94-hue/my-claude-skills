#!/usr/bin/env python3
"""Нужные места из большого документа: клинические рекомендации, инструкции, обзоры.

  python3 scripts/dokument.py ФАЙЛ.docx                                     титул и оглавление
  python3 scripts/dokument.py ФАЙЛ.docx --slovo "противопоказ" "приживл"    места, где это сказано
  python3 scripts/dokument.py ФАЙЛ.docx --razdel "информация для пациента"  раздел целиком
  python3 scripts/dokument.py ФАЙЛ.pdf --v-fayl ТЕКСТ.txt                   весь текст в файл

Читает .docx, .pdf, .html и .txt. В PDF вместо разделов страницы: --razdel "стр. 12".
В сеть не ходит, документ не меняет.

Коды: 0 готово, 1 ничего не нашли, 2 файл не прочитан.
"""
import argparse
import re
import sys
import zipfile
import zlib
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

PREDEL_BAYT = 60_000_000      # больше не распаковываем
OKNO = 330                    # знаков по обе стороны от найденного слова
KOROTKIY = 150                # короткая строка: за ней показываем и следующие, там сам список
MESTO = 750                   # знаков в одном показанном месте
RAZDEL = 6000                 # знаков раздела за один показ
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
OGLAVLENIE = re.compile(r"[.…_]{4,}\s*\d*\s*$")
NOMER = re.compile(r"(?:\d{1,2}(?:\.\d{1,2}){1,3}\.?|Приложение\s+[А-ЯA-Z]\d*\.?)\s*[А-ЯЁA-Z]")


class NeChitaetsya(Exception):
    """Файл не прочитан. Текст ошибки человек видит как есть."""


def szhat(s):
    return re.sub(r"\s+", " ", s.replace("\xad", "")).strip()


def _raskodirovat(bayty):
    m = re.search(rb"charset\s*=\s*[\"']?\s*([\w-]+)", bayty[:4000], re.I)
    imena = [m.group(1).decode("ascii", "replace")] if m else []
    for kod in imena + ["utf-8-sig", "cp1251"]:
        try:
            return bayty.decode(kod)
        except (LookupError, UnicodeDecodeError):
            continue
    return bayty.decode("utf-8", "replace")


# ---------- .docx ----------

def _tekst_uzla(uzel):
    """Текст абзаца без вложенных надписей: у них свои абзацы."""
    kuski = []
    for d in uzel:
        if d.tag in (W + "p", MC + "Fallback"):
            continue
        if d.tag == W + "t":
            kuski.append(d.text or "")
        elif d.tag in (W + "tab", W + "br", W + "cr"):
            kuski.append(" ")
        elif d.tag == W + "noBreakHyphen":
            kuski.append("-")
        else:
            kuski.append(_tekst_uzla(d))
    return "".join(kuski)


def _abzacy_uzla(uzel, stili, vyhod):
    for d in uzel:
        if d.tag == MC + "Fallback":
            continue
        if d.tag == W + "tr":       # строка таблицы одной строкой: ячейка без соседей непонятна
            yacheyki = []
            for y in d.iter(W + "tc"):
                yacheyki.append(szhat(" ".join(_tekst_uzla(p) for p in y.iter(W + "p"))))
            stroka = " | ".join(x for x in yacheyki if x)
            if stroka:
                vyhod.append((stroka, ""))
            continue
        if d.tag == W + "p":
            stil = d.find(W + "pPr/" + W + "pStyle")
            tekst = szhat(_tekst_uzla(d))
            if tekst:
                kod = stil.get(W + "val") if stil is not None else ""
                vyhod.append((tekst, (stili.get(kod) or kod or "").lower()))
        _abzacy_uzla(d, stili, vyhod)


def _bez_nomera(s):
    s = re.sub(r"^[\dIVXLCХ.\s]+", "", s)
    return re.sub(r"[^a-zа-я]", "", s.lower().replace("ё", "е"))


def _po_razdelam(abzacy):
    """[(текст, стиль)] -> [(текст, раздел)]. Разделы узнаём по оглавлению самого документа."""
    v_oglavlenii = {}
    for n, (t, stil) in enumerate(abzacy):
        if stil.startswith(("toc", "оглавление")) or OGLAVLENIE.search(t):
            klyuch = _bez_nomera(re.sub(r"[\s.…_]*\d*\s*$", "", t))
            if len(klyuch) > 4:
                v_oglavlenii[klyuch] = n
    vyhod, razdel = [], ""
    for n, (t, stil) in enumerate(abzacy):
        if stil.startswith(("toc", "оглавление")) or OGLAVLENIE.search(t):
            continue
        klyuch = _bez_nomera(t)
        zagolovok = len(t) < 260 and (
            klyuch in v_oglavlenii or bool(NOMER.match(t))
            or (not v_oglavlenii and len(t) < 160 and stil.startswith(("heading", "заголов"))))
        if zagolovok:
            razdel = t
        vyhod.append((t, razdel))
    return vyhod


def iz_docx(put):
    try:
        with zipfile.ZipFile(put) as arhiv:
            imena = set(arhiv.namelist())
            if "word/document.xml" not in imena:
                raise NeChitaetsya("внутри нет текста Word")
            if arhiv.getinfo("word/document.xml").file_size > PREDEL_BAYT:
                raise NeChitaetsya("документ слишком большой")
            telo = arhiv.read("word/document.xml")
            spisok = arhiv.read("word/styles.xml") if "word/styles.xml" in imena else b""
    except zipfile.BadZipFile:
        raise NeChitaetsya("это не .docx. Старый .doc откройте в Word или Google Документах и сохраните как .docx")
    if any(b"<!DOCTYPE" in x or b"<!ENTITY" in x for x in (telo, spisok)):
        raise NeChitaetsya("внутри файла чужие вставки, такой не открываем")
    try:
        stili = {}
        if spisok:
            for s in ElementTree.fromstring(spisok).iter(W + "style"):
                imya = s.find(W + "name")
                stili[s.get(W + "styleId")] = imya.get(W + "val") if imya is not None else ""
        abzacy = []
        _abzacy_uzla(ElementTree.fromstring(telo), stili, abzacy)
    except (ElementTree.ParseError, RecursionError):
        raise NeChitaetsya("файл повреждён")
    return _po_razdelam(abzacy)


# ---------- .pdf ----------

CHISLO = rb"[-+]?\d*\.?\d+"
STROKA = rb"\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>"
KOMANDA = re.compile(
    rb"/([^\s/<>\[\]()]+)\s+(" + CHISLO + rb")\s+Tf"
    rb"|\[((?:" + STROKA + rb"|[^\[\]()<>])*)\]\s*TJ"
    rb"|(" + STROKA + rb")\s*(?:Tj|'|\")"
    rb"|(" + CHISLO + rb")\s+(" + CHISLO + rb")\s+T[dD]\b"
    rb"|(" + CHISLO + rb")\s+(?:" + CHISLO + rb"\s+){3}(" + CHISLO + rb")\s+(" + CHISLO + rb")\s+Tm\b"
    rb"|(T\*)|(BT)\b"
    rb"|/([^\s/<>\[\]()]+)\s+Do\b", re.S)
# Только то, где бывает текст: в отчётах с графиками линии занимают девять десятых страницы.
TEKST_ILI_VSTAVKA = re.compile(rb"\bBT\b.*?\bET\b|/[^\s/<>\[\]()]+\s+(?:" + CHISLO + rb"\s+Tf|Do)\b", re.S)


def _prosvet(em):
    """Пустое место между кусками одной строки, в размерах буквы: далеко (другая ячейка), пробел или то же слово."""
    return "\x1f" if em > 0.9 or em < -1 else " " if em > 0.2 else ""


class _Pdf:
    """Обычный PDF с текстом: сжатые потоки и таблицы букв. Картинки не распознаёт."""

    def __init__(self, bayty):
        if b"/Encrypt" in bayty[-4000:]:
            raise NeChitaetsya("PDF закрыт от копирования: прочитайте глазами или найдите его в .docx")
        self.obekty = {}
        for m in re.finditer(rb"(?<!\d)(\d+)\s+\d+\s+obj\b(.*?)\bendobj", bayty, re.S):
            self.obekty[int(m.group(1))] = m.group(2)
        for b in list(self.obekty.values()):
            if b"/ObjStm" in b:
                self._potok_obektov(b)
        self.bukvy, self.shiriny = {}, {}
        for n, b in self.obekty.items():
            m = re.search(rb"/ToUnicode\s+(\d+)\s+\d+\s+R", b)
            tablica = self._potok(self.obekty.get(int(m.group(1)), b"")) if m else None
            if tablica:
                self.bukvy[n] = (self._tablica(tablica), b"/Type0" in b or b"Identity-H" in b)

    @staticmethod
    def _potok(b):
        m = re.search(rb"stream\r?\n(.*?)\r?\n?endstream", b, re.S)
        if not m:
            return None
        if b"FlateDecode" not in b[:m.start()]:
            return m.group(1)
        try:
            return zlib.decompressobj().decompress(m.group(1), PREDEL_BAYT)
        except zlib.error:
            return None

    def _potok_obektov(self, b):
        s = self._potok(b)
        n, f = re.search(rb"/N\s+(\d+)", b), re.search(rb"/First\s+(\d+)", b)
        if not (s and n and f):
            return
        n, f = int(n.group(1)), int(f.group(1))
        shapka = [int(x) for x in s[:f].split()[:2 * n] if x.isdigit()]
        for i in range(len(shapka) // 2):
            konec = shapka[2 * i + 3] if 2 * i + 3 < len(shapka) else len(s) - f
            self.obekty.setdefault(shapka[2 * i], s[f + shapka[2 * i + 1]:f + konec])

    @staticmethod
    def _tablica(s):
        def bukva(h):
            h = h.zfill((len(h) + 3) // 4 * 4)
            return bytes.fromhex(h).decode("utf-16-be", "replace")
        t, vyhod = s.decode("latin1"), {}
        for blok in re.findall(r"beginbfchar(.*?)endbfchar", t, re.S):
            for a, b in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", blok):
                vyhod[int(a, 16)] = bukva(b)
        for blok in re.findall(r"beginbfrange(.*?)endbfrange", t, re.S):
            for a, b, c in re.findall(
                    r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]+>|\[[^\]]*\])", blok):
                nach, kon = int(a, 16), min(int(b, 16), int(a, 16) + 65535)
                if c.startswith("["):
                    for i, h in enumerate(re.findall(r"<([0-9A-Fa-f]+)>", c)):
                        vyhod[nach + i] = bukva(h)
                else:
                    osn = int(c[1:-1], 16)
                    for i in range(kon - nach + 1):
                        vyhod[nach + i] = bukva("%0*x" % (len(c) - 2, osn + i))
        return vyhod

    def _resursy(self, b):
        m = re.search(rb"/Resources\s+(\d+)\s+\d+\s+R", b)
        r = self.obekty.get(int(m.group(1)), b"") if m else b
        shrifty = {}
        m = re.search(rb"/Font\s*(<<.*?>>|\d+\s+\d+\s+R)", r, re.S)
        if m:
            f = m.group(1)
            if not f.startswith(b"<<"):
                f = self.obekty.get(int(f.split()[0]), b"")
            for imya, n in re.findall(rb"/([^\s/<>\[\]()]+)\s+(\d+)\s+\d+\s+R", f):
                shrifty[imya] = int(n)
        return shrifty, r

    @staticmethod
    def _bayty(kusok):
        if kusok[:1] == b"<":
            h = re.sub(rb"\s", b"", kusok[1:-1]).decode()
            return bytes.fromhex(h + "0" * (len(h) % 2))
        zamena = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"", b"f": b""}
        return re.sub(rb"\\([0-7]{1,3}|.)", lambda m: bytes([int(m.group(1), 8) & 255])
                      if m.group(1).isdigit() else zamena.get(m.group(1), m.group(1)), kusok[1:-1], flags=re.S)

    def _ssylka(self, b, klyuch):
        """Значение ключа: массив на месте или в другом объекте."""
        m = re.search(klyuch + rb"\s*(\[(?:[^\[\]]|\[[^\[\]]*\])*\]|(\d+)\s+\d+\s+R)", b)
        return b"" if not m else self.obekty.get(int(m.group(2)), b"").strip() if m.group(2) else m.group(1)

    def _shiriny_bukv(self, n):
        """Шрифт -> ({код буквы: ширина в тысячных долях размера}, ширина остальных)."""
        b, vyhod = self.obekty.get(n, b""), {}
        potomok = re.search(rb"(\d+)\s+\d+\s+R", self._ssylka(b, rb"/DescendantFonts"))
        if not potomok:
            nachalo = re.search(rb"/FirstChar\s+(\d+)", b)
            for i, sh in enumerate(re.findall(CHISLO, self._ssylka(b, rb"/Widths"))):
                vyhod[(int(nachalo.group(1)) if nachalo else 0) + i] = float(sh)
            return vyhod, 500.0
        b = self.obekty.get(int(potomok.group(1)), b"")
        for a, spisok, do, sh in re.findall(rb"(\d+)\s*(?:\[([^\[\]]*)\]|\s(\d+)\s+(" + CHISLO + rb"))",
                                            self._ssylka(b, rb"/W")[1:-1]):
            if do:
                vyhod.update(dict.fromkeys(range(int(a), min(int(do), 65535) + 1), float(sh)))
            else:
                vyhod.update((int(a) + i, float(x)) for i, x in enumerate(re.findall(CHISLO, spisok)))
        prochie = re.search(rb"/DW\s+(" + CHISLO + rb")", b)
        return vyhod, float(prochie.group(1)) if prochie else 1000.0

    def _dlina(self, b, shrift):
        if shrift not in self.shiriny:
            self.shiriny[shrift] = self._shiriny_bukv(shrift)
        shiriny, prochie = self.shiriny[shrift]
        po_dva = self.bukvy.get(shrift, (None, False))[1]
        kody = (int.from_bytes(b[i:i + 2], "big") for i in range(0, len(b), 2)) if po_dva else b
        return sum(shiriny.get(k, prochie) for k in kody) / 1000

    def _slova(self, b, shrift):
        if shrift not in self.bukvy:
            return b.decode("cp1251", "replace")
        tablica, po_dva = self.bukvy[shrift]
        if po_dva:
            return "".join(tablica.get(int.from_bytes(b[i:i + 2], "big"), "") for i in range(0, len(b), 2))
        return "".join(tablica.get(c, "") for c in b)

    def _idti(self, s, shrifty, resursy, vyhod, glubina=0):
        shrift, kegl, mashtab = None, 1.0, 1.0
        x = nachalo_stroki = y = 0.0            # где пишем сейчас
        konec, pokazan = 0.0, None              # где кончился прошлый кусок и на какой высоте
        for m in (m for blok in TEKST_ILI_VSTAVKA.finditer(s) for m in KOMANDA.finditer(blok.group())):
            imya, razmer, massiv, odna, dx, dy, a, e, f, novaya, nachalo, vstavka = m.groups()
            if imya:
                shrift, kegl = shrifty.get(imya), abs(float(razmer)) or 1.0
            elif massiv is not None or odna is not None:
                tekst, em, otkuda = "", kegl * mashtab, x
                for k in re.findall(STROKA + rb"|" + CHISLO, massiv if massiv is not None else odna):
                    if k[:1] in b"(<":
                        b = self._bayty(k)
                        tekst += self._slova(b, shrift)
                        x += self._dlina(b, shrift) * em
                    else:
                        tekst += _prosvet(-float(k) / 1000)
                        x -= float(k) / 1000 * em
                if tekst:
                    novaya_stroka = pokazan is None or abs(y - pokazan) > 1
                    vyhod.append(("\n" if novaya_stroka else _prosvet((otkuda - konec) / em), tekst))
                    konec, pokazan = x, y
            elif dx is not None:
                x = nachalo_stroki = nachalo_stroki + float(dx) * mashtab
                y += float(dy)
            elif a is not None:
                mashtab = abs(float(a)) or 1.0
                x, y = float(e), float(f)
                nachalo_stroki = x
            elif novaya:
                pokazan, x = None, nachalo_stroki
            elif nachalo:
                x = nachalo_stroki = y = 0.0
                mashtab = 1.0
            elif vstavka and glubina < 4:
                r = re.search(rb"/" + re.escape(vstavka) + rb"\s+(\d+)\s+\d+\s+R", resursy)
                b = self.obekty.get(int(r.group(1)), b"") if r else b""
                vnutri = self._potok(b) if b"/Form" in b else None
                if vnutri:
                    sh, res = self._resursy(b)
                    self._idti(vnutri, sh or shrifty, res, vyhod, glubina + 1)

    def stranicy(self):
        nomera = self._po_poryadku() or sorted(
            n for n, b in self.obekty.items() if re.search(rb"/Type\s*/Page\b(?!s)", b))
        for nomer, n in enumerate(nomera, 1):
            b, s = self.obekty.get(n, b""), b""
            m = re.search(rb"/Contents\s*(\[[^\]]*\]|\d+\s+\d+\s+R)", b)
            for r in re.findall(rb"(\d+)\s+\d+\s+R", m.group(1)) if m else ():
                s += b"\n" + (self._potok(self.obekty.get(int(r), b"")) or b"")
            shrifty, resursy = self._resursy(b)
            kuski = []
            self._idti(s, shrifty, resursy, kuski)
            tekst = "".join(a + t for a, t in kuski)
            if len(re.findall(r"\w", tekst)) > 200 and tekst.count(" ") < len(tekst) * 0.05:
                tekst = "".join((a or " ") + t for a, t in kuski)     # пробелов в файле нет
            # «1», «3», «29 900» в соседних ячейках: между числами черта, иначе выйдет цена 1 329 900
            tekst = re.sub(r"(?<=\d) ?\x1f\s*(?=\d)", " | ", tekst).replace("\x1f", " ")
            yield nomer, szhat(tekst)

    def _po_poryadku(self):
        """Страницы в порядке самого документа, а не номеров объектов."""
        koren = [n for n, b in self.obekty.items() if re.search(rb"/Type\s*/Pages\b", b) and b"/Parent" not in b]
        vyhod, bylo = [], set()

        def vglub(n):
            if n in bylo or len(bylo) > 20000:
                return
            bylo.add(n)
            b = self.obekty.get(n, b"")
            m = re.search(rb"/Kids\s*\[([^\]]*)\]", b)
            if m:
                for d in re.findall(rb"(\d+)\s+\d+\s+R", m.group(1)):
                    vglub(int(d))
            elif re.search(rb"/Type\s*/Page\b(?!s)", b):
                vyhod.append(n)
        for n in koren:
            vglub(n)
        return vyhod


def iz_pdf(put):
    bayty = Path(put).read_bytes()
    if b"%PDF" not in bayty[:1024]:
        raise NeChitaetsya("это не PDF")
    try:
        stranicy = [(t, "стр. %d" % n) for n, t in _Pdf(bayty).stranicy() if t]
    except (ValueError, RecursionError):
        raise NeChitaetsya("PDF устроен необычно: прочитайте глазами или найдите его в .docx")
    if sum(len(re.findall(r"[а-яёa-z]", t, re.I)) for t, _ in stranicy) < 200:
        raise NeChitaetsya("в PDF нет текста, только картинки: прочитайте глазами")
    return stranicy


# ---------- .html и .txt ----------

class _Html(HTMLParser):
    BLOKI = {"p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "article", "dd", "dt"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.abzacy, self.kuski, self.molchim, self.zagolovok = [], [], 0, ""

    def _konec(self):
        t = szhat("".join(self.kuski))
        if t:
            self.abzacy.append((t, self.zagolovok))
        self.kuski = []

    def handle_starttag(self, teg, attrs):
        if teg in ("script", "style", "noscript"):
            self.molchim += 1
        if teg in self.BLOKI:
            self._konec()
            self.zagolovok = "heading" if re.fullmatch(r"h[1-6]", teg) else ""
        elif teg in ("td", "th"):
            self.kuski.append(" | " if szhat("".join(self.kuski)) else "")

    def handle_endtag(self, teg):
        if teg in ("script", "style", "noscript"):
            self.molchim = max(0, self.molchim - 1)
        if teg in self.BLOKI:
            self._konec()
            self.zagolovok = ""

    def handle_data(self, tekst):
        if not self.molchim:
            self.kuski.append(tekst)


def iz_html(put):
    razbor = _Html()
    razbor.feed(_raskodirovat(Path(put).read_bytes()))
    razbor._konec()
    return _po_razdelam(razbor.abzacy)


def iz_txt(put):
    stroki = _raskodirovat(Path(put).read_bytes()).splitlines()
    return _po_razdelam([(szhat(x.lstrip("#")), "heading" if x.startswith("#") else "") for x in stroki if szhat(x)])


CHITATELI = {".docx": iz_docx, ".pdf": iz_pdf, ".html": iz_html, ".htm": iz_html, ".txt": iz_txt, ".md": iz_txt}


def chitat(put):
    """[(текст, раздел или страница)] в порядке документа."""
    put = Path(put)
    if not put.is_file():
        raise NeChitaetsya("файла нет: %s" % put)
    if put.stat().st_size > PREDEL_BAYT:
        raise NeChitaetsya("файл слишком большой")
    chitatel = CHITATELI.get(put.suffix.lower())
    if not chitatel:
        raise NeChitaetsya("такой файл не читаем. Подходят .docx, .pdf, .html, .txt; старый .doc сохраните как .docx")
    mesta = chitatel(put)
    if not mesta:
        raise NeChitaetsya("в файле нет текста")
    return mesta


# ---------- поиск ----------

def _bez_probelov(s):
    """Текст без пробелов и где стоял каждый знак: в PDF слово бывает разорвано."""
    gde = [i for i, c in enumerate(s) if not c.isspace()]
    return "".join(s[i] for i in gde).lower().replace("ё", "е"), gde


def nayti(mesta, slovo):
    """[(раздел, кусок текста)]: где в документе сказано это слово."""
    iskomoe = _bez_probelov(slovo)[0]
    if not iskomoe:
        return []
    vyhod, zanyato = [], -1
    for n, (tekst, razdel) in enumerate(mesta):
        if n <= zanyato:
            continue
        szhatyy, gde = _bez_probelov(tekst)
        poz, konec = szhatyy.find(iskomoe), -1
        while poz >= 0:
            a, b = gde[poz], gde[poz + len(iskomoe) - 1] + 1
            if a > konec:
                nach, konec = max(0, a - OKNO), min(len(tekst), b + OKNO)
                if nach:
                    nach = tekst.find(" ", nach, a) + 1 or nach
                if konec < len(tekst):
                    konec = max(tekst.rfind(" ", b, konec), b)
                kusok = ("…" if nach else "") + tekst[nach:konec] + ("…" if konec < len(tekst) else "")
                if not re.search(r"[.…]{8,}", kusok):        # строка оглавления
                    if len(tekst) < KOROTKIY or tekst.rstrip().endswith(":"):
                        sled = n + 1                          # заголовок списка: показываем и сам список
                        while sled < len(mesta) and mesta[sled][1] == razdel and len(kusok) < MESTO:
                            kusok += " / " + mesta[sled][0][:MESTO - len(kusok) + 60]
                            zanyato, sled = sled, sled + 1
                    vyhod.append((razdel, kusok))
            poz = szhatyy.find(iskomoe, poz + 1)
    return vyhod


def razdely(mesta):
    """[(раздел, сколько в нём знаков)] в порядке документа."""
    vyhod = []
    for t, r in mesta:
        if r and (not vyhod or vyhod[-1][0] != r):
            vyhod.append([r, 0])
        if r:
            vyhod[-1][1] += len(t)
    return vyhod


def chislo(n):
    return format(n, ",").replace(",", " ")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Нужные места из большого документа")
    ap.add_argument("fayl")
    ap.add_argument("--slovo", nargs="+", default=[], help="начало слова: «противопоказ», «приживл»")
    ap.add_argument("--razdel", help="раздел целиком, по слову из его названия")
    ap.add_argument("--skolko", type=int, default=6, help="сколько мест на слово показать")
    ap.add_argument("--v-fayl", help="записать весь текст в файл")
    a = ap.parse_args(argv)
    try:
        mesta = chitat(a.fayl)
    except NeChitaetsya as e:
        print("Не прочитан: %s" % e, file=sys.stderr)
        return 2
    vse = razdely(mesta)
    print("%s: %s знаков, %s %d" % (Path(a.fayl).name, chislo(sum(len(t) for t, _ in mesta)),
                                    "страниц" if a.fayl.lower().endswith(".pdf") else "разделов", len(vse)))
    if a.v_fayl:
        cel = Path(a.v_fayl)
        if cel.exists():
            print("Не записан: файл уже есть, %s" % cel, file=sys.stderr)
            return 2
        cel.write_text("\n".join(t for t, _ in mesta) + "\n", encoding="utf-8")
        print("Весь текст: %s" % cel)
        return 0
    if a.razdel:
        iskomoe = _bez_probelov(a.razdel)[0]
        podoshli = [r for r, _ in vse if r and (_bez_probelov(r)[0] == iskomoe if iskomoe.startswith("стр.")
                                                else iskomoe in _bez_probelov(r)[0])]
        if not podoshli and not iskomoe.startswith("стр."):
            # «для пациента» и «для пациентов»: ищем по словам без окончаний
            osnovy = [w[:-2] if len(w) > 5 else w for w in re.findall(r"\w+", a.razdel.lower().replace("ё", "е"))]
            podoshli = [r for r, _ in vse if r and osnovy and all(o in _bez_probelov(r)[0] for o in osnovy)]
        if not podoshli:
            print("Раздела со словом «%s» нет. Оглавление печатает команда без ключей." % a.razdel)
            return 1
        tekst = "\n".join(t for t, r in mesta if r == podoshli[0])
        print("\n" + tekst[:RAZDEL])
        if len(tekst) > RAZDEL:
            print("\n… ещё %s знаков раздела: ищите словом (--slovo) или заберите текст (--v-fayl)" % chislo(len(tekst) - RAZDEL))
        if len(set(podoshli)) > 1:
            print("\nПодходят ещё: " + "; ".join(x[:80] for x in dict.fromkeys(podoshli[1:6]) if x != podoshli[0]))
        return 0
    if not a.slovo:
        titul = " / ".join(t for t, r in mesta[:14] if not r)[:700]
        if titul:
            print("\nНачало: " + titul)
        if a.fayl.lower().endswith(".pdf"):
            print("\nСтраница целиком: --razdel \"стр. 1\". Искать: --slovo \"противопоказ\"")
        else:
            print()
            for r, n in vse[:60]:
                print("- %s (%s)" % (r[:110], chislo(n)))
        return 0
    nashli = 0
    for slovo in a.slovo:
        najdeno = nayti(mesta, slovo)
        nashli += len(najdeno)
        print("\n«%s»: %s" % (slovo, "мест %d%s" % (
            len(najdeno), ", показаны первые %d" % a.skolko if len(najdeno) > a.skolko else "") if najdeno
            else "такого в документе нет, попробуйте врачебное слово: «приживление» там «остеоинтеграция»"))
        for i, (razdel, kusok) in enumerate(najdeno[:a.skolko], 1):
            print("%d) %s%s" % (i, "[%s] " % razdel[:90] if razdel else "", kusok))
    return 0 if nashli else 1


if __name__ == "__main__":
    sys.exit(main())
