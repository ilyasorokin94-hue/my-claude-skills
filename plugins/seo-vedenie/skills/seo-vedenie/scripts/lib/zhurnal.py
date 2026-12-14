"""Запись полей в журнал правок клиники (seo/zhurnal-pravok.md).

Даты «Выложено», «Робот увидел» и замеры D+N ставит скрипт, а не память
модели. Запись точечная: меняется одна строка поля в блоке «### П-N · …»
или «### ПК-N · …», остальной текст журнала остаётся как был. Блоки в рамке
``` (примеры) не трогаются. Файл пишется целиком через временный файл.

Режимы:
  esli_pusto  поставить, только если поле пустое (по умолчанию);
  dopisat     пустое поле поставить, непустое дополнить через «; », если
              такого значения в нём ещё нет;
  zamenit     заменить значение.
"""
import re
from pathlib import Path


def _bloki(stroki):
    """Номер блока -> (первая строка, строка после конца блока). Рамки ``` пропускаются."""
    bloki, tek, nachalo, v_kode = {}, None, None, False
    for i, s in enumerate(stroki):
        if s.strip().startswith("```"):
            v_kode = not v_kode
            continue
        if v_kode:
            continue
        if s.startswith("#"):
            if tek is not None:
                bloki.setdefault(tek, (nachalo, i))
                tek = None
            m = re.match(r"^###\s+(ПК?-\d+)\s*(?:·|$)", s)
            if m:
                tek, nachalo = m.group(1), i
    if tek is not None:
        bloki.setdefault(tek, (nachalo, len(stroki)))
    return bloki


def zapisat_pole(tekst, nomer, pole, znachenie, rezhim="esli_pusto", posle=()):
    """Поставить поле в блоке nomer. Возвращает (новый текст, что сделано словами).

    posle: имена полей, после которых вставить новое поле, если его в блоке
    нет (первое найденное); иначе в конец блока.
    """
    perevod = "\r\n" if "\r\n" in tekst else "\n"
    konec_fayla = tekst.endswith(("\n", "\r\n"))
    stroki = tekst.splitlines()
    bloki = _bloki(stroki)
    if nomer not in bloki:
        return tekst, "%s: блока нет в журнале" % nomer
    nachalo, konec = bloki[nomer]
    shablon = re.compile(r"^%s:\s*(.*)$" % re.escape(pole))
    for i in range(nachalo + 1, konec):
        m = shablon.match(stroki[i])
        if not m:
            continue
        bylo = m.group(1).strip()
        if not bylo or rezhim == "zamenit":
            if bylo == znachenie:
                return tekst, "%s: «%s» уже стоит" % (nomer, pole)
            stroki[i] = "%s: %s" % (pole, znachenie)
            sdelano = "%s: «%s» = %s" % (nomer, pole, znachenie)
        elif rezhim == "dopisat":
            if znachenie in bylo:
                return tekst, "%s: «%s» уже содержит это" % (nomer, pole)
            stroki[i] = "%s: %s; %s" % (pole, bylo, znachenie)
            sdelano = "%s: «%s» дополнено: %s" % (nomer, pole, znachenie)
        else:
            return tekst, "%s: «%s» уже заполнено («%s»), не трогаю" % (nomer, pole, bylo[:80])
        break
    else:
        kuda = None
        for imya in posle:
            sh = re.compile(r"^%s:" % re.escape(imya))
            for i in range(nachalo + 1, konec):
                if sh.match(stroki[i]):
                    kuda = i + 1
                    break
            if kuda:
                break
        if kuda is None:
            kuda = konec
            while kuda - 1 > nachalo and not stroki[kuda - 1].strip():
                kuda -= 1
        stroki.insert(kuda, "%s: %s" % (pole, znachenie))
        sdelano = "%s: новое поле «%s» = %s" % (nomer, pole, znachenie)
    novyy = perevod.join(stroki) + (perevod if konec_fayla else "")
    return novyy, sdelano


def zapisat_fayl(put, izmeneniya):
    """izmeneniya: [(nomer, pole, znachenie, rezhim, posle)] -> список «что сделано».

    Файл перезаписывается, только если что-то поменялось.
    """
    put = Path(put)
    with open(put, encoding="utf-8", newline="") as f:  # переводы строк Windows сохраняются
        tekst = f.read()
    ishodnyy, sdelano = tekst, []
    for nomer, pole, znachenie, rezhim, posle in izmeneniya:
        tekst, chto = zapisat_pole(tekst, nomer, pole, znachenie, rezhim, posle)
        sdelano.append(chto)
    if tekst != ishodnyy:
        vremennyy = put.with_name(put.name + ".tmp")
        with open(vremennyy, "w", encoding="utf-8", newline="") as f:
            f.write(tekst)
        vremennyy.replace(put)
    return sdelano
