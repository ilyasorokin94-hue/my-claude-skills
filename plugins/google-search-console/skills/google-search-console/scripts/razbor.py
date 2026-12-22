"""Арифметика разбора кликов Google. Сети здесь нет, только числа.

Три вопроса: из чего сложился сдвиг кликов (razlozhit), какой формы кривая по
неделям (forma) и как страницу кликают из ответа нейросети (sud_stranicy).

Цифры Google об ответах нейросетей (AI Overviews, AI Mode) входят в общие
цифры того же запроса. Поэтому «всего минус внутри ответов» это всё, что
вне ответов. Каждая функция ниже работает с этими двумя частями.

Способ разложить изменение кликов на четыре строки и пороги придуманы автором
Suganthans-GSC-MCP (Suganthan Mohanadasan, лицензия Apache-2.0,
github.com/Suganthan-Mohanadasan/Suganthans-GSC-MCP). Здесь своя реализация:
Python, русские выводы и проверка на шум.
"""
from __future__ import annotations

import math

MIN_SDVIG = 10              # сдвиг меньше этого числа кликов на строки не делим
MIN_POKAZOV_DO = 200        # показов в первом периоде меньше: делить не от чего
MIN_STROKA_AI = 5           # строка ответов нейросети меньше: в выводе не называем
SDVIG_DOLI = 0.05           # доля показов в ответах сдвинулась хотя бы на столько: даём вилку
GASYAT = 0.1                # итог меньше этой доли от суммы строк: строки гасят друг друга
MIN_POKAZOV_AI = 200        # показов в ответах у страницы меньше: кликабельность не сравниваем
POCHTI_NE_KLIKAYUT = 0.002  # кликабельность ниже с обеих сторон: сравнивать нечего
MIN_RAZNICA = 3             # разница кликабельностей должна стоить хотя бы стольких кликов
MIN_NEDEL = 8               # недель в ряду меньше: форму кривой не называем
Z_FORMA = 3.0               # место ступени подбираем, поэтому порог выше обычного
MIN_PEREMENA = 0.15         # перемена меньше 15 % формой не считается
NE_OTLICHIT = 1.6           # ошибки двух моделей ближе этого: ступень и пологий ход не различаем
Z_POROG = 2.0               # сдвиг меньше двух корней из суммы это шум

OGOVORKI = (
    "Google считает ответ нейросети, только если в нём есть ссылка на сайт. Ответ без "
    "нас виден здесь как упавшая кликабельность вне ответов или как потерянные показы.",
    "Если страница стоит и в ответе, и в обычной выдаче, показ записан в ответы, а клик "
    "по обычному месту вне ответов. Поэтому при росте доли ответов кликабельность вне "
    "них выглядит чуть лучше, чем есть.",
)

STROKI = {
    "pokazy": ("сайт показывали реже", "сайт показывали чаще"),
    "dolya_ai": ("сдвиг показов между ответами нейросети и обычной выдачей отнял клики",
                 "сдвиг показов между ответами нейросети и обычной выдачей добавил клики"),
    "ctr_vne": ("вне ответов по сайту стали кликать реже", "вне ответов по сайту стали кликать чаще"),
    "ctr_vnutri": ("внутри ответов по сайту стали кликать реже",
                   "внутри ответов по сайту стали кликать чаще"),
}

PROVERIT = {
    "pokazy": "спрос по теме и сезон; страницы в индексе (inspect); место: не ушла ли страница на "
              "вторую страницу выдачи; обновление Google в этих датах",
    "dolya_ai": "какие страницы переехали в ответы (ai --compare); есть ли на них то, ради чего "
                "заходят из ответа: цена, врач, запись",
    "ctr_vne": "место до и после; появился ли над страницей ответ нейросети без ссылки на нас, "
               "реклама или карта; не переписал ли Google заголовок",
    "ctr_vnutri": "что цитируют со страницы и остался ли повод перейти на сайт",
}


def shum(do: float, posle: float) -> dict:
    """Два счётных числа: сдвиг, коридор случайности и вывод."""
    summa = do + posle
    sdvig = posle - do
    koridor = 2 * math.sqrt(summa) if summa > 0 else 0.0
    z = sdvig / math.sqrt(summa) if summa > 0 else 0.0
    return {"sdvig": sdvig, "koridor": round(koridor, 1), "z": round(z, 2),
            "eto_shum": abs(z) < Z_POROG}


def dolya(chast: float, celoe: float) -> float:
    return chast / celoe if celoe > 0 else 0.0


def procent(chast: float, celoe: float, znakov: int = 1) -> float:
    return round(100 * dolya(chast, celoe), znakov)


def _shans(kliki: float, pokazy: float) -> float:
    """Кликабельность как вероятность: выше 100 % не бывает."""
    return min(1.0, kliki / pokazy) if pokazy > 0 else 0.0


def okruglit_do_summy(chisla: list, itogo: int) -> list:
    """Целые числа, которые складываются ровно в itogo."""
    if not chisla:
        return []
    celye = [math.floor(x) for x in chisla]
    ostatok = int(round(itogo)) - sum(celye)
    if abs(ostatok) > len(chisla):
        bolshoe = max(range(len(chisla)), key=lambda i: abs(chisla[i]))
        celye[bolshoe] += ostatok
        ostatok = 0
    poryadok = sorted(range(len(chisla)), key=lambda i: chisla[i] - math.floor(chisla[i]), reverse=True)
    n = 0
    while ostatok > 0:
        celye[poryadok[n % len(poryadok)]] += 1
        ostatok -= 1
        n += 1
    n = len(poryadok) - 1
    while ostatok < 0:
        celye[poryadok[n % len(poryadok)]] -= 1
        ostatok += 1
        n -= 1
    return [int(x) for x in celye]


def razlozhit(do: dict, posle: dict, ai_izvestno: bool = True) -> dict:
    """Изменение кликов между периодами четырьмя строками, которые складываются точно.

    do и posle: {"vsego": (клики, показы), "ai": (клики, показы)}.

    Лишние показы второго периода оценены по тому, что показ приносит в нём;
    пропавшие по тому, что показ приносил в первом. Показы, переехавшие между
    «внутри ответов» и «вне ответов», оценены по тому, сколько показ приносил
    там, где был, и приносит там, где стал. Остаток каждой стороны это её
    кликабельность.

    ai_izvestno=False: за эти даты Google не отдаёт данных об ответах, делим
    только на показы и кликабельность и прямо это говорим.
    """
    if not ai_izvestno:
        do, posle = {**do, "ai": (0, 0)}, {**posle, "ai": (0, 0)}
    c1, i1 = do["vsego"]
    c2, i2 = posle["vsego"]
    ca1, ia1 = min(do["ai"][0], c1), min(do["ai"][1], i1)
    ca2, ia2 = min(posle["ai"][0], c2), min(posle["ai"][1], i2)
    cn1, in1, cn2, in2 = c1 - ca1, i1 - ia1, c2 - ca2, i2 - ia2

    s1 = ia1 / i1 if i1 > 0 else None
    s2 = ia2 / i2 if i2 > 0 else None
    if s1 is None:
        s1 = s2 if s2 is not None else 0.0
    if s2 is None:
        s2 = s1

    lishnie = i2 - i1

    def za_pokaz(k1, k2):
        if lishnie >= 0:
            return k2 / i2 if i2 > 0 else 0.0
        return k1 / i1

    pokazy_vnutri = lishnie * za_pokaz(ca1, ca2)
    pokazy_vne = lishnie * za_pokaz(cn1, cn2)
    pereehalo = min(i1, i2) * (s2 - s1)
    if pereehalo >= 0:
        sdvig_vnutri = pereehalo * _shans(ca2, ia2)
        sdvig_vne = -pereehalo * _shans(cn1, in1)
    else:
        sdvig_vnutri = pereehalo * _shans(ca1, ia1)
        sdvig_vne = -pereehalo * _shans(cn2, in2)

    sdvig = c2 - c1
    imena = ("pokazy", "dolya_ai", "ctr_vne", "ctr_vnutri")
    znacheniya = okruglit_do_summy([
        pokazy_vnutri + pokazy_vne,
        sdvig_vnutri + sdvig_vne,
        cn2 - cn1 - pokazy_vne - sdvig_vne,
        ca2 - ca1 - pokazy_vnutri - sdvig_vnutri,
    ], sdvig)
    stroki = dict(zip(imena, znacheniya))

    # Двойное присутствие (вторая оговорка) тянет кликабельность вне ответов
    # навстречу строке ответов. Тогда строку ответов даём вилкой.
    mix, vne = stroki["dolya_ai"], stroki["ctr_vne"]
    vilka, dalniy = None, mix
    if (abs(s2 - s1) >= SDVIG_DOLI - 1e-9 and mix and vne
            and (vne > 0) == (s2 > s1) and (mix > 0) != (vne > 0)):
        itog = mix + vne
        dalniy = itog if itog and (itog > 0) == (mix > 0) else 0
        vilka = (min(mix, dalniy), max(mix, dalniy))

    rez = {"kliki_do": c1, "kliki_posle": c2, "sdvig": sdvig, "stroki": stroki, "vilka_ai": vilka,
           "dolya_ai_do": procent(ia1, i1), "dolya_ai_posle": procent(ia2, i2),
           "ctr_vne_do": procent(cn1, in1, 2), "ctr_vne_posle": procent(cn2, in2, 2),
           "ctr_vnutri_do": procent(ca1, ia1, 2), "ctr_vnutri_posle": procent(ca2, ia2, 2),
           "shum": shum(c1, c2), "ai_izvestno": ai_izvestno}
    rez["kod"], rez["vyvod"], rez["proverit"] = _vyvod(rez, dalniy, i1, i2, ia1, ia2, (cn1, in1), (cn2, in2))
    return rez


def _podpis(stroki: dict, imya: str, ai_izvestno: bool = True) -> str:
    x = stroki[imya]
    tekst = STROKI[imya][0 if x < 0 else 1]
    if not ai_izvestno:
        tekst = tekst.replace("вне ответов ", "")
    return f"{tekst} ({x:+d})"


def _vyvod(rez, dalniy, i1, i2, ia1, ia2, vne1, vne2):
    stroki, sdvig, izvestno = rez["stroki"], rez["sdvig"], rez["ai_izvestno"]
    mix = stroki["dolya_ai"]

    def podpis(imya):
        return _podpis(stroki, imya, izvestno)

    summa = sum(abs(x) for x in stroki.values())
    krupnaya = max(abs(x) for x in stroki.values())
    if sdvig == 0 and krupnaya < MIN_SDVIG:
        return "bez_izmeneniy", "Клики не изменились.", []
    if i1 < MIN_POKAZOV_DO:
        return "malo", f"В первом периоде {i1} показов, этого мало, чтобы делить сдвиг {sdvig:+d} на причины.", []
    if krupnaya >= MIN_SDVIG and abs(sdvig) < GASYAT * summa:
        vniz = min(stroki, key=lambda k: stroki[k])
        vverh = max(stroki, key=lambda k: stroki[k])
        return ("gasyat", f"Итог почти не сдвинулся ({sdvig:+d}), но внутри две силы тянут в разные стороны: "
                f"{podpis(vniz)} и {podpis(vverh)}.", [vniz])
    if rez["shum"]["eto_shum"]:
        return ("shum", f"Сдвиг {sdvig:+d} внутри случайного разброса ±{rez['shum']['koridor']:g}. "
                "Причину не ищем, ждём больше данных.", [])
    if abs(sdvig) < MIN_SDVIG:
        return "malo", f"Сдвиг {sdvig:+d} слишком мал, чтобы делить его на причины.", []
    porog = max(MIN_STROKA_AI, GASYAT * abs(sdvig))
    if vne1[0] - vne1[1] >= porog or vne2[0] - vne2[1] >= porog:
        return ("ne_shoditsya", "Вне ответов кликов записано больше, чем показов: так Google считает страницы, "
                "которые почти всегда стоят внутри ответа. Главную причину не называем.", [])

    drugie = sorted((k for k in stroki if k != "dolya_ai" and stroki[k] and (stroki[k] > 0) == (sdvig > 0)),
                    key=lambda k: -abs(stroki[k]))
    glavnaya = drugie[0] if drugie else None
    if i2 == 0:
        return "net_pokazov", "Во втором периоде показов нет совсем: сайт пропал из выдачи.", ["pokazy"]
    if ia1 == 0 and ia2 == 0:
        tekst = ("Внутри ответов нейросети сайт не показывали ни до, ни после." if izvestno else
                 "Долю ответов нейросети за эти даты не узнать: Google отдаёт её с 18.05.2026.")
        if glavnaya:
            tekst += f" Главное: {podpis(glavnaya)}."
        return "net_ai", tekst, [glavnaya] if glavnaya else []

    def klass(x):
        chast = x / sdvig
        if abs(x) >= MIN_STROKA_AI and chast >= 0.5:
            return "v_osnovnom_ai"
        if abs(x) >= MIN_STROKA_AI and chast >= 0.15:
            return "otchasti_ai"
        return "ne_ai"

    bliz, dal = klass(mix), klass(dalniy)
    skolko = (f"от {rez['vilka_ai'][0]:+d} до {rez['vilka_ai'][1]:+d}" if rez["vilka_ai"] else f"{mix:+d}")
    dolya_byla = f"доля показов в ответах {rez['dolya_ai_do']:g} % → {rez['dolya_ai_posle']:g} %"
    esche = f" Ещё: {podpis(glavnaya)}." if glavnaya else ""
    if bliz != dal:
        kod, tekst = "neyasno_ai", (f"Сколько забрали ответы нейросети, точно не сказать: {skolko} из {sdvig:+d}, "
                                    f"{dolya_byla}.{esche}")
    elif bliz == "v_osnovnom_ai":
        kod, tekst = bliz, f"В основном это ответы нейросети: {skolko} из {sdvig:+d}, {dolya_byla}."
    elif bliz == "otchasti_ai":
        kod, tekst = bliz, f"Отчасти это ответы нейросети: {skolko} из {sdvig:+d}, {dolya_byla}.{esche}"
    else:
        glav = f" Главное: {podpis(glavnaya)}." if glavnaya else ""
        kod, tekst = bliz, f"Дело не в доле ответов нейросети ({skolko} из {sdvig:+d}, {dolya_byla}).{glav}"
    proverit = ["dolya_ai"] if kod in ("v_osnovnom_ai", "otchasti_ai", "neyasno_ai") else []
    if glavnaya and kod != "v_osnovnom_ai":
        proverit.append(glavnaya)
    if kod != "v_osnovnom_ai" and sdvig < 0 and (stroki["ctr_vne"] < 0 or stroki["pokazy"] < 0):
        tekst += " Ответы без ссылки на нас в эту строку не попадают, поэтому совсем их не исключаем."
    return kod, tekst, proverit


STRANICA = {
    "net": "в ответах не показывали",
    "malo": "мало данных",
    "ne_klikayut": "почти не кликают нигде",
    "luchshe": "из ответа кликают чаще, чем из обычной выдачи",
    "huzhe": "из ответа кликают намного реже",
    "bez_klikov": "в ответах показывают, но не кликают",
    "rovno": "примерно одинаково",
}


def sud_stranicy(vsego: tuple, ai: tuple) -> str:
    """Код из STRANICA: как страницу кликают из ответа против обычной выдачи."""
    kliki, pokazy = vsego
    ka, pa = ai
    if pa <= 0:
        return "net"
    vne_p, vne_k = pokazy - pa, max(0, kliki - ka)
    if pa < MIN_POKAZOV_AI or vne_p < MIN_POKAZOV_AI or vne_k > vne_p:
        return "malo"
    vnutri, vne = ka / pa, vne_k / vne_p
    if vnutri < POCHTI_NE_KLIKAYUT and vne < POCHTI_NE_KLIKAYUT:
        return "ne_klikayut"
    vyshe, nizhe = vnutri >= 1.5 * vne - 1e-12, vnutri <= 0.5 * vne + 1e-12
    if not vyshe and not nizhe:
        return "rovno"
    if abs(ka - vne * pa) < MIN_RAZNICA - 1e-9:
        return "malo"
    if vyshe:
        return "luchshe"
    return "bez_klikov" if ka == 0 else "huzhe"


def skrytye(stranicy: dict, vidimye: dict) -> dict:
    """Доля кликов и показов страницы, у которых Google скрыл запрос.

    stranicy: адрес -> (клики, показы); vidimye: адрес -> сумма по видимым запросам.
    Отрицательный остаток значит разный способ счёта, его держим нулём.
    """
    rez = {}
    for adres, (kliki, pokazy) in stranicy.items():
        vk, vp = vidimye.get(adres, (0, 0))
        rez[adres] = {"kliki": max(0, kliki - vk), "pokazy": max(0, pokazy - vp),
                      "dolya_klikov": procent(max(0, kliki - vk), kliki),
                      "dolya_pokazov": procent(max(0, pokazy - vp), pokazy)}
    return rez


PERELOM = {
    "mesto_nizhe": "место стало ниже: страницы обошли, причину искать в них и в соседях по выдаче",
    "mesto_vyshe": "место стало выше: страницы поднялись",
    "vydacha": "место прежнее, а кликают реже: изменилась сама выдача (ответ нейросети, реклама, карта) "
               "или заголовок в ней",
    "zagolovok": "место прежнее, а кликают чаще: изменился вид в выдаче или состав запросов",
    "pokazy_nizhe": "место и кликабельность прежние, показов меньше: спрос, сезон или выпавшие страницы",
    "pokazy_vyshe": "место и кликабельность прежние, показов больше: спрос, сезон или новые страницы",
    "neyasno": "по месту, показам и кликабельности причина не видна, разложите сдвиг командой why",
}


def chto_dvinulos(do: tuple, posle: tuple) -> str:
    """Код из PERELOM. do и posle: (клики в неделю, показы в неделю, среднее место).

    Место важнее всего: от него зависят и показы, и кликабельность.
    """
    (k1, p1, m1), (k2, p2, m2) = do, posle
    if p1 <= 0 or p2 <= 0:
        return "neyasno"
    if abs(m2 - m1) >= max(1.0, 0.1 * m1):
        return "mesto_nizhe" if m2 > m1 else "mesto_vyshe"
    if k1 > 0 and abs((k2 / p2) / (k1 / p1) - 1) >= MIN_PEREMENA:
        return "vydacha" if k2 / p2 < k1 / p1 else "zagolovok"
    if abs(p2 / p1 - 1) >= MIN_PEREMENA:
        return "pokazy_nizhe" if p2 < p1 else "pokazy_vyshe"
    return "neyasno"


FORMA = {
    "malo": "недель мало, форму не называем",
    "rovno": "ровно, всё в пределах обычного разброса",
    "stupen": "ступень: перемена случилась на одной неделе",
    "polog": "пологий ход: меняется понемногу много недель подряд",
    "proval": "провал с возвратом: одна-две недели выпали, потом всё вернулось",
    "neyasno": "перемена есть, но ступень это или пологий ход, по этим неделям не отличить",
}


def forma(ryad: list) -> dict:
    """Форма кривой по равным отрезкам (неделям), от старого к новому.

    Сравниваем три модели: ровная линия, ступень в лучшем месте и прямая.
    Разброс берём не меньше корня из среднего (случайность счёта), а если ряд
    шумит сильнее, то по остаткам лучшей модели. "mesto" это номер первого
    отрезка после ступени, "nedeli" номера выпавших отрезков.
    """
    n = len(ryad)
    if n < MIN_NEDEL or sum(ryad) <= 0:
        return {"vid": "malo"}
    srednee = sum(ryad) / n

    def kvadraty(chast, centr):
        return sum((y - centr) ** 2 for y in chast)

    stupen = None
    for k in range(2, n - 1):
        m1, m2 = sum(ryad[:k]) / k, sum(ryad[k:]) / (n - k)
        oshibka = kvadraty(ryad[:k], m1) + kvadraty(ryad[k:], m2)
        if stupen is None or oshibka < stupen["oshibka"]:
            stupen = {"oshibka": oshibka, "mesto": k, "bylo": m1, "stalo": m2}
    xc = (n - 1) / 2
    xx = sum((x - xc) ** 2 for x in range(n))
    naklon = sum((x - xc) * (y - srednee) for x, y in enumerate(ryad)) / xx
    pryamaya = {"oshibka": sum((y - srednee - naklon * (x - xc)) ** 2 for x, y in enumerate(ryad)),
                "bylo": srednee - naklon * xc, "stalo": srednee + naklon * xc}
    razbros = max(srednee, min(stupen["oshibka"], pryamaya["oshibka"]) / max(1, n - 3))

    k = stupen["mesto"]
    z_stupen = (stupen["stalo"] - stupen["bylo"]) / math.sqrt(razbros * (1 / k + 1 / (n - k)))
    z_pryamaya = naklon / math.sqrt(razbros / xx)

    def zametna(model, z):
        baza = max(model["bylo"], 1e-9)
        return abs(z) >= Z_FORMA and abs(model["stalo"] - model["bylo"]) >= MIN_PEREMENA * baza

    def otvet(vid, model, **esche):
        bylo, stalo = max(0.0, model["bylo"]), max(0.0, model["stalo"])
        return {"vid": vid, "kuda": "вниз" if stalo < bylo else "вверх", "bylo": round(bylo, 1),
                "stalo": round(stalo, 1), "procent": round(100 * (stalo - bylo) / bylo) if bylo > 0 else None,
                **esche}

    proval = _proval(ryad)
    if proval:
        return proval
    est_stupen, est_pryamaya = zametna(stupen, z_stupen), zametna(pryamaya, z_pryamaya)
    if not est_stupen and not est_pryamaya:
        return {"vid": "rovno", "bylo": round(srednee, 1), "stalo": round(srednee, 1), "procent": 0}
    if est_stupen and est_pryamaya:
        malaya, bolshaya = sorted((stupen["oshibka"], pryamaya["oshibka"]))
        if bolshaya < NE_OTLICHIT * malaya + 1e-9:
            return otvet("neyasno", stupen, mesto=k)
        est_stupen = stupen["oshibka"] < pryamaya["oshibka"]
    return otvet("stupen", stupen, mesto=k) if est_stupen else otvet("polog", pryamaya)


def _proval(ryad: list) -> dict | None:
    """Одна-две недели внутри ряда выпали, а соседи по обе стороны одинаковы."""
    n = len(ryad)
    for dlina in (1, 2):
        for i in range(2, n - dlina - 1):
            vnutri, do, posle = ryad[i:i + dlina], ryad[:i], ryad[i + dlina:]
            m1, m2 = sum(do) / len(do), sum(posle) / len(posle)
            sosedi = do + posle
            m = sum(sosedi) / len(sosedi)
            if m <= 0 or abs(m1 - m2) > max(MIN_PEREMENA * m, 2 * math.sqrt(m)):
                continue
            sigma = math.sqrt(max(m, sum((y - m) ** 2 for y in sosedi) / max(1, len(sosedi) - 1)))
            if all(y < 0.6 * m and m - y >= Z_FORMA * sigma for y in vnutri):
                return {"vid": "proval", "kuda": "вниз", "bylo": round(m, 1),
                        "stalo": round(sum(vnutri) / dlina, 1),
                        "procent": round(100 * (sum(vnutri) / dlina - m) / m),
                        "nedeli": list(range(i, i + dlina))}
    return None
