# Шапка страницы и разметка: готовые куски

Для разработчика и для задания на правки. Разметка это подпись к странице для
робота: «здесь клиника, вот её адрес, вот врач». Ставим один раз, честно и
больше к ней не возвращаемся: **мест она не поднимает и в ответы нейросетей не
приводит**, зато убирает ошибки в адресе, имени и цене.

Три правила:

1. В разметке только то, что человек видит на этой же странице. Цена в коде и
   цена в тексте одинаковые.
2. Один кусок на одну вещь. Тема сайта или плагин уже ставят клинику или
   крошки: оставляем одно, второе выключаем.
3. Не ставим: звёзды и отзывы о самих себе (`aggregateRating`, `Review`),
   `FAQPage`, `QAPage` на услугах и статьях, врачей и услуги, которых на
   странице нет.

| Страница | Какие куски |
|---|---|
| Главная | шапка · клиника · название сайта |
| Контакты | клиника |
| Филиал | крошки · филиал |
| Услуга | шапка · крошки · услуга с ценой |
| Врач | крошки · врач |
| Статья | крошки · статья; есть ролик: видео |

Слова ПРОПИСНЫМИ и адрес `example.ru` заменить своими данными из
[листа фактов](fakty-kliniki.yaml). Лишнюю строку удалить целиком: пустых полей
в разметке не бывает.

## Шапка страницы

Внутрь `head` каждой страницы. `title` и `description` у каждой свои.

```html
<title>Имплантация зубов в ГОРОДЕ: цены, врачи | КЛИНИКА</title>
<meta name="description" content="Что входит в цену, сколько визитов, кому нельзя. Имплант с коронкой от 65 000 ₽. Запись по телефону и на сайте.">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="canonical" href="https://example.ru/uslugi/implantatsiya/">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="icon" href="/favicon-120.png" type="image/png" sizes="120x120">
<meta property="og:type" content="website">
<meta property="og:site_name" content="КЛИНИКА">
<meta property="og:title" content="Имплантация зубов в ГОРОДЕ: цены и врачи">
<meta property="og:description" content="Что входит в цену, сколько визитов, кому нельзя.">
<meta property="og:url" content="https://example.ru/uslugi/implantatsiya/">
<meta property="og:image" content="https://example.ru/img/implantatsiya-1200x630.jpg">
```

- У тега `html` стоит `lang="ru"`.
- `canonical` ведёт на саму страницу, без меток рекламы. На всём сайте один и
  тот же адрес главной в `canonical` это поломка: страницы выпадут из поиска.
- У статьи `og:type` равен `article`, и добавляется
  `<meta property="article:published_time" content="2026-03-12T10:00:00+03:00">`:
  по ней Яндекс узнаёт дату.

## Клиника

Главная и контакты. Один адрес: этот кусок целиком. Несколько: на главной без
`address`, `geo` и часов, а они стоят у каждого филиала.

```json
{
  "@context": "https://schema.org",
  "@type": "Dentist",
  "@id": "https://example.ru/#clinic",
  "name": "КЛИНИКА",
  "url": "https://example.ru/",
  "logo": "https://example.ru/img/logo.png",
  "image": "https://example.ru/img/fasad.jpg",
  "telephone": "+7 000 000-00-00",
  "address": {
    "@type": "PostalAddress",
    "streetAddress": "УЛИЦА, ДОМ",
    "addressLocality": "ГОРОД",
    "addressRegion": "ОБЛАСТЬ",
    "postalCode": "000000",
    "addressCountry": "RU"
  },
  "geo": {
    "@type": "GeoCoordinates",
    "latitude": 55.75583,
    "longitude": 37.6173
  },
  "openingHoursSpecification": [
    {
      "@type": "OpeningHoursSpecification",
      "dayOfWeek": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
      "opens": "09:00",
      "closes": "21:00"
    },
    {
      "@type": "OpeningHoursSpecification",
      "dayOfWeek": ["Saturday", "Sunday"],
      "opens": "10:00",
      "closes": "18:00"
    }
  ],
  "sameAs": [
    "АДРЕС КАРТОЧКИ НА ПЛОЩАДКЕ",
    "АДРЕС ЖИВОГО АККАУНТА"
  ]
}
```

- Многопрофильный центр: `MedicalClinic` вместо `Dentist`.
- Название, телефон, улица и часы пишутся так же, как в подвале и в карточках
  на площадках.
- В `sameAs` только страницы этой клиники: Яндекс Бизнес, 2ГИС, площадки с
  отзывами, соцсети, которые ведут.
- Адрес и часы в строке выдачи Яндекс берёт из Яндекс Бизнеса, а не отсюда.

## Название сайта

Только главная, рядом с клиникой. По нему Google пишет имя над адресом.

```json
{
  "@context": "https://schema.org",
  "@type": "WebSite",
  "name": "КЛИНИКА",
  "alternateName": ["КЛИНИКА ЛАТИНИЦЕЙ", "example.ru"],
  "url": "https://example.ru/"
}
```

## Филиал

Страница филиала. Своё имя, адрес, телефон и часы; ссылка на клинику целиком.

```json
{
  "@context": "https://schema.org",
  "@type": "Dentist",
  "@id": "https://example.ru/filialy/ULITSA/#clinic",
  "name": "КЛИНИКА на УЛИЦЕ",
  "url": "https://example.ru/filialy/ULITSA/",
  "image": "https://example.ru/img/filial-ulitsa.jpg",
  "telephone": "+7 000 000-00-00",
  "parentOrganization": { "@id": "https://example.ru/#clinic" },
  "address": {
    "@type": "PostalAddress",
    "streetAddress": "УЛИЦА, ДОМ",
    "addressLocality": "ГОРОД",
    "postalCode": "000000",
    "addressCountry": "RU"
  },
  "openingHoursSpecification": {
    "@type": "OpeningHoursSpecification",
    "dayOfWeek": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
    "opens": "09:00",
    "closes": "21:00"
  }
}
```

## Крошки

Все страницы, кроме главной. Те же названия, что в строке крошек наверху
страницы.

```json
{
  "@context": "https://schema.org",
  "@type": "BreadcrumbList",
  "itemListElement": [
    {
      "@type": "ListItem",
      "position": 1,
      "name": "Услуги",
      "item": "https://example.ru/uslugi/"
    },
    {
      "@type": "ListItem",
      "position": 2,
      "name": "Имплантация зубов",
      "item": "https://example.ru/uslugi/implantatsiya/"
    },
    {
      "@type": "ListItem",
      "position": 3,
      "name": "Имплантация под ключ"
    }
  ]
}
```

- Яндекс советует не больше трёх звеньев, главную из цепочки убирает сам, а
  название короче четырёх букв может выкинуть.
- Адреса на том же домене и том же `https`. Последнее звено это сама страница,
  адреса у него может не быть.

## Врач

Страница врача. Что на ней должно быть: [врачи и
закон, раздел 2](../put/vrachi-i-zakon.md#2-страница-врача-шаг-61).

```json
{
  "@context": "https://schema.org",
  "@type": "Person",
  "@id": "https://example.ru/vrachi/FAMILIYA/#person",
  "name": "ФАМИЛИЯ ИМЯ ОТЧЕСТВО",
  "jobTitle": "Стоматолог-хирург",
  "url": "https://example.ru/vrachi/FAMILIYA/",
  "image": "https://example.ru/img/vrach-familiya.jpg",
  "worksFor": { "@id": "https://example.ru/#clinic" },
  "alumniOf": {
    "@type": "CollegeOrUniversity",
    "name": "НАЗВАНИЕ ВУЗА"
  },
  "knowsAbout": ["Имплантация зубов", "Костная пластика"],
  "sameAs": ["АДРЕС ПРОФИЛЯ ВРАЧА НА ПЛОЩАДКЕ"]
}
```

Врач ушёл из клиники: разметку убираем вместе со страницей, в тот же день.

## Услуга с ценой

Страница услуги. Показа в поиске эта разметка не обещает: она нужна, чтобы цена
в коде не разошлась с ценой в тексте. Проект не готов следить за двумя местами:
лучше без неё.

```json
{
  "@context": "https://schema.org",
  "@type": "Service",
  "name": "Имплантация зуба под ключ",
  "url": "https://example.ru/uslugi/implantatsiya/",
  "provider": { "@id": "https://example.ru/#clinic" },
  "areaServed": { "@type": "City", "name": "ГОРОД" },
  "offers": {
    "@type": "Offer",
    "priceCurrency": "RUB",
    "priceSpecification": {
      "@type": "PriceSpecification",
      "minPrice": 65000,
      "priceCurrency": "RUB"
    }
  }
}
```

Цена точная, без «от»: вместо `priceSpecification` одна строка `"price": 65000`.

## Статья

`author` это тот, кто писал. Врача, который проверил текст, указываем в
`reviewedBy` и на самой странице, иначе это неправда.

```json
{
  "@context": "https://schema.org",
  "@type": "MedicalWebPage",
  "name": "ЗАГОЛОВОК СТАТЬИ",
  "url": "https://example.ru/stati/IMYA/",
  "lastReviewed": "2026-03-12",
  "reviewedBy": { "@id": "https://example.ru/vrachi/FAMILIYA/#person" },
  "mainEntity": {
    "@type": "Article",
    "headline": "ЗАГОЛОВОК СТАТЬИ",
    "image": "https://example.ru/img/statya.jpg",
    "datePublished": "2026-03-12",
    "dateModified": "2026-03-12",
    "author": {
      "@type": "Person",
      "name": "ИМЯ АВТОРА",
      "url": "https://example.ru/vrachi/FAMILIYA/"
    },
    "publisher": { "@id": "https://example.ru/#clinic" }
  }
}
```

Дата меняется вместе с текстом, а не сама по себе.

## Видео

Разметку ставим там, где ролик стоит на странице и это главное на ней.

**Когда ролик нужен.** Врач за одну-две минуты отвечает на вопрос этой страницы:
как проходит приём, чего ждать после. Ролик ради ролика не ставим, цена, врач и
запись важнее.

- Рядом те же слова текстом: поисковик и человек без звука читают их, а не видео.
- Сначала картинка-заставка, плеер загружается по нажатию: иначе страница
  открывается дольше.
- Проверяем с телефона в городе клиники без VPN: плеер, который здесь не
  открывается, хуже, чем его отсутствие.
- Согласие врача и всех, кто попал в кадр, есть у клиники на бумаге.

```json
{
  "@context": "https://schema.org",
  "@type": "VideoObject",
  "name": "О ЧЁМ РОЛИК",
  "description": "ОДНО-ДВА ПРЕДЛОЖЕНИЯ СЛОВАМИ ВРАЧА",
  "thumbnailUrl": "https://example.ru/img/rolik.jpg",
  "uploadDate": "2026-03-12T10:00:00+03:00",
  "duration": "PT2M30S",
  "embedUrl": "АДРЕС ПЛЕЕРА"
}
```

## Как вставить и проверить

Каждый кусок кладут в `head` или в конец страницы:

```html
<script type="application/ld+json">
сюда кусок целиком
</script>
```

Тильда: блок с кодом на странице или настройки страницы, «HTML-код для вставки
внутрь HEAD», потом страницу публикуют заново. Готовая система или плагин:
сначала посмотреть, что она уже ставит сама.

Проверяем на живой странице, а не в черновике:

1. Проверка разметки в Вебмастере и [проверяльщик
   Schema.org](https://validator.schema.org): ошибок нет. Куски с этой страницы
   прошли его 26.12.2026 без ошибок и предупреждений. Ругань на строку «АДРЕС …»
   значит, что подсказку забыли заменить настоящим адресом.
2. Проверка расширенных результатов Google: «ничего не найдено» для клиники,
   врача и услуги не ошибка, у таких страниц особого вида в выдаче нет.
3. Адрес, телефон, часы и цена совпали с тем, что видно глазами.
4. Каждая вещь размечена один раз.

В отчёте пишем «внедрено и проверено», а не «поднимет позиции».
