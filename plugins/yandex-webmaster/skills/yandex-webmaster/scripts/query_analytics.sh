#!/bin/sh
# Advanced query analytics (POST endpoint, last 14 days)
# The API returns every metric per day. Output is the total for the whole window
# (position weighted by impressions, CTR in percent); daily rows are saved next to it.
# Usage: query_analytics.sh --host <domain> --text-indicator QUERY|URL
#        [--filter-text "..."] [--filter-impressions ">100"] [--filter-clicks "<50"]
#        [--filter-position "<10"] [--filter-ctr ">0.05"] [--filter-demand ">1000"]
#        [--region-ids "213,2"] [--device ALL|DESKTOP|MOBILE_AND_TABLET|MOBILE|TABLET]
#        [--search-location WEB_LOCATION|ALL_LOCATIONS] [--limit N] [--offset N]
#        [--sort-by ASC|DESC]

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
. "$SCRIPT_DIR/common.sh"
load_config

TEXT_INDICATOR="QUERY"
FILTER_TEXT=""
FILTER_IMPRESSIONS=""
FILTER_CLICKS=""
FILTER_POSITION=""
FILTER_CTR=""
FILTER_DEMAND=""
REGION_IDS=""
DEVICE_QA="ALL"
SEARCH_LOCATION="WEB_LOCATION"
SORT_BY=""

_args=""
while [ $# -gt 0 ]; do
    case "$1" in
        --text-indicator)    TEXT_INDICATOR="$2"; shift 2 ;;
        --filter-text)       FILTER_TEXT="$2"; shift 2 ;;
        --filter-impressions) FILTER_IMPRESSIONS="$2"; shift 2 ;;
        --filter-clicks)     FILTER_CLICKS="$2"; shift 2 ;;
        --filter-position)   FILTER_POSITION="$2"; shift 2 ;;
        --filter-ctr)        FILTER_CTR="$2"; shift 2 ;;
        --filter-demand)     FILTER_DEMAND="$2"; shift 2 ;;
        --region-ids)        REGION_IDS="$2"; shift 2 ;;
        --device)            DEVICE_QA="$2"; shift 2 ;;
        --search-location)   SEARCH_LOCATION="$2"; shift 2 ;;
        --sort-by)           SORT_BY="$2"; shift 2 ;;
        *)                   _args="$_args $1"; shift ;;
    esac
done
# shellcheck disable=SC2086
parse_host_params $_args
ensure_user_id
resolve_host
require_host

TMPFILE="${WM_TMPDIR}/wm_qa_$$.json"
TMPFILE2="${WM_TMPDIR}/wm_qa_parsed_$$.tsv"
TMPOUT="${WM_TMPDIR}/wm_qa_out_$$.tsv"
TMPDAILY="${WM_TMPDIR}/wm_qa_daily_$$.tsv"
TMPINFO="${WM_TMPDIR}/wm_qa_info_$$.txt"
trap 'rm -f "$TMPFILE" "$TMPFILE2" "$TMPOUT" "$TMPDAILY" "$TMPINFO"' EXIT

# Build JSON request body
_limit="${LIMIT:-500}"
_offset="${OFFSET:-0}"

_json="{\"offset\":$_offset,\"limit\":$_limit"
_json="$_json,\"device_type_indicator\":\"$DEVICE_QA\""
_json="$_json,\"text_indicator\":\"$TEXT_INDICATOR\""
_json="$_json,\"search_location\":\"$SEARCH_LOCATION\""

# Filters
_filters=""

# Text filter (with JSON escaping)
if [ -n "$FILTER_TEXT" ]; then
    _escaped_ft=$(json_escape "$FILTER_TEXT")
    _filters="$_filters,\"text_filters\":[{\"text_indicator\":\"$TEXT_INDICATOR\",\"operation\":\"TEXT_CONTAINS\",\"value\":\"$_escaped_ft\"}]"
fi

# Statistic filters
_stat_filters=""
_build_stat_filter() {
    _bsf_val="$1"
    _bsf_field="$2"
    if [ -n "$_bsf_val" ]; then
        _bsf_op=""
        _bsf_num=""
        case "$_bsf_val" in
            ">="*) _bsf_op="GREATER_EQUAL";   _bsf_num=$(echo "$_bsf_val" | sed 's/^>=//') ;;
            "<="*) _bsf_op="LESS_EQUAL";       _bsf_num=$(echo "$_bsf_val" | sed 's/^<=//') ;;
            ">"*)  _bsf_op="GREATER_THAN";     _bsf_num=$(echo "$_bsf_val" | sed 's/^>//') ;;
            "<"*)  _bsf_op="LESS_THAN";        _bsf_num=$(echo "$_bsf_val" | sed 's/^<//') ;;
            "="*)  _bsf_op="EQUAL";            _bsf_num=$(echo "$_bsf_val" | sed 's/^=//') ;;
            *)     _bsf_op="GREATER_THAN";     _bsf_num="$_bsf_val" ;;
        esac
        if [ -n "$_stat_filters" ]; then
            _stat_filters="$_stat_filters,"
        fi
        _stat_filters="${_stat_filters}{\"field\":\"$_bsf_field\",\"operation\":\"$_bsf_op\",\"value\":\"$_bsf_num\"}"
    fi
}

_build_stat_filter "$FILTER_IMPRESSIONS" "IMPRESSIONS"
_build_stat_filter "$FILTER_CLICKS" "CLICKS"
_build_stat_filter "$FILTER_POSITION" "POSITION"
_build_stat_filter "$FILTER_CTR" "CTR"
_build_stat_filter "$FILTER_DEMAND" "DEMAND"

if [ -n "$_stat_filters" ]; then
    _filters="$_filters,\"statistic_filters\":[$_stat_filters]"
fi

if [ -n "$_filters" ]; then
    _json="$_json,\"filters\":{$(echo "$_filters" | sed 's/^,//')}"
fi

# Region IDs
if [ -n "$REGION_IDS" ]; then
    _regions=$(echo "$REGION_IDS" | sed 's/,/,/g')
    _json="$_json,\"region_ids\":[$_regions]"
fi

# Sort
if [ -n "$SORT_BY" ]; then
    _json="$_json,\"sort_by_date\":{\"OrderDirection\":\"$SORT_BY\"}"
fi

_json="$_json}"

# Compute cache path BEFORE API call.
# The key is the whole request: another filter, region or limit is another file.
_host_dir=$(cache_host_dir)
mkdir -p "$_host_dir/queries"
_hash=$(cache_key "analytics_period $_json")
_out_file="$_host_dir/queries/analytics_${_hash}.tsv"
_daily_file="$_host_dir/queries/daily_${_hash}.tsv"

# TTL cache check (24h)
if [ -z "$NO_CACHE" ] && [ -s "$_daily_file" ] && cache_get_ttl "$_out_file" 1440; then
    print_tsv_head "$_out_file" 30
    echo ""
    echo "(cached: $_out_file)"
    echo "Daily rows: $_daily_file"
    exit 0
fi

webmaster_post "/query-analytics/list" "$_json" > "$TMPFILE"

_count=$(json_extract_number "$(cat "$TMPFILE")" "count")

# One JSON object per line (an object starts with {"key":).
# Each text indicator is followed by "statistics":[{"date":…,"field":…,"value":…},…],
# one object per day and metric, so every day has to be read, not the first match.
tr -d '\n\r' < "$TMPFILE" | LC_ALL=C sed 's/{\([[:space:]]*"[a-z_]*"[[:space:]]*:\)/\
{\1/g' > "$TMPFILE2"

if ! LC_ALL=C awk -v daily="$TMPDAILY" -v info="$TMPINFO" '
function text_field(s, k,    r) {
    if (!match(s, "\"" k "\"[ \t]*:[ \t]*\"([^\"\\\\]|\\\\.)*\"")) return ""
    r = substr(s, RSTART, RLENGTH)
    sub("^\"" k "\"[ \t]*:[ \t]*\"", "", r)
    sub(/"$/, "", r)
    gsub(/\\\//, "/", r); gsub(/\\"/, "\"", r); gsub(/\\[tnr]/, " ", r); gsub(/\\\\/, "\\", r)
    return r
}
function num_field(s, k,    r) {
    if (!match(s, "\"" k "\"[ \t]*:[ \t]*-?[0-9][0-9.eE+-]*")) return ""
    r = substr(s, RSTART, RLENGTH)
    sub(/^[^:]*:[ \t]*/, "", r)
    return r + 0
}
function flush_text(    i, d, im, cl, dem, w, pos, has_dem, dctr, dpos, ddem) {
    if (!have) return
    im = cl = dem = w = pos = has_dem = 0
    for (i = 1; i <= ndays; i++) {
        d = day[i]
        im += I[d]; cl += C[d]
        dctr = dpos = ddem = ""
        if (d in D) { dem += D[d]; has_dem = 1; ddem = sprintf("%.0f", D[d]) }
        if (I[d] > 0) dctr = sprintf("%.2f", 100 * C[d] / I[d])
        if (d in P) {
            dpos = sprintf("%.2f", P[d])
            if (I[d] > 0) { w += I[d]; pos += P[d] * I[d] }
        }
        printf "%s\t%s\t%.0f\t%.0f\t%s\t%s\t%s\n", d, txt, I[d], C[d], dctr, dpos, ddem >> daily
    }
    printf "%s\t%.0f\t%.0f\t%s\t%s\t%s\n", txt, im, cl, \
        (im > 0 ? sprintf("%.2f", 100 * cl / im) : "-"), \
        (w > 0 ? sprintf("%.2f", pos / w) : "-"), \
        (has_dem ? sprintf("%.0f", dem) : "-")
    split("", I); split("", C); split("", D); split("", P); split("", day); split("", seen)
    ndays = 0; have = 0
}
wait_text { flush_text(); txt = text_field($0, "value"); have = (txt != ""); texts += have; wait_text = 0 }
/"text_indicator"[ \t]*:[ \t]*$/ { wait_text = 1; next }
/"field"[ \t]*:/ {
    if (!have) next
    d = substr(text_field($0, "date"), 1, 10); f = text_field($0, "field"); v = num_field($0, "value")
    if (d == "" || v == "") next
    dated++
    if (!(d in seen)) { seen[d] = 1; day[++ndays] = d }
    if (!(d in all)) { all[d] = 1; total_days++ }
    if (first == "" || d < first) first = d
    if (last == "" || d > last) last = d
    if (f == "IMPRESSIONS") I[d] = v
    else if (f == "CLICKS") C[d] = v
    else if (f == "POSITION") P[d] = v
    else if (f == "DEMAND") D[d] = v
}
END {
    flush_text()
    printf "%s %s %d %d\n", (first == "" ? "-" : first), (last == "" ? "-" : last), total_days, texts > info
    if (texts > 0 && !dated) exit 3
}' "$TMPFILE2" > "$TMPOUT"; then
    echo "Error: no daily values in the query-analytics response, its format has changed. Nothing saved: wrong numbers are worse than none." >&2
    exit 1
fi

{ printf 'text\timpressions\tclicks\tctr\tposition\tdemand\n'; cat "$TMPOUT"; } > "$_out_file"
{ printf 'date\ttext\timpressions\tclicks\tctr\tposition\tdemand\n'; cat "$TMPDAILY" 2>/dev/null || true; } > "$_daily_file"
read -r _first _last _days _texts < "$TMPINFO"

# Output with 30-line limit
print_tsv_head "$_out_file" 30

echo ""
echo "Total results: ${_count:-?}, rows received: $_texts"
if [ "$((_offset + _texts))" -lt "${_count:-0}" ] 2>/dev/null; then
    echo "Warning: rows beyond the limit are missing, repeat with --offset $((_offset + _texts))."
fi
echo "Period: ${_first}..${_last}, days: $_days (totals for the whole period)"
echo "Cached: $_out_file"
echo "Daily rows: $_daily_file"
