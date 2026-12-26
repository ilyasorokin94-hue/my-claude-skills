#!/usr/bin/env bash
# Сбор цифр клиники через API-скиллы агентства за один запуск. Только чтение.
#
#   bash sbor_api.sh --host <домен> --counter <id Метрики> --brand '<регулярка бренда>' \
#        --out <папка seo/dannye/ГГГГ-ММ/api-ДД базы клиники> \
#        [--goals 'id,id'] [--gsc-site <домен>] [--region <id Вордстата>] \
#        [--phrases 'фраза1;фраза2'] [--date2 ГГГГ-ММ-ДД] [--arhiv <папка архива> | --arhiv net]
#        [--reklama]
#
# --reklama: у клиники в Директе включены «динамические места». Запросы и страницы
# Вебмастера тогда снимаются без купленных кликов, но с бесплатными, которые ушли на эти
# места. Без ключа берётся только обычная выдача: у такой клиники она покажет падение,
# которого нет. День смены запиши в журнал: дни до и после между собой не сравниваем.
#
# Ключи берут сами API-скиллы: из окружения, из своей папки config/ или из общего файла
# Яндекса ~/.config/yandex-oauth/.env (один ключ на Вебмастер и Метрику). Скрипт только
# спрашивает скилл, видит ли тот свой ключ. Ключи не читаются и не выводятся.
# Чего нет в API (запрос индексации в Google, ссылки и статистика сканирования Google,
# часть отчётов Вебмастера), скрипт не трогает: это Chrome по компасу 2.
#
# Каждый раздел пишется в manifest.json папки (scripts/arhiv_dannyh.py): источник,
# период, дата снятия, строк, статус. NOT_LOADED, пустой раздел, нет доступа или
# ошибка помечаются явно, а не лежат молча пустым файлом. Полный вывод каждого
# раздела в log/<раздел>.txt; sbor.log начинается со «Статуса данных». В конце
# выгрузки складываются в архив клиники seo/dannye/arhiv/ (по страницам и запросам
# API Вебмастера отдаёт только последние 14 дней): дневные ряды склеиваются, правки
# задним числом и пропущенные дни видны.
set -u
S="${S:-$HOME/.claude/skills}"
SKR="$(cd "$(dirname "$0")" && pwd)"
HOST="" COUNTER="" BRAND="" OUT="" GOALS="" GSC="" REGION="" PHRASES="" DATE2="" ARHIV=""
MESTA="${MESTA:-WEB_LOCATION}"
while [ $# -gt 0 ]; do
    case "$1" in
        --host) HOST="$2"; shift 2 ;;
        --counter) COUNTER="$2"; shift 2 ;;
        --brand) BRAND="$2"; shift 2 ;;
        --out) OUT="$2"; shift 2 ;;
        --goals) GOALS="$2"; shift 2 ;;
        --gsc-site) GSC="$2"; shift 2 ;;
        --region) REGION="$2"; shift 2 ;;
        --phrases) PHRASES="$2"; shift 2 ;;
        --date2) DATE2="$2"; shift 2 ;;
        --arhiv) ARHIV="$2"; shift 2 ;;
        --reklama) MESTA="ALL_LOCATIONS_ORGANIC"; shift ;;
        *) echo "неизвестный параметр: $1" >&2; exit 2 ;;
    esac
done
[ -n "$HOST" ] && [ -n "$OUT" ] || { echo "нужны --host и --out" >&2; exit 2; }
GSC="${GSC:-$HOST}"
mkdir -p "$OUT/log"
OUT="$(cd "$OUT" && pwd)"   # дальше скрипт переходит в папки скиллов: путь нужен полный

# На Windows «python3» бывает заглушкой Microsoft Store, а скиллы зовут python3.
if ! python3 -c "" >/dev/null 2>&1 && command -v python >/dev/null 2>&1; then
    python3() { python "$@"; }
    export -f python3
fi
export PYTHONIOENCODING=utf-8

# Периоды: 28 полных дней, закончившихся 3 дня назад, и предыдущие 28.
D2="${DATE2:-$(python3 -c 'import datetime as d;print(d.date.today()-d.timedelta(days=3))')}"
D1=$(python3 -c "import datetime as d;print(d.date.fromisoformat('$D2')-d.timedelta(days=27))")
P2=$(python3 -c "import datetime as d;print(d.date.fromisoformat('$D1')-d.timedelta(days=1))")
P1=$(python3 -c "import datetime as d;print(d.date.fromisoformat('$P2')-d.timedelta(days=27))")
H1=$(python3 -c "import datetime as d;print(d.date.fromisoformat('$P1')-d.timedelta(days=28))")
SNYATO=$(python3 -c 'import datetime as d;print(d.date.today())')
echo "Период: $D1..$D2 против $P1..$P2"

sec() { echo; echo "### $*"; }
log() { tee -a "$OUT/sbor.log"; }
: > "$OUT/sbor.log"

# shag <раздел> <заголовок> <h20 | t4: сколько строк показать с начала или с конца> команда…
# Полный вывод в log/<раздел>.txt, код возврата в log/<раздел>.kod.
shag() {
    local r="$1" z="$2" n="$3"; shift 3
    sec "$z"
    "$@" > "$OUT/log/$r.txt" 2>&1
    local k=$?
    echo "$k" > "$OUT/log/$r.kod"
    case "$n" in
        t*) tail -n "${n#t}" "$OUT/log/$r.txt" ;;
        *) head -n "${n#h}" "$OUT/log/$r.txt" ;;
    esac
    return $k
}

# vzyat <раздел> <шаблон файла в кэше скилла> <имя в папке выгрузки>
# Копирует свежую выгрузку, только если скрипт раздела сам назвал этот файл в выводе:
# чужой или старый файл из кэша за новую выгрузку не выдаём.
vzyat() {
    local r="$1" shablon="$2" kuda="$3" f
    f=$(ls -t $shablon 2>/dev/null | head -1)
    if [ -n "$f" ] && grep -qF "$(basename "$f")" "$OUT/log/$r.txt"; then
        cp "$f" "$OUT/$kuda"
    fi
}

# zapis <раздел> <источник> <файл или -> <начало периода> <конец периода> [ключи arhiv_dannyh.py zapis]
zapis() {
    local r="$1" ist="$2" f="$3" s="$4" po="$5"; shift 5
    python3 "$SKR/arhiv_dannyh.py" zapis --papka "$OUT" --razdel "$r" --istochnik "$ist" --fayl "$f" \
        ${s:+--s "$s"} ${po:+--po "$po"} --log "log/$r.txt" \
        --kod "$(cat "$OUT/log/$r.kod" 2>/dev/null || echo 1)" "$@"
}

# po_dnyam <раздел с итогом> <новый раздел> <файл> <что в строках>
# query_analytics.sh кладёт рядом с итогом те же цифры по дням: из них архив копит
# ряд «дата × страница», по нему судят пакет правок (scripts/zamer_paketa.py).
po_dnyam() {
    local f
    for f in txt kod; do cp "$OUT/log/$1.$f" "$OUT/log/$2.$f"; done
    vzyat "$2" "cache/host_*${HOST}*/queries/daily_*.tsv" "$3"
    zapis "$2" "Вебмастер API: query_analytics.sh, $4 по дням" "$3" "" "" \
        --period-tekst "последние 14 дней кабинета на $SNYATO, по дням" --host-status "$HS"
}

# klyuch_est <скилл>: видит ли скилл свой ключ. Причина отказа остаётся в PRICHINA.
klyuch_est() {
    PRICHINA=""
    [ -d "$S/$1" ] || { PRICHINA="скилла $1 нет"; return 1; }
    case "$1" in
        google-search-console)
            PRICHINA=$( cd "$S/$1" && python3 -c 'import sys
sys.path.insert(0, "scripts")
import gsc
try:
    gsc.load_service_account()
except Exception as e:
    sys.exit(str(e))' 2>&1 ) && return 0 ;;
        yandex-wordstat)
            [ -z "${YANDEX_AI_API_KEY:-}" ] || return 0
            grep -q '^YANDEX_AI_API_KEY=.' "$S/$1/config/.env" 2>/dev/null \
                && ! grep -q 'injected-by-proxy' "$S/$1/config/.env" && return 0
            PRICHINA="нет ключа YANDEX_AI_API_KEY" ;;
        *)
            PRICHINA=$( cd "$S/$1/scripts" && sh -c '. ./common.sh; load_config' 2>&1 >/dev/null ) && return 0 ;;
    esac
    PRICHINA=$(printf '%s' "$PRICHINA" | head -1)
    return 1
}

propusk() {  # propusk <раздел> <источник> <причина>
    python3 "$SKR/arhiv_dannyh.py" zapis --papka "$OUT" --razdel "$1" --istochnik "$2" --fayl - \
        --status propushcheno --prichina "$3"
}

if klyuch_est yandex-webmaster; then
    W="$S/yandex-webmaster"
    ( cd "$W" || exit
      shag yandex-sayt "Вебмастер: статус данных сайта" h8 bash scripts/host_info.sh --host "$HOST"
      sed -i.bak '/=== Owners ===/,$d' "$OUT/log/yandex-sayt.txt" && rm -f "$OUT/log/yandex-sayt.txt.bak"
      HS=$(sed -n 's/^Data status: *//p' "$OUT/log/yandex-sayt.txt" | head -1 | tr -d '\r ')
      { [ -n "$HS" ] && [ "$HS" != "-" ]; } || HS="неизвестно"
      echo "Статус данных Вебмастера: $HS"
      case "$HS" in
          NOT_LOADED|NOT_INDEXED) echo "Данные Вебмастера не загружены ($HS): нули и пустые разделы ниже не значат ноль. Индекс: нижняя граница site: через Search API; клики: Search Console." ;;
      esac
      zapis yandex-sayt "Вебмастер API: host_info.sh" - "" "" --vid tekst --host-status "$HS" --prichina "host_data_status: $HS"

      shag yandex-svodka "Вебмастер: сводка и диагностика" h20 bash scripts/summary.sh --host "$HOST"
      cp "$OUT/log/yandex-svodka.txt" "$OUT/yandex-svodka.txt"
      zapis yandex-svodka "Вебмастер API: summary.sh" yandex-svodka.txt "" "" --vid tekst --host-status "$HS"

      shag yandex-zaprosy-po-dnyam "Вебмастер: все запросы по дням (показы, клики, позиция)" t4 \
          bash scripts/queries_history.sh --host "$HOST" --date-from "$H1" --date-to "$D2"
      vzyat yandex-zaprosy-po-dnyam "cache/host_*${HOST}*/queries/history_*.tsv" yandex-vse-zaprosy-po-dnyam.tsv
      zapis yandex-zaprosy-po-dnyam "Вебмастер API: queries_history.sh" yandex-vse-zaprosy-po-dnyam.tsv "$H1" "$D2" --host-status "$HS"

      shag yandex-zaprosy-14dn "Вебмастер: запросы за 14 дней (суммы)" t5 \
          bash scripts/query_analytics.sh --host "$HOST" --text-indicator QUERY --search-location "$MESTA" --limit 500 --no-cache
      vzyat yandex-zaprosy-14dn "cache/host_*${HOST}*/queries/analytics_*.tsv" yandex-zaprosy-14dn.tsv
      zapis yandex-zaprosy-14dn "Вебмастер API: query_analytics.sh, запросы" yandex-zaprosy-14dn.tsv "" "" \
          --period-tekst "последние 14 дней кабинета на $SNYATO, суммы, места $MESTA" --host-status "$HS"
      po_dnyam yandex-zaprosy-14dn yandex-frazy-po-dnyam yandex-frazy-po-dnyam.tsv "каждый запрос"

      shag yandex-stranicy-14dn "Вебмастер: страницы за 14 дней (суммы)" t5 \
          bash scripts/query_analytics.sh --host "$HOST" --text-indicator URL --search-location "$MESTA" --limit 500 --no-cache
      vzyat yandex-stranicy-14dn "cache/host_*${HOST}*/queries/analytics_*.tsv" yandex-stranicy-14dn.tsv
      zapis yandex-stranicy-14dn "Вебмастер API: query_analytics.sh, страницы" yandex-stranicy-14dn.tsv "" "" \
          --period-tekst "последние 14 дней кабинета на $SNYATO, суммы, места $MESTA" --host-status "$HS"
      po_dnyam yandex-stranicy-14dn yandex-stranicy-po-dnyam yandex-stranicy-po-dnyam.tsv "каждая страница"

      shag yandex-v-poiske "Вебмастер: страницы в поиске" t6 bash scripts/insearch.sh --host "$HOST" --action history --date-from "$P1"
      vzyat yandex-v-poiske "cache/host_*${HOST}*/insearch/history_*.tsv" yandex-stranic-v-poiske.tsv
      zapis yandex-v-poiske "Вебмастер API: insearch.sh history" yandex-stranic-v-poiske.tsv "$P1" "$D2" --host-status "$HS"

      shag yandex-sobytiya "Вебмастер: появление и выпадение страниц" h30 bash scripts/search_events.sh --host "$HOST" --action samples --limit 100
      zapis yandex-sobytiya "Вебмастер API: search_events.sh samples" - "" "" --vid tekst --host-status "$HS"

      shag yandex-iks "Вебмастер: ИКС" t3 bash scripts/sqi_history.sh --host "$HOST" --date-from "$P1"
      vzyat yandex-iks "cache/host_*${HOST}*/sqi_history.tsv" yandex-iks.tsv
      zapis yandex-iks "Вебмастер API: sqi_history.sh" yandex-iks.tsv "$P1" "" --host-status "$HS"

      shag yandex-sitemap "Вебмастер: sitemap" h6 bash scripts/sitemaps.sh --host "$HOST" --action list
      zapis yandex-sitemap "Вебмастер API: sitemaps.sh list" - "" ""

      shag yandex-pereobhod "Вебмастер: квота переобхода" h4 bash scripts/recrawl.sh --host "$HOST" --action quota
      zapis yandex-pereobhod "Вебмастер API: recrawl.sh quota" - "" ""
    ) 2>&1 | log
else
    echo "Вебмастер: ключа нет ($PRICHINA), шаги Я1-Я12 в Chrome" | log
    propusk yandex "Вебмастер API" "ключа нет: шаги Я1-Я12 в Chrome" | log
fi

if klyuch_est yandex-metrika && [ -n "$COUNTER" ]; then
    ( cd "$S/yandex-metrika" || exit
      for P in "$D1 $D2" "$P1 $P2"; do
          set -- $P
          shag "metrika-poisk-$1" "Метрика $1..$2: поисковые системы" h8 \
              bash scripts/search_engines.sh --counter "$COUNTER" --date1 "$1" --date2 "$2" --csv "$OUT/metrika-poisk-$1.csv"
          zapis "metrika-poisk-$1" "Метрика API: search_engines.sh" "metrika-poisk-$1.csv" "$1" "$2" \
              --parametry "выборка Метрики: не проверялась"
          if [ -n "$GOALS" ]; then
              shag "metrika-celi-$1" "Метрика $1..$2: цели по переходам из поиска" h6 \
                  bash scripts/conversions.sh --counter "$COUNTER" --date1 "$1" --date2 "$2" --goals "$GOALS" --source organic --csv "$OUT/metrika-celi-poisk-$1.csv"
              zapis "metrika-celi-$1" "Метрика API: conversions.sh, переходы из поиска" "metrika-celi-poisk-$1.csv" "$1" "$2" \
                  --parametry "выборка Метрики: не проверялась"
          fi
      done
      shag metrika-istochniki "Метрика: источники за период" h10 \
          bash scripts/traffic_summary.sh --counter "$COUNTER" --date1 "$D1" --date2 "$D2" --csv "$OUT/metrika-istochniki.csv"
      zapis metrika-istochniki "Метрика API: traffic_summary.sh" metrika-istochniki.csv "$D1" "$D2" \
          --parametry "выборка Метрики: не проверялась"
    ) 2>&1 | log
else
    echo "Метрика: ${PRICHINA:-нет номера счётчика}, шаги в Chrome" | log
    propusk metrika "Метрика API" "нет ключа или номера счётчика: шаги в Chrome" | log
fi

if klyuch_est google-search-console; then
    ( cd "$S/google-search-console" || exit
      shag google-zaprosy "Search Console: запросы, сравнение периодов, бренд отдельно" h12 \
          python3 scripts/gsc.py perf --site "$GSC" --start "$D1" --end "$D2" --compare ${BRAND:+--brand "$BRAND"}
      vzyat google-zaprosy "cache/perf_*${GSC}*_query_${D1}_${D2}.tsv" google-zaprosy.tsv
      zapis google-zaprosy "Search Console API: gsc.py perf --compare" google-zaprosy.tsv "$D1" "$D2"

      shag google-stranicy "Search Console: страницы" h30 \
          python3 scripts/gsc.py perf --site "$GSC" --start "$D1" --end "$D2" --dims page
      vzyat google-stranicy "cache/perf_*${GSC}*_page_${D1}_${D2}.tsv" google-stranicy.tsv
      zapis google-stranicy "Search Console API: gsc.py perf --dims page" google-stranicy.tsv "$D1" "$D2"

      shag google-tochki-rosta "Search Console: точки роста" h15 python3 scripts/gsc.py quickwins --site "$GSC" ${BRAND:+--brand "$BRAND"}
      zapis google-tochki-rosta "Search Console API: gsc.py quickwins" - "" ""

      shag google-indeks "Search Console: индекс по адресам sitemap" h40 \
          python3 scripts/gsc.py inspect --site "$GSC" --sitemap "https://$GSC/sitemap.xml" --max 300
      vzyat google-indeks "cache/inspect_*${GSC}*.tsv" google-indeks.tsv
      zapis google-indeks "Search Console API: gsc.py inspect" google-indeks.tsv "" "" --period-tekst "на $SNYATO"

      shag google-sitemap "Search Console: sitemap" h5 python3 scripts/gsc.py sitemaps --site "$GSC"
      zapis google-sitemap "Search Console API: gsc.py sitemaps" - "" ""
    ) 2>&1 | log
else
    echo "Search Console: ключа нет ($PRICHINA), шаги G1-G9 в Chrome" | log
    propusk google "Search Console API" "ключа нет: шаги G1-G9 в Chrome" | log
fi

if [ -n "$REGION" ] && [ -n "$PHRASES" ] && klyuch_est yandex-wordstat; then
    ( cd "$S/yandex-wordstat" || exit
      sec "Вордстат, регион $REGION"
      : > "$OUT/log/vordstat.txt"
      k=0
      STARYY_IFS=$IFS
      IFS=';'
      for ph in $PHRASES; do
          bash scripts/top_requests.sh --phrase "$ph" --regions "$REGION" --limit 10 >> "$OUT/log/vordstat.txt" 2>&1 || k=1
      done
      IFS=$STARYY_IFS
      echo "$k" > "$OUT/log/vordstat.kod"
      awk '/^=== Associations/{skip=1} /^Phrase:/{skip=0} !skip && /^Phrase:|^Total count|^\| [0-9]+ \|/' "$OUT/log/vordstat.txt"
      zapis vordstat "Вордстат API: top_requests.sh, регион $REGION" - "" "" --period-tekst "на $SNYATO"
    ) 2>&1 | log
elif [ -n "$PHRASES" ]; then
    propusk vordstat "Вордстат API" "нет ключа YANDEX_AI_API_KEY или региона: спрос по показам Вебмастера с пометкой «без Вордстата»" | log
fi

# «Статус данных» первым разделом sbor.log и в консоль.
python3 "$SKR/arhiv_dannyh.py" proverit --papka "$OUT" > "$OUT/log/status-dannyh.txt" 2>&1
{ cat "$OUT/log/status-dannyh.txt"; echo; cat "$OUT/sbor.log"; } > "$OUT/sbor.log.tmp" && mv "$OUT/sbor.log.tmp" "$OUT/sbor.log"
echo
cat "$OUT/log/status-dannyh.txt"

if [ "$ARHIV" != "net" ]; then
    echo
    python3 "$SKR/arhiv_dannyh.py" arhiv --papka "$OUT" ${ARHIV:+--arhiv "$ARHIV"} 2>&1 | log
fi

echo
echo "Готово. Выгрузки: $OUT, манифест: $OUT/manifest.json, полный вывод: $OUT/sbor.log и $OUT/log/"
