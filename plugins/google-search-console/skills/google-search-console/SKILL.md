---
name: google-search-console
description: |
  Google Search Console API и PageSpeed Insights / CrUX: клики, показы, CTR и
  позиции в Google по запросам и страницам, бренд/небренд, сравнение периодов,
  показы и клики внутри ответов нейросетей Google (AI Overviews, AI Mode),
  почему изменились клики, форма падения и обновления Google, точки роста
  (позиции 4–20), проверка индексации страниц (URL Inspection), sitemap,
  скорость страниц. Только чтение, Python без зависимостей.
  Google Analytics не использует. Связка с yandex-webmaster, yandex-metrika,
  crawl4ai-seo.
  Triggers: google search console, gsc, search console api, позиции в google,
  запросы google, индексация google, url inspection, проверка индексации google,
  pagespeed, page speed, скорость сайта, core web vitals, crux, гугл вебмастер,
  ai overviews отчёт, показы в ответах нейросетей google, почему упали клики google,
  обновление google, упал трафик из google.
---

# google-search-console

Один скрипт `scripts/gsc.py`, Python 3 стандартной библиотеки + `openssl`.
Выводит в консоль не больше ~30 строк, полные таблицы кладёт в `cache/*.tsv`,
а с ключом `--papka <папка>` в базу клиники. Отбор (`--page-contains`,
`--country` и другие) виден в имени файла, поэтому выгрузки не затирают друг
друга. Кеш общий для всех сайтов: данные клиники держим в её папке.

## Config

- Search Console: ключ сервисного аккаунта в `GSC_SERVICE_ACCOUNT_JSON`
  (JSON или base64) или `GSC_SERVICE_ACCOUNT_FILE`. E-mail сервисного аккаунта
  должен быть пользователем ресурса в Search Console (хватает «Ограниченного»).
- PageSpeed / CrUX: ключ API в `PSI_API_KEY` или network secret среды
  (заголовок `X-Goog-Api-Key` для `pagespeedonline.googleapis.com` и
  `chromeuxreport.googleapis.com`). Без ключа общая квота Google почти всегда
  исчерпана.
- Пошагово: [config/README.md](config/README.md).

Ключи не печатать, не записывать в файлы репозитория, не просить вставить в чат.

## Workflow

1. `python3 scripts/gsc.py doctor` — ключ, токен, список ресурсов, права.
2. Ресурс: `--site example.ru` (скрипт сам выберет `sc-domain:` или
   `https://…/` из доступных) или точное имя ресурса.
3. Нужный отчёт ниже. Данные Search Console отстают на 2–3 дня, поэтому по
   умолчанию период заканчивается «сегодня − 3». `--fresh` берёт и свежие. Если
   Google ещё не отдал последние дни, период сам сдвигается назад до последнего
   дня с показами, и об этом есть строка в выводе. Показов нет больше десяти дней:
   это обрыв данных или закрытый сайт, а не ноль спроса.

## Команды

| Команда | Что даёт | Ключевые параметры |
|---|---|---|
| `doctor` | проверка доступа | — |
| `sites` | ресурсы и права | `--refresh` |
| `perf` | клики, показы, CTR, позиция | `--dims query,page,date,device,country`, `--days 28`, `--start/--end`, `--compare`, `--brand REGEX`, `--country rus`, `--device mobile`, `--page-contains`, `--query-contains`, `--google-brand`, `--hidden` (с `--dims page`) |
| `ai` | показы и клики внутри ответов нейросетей: доля, страницы, вывод по каждой | `--by page\|section\|date\|country\|device`, `--compare`; данные с 18.05.2026 |
| `why` | почему изменились клики: четыре строки, которые складываются точно, проверка на шум и страницы, выпавшие из показов | `--days 28`, `--country rus`, `--page-contains` |
| `okna` | переходы по отрезкам дат рядом, по типам страниц и без имени клиники | `--okno С:ПО` (повторить), `--tipy ФАЙЛ` (строки «адрес, табуляция, тип»), `--brand REGEX` |
| `trend` | кривая по неделям: ступень, пологий ход или провал, рядом ли обновление Google | `--weeks 16`, `--metric clicks\|impressions` |
| `events` | обновления Google и ошибки счёта, чистые дни для сравнения; ключ не нужен | `--days 180` |
| `quickwins` | запросы/страницы на позициях 4–20 | `--by query\|page\|query-page`, `--min-impr 10`, `--brand REGEX` (исключить), период 90 дней |
| `inspect` | в индексе ли страница, почему нет, канонический | URL списком, `--file`, `--sitemap URL`, `--max 100` |
| `sitemaps` | sitemap в Search Console | `--submit URL` (нужен «Полный доступ») |
| `psi` | PageSpeed: баллы, LCP/CLS/TBT, полевые данные, топ-3 улучшения | URL списком, `--strategy mobile\|desktop\|both` |
| `crux` | полевые данные Chrome за 28 дней | `--origin` или `--url`, `--form-factor phone` |

## Примеры

```bash
python3 scripts/gsc.py perf --site example.ru --brand 'ромашк|romashka' --compare
python3 scripts/gsc.py perf --site example.ru --dims page --days 90
python3 scripts/gsc.py perf --site example.ru --dims date --days 90
python3 scripts/gsc.py why --site example.ru --country rus
python3 scripts/gsc.py okna --site example.ru --tipy tipy.tsv --brand 'ромашк|romashka'
python3 scripts/gsc.py okna --site example.ru --okno 2026-06-03:2026-06-23 --okno 2026-07-03:2026-07-23 --tipy tipy.tsv
python3 scripts/gsc.py ai --site example.ru --by section --compare
python3 scripts/gsc.py trend --site example.ru --weeks 16
python3 scripts/gsc.py quickwins --site example.ru --brand 'ромашк|romashka'
python3 scripts/gsc.py inspect --site example.ru --sitemap https://example.ru/sitemap.xml
python3 scripts/gsc.py psi https://example.ru/ https://example.ru/zapis/ --strategy both
```

## Как читать

- **Скрытые запросы.** Google не показывает редкие запросы ни в интерфейсе, ни в
  API. `perf --dims query` печатает, какая доля кликов видна. Небрендовый спрос
  малого сайта часто почти весь скрыт: смотри страницы (`--dims page`).
- **Бренд.** `--brand` делит видимые запросы на brand/nonbrand. Главная метрика
  SEO — небрендовые клики за 28 дней, Яндекс и Google отдельно.
- **Бренд по Google.** `--google-brand` берёт деление самого Google. Он даёт его
  не всем сайтам, тогда остаётся `--brand`. Если есть оба, сверяй: расходятся
  сильно, значит, в regex не хватает написаний имени.
- **Ответы нейросетей.** Клики и показы внутри ответов входят в общие цифры.
  Google отдаёт страницы, дни, страны и устройства, а запросов и места не даёт.
  Показ записан, только если ответ сослался на сайт. Пустой отчёт это не ошибка.
- **why.** Сначала смотри строку про случайный разброс: внутри него причин не
  ищем. Дальше самая большая из четырёх строк и «Проверить». Причину
  подтверждает только сверка с выдачей и с журналом правок. Раздел «выпали из
  показов» важен и при спокойном итоге: страница раньше показывалась, а теперь
  нет, это поломка, а не шум.
- **okna.** «Без имени» считается как все переходы минус видимые запросы с именем:
  скрытые запросы остаются внутри. Строка «Данные начинаются с …» значит, что
  раньше этого дня сайта в Search Console не было: пустой отрезок не ноль.
- **trend.** Ступень рядом с обновлением Google это совпадение по времени, а не
  доказательство. Ступень без обновления почти всегда своя правка: robots.txt,
  noindex, canonical, адреса, шаблон.
- **Даты с подвохом.** С 13.05.2025 по 27.04.2026 Google писал показы, CTR и
  место с искажением, клики верны. Отчёты сами предупреждают об этом и об
  обновлениях. Список событий: `scripts/sobytiya.json`, лента обновлений читается
  сама, ошибки счёта раз в полтора месяца сверяй со справкой (адрес в файле).
- **inspect.** `verdict=PASS` — в индексе. Частые причины вне индекса:
  «Discovered – currently not indexed» (Google знает, но не обходил),
  «Crawled – currently not indexed» (обошёл, счёл слабой/дублем),
  «Page with redirect», «Not found (404)», «Alternate page with proper canonical
  tag». `canonicalMismatch=yes` — Google выбрал другой канонический.
- **Квоты.** URL Inspection: 2000 в день и 600 в минуту на ресурс. Search
  Analytics: до 25 000 строк за запрос, скрипт листает сам.
- **CrUX.** У сайтов с малым трафиком полевых данных нет (HTTP 404) — это норма,
  тогда опирайся на лабораторные цифры `psi`.

## Проверка скриптов

`python3 -m unittest discover -s scripts/tests`: без сети и ключей. Способ
разложить сдвиг кликов на четыре строки взят из
[Suganthans-GSC-MCP](https://github.com/Suganthan-Mohanadasan/Suganthans-GSC-MCP)
(Apache-2.0), реализация своя.

## Чего скилл не делает

- Не трогает Google Analytics (не подключаем: 152-ФЗ, трансграничная передача).
- Не использует Indexing API: Google разрешает его только для вакансий и
  трансляций.
- Не удаляет ресурсы, sitemap и не отправляет URL на удаление.
