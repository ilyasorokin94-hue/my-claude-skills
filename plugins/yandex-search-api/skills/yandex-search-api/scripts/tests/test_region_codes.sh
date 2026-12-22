#!/bin/sh
# Region codes: a wrong code silently returns the demand or the results of
# another city. Expected codes were checked on 2026-12-22 against
# https://yandex.ru/pogoda/<id>, which redirects to the city page.

set -eu

TESTS_DIR="$(cd "$(dirname "$0")" && pwd)"

proverka() {
    kod=$1
    gorod=$2
    sh "$TESTS_DIR/../search_region.sh" --name "$gorod" | grep -Fq "| $kod | $gorod" || {
        echo "FAIL: $gorod is not $kod in search_region.sh"
        exit 1
    }
}

proverka 213 "Москва"
proverka 50 "Пермь"
proverka 193 "Воронеж"
proverka 194 "Саратов"
proverka 55 "Тюмень"
proverka 10716 "Балашиха"
proverka 67 "Томск"
proverka 197 "Барнаул"

sh "$TESTS_DIR/../regions_tree.sh" | grep -Eq '^ *10716 +- Балашиха' || {
    echo 'FAIL: 10716 is not Балашиха in regions_tree.sh'
    exit 1
}

# The same code must not stand for two places.
dubli=$(sed -n 's/^\([0-9][0-9]*\)|.*/\1/p' "$TESTS_DIR/../search_region.sh" | sort | uniq -d)
[ -z "$dubli" ] || {
    echo "FAIL: repeated region codes: $dubli"
    exit 1
}

echo PASS
