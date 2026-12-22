"""Русские основы слов и семьи близких слов: без сети и без словарей."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import slova as sl  # noqa: E402


class Osnovy(unittest.TestCase):
    def test_formy_odnogo_slova_shodyatsya(self):
        for gruppa in (("имплантация", "имплантации", "имплантацию"), ("брекеты", "брекетов", "брекетами"),
                       ("удаление", "удаления", "удалением"), ("отбеливание", "отбеливания"),
                       ("врач", "врачи", "врачей"), ("цена", "цены", "ценам", "ценой")):
            self.assertEqual(1, len({sl.semya(sl.osnova(s)) for s in gruppa}), gruppa)

    def test_raznye_slova_ne_shodyatsya(self):
        for a, b in (("имплант", "брекет"), ("удаление", "отбеливание"), ("боль", "больница"), ("зуб", "губа")):
            self.assertNotEqual(sl.semya(sl.osnova(a)), sl.semya(sl.osnova(b)), (a, b))

    def test_sinonimy_v_odnoy_seme(self):
        for a, b in (("стоимость", "цена"), ("рассрочка", "кредит"), ("противопоказания", "нельзя"),
                     ("анестезия", "обезболивание")):
            self.assertEqual(sl.semya(sl.osnova(a)), sl.semya(sl.osnova(b)), (a, b))

    def test_sluzhebnye_slova_ne_schitayutsya(self):
        self.assertEqual([], [o for o in sl.osnovy("как это и для чего бывает") if o])

    def test_chisla_po_zhelaniyu(self):
        self.assertIn("35", " ".join(sl.osnovy("цена 35 тысяч", chisla=True)))
        self.assertNotIn("35", " ".join(sl.osnovy("цена 35 тысяч", chisla=False)))

    def test_pohozhest(self):
        a = {sl.semya(o) for o in sl.osnovy("Сколько стоит имплантация зуба")}
        b = {sl.semya(o) for o in sl.osnovy("Цена имплантации одного зуба под ключ")}
        v = {sl.semya(o) for o in sl.osnovy("Детская стоматология в центре")}
        self.assertGreater(sl.pohozhest(a, b), 0.6)
        self.assertLess(sl.pohozhest(a, v), 0.35)
        self.assertEqual(0, sl.pohozhest(set(), a))


if __name__ == "__main__":
    unittest.main()
