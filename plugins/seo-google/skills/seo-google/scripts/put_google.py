#!/usr/bin/env python3
"""Путь сайта в Google: этап, следующий шаг, кого ждём, что уже закрыто для Яндекса.

Счёт один на два поисковика: его ведёт put_sayta.py скилла seo-vedenie, а шаги
Google лежат здесь, в put/put-google.json. Команды те же:

  python put_google.py nachat seo/google/put-google.tsv --sayt "Клиника"
  python put_google.py napravlenie seo/google/put-google.tsv "Имплантация"
  python put_google.py zachest seo/google/put-google.tsv --iz seo/put.tsv
  python put_google.py otmetit seo/google/put-google.tsv 1.2 --status готово --dokazatelstvo "…"
  python put_google.py gde seo/google/put-google.tsv
  python put_google.py svod --spisok <список клиник>
  python put_google.py proverka | stranica

Коды выхода те же: 0 порядок, 2 ошибка, 3 прошёл срок ответа.
"""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import sosedi  # noqa: E402

ISTOCHNIK = Path(__file__).resolve().parent.parent / "put" / "put-google.json"


def komanda(argv, papka=None):
    """Полная команда соседа. Отдельным процессом: у обоих скиллов своя папка lib, в одном они бы столкнулись."""
    papka = papka or sosedi.papka("seo-vedenie")
    skript = papka / "scripts" / "put_sayta.py" if papka else None
    if not skript or not skript.exists():
        return None, "рядом нет скилла seo-vedenie: счёт шагов ведёт он, поставьте его тем же установщиком"
    if "--istochnik" not in skript.read_text(encoding="utf-8"):
        return None, "скилл seo-vedenie старый и знает только путь Яндекса: обновите его"
    return [sys.executable, str(skript), "--istochnik", str(ISTOCHNIK)] + list(argv), ""


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    cmd, beda = komanda(argv)
    if not cmd:
        print("Ошибка: %s." % beda, file=sys.stderr)
        return 2
    return subprocess.run(cmd, env=dict(os.environ, SEO_PUT_IMYA="put_google.py")).returncode


if __name__ == "__main__":
    sys.exit(main())
