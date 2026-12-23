"""Где лежат соседние скиллы: рядом в установленной папке или соседним плагином в репозитории."""
import importlib.util
from pathlib import Path

KOREN = Path(__file__).resolve().parents[2]


def papka(imya, koren=KOREN):
    """Папка соседнего скилла или None, если он не установлен."""
    varianty = [koren.parent / imya]
    if len(koren.parents) > 2:
        varianty.append(koren.parents[2] / imya / "skills" / imya)
    return next((p for p in varianty if (p / "SKILL.md").is_file()), None)


def modul(skill, imya, koren=KOREN):
    """Скрипт соседнего скилла как модуль или None. Второй копии такого кода у себя не держим."""
    p = papka(skill, koren)
    fayl = p / "scripts" / (imya + ".py") if p else None
    if not fayl or not fayl.is_file():
        return None
    spec = importlib.util.spec_from_file_location("%s_%s" % (skill.replace("-", "_"), imya), fayl)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m
