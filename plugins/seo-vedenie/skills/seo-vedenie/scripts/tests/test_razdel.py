"""Тесты razdel.py: раздел листа печатается один, а команды из листов находят свои разделы."""
import io
import re
import shlex
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SKRIPTY = Path(__file__).resolve().parent.parent
KOREN = SKRIPTY.parent
sys.path.insert(0, str(SKRIPTY))

import razdel  # noqa: E402

LIST = """# Лист

Вступление.

## 1. Периоды и сравнения

Текст о периодах.

### Окна

Текст об окнах.

```
## это строка кода, а не раздел
```

## 2. Шум или сигнал

Текст о шуме.

## Шумные соседи

Другой текст.
"""


def zapusk(*argi):
    vyvod, oshibki = io.StringIO(), io.StringIO()
    with redirect_stdout(vyvod), redirect_stderr(oshibki):
        kod = razdel.main([str(a) for a in argi])
    return kod, vyvod.getvalue(), oshibki.getvalue()


def komandy():
    """Команды razdel.py с именами разделов из всех листов: [(лист, где написана, [разделы])]."""
    najdeno = []
    for f in sorted(KOREN.rglob("*.md")):
        if f.name == "CHANGELOG.md":
            continue
        tekst = f.read_text(encoding="utf-8")
        for m in re.finditer(r"`python3 scripts/razdel\.py\s+([^`]+)`", tekst):
            chasti = shlex.split(re.sub(r"\s+", " ", m.group(1)))
            if chasti[0].endswith(".md"):
                najdeno.append((chasti[0], f.relative_to(KOREN).as_posix(), chasti[1:]))
    return najdeno


class Razdel(unittest.TestCase):
    def setUp(self):
        self.papka = tempfile.TemporaryDirectory()
        self.addCleanup(self.papka.cleanup)
        self.list = Path(self.papka.name) / "list.md"
        self.list.write_text(LIST, encoding="utf-8")

    def test_oglavlenie(self):
        kod, vyvod, _ = zapusk(self.list)
        self.assertEqual(kod, 0)
        self.assertRegex(vyvod, r"(?m)^1\. Периоды и сравнения  \(\d+ знаков\)$")
        self.assertRegex(vyvod, r"(?m)^  Окна  \(\d+ знаков\)$")
        self.assertNotIn("строка кода", vyvod)

    def test_razdel_s_podrazdelami_bez_sleduyuschego(self):
        kod, vyvod, _ = zapusk(self.list, "периоды")
        self.assertEqual(kod, 0)
        self.assertIn("Текст об окнах.", vyvod)
        self.assertNotIn("Текст о шуме.", vyvod)
        self.assertNotIn("Вступление.", vyvod)

    def test_razdel_po_nomeru(self):
        for nomer in ("1", "1."):
            kod, vyvod, _ = zapusk(self.list, nomer)
            self.assertEqual(kod, 0, nomer)
            self.assertIn("Текст о периодах.", vyvod)
        self.assertEqual(zapusk(self.list, "17")[0], 1)

    def test_tochnoe_imya_glavnee_chasti(self):
        kod, vyvod, _ = zapusk(self.list, "Шум или сигнал")
        self.assertEqual(kod, 0)
        self.assertIn("Текст о шуме.", vyvod)
        self.assertNotIn("Другой текст.", vyvod)

    def test_net_razdela_i_dva_podhodyat(self):
        kod, vyvod, oshibki = zapusk(self.list, "Цены")
        self.assertEqual((kod, vyvod), (1, ""))
        self.assertIn("Шум или сигнал", oshibki)
        kod, _, oshibki = zapusk(self.list, "шум")
        self.assertEqual(kod, 1)
        self.assertIn("подходят несколько", oshibki)

    def test_net_lista(self):
        self.assertEqual(zapusk(Path(self.papka.name) / "drugoy.md")[0], 1)

    def test_komandy_iz_listov_rabotayut(self):
        vse = komandy()
        self.assertGreaterEqual(len(vse), 8)
        for lst, gde, razdely in vse:
            with self.subTest(gde=gde, list=lst):
                self.assertTrue(razdely)
                kod, vyvod, oshibki = zapusk(lst, *razdely)
                self.assertEqual(kod, 0, oshibki)
                self.assertTrue(vyvod.strip())


if __name__ == "__main__":
    unittest.main()
