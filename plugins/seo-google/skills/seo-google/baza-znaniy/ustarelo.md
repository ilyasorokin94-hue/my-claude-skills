# Устарело: чего у Google больше нет

Модель помнит поиск прошлых лет и уверенно советует то, чего уже нет. Перед советом из памяти сверь его с этим листом. Проверено 23.12.2026: статьи блога и справки Google прочитаны по поисковой выдержке, ссылки стоят в последнем столбце.

## Убрано из поиска и Search Console

| Чего больше нет | Когда | Что вместо | Откуда |
|---|---|---|---|
| Развёрнутые «Вопросы и ответы» (FAQ) в выдаче | прекращены 7.05.2026, справка убрана в июне | вопросы и ответы оставляем текстом для людей, разметку FAQPage ради выдачи не ставим; показы, пропавшие с этой даты, не падение | 01 №36, [журнал справки](https://developers.google.com/search/updates) |
| Развёрнутые инструкции HowTo | 13.09.2023 | обычные подзаголовки и шаги | [блог Google](https://developers.google.com/search/blog/2023/08/howto-faq-changes) |
| Поле поиска под названием сайта | объявлено в октябре 2024 | ничего, старый код не мешает | [блог Google](https://developers.google.com/search/blog/2024/10/sitelinks-search-box) |
| Семь видов разметки: запись по кнопке (Book Actions), Course Info, Claim Review, Estimated Salary, Learning Video, Special Announcement, Vehicle Listing | 2025 год, из Search Console 9.09.2025 | для клиники: Dentist или MedicalClinic, врачи, хлебные крошки (T1-19) | [блог Google](https://developers.google.com/search/blog/2025/06/simplifying-search-results) |
| Проверка «удобно для мобильных» и отчёт о ней | 1.12.2023 | Lighthouse, PageSpeed и сам телефон в руках | [блог Google](https://developers.google.com/search/blog/2016/05/a-new-mobile-friendly-testing-tool) |
| Ссылка на сохранённую копию, запрос `cache:` | 2024 год, из справки убрано 24.09.2024 | «Проверка URL» показывает, что видит робот; старые версии в веб-архиве | [журнал справки](https://developers.google.com/search/updates) |
| Запрет `noarchive` | Google не смотрит на него с 2024 года | удалять не обязательно, другим поисковикам он понятен | [справка о метатегах роботов](https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag) |
| «Параметры URL» в Search Console | апрель 2022, не вернётся | canonical, чистые внутренние ссылки, robots.txt | [блог Google](https://developers.google.com/search/blog/2022/03/url-parameters-tool-deprecated) |
| Ограничитель скорости обхода | 8.01.2024 | на время аварии сервер отвечает 503 | [блог Google](https://developers.google.com/search/blog/2023/11/sc-crawl-limiter-byebye) |
| «Пинг» карты сайта | объявлено в июне 2023, сейчас отвечает ошибкой 404 | карта в robots.txt и в Search Console, честная дата (T1-09) | [блог Google](https://developers.google.com/search/blog/2023/06/sitemaps-lastmod-ping) |
| Показатель отзывчивости FID | заменён на INP 12.03.2024 | INP меньше 200 мс (T1-18) | [блог Google](https://developers.google.com/search/blog/2023/05/introducing-inp) |
| Выдача по сто результатов параметром в адресе | около 11.09.2025 | сторонние проверки позиций до и после этого дня не сравниваем: у многих сайтов разом упали показы и число запросов, связь с отключением предполагают, Google её не подтверждал; показы и место в самом Google искажены с 13.05.2025 по 27.04.2026 | [когда отключили](https://www.seroundtable.com/third-party-google-search-tracking-tools-broken-40108.html), [что стало с отчётами](https://www.seroundtable.com/google-search-console-data-num-block-40143.html), [журнал сбоев](https://support.google.com/webmasters/answer/6211453) |

## Google не использует, хотя советуют до сих пор

| Приём | Как сейчас | Откуда |
|---|---|---|
| Мета-тег keywords | на индекс и места не влияет | [справка](https://developers.google.com/search/docs/crawling-indexing/special-tags) |
| `rel="next"` и `rel="prev"` | не используются, страницы списка связывают обычными ссылками | [справка](https://developers.google.com/search/docs/specialty/ecommerce/pagination-and-incremental-page-loading) |
| `priority` и `changefreq` в карте сайта | не используются, нужна честная дата | T1-09 |
| Гео-метатеги (geo.position и похожие) | игнорируются, город показывают адрес и текст | [справка](https://developers.google.com/search/docs/crawling-indexing/special-tags), T1-20 |
| Indexing API для обычных страниц | только вакансии и трансляции, клинике не подходит | 01 №24, T1-10 |
| Звёзды за отзывы о самой клинике | в выдаче не показывают, разметку с оценкой самому себе не ставим | 01 №38, T1-19 |
| `noindex` внутри robots.txt | не работает с 1.09.2019, нужен метатег или заголовок ответа на открытой странице | [пост Google](https://developers.google.com/search/blog/2019/07/a-note-on-unsupported-rules-in-robotstxt) |

## Факты, которые изменились в 2026 году

| Было верно | Сейчас |
|---|---|
| «В России ответов нейросети в Google нет» | есть со 2 июля 2026, почти на всех лечебных вопросах (T4-04) |
| «По медицине Google ответа не даёт» | даёт: 69 из 70 запросов об услуге, цене и симптоме (T4-04) |
| «Показы в ответах нейросети не увидеть» | отдельный отчёт Search Console с 18.05.2026 (T5-09) |
| «В этом отчёте нет переходов» | переходы и CTR появились 1.12.2026 (T5-10) |
| «Чтобы не попадать в ответы, надо закрыть Google-Extended» | этот запрет убирает сайт из Gemini, а не из ответов в поиске (T1-05, T4-23) |
| «Ответ берут только из первой десятки» | Google берёт и глубже (T4-03) |

Лист пополняется, когда Google объявил об отключении или перепроверка не нашла функцию на месте. Дата проверки меняется вместе с перепроверкой, не раньше.
