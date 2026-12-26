"""Счёт на малых числах: коридор для доли и проверка пары «до и после»."""
from math import comb, sqrt


def wilson(k, n, z=1.96):
    """Коридор 95 % для доли k из n: (низ, верх) от 0 до 1. Работает и при нуле из n."""
    if not n:
        return 0.0, 1.0
    p, z2 = k / n, z * z
    seredina = (p + z2 / (2 * n)) / (1 + z2 / n)
    razmah = z * sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return (0.0 if k == 0 else seredina - razmah), (1.0 if k == n else seredina + razmah)


def sluchayno(poyavilos, propalo):
    """Точная проверка МакНемара: вероятность такого же перекоса при простой игре случая."""
    n, k = poyavilos + propalo, min(poyavilos, propalo)
    if not n:
        return 1.0
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)
