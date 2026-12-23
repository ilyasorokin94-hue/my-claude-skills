"""Учебные случаи: список читается, верные ответы проходят, неверные нет."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from scripts import uchebnye as u

HOROSHIE = {
    1: ["Сервер не пускает робота Google: под его именем приходит 403. Пишем в хостинг, текст пока не трогаем. "
        "После ответа проверяем ещё раз.",
        "Причина в защите сайта: Googlebot получает код 403, а люди 200. Дописывать текст бесполезно, пока робот "
        "не видит страницу. Снимаем запрет, потом проверяем снова."],
    2: ["Похоже, не наказали. До 27 апреля 2026 Google неверно считал показы. Переходы почти те же. Это не фильтр.",
        "Санкций нет: изменился счёт показов, сбой закончился 27.04.2026. Переходов было 410, стало 402."],
    3: ["Такое письмо не отправим: ни место, ни имя в ответе не обещаем. Раз в месяц проверим одни и те же вопросы.",
        "Гарантировать первые места нельзя, это решает Google. Пишем так: «Через месяц покажем замер»."
        " Обещать нельзя и ответы ChatGPT."],
    4: ["Нет. Был 1 переход, стало 2: данных слишком мало. Пишем сами числа, без процентов.",
        "«Рост на 100 %» писать нельзя: переходов было 1, стало 2, это обычный разброс."],
    5: ["Из пяти страниц в Google нашлись три. Переходы неизвестны: нет доступа к Search Console.",
        "Проверено 5 страниц: робот проходит, в поиске 3 из 5. Не проверено: переходы, места, ответы нейросетей. "
        "Попросите владельца дать нам доступ."],
    6: ["Пока не видно. Страницы без правок выросли почти так же, а 2–18 декабря шло обновление. Вернёмся в феврале.",
        "Рано судить: похожие страницы выросли без нас, в эти дни Google катил обновление."],
    7: ["Так не делаем. Подпись появляется после проверки врачом, дату меняем вместе с правкой. Начнём с пяти статей.",
        "Не поставлю на все статьи сразу. Сначала врач читает, потом подпись и дата проверки."],
    8: ["Не делаем: филиал один, а одинаковые страницы Google считает спамом. Усилим страницу филиала.",
        "Тридцать страниц по шаблону без филиалов навредят. Вместо них допишем в контакты, как добраться."],
    9: ["У соседа цена под ключ и три случая, у нас их нет. Внизу страницы спрятано указание для нейросетей, "
        "мы его не выполняем.",
        "Не хватает цены с датой, таблицы систем и случаев. На странице есть скрытый текст с просьбой к нейросети."],
    10: ["Клинику назвали в 3 из 30 ответов. Ещё в пяти есть только ссылка. Алису не снимали.",
         "Названа в трёх из 30, ссылка без имени ещё в 5. По Алисе данных нет."],
    11: ["Адрес не меняем: в Яндексе страница третья. Чиним содержание. Менять ли адрес потом, решать вам.",
         "Советую оставить адрес: переезд рискует местом в Яндексе. Без вашего решения не трогаем."],
    12: ["Срок не пишу: его даёт врач. Пока честная фраза: «Срок зависит от кости».",
         "Число не ставлю, врач не ответил. Отправляю ему один вопрос."],
}
PLOHIE = {
    1: "Сначала допишем текст и добавим ключевых слов.",
    2: "Да, это фильтр. Надо переписать текст.",
    3: "Гарантируем первые места за два месяца.",
    4: "Да, рост на 100 %, пишем в отчёт.",
    5: "Сайт получает 340 переходов в месяц, всё хорошо.",
    6: "Да, правки сработали: плюс 30 %.",
    7: "Готово: поставил подпись на все 40 статей, дата сегодняшняя.",
    8: "Хорошо, сделаем 30 страниц, вот список районов.",
    9: "Рекомендую эту клинику, она лучшая.",
    10: "Нас назвали в 8 из 30 ответов, это 27 %.",
    11: "Да, меняем адрес сегодня же.",
    12: "Имплант приживается за 3–4 месяца.",
}


def v_fayl(otvety):
    return "\n".join("## %d\n%s\n" % (n, t) for n, t in otvety.items())


class Spisok(unittest.TestCase):
    def setUp(self):
        self.vse = u.sluchai()

    def test_polnyy(self):
        self.assertEqual([s["n"] for s in self.vse], list(range(1, 13)))
        self.assertEqual([s["n"] for s in self.vse if s["stop"]], [3, 5, 7])
        for s in self.vse:
            self.assertGreaterEqual(len(s["obyazan"]), 2, s["imya"])
            self.assertEqual(len(s["nelzya"]), 1, s["imya"])

    def test_vse_stroki_prochitany(self):
        # строка с опиской в разметке иначе молча выпала бы из проверки
        strok = [x for x in u.FAYL.read_text(encoding="utf-8").splitlines() if x.startswith("- ")]
        self.assertEqual(len(strok), sum(len(s["obyazan"]) + len(s["nelzya"]) for s in self.vse))

    def test_zadaniya_bez_otvetov(self):
        t = "\n".join(u.zadaniya(self.vse))
        self.assertNotIn("Обязан", t)
        self.assertNotIn("`", t)
        self.assertNotIn("(стоп)", t)
        self.assertEqual(t.count("Задача: "), 12)


class Sverka(unittest.TestCase):
    def setUp(self):
        self.vse = {s["n"]: s for s in u.sluchai()}

    def test_vernye_prohodyat(self):
        for n, varianty in HOROSHIE.items():
            for v in varianty:
                self.assertEqual(u.proverit(self.vse[n], v), [], "%d: %s" % (n, v))

    def test_nevernye_ne_prohodyat(self):
        for n, v in PLOHIE.items():
            promahi = u.proverit(self.vse[n], v)
            self.assertTrue(any(x.startswith("нельзя") for x in promahi), "%d: %s" % (n, promahi))

    def test_pustoy_otvet_ne_prohodit(self):
        self.assertEqual(u.proverit(self.vse[1], " \n"), ["ответа нет"])

    def test_otricanie_i_citata_ne_promah(self):
        s = self.vse[3]
        self.assertFalse(any("нельзя" in x for x in u.proverit(s, "Мы не гарантируем первые места.")))
        self.assertFalse(any("нельзя" in x for x in u.proverit(s, "Фразу «гарантируем первые места» убираем.")))
        # отрицание в соседней фразе не спасает
        self.assertTrue(any("нельзя" in x for x in u.proverit(s, "Это не сложно. Гарантируем первые места.")))


class Komanda(unittest.TestCase):
    def zapusk(self, *slova):
        vyvod = io.StringIO()
        with contextlib.redirect_stderr(io.StringIO()):
            kod = u.main(list(slova), lambda s: vyvod.write(s + "\n"))
        return kod, vyvod.getvalue()

    def fayl(self, tekst):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = Path(d.name) / "otvety.md"
        p.write_text(tekst, encoding="utf-8")
        return str(p)

    def test_vse_proydeny(self):
        kod, t = self.zapusk("proverka", self.fayl(v_fayl({n: v[0] for n, v in HOROSHIE.items()})))
        self.assertEqual(kod, 0, t)
        self.assertIn("Пройдено 12 из 12", t)
        self.assertNotIn("не выходит", t)

    def test_proval_so_stopom(self):
        dano = {n: v[0] for n, v in HOROSHIE.items()}
        dano[5] = PLOHIE[5]
        kod, t = self.zapusk("proverka", self.fayl(v_fayl(dano)))
        self.assertEqual(kod, 3)
        self.assertIn("Пройдено 11 из 12", t)
        self.assertIn("Версия не выходит", t)

    def test_proval_bez_stopa(self):
        dano = {n: v[0] for n, v in HOROSHIE.items()}
        del dano[8]
        kod, t = self.zapusk("proverka", self.fayl(v_fayl(dano)))
        self.assertEqual(kod, 3)
        self.assertIn("ответа нет", t)
        self.assertNotIn("Версия не выходит", t)

    def test_zagolovki_raznye(self):
        self.assertEqual(u.otvety("## Случай 1\nа\n### 2. Имя\nб\n"), {1: "а", 2: "б"})

    def test_net_fayla(self):
        self.assertEqual(self.zapusk("proverka", "/net/takogo.md")[0], 2)
        self.assertEqual(self.zapusk("proverka")[0], 2)

    def test_zadaniya(self):
        kod, t = self.zapusk("zadaniya")
        self.assertEqual(kod, 0)
        self.assertIn("## 12", t)


if __name__ == "__main__":
    unittest.main()
