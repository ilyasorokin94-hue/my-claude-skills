#!/usr/bin/env python3
"""Google Search Console + PageSpeed Insights / CrUX, read-only, stdlib only.

Subcommands:
  doctor     check config, token and access (no secrets printed)
  sites      list Search Console properties of the service account
  perf       search analytics: clicks, impressions, CTR, position
  ai         clicks and impressions inside Google's AI answers, by page or day
  why        why clicks changed: impressions, AI answers, CTR, with a noise check
  trend      weekly curve: step, slope or dip, checked against Google updates
  events     Google updates and reporting faults that move the numbers by themselves
  quickwins  queries/pages on positions 4-20 with impressions
  inspect    URL Inspection: is the page in Google's index and why not
  sitemaps   sitemaps known to Search Console (submit with --submit)
  psi        PageSpeed Insights (lab + field data) for URLs
  crux       Chrome UX Report field data for an origin or URL

Auth for Search Console: a service account key (JSON) in one of
  GSC_SERVICE_ACCOUNT_JSON  raw JSON or base64 of it (env or config/.env)
  GSC_SERVICE_ACCOUNT_FILE  path to the JSON file
  config/service-account.json
The service account e-mail must be added as a user of the property in
Search Console. The JWT is signed with the `openssl` CLI; the key is written
to a private temp file only for the duration of the signing call.

Auth for PageSpeed / CrUX: API key in PSI_API_KEY (or GOOGLE_API_KEY), sent as
the X-Goog-Api-Key header. If it is not set, the request goes without a key, so
a network secret of the environment (header X-Goog-Api-Key on
pagespeedonline.googleapis.com / chromeuxreport.googleapis.com) can supply it.

Output: at most ~30 lines to stdout, full tables as TSV in ../cache/ or --papka.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from xml.etree import ElementTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import razbor  # noqa: E402
import sobytiya  # noqa: E402

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(SKILL_DIR, "cache")
PAPKA = None  # --papka: таблицы клиники кладём в её базу, а не в общий кеш
CONFIG_DIR = os.path.join(SKILL_DIR, "config")

TOKEN_URI = "https://oauth2.googleapis.com/token"
GSC_V3 = "https://www.googleapis.com/webmasters/v3"
INSPECT_URL = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
PSI_URL = "https://pagespeedonline.googleapis.com/pagespeedonline/v5/runPagespeed"
CRUX_URL = "https://chromeuxreport.googleapis.com/v1/records:queryRecord"
SCOPE_RO = "https://www.googleapis.com/auth/webmasters.readonly"
SCOPE_RW = "https://www.googleapis.com/auth/webmasters"
PLACEHOLDERS = {"", "injected-by-proxy", "changeme", "your_key_here"}
STDOUT_ROWS = 25

# Ответы нейросетей в Google (AI Overviews, AI Mode): что отдаёт и чего не отдаёт API.
AI_START = date(2026, 5, 18)
AI_TYPES = ("web", "webMultimodal", "discover")
AI_NO_DIMS = {"query", "searchAppearance", "brandedClassification"}
# До этой даты Google записывал показы, CTR и место с искажением, клики верны.
CLEAN_START = date(2026, 4, 27)


class GscError(Exception):
    pass


# --------------------------------------------------------------------------- config

def _dotenv() -> dict:
    path = os.path.join(CONFIG_DIR, ".env")
    out = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def setting(name: str) -> str:
    val = os.environ.get(name)
    if val is None:
        val = _dotenv().get(name, "")
    return val.strip()


def load_service_account() -> dict:
    raw = setting("GSC_SERVICE_ACCOUNT_JSON")
    source = "GSC_SERVICE_ACCOUNT_JSON"
    if raw.lower() in PLACEHOLDERS:
        raw = ""
    if not raw:
        path = setting("GSC_SERVICE_ACCOUNT_FILE") or os.path.join(CONFIG_DIR, "service-account.json")
        path = os.path.expanduser(path)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                raw = fh.read()
            source = path
    if not raw:
        raise GscError(
            "Нет ключа сервисного аккаунта. Задай GSC_SERVICE_ACCOUNT_JSON (JSON или base64) "
            "в переменных среды, или положи файл в config/service-account.json. "
            "Инструкция: config/README.md")
    text = raw.strip()
    if not text.startswith("{"):
        try:
            text = base64.b64decode(text + "=" * (-len(text) % 4)).decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            raise GscError(f"{source}: не JSON и не base64 ({type(exc).__name__})") from None
    try:
        sa = json.loads(text)
    except json.JSONDecodeError as exc:
        raise GscError(f"{source}: JSON не читается (строка {exc.lineno})") from None
    if sa.get("type") != "service_account" or not sa.get("private_key") or not sa.get("client_email"):
        raise GscError(f"{source}: это не ключ сервисного аккаунта (нужны type=service_account, "
                       "client_email, private_key)")
    return sa


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def sign_rs256(message: bytes, private_key_pem: str) -> bytes:
    if not shutil.which("openssl"):
        raise GscError("Нужен openssl в PATH для подписи JWT")
    tmpdir = tempfile.mkdtemp(prefix="gsc-")
    keyfile = os.path.join(tmpdir, "k.pem")
    try:
        fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(private_key_pem)
        proc = subprocess.run(["openssl", "dgst", "-sha256", "-sign", keyfile],
                              input=message, capture_output=True, check=False)
        if proc.returncode != 0 or not proc.stdout:
            raise GscError("openssl не смог подписать JWT: ключ повреждён?")
        return proc.stdout
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def build_jwt(sa: dict, scope: str, now: int | None = None) -> str:
    now = int(now if now is not None else time.time())
    header = {"alg": "RS256", "typ": "JWT"}
    if sa.get("private_key_id"):
        header["kid"] = sa["private_key_id"]
    claims = {"iss": sa["client_email"], "scope": scope,
              "aud": sa.get("token_uri") or TOKEN_URI, "iat": now, "exp": now + 3600}
    signing_input = (b64url(json.dumps(header, separators=(",", ":")).encode()) + "." +
                     b64url(json.dumps(claims, separators=(",", ":")).encode())).encode()
    return signing_input.decode() + "." + b64url(sign_rs256(signing_input, sa["private_key"]))


_TOKENS: dict = {}


def access_token(scope: str = SCOPE_RO) -> str:
    if scope in _TOKENS:
        return _TOKENS[scope]
    sa = load_service_account()
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": build_jwt(sa, scope),
    }).encode()
    req = urllib.request.Request(sa.get("token_uri") or TOKEN_URI, data=body, method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            tok = json.loads(resp.read().decode())["access_token"]
    except urllib.error.HTTPError as exc:
        detail = _error_text(exc)
        raise GscError(f"Google не выдал токен (HTTP {exc.code}): {detail}. "
                       "Проверь, что ключ не удалён в Google Cloud и включён Search Console API.") from None
    _TOKENS[scope] = tok
    return tok


# --------------------------------------------------------------------------- http

def _error_text(exc: urllib.error.HTTPError) -> str:
    try:
        payload = json.loads(exc.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return exc.reason or "error"
    err = payload.get("error")
    if isinstance(err, dict):
        return f"{err.get('status', '')} {err.get('message', '')}".strip()
    return f"{err} {payload.get('error_description', '')}".strip()


def http_json(method: str, url: str, body=None, headers=None, timeout=60, retries=3):
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"Accept": "application/json"}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    delay = 2.0
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            if exc.code in (500, 502, 503, 504) and attempt < retries:
                time.sleep(delay)
                delay *= 2
                continue
            raise GscHttpError(exc.code, _error_text(exc)) from None
        except urllib.error.URLError as exc:
            if attempt < retries:
                time.sleep(delay)
                delay *= 2
                continue
            raise GscError(f"Сеть: {exc.reason}") from None
    raise GscError("unreachable")


class GscHttpError(GscError):
    def __init__(self, code: int, message: str):
        super().__init__(f"HTTP {code}: {message}")
        self.code = code
        self.message = message


def gsc(method: str, url: str, body=None, scope: str = SCOPE_RO):
    try:
        return http_json(method, url, body, {"Authorization": "Bearer " + access_token(scope)})
    except GscHttpError as exc:
        if exc.code == 403:
            raise GscError(
                f"{exc}. Сервисный аккаунт не добавлен пользователем этого ресурса в Search Console "
                "(Настройки → Пользователи и разрешения), или выключен Search Console API в проекте.") from None
        if exc.code == 429:
            raise GscError(f"{exc}. Квота Search Console исчерпана, повтори позже.") from None
        raise


def google_key_headers() -> dict:
    key = setting("PSI_API_KEY") or setting("GOOGLE_API_KEY")
    if key.lower() in PLACEHOLDERS:
        return {}
    return {"X-Goog-Api-Key": key}


# --------------------------------------------------------------------------- helpers

def ensure_cache() -> None:
    os.makedirs(CACHE_DIR, exist_ok=True)


def slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9.-]+", "_", text).strip("_")[:80]


def filtry(args) -> str:
    """Хвост имени файла: выборка по разделу или телефонам не затирает выгрузку по всему сайту."""
    chasti = []
    for klyuch, metka in (("country", ""), ("device", ""), ("type", ""),
                          ("page_contains", "str-"), ("query_contains", "zapros-")):
        v = getattr(args, klyuch, None)
        if not v or (klyuch == "type" and v == "web"):
            continue
        s = slug(v)[:40]
        if re.search(r"[^\x00-\x7f]", v) or not s:
            s = (s + "-" if s else "") + hashlib.md5(v.encode("utf-8")).hexdigest()[:6]
        chasti.append(metka + s)
    return "".join("_" + c for c in chasti)


def write_tsv(name: str, header: list, rows: list) -> str:
    papka = PAPKA or CACHE_DIR
    os.makedirs(papka, exist_ok=True)
    path = os.path.join(papka, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\t".join(header) + "\n")
        for r in rows:
            fh.write("\t".join("" if v is None else str(v).replace("\t", " ").replace("\n", " ") for v in r) + "\n")
    return path


def print_table(header: list, rows: list, limit: int = STDOUT_ROWS) -> None:
    shown = rows[:limit]
    cols = [[str(h)] + ["" if r[i] is None else str(r[i]) for r in shown] for i, h in enumerate(header)]
    widths = [min(max(len(c) for c in col), 70) for col in cols]
    for line_no in range(len(shown) + 1):
        cells = []
        for i, col in enumerate(cols):
            cell = col[line_no]
            if len(cell) > widths[i]:
                cell = cell[: widths[i] - 1] + "…"
            cells.append(cell.ljust(widths[i]))
        print("  ".join(cells).rstrip())
    if len(rows) > limit:
        print(f"… ещё {len(rows) - limit} строк в файле")


def list_sites(refresh: bool = False) -> list:
    ensure_cache()
    path = os.path.join(CACHE_DIR, "sites.json")
    if not refresh and os.path.isfile(path) and time.time() - os.path.getmtime(path) < 86400:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    entries = gsc("GET", f"{GSC_V3}/sites").get("siteEntry", [])
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(entries, fh, ensure_ascii=False, indent=1)
    return entries


def bare_domain(text: str) -> str:
    text = text.strip()
    if text.startswith("sc-domain:"):
        return text[len("sc-domain:"):].lower()
    host = urllib.parse.urlparse(text if "://" in text else "https://" + text).hostname or text
    host = host.lower()
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    return host[4:] if host.startswith("www.") else host


def resolve_site(arg: str) -> str:
    if arg.startswith("sc-domain:") or (arg.startswith("http") and arg.endswith("/")):
        return arg
    domain = bare_domain(arg)
    try:
        sites = [s["siteUrl"] for s in list_sites()]
    except GscError:
        sites = []
    for cand in (f"sc-domain:{domain}", f"https://{domain}/", f"https://www.{domain}/",
                 f"http://{domain}/", f"http://www.{domain}/"):
        if cand in sites:
            return cand
    if sites:
        raise GscError(f"Ресурса для {domain} нет среди доступных: {', '.join(sites)}")
    return f"sc-domain:{domain}"


def site_enc(site: str) -> str:
    return urllib.parse.quote(site, safe="")


def date_range(args) -> tuple:
    lag = 1 if getattr(args, "fresh", False) else 3
    end = date.fromisoformat(args.end) if args.end else date.today() - timedelta(days=lag)
    start = date.fromisoformat(args.start) if args.start else end - timedelta(days=args.days - 1)
    if start > end:
        raise GscError("start позже end")
    return start, end


def analytics(site: str, start: date, end: date, dims: list, filters: list, args,
              max_rows: int = 100000, scope: str | None = None, meta: dict | None = None) -> list:
    """Rows of searchAnalytics.query. scope="generativeAi" keeps only Google's AI answers."""
    if scope == "generativeAi":
        if args.type not in AI_TYPES:
            raise GscError(f"Ответы нейросетей Google считает только для типов {', '.join(AI_TYPES)}")
        banned = AI_NO_DIMS & (set(dims) | {f["dimension"] for f in filters})
        if banned:
            raise GscError(f"По ответам нейросетей Google не отдаёт: {', '.join(sorted(banned))}. "
                           "Есть страницы, дни, страны и устройства")
    rows, start_row = [], 0
    while True:
        body = {"startDate": start.isoformat(), "endDate": end.isoformat(), "dimensions": dims,
                "rowLimit": 25000, "startRow": start_row, "type": args.type,
                "dataState": "all" if getattr(args, "fresh", False) else "final"}
        if scope:
            body["scope"] = scope
        if filters:
            body["dimensionFilterGroups"] = [{"groupType": "and", "filters": filters}]
        resp = gsc("POST", f"{GSC_V3}/sites/{site_enc(site)}/searchAnalytics/query", body)
        if meta is not None:
            meta.update(resp.get("metadata") or {})
        batch = resp.get("rows", [])
        rows.extend(batch)
        if len(batch) < 25000 or len(rows) >= max_rows:
            return rows
        start_row += 25000


def build_filters(args) -> list:
    f = []
    if args.country:
        f.append({"dimension": "country", "operator": "equals", "expression": args.country.lower()})
    if args.device:
        f.append({"dimension": "device", "operator": "equals", "expression": args.device.upper()})
    if args.page_contains:
        f.append({"dimension": "page", "operator": "contains", "expression": args.page_contains})
    if args.query_contains:
        f.append({"dimension": "query", "operator": "contains", "expression": args.query_contains})
    return f


def totals(site, start, end, filters, args, scope: str | None = None) -> dict:
    rows = analytics(site, start, end, [], filters, args, scope=scope)
    if not rows:
        return {"clicks": 0, "impressions": 0, "ctr": 0.0, "position": 0.0}
    return rows[0]


def previous(start: date, end: date) -> tuple:
    """Такой же отрезок сразу перед этим."""
    span = (end - start).days + 1
    return start - timedelta(days=span), start - timedelta(days=1)


def pair(row: dict | None) -> tuple:
    row = row or {}
    return int(row.get("clicks", 0)), int(row.get("impressions", 0))


def by_key(rows: list) -> dict:
    return {r["keys"][0]: r for r in rows}


def ru(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def load_events() -> tuple:
    """События Google и строка о свежести списка; без сети работаем по списку из файла."""
    return sobytiya.vse(CACHE_DIR, lambda url: http_json("GET", url, timeout=15, retries=0))


def warn_events(prev, cur, topics: set, country: str | None = None, limit: int = 5) -> list:
    """Печатает, что могло сдвинуть цифры само. prev=None, когда период один."""
    events, _ = load_events()
    lines = sobytiya.preduprezhdeniya(events, prev, cur, topics, country)
    if lines:
        print("Мешает сравнению:" if prev else "Учесть при чтении:")
        for line in lines[:limit]:
            print(f"  - {line}")
        if len(lines) > limit:
            print(f"  … ещё {len(lines) - limit}, весь список: gsc.py events")
    return lines


def google_brand(site, start, end, filters, args) -> dict | None:
    """Деление Google «с названием / без названия». None, если Google его не даёт."""
    if any(f["dimension"] == "query" for f in filters):
        return None
    try:
        rows = analytics(site, start, end, ["brandedClassification"], filters, args)
    except GscHttpError as exc:
        if exc.code == 400:
            return None
        raise
    out = {r["keys"][0]: pair(r) for r in rows if r["keys"][0] in ("BRANDED", "NON_BRANDED")}
    return out or None


def last_full_day(site, end, args) -> date | None:
    """Последний день, который Google досчитал. Нужен только при --fresh."""
    meta: dict = {}
    analytics(site, end - timedelta(days=5), end, ["date"], [], args, meta=meta)
    first = meta.get("firstIncompleteDate") or meta.get("first_incomplete_date")
    return date.fromisoformat(first[:10]) - timedelta(days=1) if first else None


def po_dannym(site: str, start: date, end: date, args) -> tuple:
    """Период до последнего дня, который Google уже отдал: пустой хвост иначе выглядит падением."""
    if getattr(args, "fresh", False):
        return start, end
    dni = [r["keys"][0] for r in analytics(site, end - timedelta(days=9), end, ["date"], [], args) if r.get("impressions")]
    if not dni:
        vse = [r["keys"][0] for r in analytics(site, date.today() - timedelta(days=485), date.today() - timedelta(days=1),
                                               ["date"], [], args) if r.get("impressions")]
        if vse and date.fromisoformat(min(vse)) > end:
            print(f"Данные этого сайта в Google начинаются с {ru(date.fromisoformat(min(vse)))}: "
                  "за выбранный период их нет, сравнить не с чем. Это не поломка")
            return start, end
        print(f"ВНИМАНИЕ: с {ru(end - timedelta(days=9))} по {ru(end)} у сайта нет ни одного показа. Это обрыв данных или "
              "закрытый сайт, а не обычное падение: проверить inspect, robots.txt и права на ресурс")
        return start, end
    last = date.fromisoformat(max(dni))
    if last >= end:
        return start, end
    if args.end:
        print(f"ВНИМАНИЕ: Google отдал данные только по {ru(last)}, хвост периода пустой, сдвигу не верить. "
              f"Повторить с --end {last}")
        return start, end
    print(f"Google отдал данные только по {ru(last)}: период сдвинут, чтобы пустые дни не выглядели падением")
    return start - (end - last), last


def fmt_row(r: dict) -> tuple:
    return (int(r.get("clicks", 0)), int(r.get("impressions", 0)),
            round(100 * r.get("ctr", 0.0), 1), round(r.get("position", 0.0), 1))


# --------------------------------------------------------------------------- commands

def cmd_doctor(args) -> int:
    ok = True
    print("== Search Console")
    try:
        sa = load_service_account()
        print(f"ключ: найден, сервисный аккаунт {sa['client_email']} (проект {sa.get('project_id', '?')})")
        access_token()
        print("токен: Google выдал")
        sites = list_sites(refresh=True)
        if sites:
            for s in sites:
                print(f"ресурс: {s['siteUrl']}  права: {s.get('permissionLevel')}")
        else:
            ok = False
            print("ресурсов нет: добавь e-mail сервисного аккаунта пользователем в Search Console")
    except GscError as exc:
        ok = False
        print(f"ошибка: {exc}")
    print("== PageSpeed / CrUX")
    if google_key_headers():
        print("ключ API: задан в PSI_API_KEY / GOOGLE_API_KEY")
    else:
        print("ключ API: в переменных нет; сработает, только если его подставляет прокси среды "
              "(network secret, заголовок X-Goog-Api-Key). Проверка: gsc.py psi <url>")
    print("== openssl:", "есть" if shutil.which("openssl") else "НЕТ")
    return 0 if ok else 1


def cmd_sites(args) -> int:
    sites = list_sites(refresh=args.refresh)
    rows = [(s["siteUrl"], s.get("permissionLevel", "")) for s in sites]
    print_table(["siteUrl", "permission"], rows)
    if not rows:
        print("Нет ресурсов. Добавь e-mail сервисного аккаунта в Search Console → Пользователи и разрешения.")
    return 0


def cmd_perf(args) -> int:
    site = resolve_site(args.site)
    start, end = date_range(args)
    start, end = po_dannym(site, start, end, args)
    dims = [d.strip() for d in args.dims.split(",") if d.strip()]
    filters = build_filters(args)
    tot = totals(site, start, end, filters, args)
    rows = analytics(site, start, end, dims, filters, args)
    prev_map, ptot, prev = {}, None, None
    if args.compare:
        prev = pstart, pend = previous(start, end)
        ptot = totals(site, pstart, pend, filters, args)
        for r in analytics(site, pstart, pend, dims, filters, args):
            prev_map[tuple(r["keys"])] = r
    brand = re.compile(args.brand, re.I) if args.brand else None
    out = []
    for r in rows:
        keys = r["keys"]
        c, i, ctr, pos = fmt_row(r)
        line = list(keys) + [c, i, ctr, pos]
        if brand is not None and "query" in dims:
            line.append("brand" if brand.search(keys[dims.index("query")]) else "nonbrand")
        if args.compare:
            p = prev_map.get(tuple(keys), {})
            line += [int(p.get("clicks", 0)), c - int(p.get("clicks", 0)),
                     round(p.get("position", 0.0), 1) if p else ""]
        out.append(line)
    if dims == ["date"]:
        out.sort(key=lambda x: x[0])
    else:
        out.sort(key=lambda x: (-x[len(dims)], -x[len(dims) + 1]))
    header = dims + ["clicks", "impressions", "ctr%", "position"]
    if brand is not None and "query" in dims:
        header.append("segment")
    if args.compare:
        header += ["clicks_prev", "clicks_delta", "position_prev"]
    if args.hidden:
        if dims != ["page"]:
            raise GscError("--hidden работает только с --dims page: скрытое видно как разница между "
                           "строкой страницы и суммой её запросов")
        visible: dict = {}
        for r in analytics(site, start, end, ["page", "query"], filters, args):
            c, i = visible.get(r["keys"][0], (0, 0))
            visible[r["keys"][0]] = (c + int(r.get("clicks", 0)), i + int(r.get("impressions", 0)))
        hidden = razbor.skrytye({x[0]: (x[1], x[2]) for x in out}, visible)
        for line in out:
            h = hidden[line[0]]
            line += [h["kliki"], h["dolya_pokazov"]]
        header += ["hidden_clicks", "hidden_impr%"]
    name = f"perf_{slug(site)}_{'-'.join(dims) or 'total'}_{start}_{end}{filtry(args)}.tsv"
    path = write_tsv(name, header, out)
    c, i, ctr, pos = fmt_row(tot)
    print(f"{site}  {start}..{end}  ({args.type}{', ' + args.country if args.country else ''})")
    print(f"Итого: клики {c}, показы {i}, CTR {ctr}%, ср. позиция {pos}")
    if ptot is not None:
        pc, pi, _, ppos = fmt_row(ptot)
        print(f"Прошлый период: клики {pc}, показы {pi}, ср. позиция {ppos}")
        noise = razbor.shum(pc, c)
        print(f"Сдвиг кликов {c - pc:+d}, случайный разброс ±{noise['koridor']:g}: "
              f"{'это шум' if noise['eto_shum'] else 'сдвиг настоящий, причину покажет gsc.py why'}")
    if args.fresh:
        full = last_full_day(site, end, args)
        print(f"Последний досчитанный день: {ru(full)}, дальше цифры ещё вырастут" if full else
              "Google не отметил недосчитанных дней")
    if args.brand or args.google_brand:
        split = google_brand(site, start, end, filters, args)
        if split:
            (bk, bp), (nk, np) = split.get("BRANDED", (0, 0)), split.get("NON_BRANDED", (0, 0))
            print(f"Деление Google: с названием сайта клики {bk}, показы {bp}; без названия клики {nk}, показы {np}")
        else:
            print("Google не делит запросы этого сайта на «с названием» и «без»: мало показов или ресурс "
                  "не верхнего уровня. Верим --brand")
    if args.hidden and out:
        hc = sum(x[-2] for x in out)
        print(f"Запрос скрыт: {hc} кликов из {sum(x[1] for x in out)}. Рост считаем по страницам, "
              "видимые запросы только подсказка")
    if "query" in dims and c:
        seen = sum(x[len(dims)] for x in out)
        print(f"Клики с видимыми запросами: {seen} из {c} ({round(100 * seen / c)}%), "
              "остальное Google скрывает (редкие запросы)")
        if brand is not None:
            bc = sum(x[len(dims)] for x in out if x[len(dims) + 4] == "brand")
            bi = sum(x[len(dims) + 1] for x in out if x[len(dims) + 4] == "brand")
            print(f"Бренд: клики {bc}, показы {bi}; небрендовые видимые: клики {seen - bc}, "
                  f"показы {sum(x[len(dims) + 1] for x in out) - bi}")
    topics = {"pokazy", "kliki"} | ({"ctr"} if args.compare else set()) | ({"brend"} if args.brand or args.google_brand else set())
    warn_events(prev, (start, end), topics | ({"discover"} if args.type == "discover" else set()), args.country)
    print_table(header, out, args.limit)
    print(f"Файл: {path}")
    return 0


# Сдвиг кликов, ответы нейросетей, форма кривой -------------------------------

AI_EMPTY = ("Внутри ответов нейросетей сайт за этот срок не показывали. Это не ошибка доступа. Проверьте: "
            "не выключены ли ответы нейросетей для сайта в настройках Search Console, нет ли на страницах "
            "nosnippet, хватает ли у сайта показов вообще.")
ROW_NAMES = {"pokazy": "показы", "dolya_ai": "доля показов внутри ответов нейросети",
             "ctr_vne": "кликабельность вне ответов", "ctr_vnutri": "кликабельность внутри ответов"}


def ai_period(start: date, end: date) -> date:
    if end < AI_START:
        raise GscError(f"Данные об ответах нейросетей начинаются {ru(AI_START)}, этот период раньше")
    if start < AI_START:
        print(f"Начало сдвинуто на {ru(AI_START)}: раньше Google этих данных не отдаёт")
        return AI_START
    return start


def section(url: str) -> str:
    """Первый раздел адреса: /implantaciya/all-on-4/ → /implantaciya/."""
    path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    parts = [p for p in path.split("/") if p]
    return f"/{parts[0]}/" if len(parts) > 1 or (parts and path.endswith("/")) else (path or "/")


def split_pages(rows: list) -> tuple:
    """Страницы и отдельно строки с якорем: показ якоря повторяет показ самой страницы."""
    pages = [r for r in rows if "#" not in r["keys"][0]]
    return pages, [r for r in rows if "#" in r["keys"][0]]


def ai_rows(site, start, end, by, filters, args) -> tuple:
    """Ключ → ((клики, показы) всего, (клики, показы) внутри ответов) и число строк с якорем."""
    dim = "page" if by == "section" else by
    total, anchors = split_pages(analytics(site, start, end, [dim], filters, args)) if dim == "page" else \
        (analytics(site, start, end, [dim], filters, args), [])
    inside = analytics(site, start, end, [dim], filters, args, scope="generativeAi")
    if dim == "page":
        inside = split_pages(inside)[0]
    out: dict = {}
    for pos, rows in enumerate((total, inside)):
        for r in rows:
            key = section(r["keys"][0]) if by == "section" else r["keys"][0]
            cell = out.setdefault(key, [[0, 0], [0, 0]])
            c, i = pair(r)
            cell[pos][0] += c
            cell[pos][1] += i
    return {k: (tuple(a), tuple(b)) for k, (a, b) in out.items()}, len(anchors)


def cmd_ai(args) -> int:
    site = resolve_site(args.site)
    start, end = date_range(args)
    if args.compare:
        start, end = po_dannym(site, start, end, args)
    start = ai_period(start, end)
    filters = build_filters(args)
    prev = previous(start, end) if args.compare else None
    if prev and prev[0] < AI_START:
        raise GscError(f"Для сравнения нужен прошлый отрезок целиком после {ru(AI_START)}: уменьшите --days")
    (c, i), (ca, ia) = pair(totals(site, start, end, filters, args)), \
        pair(totals(site, start, end, filters, args, scope="generativeAi"))
    print(f"{site}  {start}..{end}  ({args.type}{', ' + args.country if args.country else ''})")
    if not ia:
        print(AI_EMPTY)
        return 0
    print(f"Внутри ответов нейросетей: показы {ia} ({razbor.procent(ia, i)}% всех), клики {ca}, "
          f"CTR {razbor.procent(ca, ia, 2)}%")
    print(f"Вне ответов: показы {i - ia}, клики {c - ca}, CTR {razbor.procent(c - ca, i - ia, 2)}%")
    rows, anchors = ai_rows(site, start, end, args.by, filters, args)
    judged, with_delta = args.by in ("page", "section"), bool(prev) and args.by != "date"
    before: dict = {}
    if prev:
        _, pi = pair(totals(site, *prev, filters, args))
        pca, pia = pair(totals(site, *prev, filters, args, scope="generativeAi"))
        print(f"Раньше ({ru(prev[0])}–{ru(prev[1])}) внутри ответов: показы {pia} ({razbor.procent(pia, pi)}% всех), "
              f"клики {pca}")
        if with_delta:
            before = ai_rows(site, *prev, args.by, filters, args)[0]
    out = []
    for key in list(rows) + [k for k in before if k not in rows]:
        total, inside = rows.get(key, ((0, 0), (0, 0)))
        line = [key, total[0], total[1], inside[0], inside[1], razbor.procent(inside[1], total[1])]
        if judged:
            line.append(razbor.STRANICA[razbor.sud_stranicy(total, inside)])
        if with_delta:
            line.append(inside[1] - before.get(key, ((0, 0), (0, 0)))[1][1])
        out.append(line)
    out.sort(key=(lambda x: x[0]) if args.by == "date" else (lambda x: (-x[4], -x[2])))
    header = [args.by, "clicks", "impressions", "ai_clicks", "ai_impr", "ai_share%"]
    header += ["verdict"] if judged else []
    header += ["ai_impr_delta"] if with_delta else []
    path = write_tsv(f"ai_{slug(site)}_{args.by}_{start}_{end}{filtry(args)}.tsv", header, out)
    if anchors:
        print(f"Без строк с якорем (#раздел): {anchors}, их показы уже посчитаны у самой страницы")
    warn_events(prev, (start, end), {"ai"}, args.country)
    print_table(header, out, args.limit)
    print("Запросов и места внутри ответов Google не отдаёт. Показ записан, только если ответ сослался на сайт.")
    print(f"Файл: {path}")
    return 0


def vypavshie(site, start, end, new: dict, filters, args) -> list:
    """Страницы, у которых за 90 дней показы были, а за последний период их почти нет: [(адрес, показы, переходы, день)].

    Сравнение двух соседних отрезков такую страницу прячет: если она пропала раньше, пусто с обеих сторон."""
    davno = end - timedelta(days=89)
    if davno >= start:
        return []
    bylo = by_key(split_pages(analytics(site, davno, start - timedelta(days=1), ["page"], filters, args))[0])
    dney = (start - davno).days
    rez = []
    for url, r in bylo.items():
        c, i = pair(r)
        zhdali = i * ((end - start).days + 1) / dney
        if i >= 30 and zhdali >= 10 and new.get(url, (0, 0))[1] <= 0.05 * zhdali:
            rez.append((url, i, c))
    rez.sort(key=lambda x: (-x[2], -x[1], x[0]))
    gotovo = []
    for url, i, c in rez[:5]:
        dni = analytics(site, davno, end, ["date"], filters + [{"dimension": "page", "operator": "equals",
                                                                "expression": url}], args)
        dni = [r["keys"][0] for r in dni if r.get("impressions")]
        gotovo.append((url, i, c, date.fromisoformat(max(dni)) if dni else None))
    return gotovo + [(u, i, c, None) for u, i, c in rez[5:]]


def cmd_why(args) -> int:
    site = resolve_site(args.site)
    start, end = date_range(args)
    start, end = po_dannym(site, start, end, args)
    prev = previous(start, end)
    filters = build_filters(args)
    days = (end - start).days + 1
    note = None
    if prev[0] < AI_START:
        note = f"прошлый отрезок начинается раньше {ru(AI_START)}, до этого дня Google долю ответов не отдаёт"
    elif args.type not in AI_TYPES:
        note = f"для типа {args.type} Google ответов нейросетей не считает"
    elif args.query_contains:
        note = "с фильтром по запросу Google долю ответов не отдаёт"
    known = note is None
    before, now = totals(site, *prev, filters, args), totals(site, start, end, filters, args)
    zero = {"clicks": 0, "impressions": 0}
    ai_before = totals(site, *prev, filters, args, scope="generativeAi") if known else zero
    ai_now = totals(site, start, end, filters, args, scope="generativeAi") if known else zero
    res = razbor.razlozhit({"vsego": pair(before), "ai": pair(ai_before)},
                           {"vsego": pair(now), "ai": pair(ai_now)}, ai_izvestno=known)
    print(f"{site}  сейчас {ru(start)}–{ru(end)}, раньше {ru(prev[0])}–{ru(prev[1])}  "
          f"({args.type}{', ' + args.country if args.country else ''})")
    print(f"Клики {res['kliki_do']} → {res['kliki_posle']} ({res['sdvig']:+d}, случайный разброс "
          f"±{res['shum']['koridor']:g}); показы {pair(before)[1]} → {pair(now)[1]}; "
          f"место {before.get('position', 0):.1f} → {now.get('position', 0):.1f}")
    if known:
        print(f"Показов внутри ответов нейросети {res['dolya_ai_do']:g}% → {res['dolya_ai_posle']:g}%; CTR вне ответов "
              f"{res['ctr_vne_do']:g}% → {res['ctr_vne_posle']:g}%, внутри {res['ctr_vnutri_do']:g}% → "
              f"{res['ctr_vnutri_posle']:g}%")
    else:
        print(f"CTR {res['ctr_vne_do']:g}% → {res['ctr_vne_posle']:g}%. Доли ответов нейросети нет: {note}")
    old = {k: pair(r) for k, r in by_key(split_pages(analytics(site, *prev, ["page"], filters, args))[0]).items()}
    new = {k: pair(r) for k, r in by_key(split_pages(analytics(site, start, end, ["page"], filters, args))[0]).items()}
    out = []
    for url in set(old) | set(new):
        (c1, i1), (c2, i2) = old.get(url, (0, 0)), new.get(url, (0, 0))
        out.append([url, c1, c2, c2 - c1, i1, i2, "шум" if razbor.shum(c1, c2)["eto_shum"] else "сдвиг"])
    out.sort(key=lambda x: (-abs(x[3]), -abs(x[5] - x[4]), x[0]))
    upali = vypavshie(site, start, end, new, filters, args)
    sdvinulis = [x for x in out if x[6] == "сдвиг" and x[0] not in {u[0] for u in upali}]
    tiho = res["kod"] in ("bez_izmeneniy", "malo", "shum")
    if tiho and (upali or sdvinulis):
        print(f"ВЫВОД: по сайту целиком {res['sdvig']:+d}, это внутри разброса, но у отдельных страниц сдвиг есть. "
              "Смотреть их, а не сумму")
    else:
        print(f"ВЫВОД: {res['vyvod']}")
    if upali:
        print("ВЫПАЛИ ИЗ ПОКАЗОВ (за 90 дней показы были, сейчас почти нет). Сначала они: inspect, код ответа, noindex, "
              "переадресация")
        for url, i, c, den in upali[:5]:
            print(f"  {url}: раньше показов {i}, переходов {c}" + (f", последний показ {ru(den)}" if den else ""))
        if len(upali) > 5:
            print(f"  и ещё страниц: {len(upali) - 5}")
    if tiho and sdvinulis:
        print("Сдвиг больше разброса: " + "; ".join(f"{x[0]} {x[1]} → {x[2]}" for x in sdvinulis[:3])
              + (f"; ещё {len(sdvinulis) - 3}" if len(sdvinulis) > 3 else "")
              + f". Страниц в сравнении {len(out)}: одна из двадцати выходит за разброс и случайно")
    if not tiho:
        print(f"Из чего сложилось {res['sdvig']:+d}:")
        for name, value in res["stroki"].items():
            if known or name in ("pokazy", "ctr_vne"):
                label = ROW_NAMES[name] if known else ROW_NAMES[name].replace(" вне ответов", "")
                fork = res["vilka_ai"] if name == "dolya_ai" else None
                print(f"  {value:+6d}  {label}" + (f" (точнее не сказать: от {fork[0]:+d} до {fork[1]:+d})" if fork else ""))
        for name in res["proverit"]:
            print(f"Проверить: {razbor.PROVERIT[name]}")
        if known and (pair(ai_before)[1] or pair(ai_now)[1]):
            for text in razbor.OGOVORKI:
                print(f"Оговорка: {text}")
    if days % 7:
        print(f"Период {days} дн. не кратен неделе, выходные легли неровно: берите 28")
    warn_events(prev, (start, end), {"pokazy", "kliki", "ctr", "ai"} | ({"discover"} if args.type == "discover" else set()),
                args.country, limit=4)
    header = ["page", "clicks_prev", "clicks", "clicks_delta", "impr_prev", "impr", "noise"]
    path = write_tsv(f"why_{slug(site)}_{start}_{end}{filtry(args)}.tsv", header, out)
    if out:
        print("Страницы с самым большим сдвигом:")
        print_table(header, out, min(args.limit, 8))
    print(f"Файл: {path}")
    return 0


def weeks(rows: list, end: date, count: int) -> list:
    """Строки по дням → недели, последняя кончается в end: (начало, клики, показы, место)."""
    cells = [[0, 0, 0.0] for _ in range(count)]
    for r in rows:
        n = (end - date.fromisoformat(r["keys"][0])).days // 7
        if 0 <= n < count:
            c, i = pair(r)
            cell = cells[count - 1 - n]
            cell[0] += c
            cell[1] += i
            cell[2] += r.get("position", 0.0) * i
    return [(end - timedelta(days=7 * (count - k) - 1), c, i, round(p / i, 1) if i else 0.0)
            for k, (c, i, p) in enumerate(cells)]


def cmd_trend(args) -> int:
    if args.weeks < razbor.MIN_NEDEL:
        raise GscError(f"Для формы кривой нужно не меньше {razbor.MIN_NEDEL} недель")
    site = resolve_site(args.site)
    end = date.fromisoformat(args.end) if args.end else date.today() - timedelta(days=3)
    start = end - timedelta(days=7 * args.weeks - 1)
    start, end = po_dannym(site, start, end, args)
    rows = weeks(analytics(site, start, end, ["date"], build_filters(args), args), end, args.weeks)
    events, fresh = load_events()
    metric = {"clicks": 1, "impressions": 2}[args.metric]
    shape = razbor.forma([r[metric] for r in rows])
    topics = {"ctr", "kliki"} if metric == 1 else {"ctr", "pokazy"}
    if args.type == "discover":
        topics.add("discover")
    out = []
    for day, c, i, pos in rows:
        marks = [e["tekst"] for e in sobytiya.ryadom(events, topics, day, day + timedelta(days=6), 0, args.country)
                 if e["vid"] != "sboy"]
        out.append([day.isoformat(), c, i, round(100 * c / i, 1) if i else 0.0, pos, "; ".join(marks)])
    word = "кликов" if metric == 1 else "показов"
    print(f"{site}  {ru(start)}–{ru(end)}, недель: {args.weeks}, смотрим на {'клики' if metric == 1 else 'показы'}"
          f"{', ' + args.country if args.country else ''}")
    header = ["week_from", "clicks", "impressions", "ctr%", "position", "google"]
    path = write_tsv(f"trend_{slug(site)}_{start}_{end}{filtry(args)}.tsv", header, out)
    print_table(header, out, STDOUT_ROWS)
    print(f"ФОРМА: {razbor.FORMA[shape['vid']]}")
    if shape["vid"] in ("stupen", "neyasno", "polog"):
        change = f", это {shape['procent']:+d}%" if shape["procent"] is not None else ""
        print(f"В неделю {word}: {shape['bylo']:g} → {shape['stalo']:g}{change}")
    if shape["vid"] in ("stupen", "neyasno"):
        week = rows[shape["mesto"]][0]
        near = [f"{e['tekst']} ({sobytiya.sroki(e)})"
                for e in sobytiya.ryadom(events, topics, week, week + timedelta(days=6), 7, args.country)]
        print(f"Перелом на неделе с {ru(week)}. " + (
            f"Рядом у Google: {'; '.join(near)}. Совпало по времени, причину этим ещё не доказали."
            if near else "Обновлений Google рядом нет: сверьте с журналом правок (robots.txt, noindex, canonical, "
                         "адреса, шаблон) и с сезоном."))
        k = shape["mesto"]

        def side(part):
            clicks, impr = sum(r[1] for r in part), sum(r[2] for r in part)
            return (clicks / len(part), impr / len(part),
                    sum(r[3] * r[2] for r in part) / impr if impr else 0.0)
        a, b = side(rows[:k]), side(rows[k:])
        print(f"До перелома показов в неделю {a[1]:.0f}, CTR {razbor.procent(a[0], a[1])}%, место {a[2]:.1f}; после "
              f"{b[1]:.0f}, {razbor.procent(b[0], b[1])}%, {b[2]:.1f}")
        if start < CLEAN_START:
            print(f"До {ru(CLEAN_START)} Google записывал показы и место с искажением, поэтому причину по ним не называем")
        else:
            print(f"Что двинулось: {razbor.PERELOM[razbor.chto_dvinulos(a, b)]}")
    elif shape["vid"] == "polog":
        print("Пологий спад обычно значит, что содержание устарело или соседи обошли. Пологий рост оценивайте "
              "рядом с контрольными страницами.")
    elif shape["vid"] == "proval":
        print("Выпали недели с " + ", ".join(ru(rows[n][0]) for n in shape["nedeli"])
              + ": проверьте доступность сайта, robots.txt и праздники.")
    if start < CLEAN_START and metric == 2:
        print(f"До {ru(CLEAN_START)} Google записывал показы с искажением: форме показов не верим, смотрите клики")
    print(f"({fresh})")
    print(f"Файл: {path}")
    return 0


def prochitat_tipy(put: str) -> list:
    """Файл «адрес, тип»: через табуляцию, точку с запятой или запятую; звёздочка в конце адреса значит «всё, что начинается так»."""
    try:
        stroki = open(put, encoding="utf-8-sig").read().splitlines()
    except OSError as exc:
        raise GscError(f"не открыть {put}: {exc.strerror}")
    rez = []
    for s in stroki:
        chasti = [x.strip() for x in re.split(r"\t|;|,", s) if x.strip()]
        if len(chasti) < 2 or s.lstrip().startswith("#"):
            continue
        put_str = re.sub(r"^https?://[^/]+", "", chasti[0])
        if put_str.startswith("/"):
            rez.append((put_str, chasti[1]))
    if not rez:
        raise GscError(f"в {put} нет строк «адрес, тип», например: /uslugi/implantaciya/<табуляция>услуги и цены")
    return rez


def tip_adresa(url: str, tipy: list) -> str:
    """Точный адрес главнее звёздочки, длинная звёздочка главнее короткой."""
    put = re.sub(r"^https?://[^/]+", "", url).split("?")[0] or "/"
    for a, tip in tipy:
        if not a.endswith("*") and a.rstrip("/") == put.rstrip("/"):
            return tip
    zv = [(len(a), tip) for a, tip in tipy if a.endswith("*") and put.startswith(a[:-1])]
    return max(zv)[1] if zv else "остальное"


def cmd_okna(args) -> int:
    """Два и больше отрезков рядом, страницы сложены по типам. Главная цифра и проверки «до и после даты»."""
    site = resolve_site(args.site)
    okna = []
    for o in args.okno or []:
        m = re.fullmatch(r"(\d{4}-\d\d-\d\d):(\d{4}-\d\d-\d\d)", o)
        if not m:
            raise GscError(f"--okno {o}: нужно ГГГГ-ММ-ДД:ГГГГ-ММ-ДД")
        a, b = (date.fromisoformat(x) for x in m.groups())
        if a > b:
            raise GscError(f"--okno {o}: начало позже конца")
        okna.append((a, b))
    if not okna:
        a, b = po_dannym(site, *date_range(args), args)
        okna = [previous(a, b), (a, b)]
    tipy = prochitat_tipy(args.tipy) if args.tipy else []
    filters = build_filters(args)
    imya = [{"dimension": "query", "operator": "includingRegex", "expression": args.brand}] if args.brand else None
    itogi, stranicy, po_imeni = {}, {}, [0 for _ in okna]
    for n, (a, b) in enumerate(okna):
        s_imenem = {u: pair(r) for u, r in by_key(split_pages(
            analytics(site, a, b, ["page"], filters + imya, args))[0]).items()} if imya else {}
        for url, r in by_key(split_pages(analytics(site, a, b, ["page"], filters, args))[0]).items():
            c, i = pair(r)
            minus = s_imenem.get(url, (0, 0))
            c, i = max(0, c - minus[0]), max(0, i - minus[1])
            po_imeni[n] += minus[0]
            tip = tip_adresa(url, tipy) if tipy else "все страницы"
            for kuda, klyuch in ((itogi, tip), (stranicy, url)):
                x = kuda.setdefault(klyuch, [[0, 0] for _ in okna])
                x[n][0] += c
                x[n][1] += i
    print(f"{site}  переходы и показы по отрезкам" + (f", без запросов с именем «{args.brand}»" if args.brand else ", все запросы"))
    header = ["tip"] + [f"{chto} {a:%d.%m}-{b:%d.%m}" for a, b in okna for chto in ("переходы", "показы")]
    poryadok = list(dict.fromkeys(tip for _, tip in tipy)) + ["остальное", "все страницы"]
    ryady = [[tip] + [x for para in itogi[tip] for x in para] for tip in poryadok if tip in itogi]
    print_table(header, ryady, 20)
    dlina = {(b - a).days + 1 for a, b in okna}
    if len(dlina) > 1:
        print(f"Отрезки разной длины ({', '.join(str(x) for x in sorted(dlina))} дн.): сравнивать нельзя, возьмите одинаковые")
    elif len(okna) == 2:
        for r in ryady:
            s = razbor.shum(r[1], r[3])
            print(f"  {r[0]}: {r[1]} → {r[3]}, " + ("внутри обычного разброса" if s["eto_shum"] else "больше обычного разброса")
                  + f" (±{s['koridor']:g})")
    if args.brand and not any(po_imeni):
        print("ВНИМАНИЕ: по имени не нашлось ни одного перехода, значит имя, скорее всего, не вычтено. Проверьте выражение: "
              f"gsc.py perf --site {site} --brand '{args.brand}'")
    elif args.brand:
        print(f"Переходов по имени (видимые запросы): {' → '.join(str(x) for x in po_imeni)}. Скрытые Google запросы остались "
              "в таблице выше: часть из них тоже с именем, на страницах услуг и цен таких обычно мало")
    fayl = f"okna_{slug(site)}_{okna[0][0]}_{okna[-1][1]}{filtry(args)}{'_bez-imeni' if args.brand else ''}.tsv"
    polno = [[u, tip_adresa(u, tipy) if tipy else ""] + [x for para in v for x in para]
             for u, v in sorted(stranicy.items(), key=lambda p: (-sum(x[0] for x in p[1]), p[0]))]
    print(f"Файл: {write_tsv(fayl, ['page'] + header, polno)}")
    return 0


def cmd_events(args) -> int:
    events, fresh = load_events()
    today = date.today()
    since = today - timedelta(days=args.days)
    shown = [e for e in events if sobytiya.den(e["s"]) >= since
             or (e["vid"] in ("obnovlenie", "sboy") and (not e.get("po") or sobytiya.den(e["po"]) >= since))]
    print(f"События Google за {args.days} дн. ({fresh})")
    for e in shown[-STDOUT_ROWS:]:
        print(f"  {sobytiya.sroki(e):25}  {e['tekst']}")
    clean = sobytiya.chistoe_okno(events, today)
    if clean:
        event, before, after = clean
        if after is None:
            print(f"Сейчас идёт {event['tekst']}: сайт не правим и не меряем, ждём конца и ещё неделю")
        else:
            print(f"После последнего ({event['tekst']}) Google советует ждать неделю и сравнивать "
                  f"{ru(before[0])}–{ru(before[1])} с {ru(after[0])}–{ru(after[1])}"
                  + ("" if after[1] < today - timedelta(days=2) else ", эти дни ещё не досчитаны"))
    return 0


def cmd_quickwins(args) -> int:
    site = resolve_site(args.site)
    start, end = date_range(args)
    dims = ["query", "page"] if args.by == "query-page" else [args.by]
    rows = analytics(site, start, end, dims, build_filters(args), args)
    brand = re.compile(args.brand, re.I) if args.brand else None
    out = []
    for r in rows:
        c, i, ctr, pos = fmt_row(r)
        if not (args.min_pos <= pos <= args.max_pos) or i < args.min_impr:
            continue
        if brand is not None and "query" in dims and brand.search(r["keys"][0]):
            continue
        out.append(list(r["keys"]) + [c, i, ctr, pos])
    out.sort(key=lambda x: -x[len(dims) + 1])
    header = dims + ["clicks", "impressions", "ctr%", "position"]
    path = write_tsv(f"quickwins_{slug(site)}_{args.by}_{start}_{end}{filtry(args)}.tsv", header, out)
    print(f"{site}  {start}..{end}: позиции {args.min_pos}-{args.max_pos}, показов ≥ {args.min_impr}"
          f"{', без бренда' if brand else ''}: {len(out)}")
    if start < CLEAN_START:
        print(f"До {ru(CLEAN_START)} Google записывал показы и место с искажением: берите период после этого дня")
    print_table(header, out, args.limit)
    print(f"Файл: {path}")
    return 0


def sitemap_urls(url: str, depth: int = 0) -> list:
    req = urllib.request.Request(url, headers={"User-Agent": "gsc-skill/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        tree = ElementTree.fromstring(resp.read())
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    locs = [e.text.strip() for e in tree.iter(f"{ns}loc") if e.text]
    if tree.tag == f"{ns}sitemapindex" and depth < 1:
        out = []
        for child in locs:
            out.extend(sitemap_urls(child, depth + 1))
        return out
    return locs


def cmd_inspect(args) -> int:
    site = resolve_site(args.site)
    urls = list(args.urls)
    if args.file:
        with open(args.file, encoding="utf-8") as fh:
            urls += [ln.strip() for ln in fh if ln.strip().startswith("http")]
    if args.sitemap:
        urls += sitemap_urls(args.sitemap)
    urls = list(dict.fromkeys(urls))
    if not urls:
        raise GscError("Нет URL: передай адреса, --file или --sitemap")
    if len(urls) > args.max:
        print(f"URL {len(urls)}, проверю первые {args.max} (--max; квота Google 2000 в день на ресурс)")
        urls = urls[: args.max]
    header = ["url", "verdict", "coverageState", "indexingState", "pageFetchState", "robotsTxtState",
              "lastCrawlTime", "crawledAs", "googleCanonical", "userCanonical", "canonicalMismatch",
              "inSitemaps", "referringUrls"]
    out = []
    for n, url in enumerate(urls, 1):
        try:
            resp = gsc("POST", INSPECT_URL, {"inspectionUrl": url, "siteUrl": site, "languageCode": "ru"})
            ix = resp.get("inspectionResult", {}).get("indexStatusResult", {})
            gc, uc = ix.get("googleCanonical", ""), ix.get("userCanonical", "")
            out.append([url, ix.get("verdict", ""), ix.get("coverageState", ""), ix.get("indexingState", ""),
                        ix.get("pageFetchState", ""), ix.get("robotsTxtState", ""),
                        ix.get("lastCrawlTime", ""), ix.get("crawledAs", ""), gc, uc,
                        "yes" if gc and uc and gc != uc else "", len(ix.get("sitemap", []) or []),
                        len(ix.get("referringUrls", []) or [])])
        except GscError as exc:
            out.append([url, "ERROR", str(exc)[:200]] + [""] * 10)
            if "403" in str(exc) or "429" in str(exc):
                print(f"стоп на {n}-м URL: {exc}")
                break
        time.sleep(0.15)
    path = write_tsv(f"inspect_{slug(site)}_{time.strftime('%Y-%m-%d_%H%M%S')}.tsv", header, out)
    counts: dict = {}
    for r in out:
        counts[r[2] or r[1]] = counts.get(r[2] or r[1], 0) + 1
    print(f"{site}: проверено {len(out)} URL")
    for state, k in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {k:4d}  {state}")
    bad = [r for r in out if r[1] != "PASS" or r[10]]
    if bad:
        print("Не в индексе или канонический не совпадает:")
        print_table(["url", "verdict", "coverageState", "googleCanonical"],
                    [[r[0], r[1], r[2], r[8] if r[10] else ""] for r in bad], 15)
    print(f"Файл: {path}")
    return 0


def cmd_sitemaps(args) -> int:
    site = resolve_site(args.site)
    if args.submit:
        gsc("PUT", f"{GSC_V3}/sites/{site_enc(site)}/sitemaps/{site_enc(args.submit)}", scope=SCOPE_RW)
        print(f"Отправлен: {args.submit} (нужны права «Полный доступ» у сервисного аккаунта)")
    items = gsc("GET", f"{GSC_V3}/sites/{site_enc(site)}/sitemaps").get("sitemap", [])
    rows = []
    for s in items:
        contents = "; ".join(f"{c.get('type')}: {c.get('submitted')}" for c in s.get("contents", []))
        rows.append([s.get("path"), (s.get("lastSubmitted") or "")[:10], (s.get("lastDownloaded") or "")[:10],
                     s.get("isPending"), s.get("errors"), s.get("warnings"), contents])
    header = ["path", "submitted", "downloaded", "pending", "errors", "warnings", "contents"]
    print_table(header, rows)
    if not rows:
        print("В Search Console нет ни одного sitemap. Отправить: gsc.py sitemaps --site ... --submit <url>")
    return 0


def _ms(v):
    return "" if v is None else int(round(v))


def psi_one(url: str, strategy: str) -> list:
    params = [("url", url), ("strategy", strategy.upper())]
    params += [("category", c) for c in ("PERFORMANCE", "SEO", "ACCESSIBILITY", "BEST_PRACTICES")]
    try:
        data = http_json("GET", PSI_URL + "?" + urllib.parse.urlencode(params),
                         headers=google_key_headers(), timeout=180, retries=1)
    except GscHttpError as exc:
        if exc.code == 429 and "583797351490" in exc.message:
            raise GscError("PageSpeed без своего ключа: общая квота исчерпана. Нужен PSI_API_KEY "
                           "или network secret X-Goog-Api-Key (config/README.md)") from None
        raise
    lh = data.get("lighthouseResult", {})
    cats = lh.get("categories", {})
    aud = lh.get("audits", {})

    def score(k):
        s = (cats.get(k) or {}).get("score")
        return "" if s is None else int(round(100 * s))

    def num(k):
        return (aud.get(k) or {}).get("numericValue")

    field = data.get("loadingExperience", {}) or {}
    fm = field.get("metrics", {}) or {}

    def p75(k):
        return (fm.get(k) or {}).get("percentile", "")

    field_src = "" if not fm else ("origin" if field.get("origin_fallback") else "url")
    opps = []
    for a in aud.values():
        det = a.get("details") or {}
        saving = det.get("overallSavingsMs") or 0
        if saving and saving >= 100 and (a.get("score") is not None and a.get("score") < 0.9):
            opps.append((saving, a.get("title", "")))
    opps.sort(reverse=True)
    cls = num("cumulative-layout-shift")
    return [url, strategy, score("performance"), score("seo"), score("accessibility"),
            score("best-practices"), _ms(num("first-contentful-paint")), _ms(num("largest-contentful-paint")),
            _ms(num("total-blocking-time")), "" if cls is None else round(cls, 3),
            _ms(num("speed-index")), field_src, p75("LARGEST_CONTENTFUL_PAINT_MS"),
            p75("INTERACTION_TO_NEXT_PAINT"), p75("CUMULATIVE_LAYOUT_SHIFT_SCORE"),
            field.get("overall_category", ""), " | ".join(f"{t} (-{int(s)} мс)" for s, t in opps[:3])]


def cmd_psi(args) -> int:
    strategies = ["mobile", "desktop"] if args.strategy == "both" else [args.strategy]
    header = ["url", "strategy", "perf", "seo", "a11y", "bp", "FCP_ms", "LCP_ms", "TBT_ms", "CLS",
              "SI_ms", "field", "f_LCP_p75", "f_INP_p75", "f_CLSx100_p75", "f_overall", "top_opportunities"]
    out = []
    for url in args.urls:
        for st in strategies:
            try:
                out.append(psi_one(url, st))
            except GscError as exc:
                out.append([url, st, "ERROR", str(exc)[:200]] + [""] * 13)
                if "квота" in str(exc):
                    break
    path = write_tsv(f"psi_{date.today()}_{int(time.time())}.tsv", header, out)
    print_table(header[:11] + ["field"], [r[:12] for r in out])
    for r in out:
        if r[2] != "ERROR" and r[16]:
            print(f"{r[0]} [{r[1]}]: {r[16]}")
    ok_rows = [r for r in out if r[2] != "ERROR"]
    if ok_rows and not any(r[11] for r in ok_rows):
        print("Полевых данных Chrome (CrUX) нет: у сайта мало посетителей в Chrome.")
    print(f"Файл: {path}")
    return 0


def cmd_crux(args) -> int:
    body = {"formFactor": args.form_factor.upper()}
    if args.url:
        body["url"] = args.url
    else:
        body["origin"] = args.origin.rstrip("/")
    try:
        data = http_json("POST", CRUX_URL, body, headers=google_key_headers(), retries=1)
    except GscHttpError as exc:
        if exc.code == 404:
            print("CrUX: данных нет (у сайта мало посетителей в Chrome за 28 дней).")
            return 0
        if exc.code in (400, 401, 403):
            raise GscError(f"{exc}. Для CrUX нужен ключ API (PSI_API_KEY или network secret).") from None
        raise
    rec = data.get("record", {})
    rows = []
    for name, m in sorted(rec.get("metrics", {}).items()):
        p = (m.get("percentiles") or {}).get("p75", "")
        dens = [round(100 * (h.get("density") or 0)) for h in m.get("histogram", [])]
        rows.append([name, p, "/".join(map(str, dens))])
    period = rec.get("collectionPeriod", {})
    print(f"CrUX {body.get('url') or body.get('origin')} {body['formFactor']} "
          f"{period.get('firstDate', {})}..{period.get('lastDate', {})}")
    print_table(["metric", "p75", "good/ni/poor %"], rows)
    return 0


# --------------------------------------------------------------------------- cli

def add_period(p):
    p.add_argument("--days", type=int, default=28, help="длина периода, по умолчанию %(default)s")
    p.add_argument("--start", help="YYYY-MM-DD")
    p.add_argument("--end", help="YYYY-MM-DD (по умолчанию сегодня-3: окончательные данные)")
    p.add_argument("--fresh", action="store_true", help="включить свежие неокончательные данные")
    p.add_argument("--type", default="web",
                   choices=["web", "webMultimodal", "image", "video", "news", "discover", "googleNews"],
                   help="webMultimodal: поиск картинкой и камерой, текста запросов там нет")
    p.add_argument("--country", help="ISO-3, например rus")
    p.add_argument("--device", choices=["desktop", "mobile", "tablet"])
    p.add_argument("--page-contains")
    p.add_argument("--query-contains")
    p.add_argument("--limit", type=int, default=STDOUT_ROWS, help="строк в выводе (файл полный)")


def main(argv=None) -> int:
    global PAPKA
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    kuda = argparse.ArgumentParser(add_help=False)
    kuda.add_argument("--papka", help="куда положить полную таблицу, например <база клиники>/seo/google/"
                                      "vygruzka-ГГГГ-ММ-ДД (по умолчанию общий cache/ скилла)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor")
    p = sub.add_parser("sites")
    p.add_argument("--refresh", action="store_true")
    p = sub.add_parser("perf", parents=[kuda])
    p.add_argument("--site", required=True)
    p.add_argument("--dims", default="query", help="query,page,date,device,country через запятую")
    p.add_argument("--compare", action="store_true", help="сравнить с прошлым периодом той же длины")
    p.add_argument("--brand", help="regex бренда, делит запросы на brand/nonbrand")
    p.add_argument("--google-brand", action="store_true", help="деление Google «с названием / без» одной строкой")
    p.add_argument("--hidden", action="store_true", help="с --dims page: сколько кликов со скрытым запросом")
    add_period(p)
    p = sub.add_parser("ai", parents=[kuda])
    p.add_argument("--site", required=True)
    p.add_argument("--by", default="page", choices=["page", "section", "date", "country", "device"])
    p.add_argument("--compare", action="store_true", help="сравнить с прошлым отрезком той же длины")
    add_period(p)
    p = sub.add_parser("why", parents=[kuda])
    p.add_argument("--site", required=True)
    add_period(p)
    p = sub.add_parser("trend", parents=[kuda])
    p.add_argument("--site", required=True)
    p.add_argument("--weeks", type=int, default=16)
    p.add_argument("--metric", default="clicks", choices=["clicks", "impressions"])
    add_period(p)
    p = sub.add_parser("okna", parents=[kuda], help="отрезки рядом, страницы сложены по типам")
    p.add_argument("--site", required=True)
    p.add_argument("--okno", action="append", metavar="С:ПО", help="ГГГГ-ММ-ДД:ГГГГ-ММ-ДД, повторить для каждого "
                                                                   "отрезка; без ключа прошлый период и этот")
    p.add_argument("--tipy", help="файл «адрес<табуляция>тип»: /uslugi/*, «услуги и цены»")
    p.add_argument("--brand", help="regex имени клиники: такие запросы убрать")
    add_period(p)
    p = sub.add_parser("events")
    p.add_argument("--days", type=int, default=180)
    p = sub.add_parser("quickwins", parents=[kuda])
    p.add_argument("--site", required=True)
    p.add_argument("--by", default="query", choices=["query", "page", "query-page"])
    p.add_argument("--min-pos", type=float, default=4)
    p.add_argument("--max-pos", type=float, default=20)
    p.add_argument("--min-impr", type=int, default=10)
    p.add_argument("--brand", help="regex бренда: такие запросы исключить")
    add_period(p)
    p.set_defaults(days=90)
    p = sub.add_parser("inspect", parents=[kuda])
    p.add_argument("--site", required=True)
    p.add_argument("urls", nargs="*")
    p.add_argument("--file")
    p.add_argument("--sitemap", help="URL sitemap.xml: проверить все адреса из него")
    p.add_argument("--max", type=int, default=100)
    p = sub.add_parser("sitemaps")
    p.add_argument("--site", required=True)
    p.add_argument("--submit", help="URL sitemap для отправки (нужен «Полный доступ»)")
    p = sub.add_parser("psi", parents=[kuda])
    p.add_argument("urls", nargs="+")
    p.add_argument("--strategy", default="mobile", choices=["mobile", "desktop", "both"])
    p = sub.add_parser("crux")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--origin")
    g.add_argument("--url")
    p.add_argument("--form-factor", default="phone", choices=["phone", "desktop", "tablet"])
    args = ap.parse_args(argv)
    PAPKA = getattr(args, "papka", None)
    handler = globals()["cmd_" + args.cmd]
    try:
        return handler(args)
    except GscError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
