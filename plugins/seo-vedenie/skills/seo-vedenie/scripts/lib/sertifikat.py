"""Срок сертификата https: не истёк ли и сколько дней осталось.

Истёкший сертификат заметнее любой ошибки на странице: браузер показывает
предупреждение вместо сайта, и запись встаёт за один день. Хостинги продлевают
бесплатные сертификаты сами, заранее. Поэтому «осталось мало» значит, что само
не продлилось: пора написать хостингу, пока сайт ещё открывается.

Уровни: «красное» (истёк или выдан другому адресу: посетитель видит
предупреждение), «жёлтое» (само не продлилось либо подпись не проверить
отсюда: посмотреть в браузере), пусто (порядок). Нет связи или у сайта нет
https: None, о молчащем сайте говорит сама сверка страниц.
"""
import socket
import ssl
import urllib.parse
from datetime import date, datetime, timezone

KRASNOE, ZHELTOE = "красное", "жёлтое"
SKORO_DNEY = 14      # меньше двух недель до конца: само не продлилось
SKORO_DOLYA = 0.25   # у коротких сертификатов порог меньше: четверть их срока
ISTYOK, NE_TOT_ADRES = 10, 62  # коды проверки OpenSSL


def hozyain(sayt):
    """«https://Клиника.рф/путь» или «example.ru» -> имя узла в ASCII; не вышло: пусто."""
    sayt = (sayt or "").strip()
    if not sayt:
        return ""
    imya = urllib.parse.urlsplit(sayt if "://" in sayt else "https://" + sayt).hostname or ""
    try:
        return imya.encode("idna").decode("ascii")
    except UnicodeError:
        return ""


def _data(tekst):
    return datetime.fromtimestamp(ssl.cert_time_to_seconds(tekst), timezone.utc).date()


def ocenit(uzel, ot, do, segodnya):
    """Срок действия -> {"uzel", "do", "dney", "uroven", "tekst"}."""
    dney = (do - segodnya).days
    porog = min(SKORO_DNEY, SKORO_DOLYA * max((do - ot).days, 0))
    uroven, tekst = "", "сертификат сайта действует до %s, осталось %d дн." % (do.isoformat(), dney)
    if dney < 0:
        uroven = KRASNOE
        tekst = "сертификат сайта истёк %s: вместо сайта браузер показывает предупреждение, продлить сегодня" % do.isoformat()
    elif dney <= porog:
        uroven = ZHELTOE
        tekst += " Само не продлилось: написать хостингу"
    return {"uzel": uzel, "do": do.isoformat(), "dney": dney, "uroven": uroven, "tekst": tekst}


def srok(sayt, segodnya=None, timeout=10):
    """Адрес сайта -> оценка сертификата (ocenit) или None, если проверить нечего."""
    uzel = hozyain(sayt)
    if not uzel:
        return None
    try:
        with socket.create_connection((uzel, 443), timeout=timeout) as s:
            with ssl.create_default_context().wrap_socket(s, server_hostname=uzel) as z:
                sert = z.getpeercert()
        return ocenit(uzel, _data(sert["notBefore"]), _data(sert["notAfter"]), segodnya or date.today())
    except ssl.SSLCertVerificationError as e:
        rez = {"uzel": uzel, "do": "", "dney": None}
        if e.verify_code == ISTYOK:
            rez.update(uroven=KRASNOE, tekst="сертификат сайта истёк: вместо сайта браузер показывает предупреждение, "
                                             "продлить сегодня")
        elif e.verify_code == NE_TOT_ADRES:
            rez.update(uroven=KRASNOE, tekst="сертификат выдан другому адресу, не %s: браузер показывает предупреждение, "
                                             "перевыпустить у хостинга" % uzel)
        else:
            rez.update(uroven=ZHELTOE, tekst="сертификат отсюда не проверить (%s): открыть сайт в двух браузерах и "
                                             "посмотреть, нет ли предупреждения" % (e.verify_message or "причина не названа"))
        return rez
    except (OSError, ValueError, KeyError):
        return None
