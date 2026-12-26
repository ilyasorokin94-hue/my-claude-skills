"""Тип страницы по адресу: каталог, статья, услуга, главная."""
import re
from urllib.parse import unquote, urlsplit

from . import zagruzka as zg

KATALOGI = set((
    "docdoc.ru prodoctorov.ru napopravku.ru zoon.ru 2gis.ru yandex.ru doct.ru 32top.ru yell.ru dikidi.net yc.gl "
    "sberhealth.ru sberzdorovie.ru infodoctor.ru flamp.ru otzovik.com irecommend.ru doctu.ru krasotaimedicina.ru "
    "startsmile.ru emedical.ru topdent.ru profi.ru pro-doctor.ru medihost.ru google.com google.ru").split())
VIDEOSAYTY = re.compile(r"(^|\.)(youtube\.com|youtu\.be|rutube\.ru|vkvideo\.ru|dzen\.ru|vk\.com)$")
STATYA = re.compile(
    r"blog|articl|stat[ij]|statyi|zhurnal|journal|novosti|news|polezn|faq|vopros|/baza|patsient|pacient|pamyatk|"
    r"/info|sovety|encikl|publikac|symptom|simptom|kak-|skolko-|chto-|pochemu|mozhno|zachem|vidy-|kakie|chem-")


def tip_stranicy(url):
    """Тип по адресу: быстрая догадка, спорную страницу проверяют глазами."""
    host = zg.hozyain(url)
    put = unquote(urlsplit(url).path).lower()
    osnovnoy = ".".join(host.split(".")[-2:])
    if re.search(r"\.(?:jpe?g|png|webp|gif|svg|avif)$", put):
        return "картинка"
    if VIDEOSAYTY.search(host) or "/video" in put:
        return "видео"
    if osnovnoy in KATALOGI:
        return "каталог"
    if put in ("", "/"):
        return "главная"
    if re.search(r"otzyv|reviews", put):
        return "отзывы"
    if re.search(r"/(?:vrach|doctor|specialist|team|komanda)", put):
        return "врачи"
    if STATYA.search(put):
        return "статья"
    return "услуга или цены"
