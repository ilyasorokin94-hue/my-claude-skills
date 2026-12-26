"""Сборщик цифр видит ключ там, где его видит сам скилл, и нигде его не печатает.

Раньше sbor_api.sh смотрел только на переменные окружения: ключ, сохранённый в config/.env
скилла, он не замечал и молча пропускал кабинет.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

KOREN = Path(__file__).resolve().parents[2]
SOSEDI = KOREN.parent
SBOR = KOREN / "scripts" / "sbor_api.sh"
SEKRET = "SEKRETNYY-KLYUCH-42"

COMMON = {
    "yandex-webmaster": "YANDEX_WEBMASTER_TOKEN",
    "yandex-metrika": "YANDEX_METRIKA_TOKEN",
}
SHELL_COMMON = """#!/bin/sh
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
load_config() {{
    [ ! -f "$SCRIPT_DIR/../config/.env" ] || . "$SCRIPT_DIR/../config/.env"
    [ -n "${{{imya}:-}}" ] || {{ echo "Error: {imya} not found." >&2; exit 1; }}
}}
"""
GSC = '''import json, os, sys
KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def load_service_account():
    p = os.path.join(KOREN, "config", "service-account.json")
    if not os.path.isfile(p):
        raise RuntimeError("Нет ключа сервисного аккаунта.")
    return json.load(open(p, encoding="utf-8"))
if __name__ == "__main__":
    load_service_account()
    print("gsc", *sys.argv[1:])
'''


def skripty(skill):
    """Какие скрипты скилла зовёт сборщик."""
    t = SBOR.read_text(encoding="utf-8")
    kuski = {
        "yandex-webmaster": t[t.index('W="$S/yandex-webmaster"'):t.index('klyuch_est yandex-metrika')],
        "yandex-metrika": t[t.index('klyuch_est yandex-metrika'):t.index('klyuch_est google-search-console')],
        "yandex-wordstat": t[t.index('klyuch_est yandex-wordstat;'):],
    }
    return set(re.findall(r"bash scripts/([a-z_]+\.sh)", kuski[skill]))


class SborKlyuchi(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.t, ignore_errors=True)
        self.s = self.t / "skilly"
        for skill, imya in COMMON.items():
            p = self.s / skill
            (p / "scripts").mkdir(parents=True)
            (p / "config").mkdir()
            zhivoy = SOSEDI / skill / "scripts" / "common.sh"
            if not zhivoy.is_file():
                zhivoy = SOSEDI.parents[1] / skill / "skills" / skill / "scripts" / "common.sh"
            if zhivoy.is_file():
                shutil.copy(zhivoy, p / "scripts" / "common.sh")
            else:
                (p / "scripts" / "common.sh").write_text(SHELL_COMMON.format(imya=imya), encoding="utf-8")
            for f in skripty(skill):
                (p / "scripts" / f).write_text('#!/bin/sh\necho "Data status: OK"\necho vyzov >> "$(dirname "$0")/../vyzovy"\n')
        g = self.s / "google-search-console"
        (g / "scripts").mkdir(parents=True)
        (g / "config").mkdir()
        (g / "scripts" / "gsc.py").write_text(GSC, encoding="utf-8")

    def zapusk(self, **okr):
        sreda = {k: v for k, v in os.environ.items()
                 if not k.startswith(("YANDEX_", "GSC_"))}
        sreda.update(S=str(self.s), HOME=str(self.t / "dom"), PYTHONDONTWRITEBYTECODE="1",
                     YANDEX_OAUTH_FILE=str(self.t / "obshiy.env"), **okr)
        self.out = self.t / "vygruzka"
        r = subprocess.run(["bash", str(SBOR), "--host", "klinika.example", "--counter", "1",
                            "--out", str(self.out), "--arhiv", "net"],
                           capture_output=True, text=True, env=sreda, timeout=120)
        return r.stdout + r.stderr

    def razdely(self):
        m = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))
        return json.dumps(m, ensure_ascii=False)

    def test_klyuchi_v_papkah_skillov(self):
        for skill, imya in COMMON.items():
            f = self.s / skill / "config" / ".env"
            f.write_text(f'{imya}="{SEKRET}"\n')
            f.chmod(0o600)
        (self.s / "google-search-console" / "config" / "service-account.json").write_text(
            json.dumps({"private_key": SEKRET}))
        t = self.zapusk()
        for slovo in ("Вебмастер: ключа нет", "Метрика: Error", "Метрика: нет", "Search Console: ключа нет"):
            self.assertNotIn(slovo, t)
        for skill in COMMON:
            self.assertTrue((self.s / skill / "vyzovy").is_file(), f"{skill} не вызван")
        self.assertIn("Search Console: запросы", t)
        self.assertNotIn(SEKRET, t)
        for f in self.out.rglob("*"):
            if f.is_file():
                self.assertNotIn(SEKRET, f.read_text(encoding="utf-8", errors="replace"), f.name)

    def test_klyuchey_net(self):
        t = self.zapusk()
        self.assertIn("Вебмастер: ключа нет", t)
        self.assertIn("Search Console: ключа нет (Нет ключа сервисного аккаунта.", t)
        self.assertIn("Метрика:", t)
        self.assertIn("шаги в Chrome", t)
        for skill in COMMON:
            self.assertFalse((self.s / skill / "vyzovy").exists(), f"{skill} вызван без ключа")
        self.assertIn("propushcheno", self.razdely())

    def test_net_skilla(self):
        shutil.rmtree(self.s / "yandex-webmaster")
        self.assertIn("Вебмастер: ключа нет (скилла yandex-webmaster нет)", self.zapusk())


if __name__ == "__main__":
    unittest.main()
