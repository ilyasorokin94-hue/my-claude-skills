"""Поиск по большому документу: рекомендации Минздрава и ассоциаций приходят в .docx и .pdf."""
import contextlib
import io
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from scripts import dokument

NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"')


def abzac(tekst, stil=""):
    st = '<w:pPr><w:pStyle w:val="%s"/></w:pPr>' % stil if stil else ""
    return "<w:p>%s<w:r><w:t>%s</w:t></w:r></w:p>" % (st, tekst)


def sdelat_docx(put, telo, shapka=""):
    stili = ('<w:styles %s><w:style w:styleId="o1"><w:name w:val="toc 1"/></w:style></w:styles>' % NS)
    with zipfile.ZipFile(put, "w") as z:
        z.writestr("word/document.xml", '<?xml version="1.0"?>%s<w:document %s><w:body>%s</w:body></w:document>' % (shapka, NS, telo))
        z.writestr("word/styles.xml", stili)


def sdelat_pdf(put, stranicy):
    """Страница это список строк, строка это список кусков: слово в PDF бывает разорвано. «\t» впереди: кусок в другой ячейке."""
    bukvy = sorted({c for s in stranicy for stroka in s for k in stroka for c in k.lstrip("\t")})
    kod = {c: i + 1 for i, c in enumerate(bukvy)}
    tablica = "beginbfchar\n%s\nendbfchar" % "\n".join("<%04X> <%04X>" % (kod[c], ord(c)) for c in bukvy)

    def potok(t):
        s = zlib.compress(t.encode("latin1"))
        return b"<< /Filter /FlateDecode /Length %d >>\nstream\n" % len(s) + s + b"\nendstream"
    n0 = 6
    obekty = {1: b"<< /Type /Catalog /Pages 2 0 R >>",
              2: b"<< /Type /Pages /Kids [%s] >>" % b" ".join(b"%d 0 R" % (n0 + 2 * i) for i in range(len(stranicy))),
              3: b"<< /Type /Font /Subtype /Type0 /DescendantFonts [5 0 R] /ToUnicode 4 0 R >>", 4: potok(tablica),
              5: b"<< /Type /Font /DW 1000 /W [0 [500 500] 2 %d 500] >>" % (len(bukvy) + 1)}
    for i, s in enumerate(stranicy):
        t, y = "", 700
        for stroka in s:
            x = 50
            for k in stroka:
                x += 60 if k[:1] == "\t" else 0
                k = k.lstrip("\t")
                t += "BT /F1 12 Tf 1 0 0 1 %d %d Tm <%s> Tj ET\n" % (x, y, "".join("%04X" % kod[c] for c in k))
                x += 6 * len(k)
            y -= 20
        obekty[n0 + 2 * i] = b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (n0 + 2 * i + 1)
        obekty[n0 + 2 * i + 1] = potok(t)
    Path(put).write_bytes(b"%PDF-1.7\n" + b"\n".join(b"%d 0 obj\n%s\nendobj" % (n, b) for n, b in sorted(obekty.items())) + b"\n%%EOF")


class Dokument(unittest.TestCase):
    def setUp(self):
        self.vremya = tempfile.TemporaryDirectory()
        self.addCleanup(self.vremya.cleanup)
        self.papka = Path(self.vremya.name)

    def zapusk(self, *a):
        v, o = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(v), contextlib.redirect_stderr(o):
            kod = dokument.main([str(x) for x in a])
        return kod, v.getvalue(), o.getvalue()

    def docx(self):
        f = self.papka / "r.docx"
        sdelat_docx(f, "".join([
            abzac("Клинические рекомендации. Потеря зубов"),
            abzac("VII. Лечение 12", "o1"), abzac("XIX. Информация для пациента 40", "o1"),
            abzac("VII. Лечение"),
            abzac("Абсолютные противопоказания к имплантации:"),
            abzac("тяжёлые болезни крови"), abzac("приём некоторых лекарств для костей"),
            "<w:tbl><w:tr><w:tc>%s</w:tc><w:tc>%s</w:tc></w:tr></w:tbl>" % (abzac("нижняя челюсть"), abzac("остеоинтеграция 2-4 месяца")),
            abzac("XIX. Информация для пациента"), abzac("Осмотр дважды в год."),
        ]))
        return f

    def test_mesto_s_razdelom_spiskom_i_strokoy_tablicy(self):
        kod, t, _ = self.zapusk(self.docx(), "--slovo", "противопоказан", "остеоинтеграц")
        self.assertEqual(kod, 0)
        self.assertIn("[VII. Лечение] Абсолютные противопоказания к имплантации: / тяжёлые болезни крови / приём", t)
        self.assertIn("нижняя челюсть | остеоинтеграция 2-4 месяца", t)

    def test_oglavlenie_i_razdel_celikom(self):
        f = self.docx()
        _, t, _ = self.zapusk(f)
        self.assertIn("- VII. Лечение (", t)
        self.assertNotIn("Лечение 12", t)
        kod, t, _ = self.zapusk(f, "--razdel", "для пациента")
        self.assertEqual(kod, 0)
        self.assertIn("Осмотр дважды в год.", t)
        self.assertNotIn("болезни крови", t)
        self.assertEqual(self.zapusk(f, "--razdel", "информация для пациентов")[0], 0)   # другое окончание
        self.assertEqual(self.zapusk(f, "--razdel", "реабилитация пациентов")[0], 1)

    def test_slova_net(self):
        kod, t, _ = self.zapusk(self.docx(), "--slovo", "приживление")
        self.assertEqual(kod, 1)
        self.assertIn("врачебное слово", t)

    def test_pdf_razorvannoe_slovo_i_stranica(self):
        f = self.papka / "r.pdf"
        nabor = [["Кариес ", "зубов ", "у ", "взрослых "]] * 12
        sdelat_pdf(f, [nabor, nabor + [["Проти", "вопоказания ", "к ", "лечению"]]])
        kod, t, _ = self.zapusk(f, "--slovo", "противопоказ")
        self.assertEqual(kod, 0)
        self.assertIn("страниц 2", t)
        self.assertIn("[стр. 2]", t)
        self.assertIn("Противопоказания к лечению", t)
        kod, t, _ = self.zapusk(f, "--razdel", "стр. 2")
        self.assertIn("Противопоказания", t)

    def test_chisla_sosednih_yacheek_pdf_ne_skleivayutsya(self):
        f = self.papka / "prays.pdf"
        sdelat_pdf(f, [[["Имплант Osstem", "\t1", "\t3", "\t29 900"], ["Коронка", "\t35 000"]] + [["Приживление идёт три месяца. "]] * 9])
        kod, t, _ = self.zapusk(f, "--slovo", "имплант")
        self.assertEqual(kod, 0)
        self.assertIn("Имплант Osstem 1 | 3 | 29 900 Коронка 35 000 Приживление идёт три месяца.", t)

    def test_pdf_iz_kartinok_i_zakrytyy(self):
        f = self.papka / "k.pdf"
        sdelat_pdf(f, [[["а"]]])
        kod, _, o = self.zapusk(f)
        self.assertEqual(kod, 2)
        self.assertIn("только картинки", o)
        f.write_bytes(f.read_bytes() + b"\ntrailer << /Encrypt 9 0 R >>")
        self.assertIn("закрыт", self.zapusk(f)[2])

    def test_html_v_staroy_kodirovke(self):
        f = self.papka / "s.html"
        f.write_bytes("<meta charset=windows-1251><script>var x='швы'</script><h2>Уход</h2><p>Швы снимают на десятый день</p>".encode("cp1251"))
        kod, t, _ = self.zapusk(f, "--slovo", "швы")
        self.assertEqual(kod, 0)
        self.assertIn("мест 1", t)
        self.assertIn("[Уход] Швы снимают", t)

    def test_chuzhoe_i_povrezhdyonnoe_ne_chitaem(self):
        f = self.papka / "x.docx"
        sdelat_docx(f, abzac("текст"), '<!DOCTYPE a [<!ENTITY b "c">]>')
        self.assertEqual(self.zapusk(f)[0], 2)
        f.write_bytes(b"\xd0\xcf\x11\xe0 staryy doc")
        kod, _, o = self.zapusk(f)
        self.assertEqual(kod, 2)
        self.assertIn("сохраните как .docx", o)
        self.assertEqual(self.zapusk(self.papka / "net.docx")[0], 2)

    def test_ves_tekst_v_fayl_bez_zatiraniya(self):
        cel = self.papka / "t.txt"
        self.assertEqual(self.zapusk(self.docx(), "--v-fayl", cel)[0], 0)
        self.assertIn("тяжёлые болезни крови", cel.read_text(encoding="utf-8"))
        self.assertEqual(self.zapusk(self.docx(), "--v-fayl", cel)[0], 2)


if __name__ == "__main__":
    unittest.main()
