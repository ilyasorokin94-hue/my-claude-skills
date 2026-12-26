# my-claude-skills

Набор скиллов Claude Code для работы с сайтами: семантика, SEO, Яндекс и Google.

| Скилл | Назначение | Доступ |
|---|---|---|
| `yandex-wordstat` | Спрос, семантика, сезонность, регионы | Ключ Yandex Cloud (через прокси среды) |
| `yandex-search-api` | Выдача Яндекса, конкуренты | Ключ Yandex Cloud |
| `crawl4ai-seo` | Технический SEO-аудит сайта | Не нужен |
| `yandex-webmaster` | Индексация, запросы, сайтмапы, переобход | `YANDEX_WEBMASTER_TOKEN` |
| `yandex-metrika` | Трафик и конверсии | `YANDEX_METRIKA_TOKEN` |
| `google-search-console` | Google: запросы, страницы, показы в ответах нейросетей, почему изменились клики, обновления Google, индексация, sitemap, PageSpeed | `GSC_SERVICE_ACCOUNT_JSON`, ключ API (network secret) |
| `yandex-maps-analysis` | Яндекс Карты: один цикл ведения карточки клиники (знакомство, накопление базы, разбор раз в 2 недели, пересмотр раз в квартал), отзывы, новости, фото, замер позиций в выдаче по запросам и точкам клиники; база знаний растёт после каждого запуска | `YANDEX_METRIKA_TOKEN` (счётчик карточки); кабинет и карточки через Chrome на ПК; `TG_BOT_TOKEN` и `TG_CHAT_ID` на ПК для сводки обхода отзывов |
| `seo-vedenie` | SEO сайта клиники в Яндексе и Google по запросу руководителя, один процесс от «сайта ещё нет» до роста: 10 этапов, 63 шагов, у каждого проверка и ответственный. Семантическое ядро, карта страниц, требования к новому сайту, страницы услуг, врачи, статьи, ответы нейросетей, ссылки без риска, замер, отчёт клинике. Общие правила SEO, поверх слой медицины и стоматологии; у правил Google записана сила доказательства. Сайт сам не меняет, по расписанию не работает | Свой не нужен: цифры берёт через `yandex-webmaster`, `yandex-metrika`, `google-search-console` (их токены) или через Chrome; спрос и выдача через `yandex-wordstat` и `yandex-search-api` |

Скиллы взяты из [artwist-polyakov/polyakov-claude-skills](https://github.com/artwist-polyakov/polyakov-claude-skills)
(MIT, см. `LICENSE`) и адаптированы (кроме `google-search-console`: написан здесь, идеи взяты из
[AgriciDaniel/claude-seo](https://github.com/AgriciDaniel/claude-seo), MIT; `yandex-maps-analysis` и `seo-vedenie`: написаны здесь
по опыту агентства):

- `yandex-wordstat`: в режиме API-ключа ID каталога Yandex Cloud необязателен.

## Установка

Облачная среда Claude Code → Edit → Setup script:

```bash
git clone --depth 1 https://github.com/ilyasorokin94-hue/my-claude-skills /opt/my-claude-skills
sh /opt/my-claude-skills/install.sh
```

Только часть скиллов: `sh install.sh yandex-wordstat crawl4ai-seo`.

Локально: `git clone` и `sh install.sh` — скиллы попадут в `~/.claude/skills`.

## Секреты

Никаких ключей в репозитории. Токены задаются в настройках среды (Network secrets
или переменные окружения). Файлы `config/.env`, `config/config.json` и ключи
сервисных аккаунтов внутри скиллов игнорируются git.
