# Price Tracker Bot

Telegram-бот на Python для отслеживания цен и расчёта прибыли по купленным позициям.

## Что умеет

- Отслеживать цены:
  - валютные пары, которые вводит пользователь (`USD/RUB`, `EUR/USD`, `BTC/USDT`);
  - криптовалюты (пары Binance);
  - акции (Мосбиржа и Yahoo Finance);
  - предметы Steam Market;
  - товары Wildberries по ссылке или артикулу.
- Для каждого актива:
  - просто следить за ценой;
  - указать цену покупки, количество и комиссию — бот считает нереализованную прибыль/убыток;
  - поставить алерт на целевую цену или процент изменения.
- Ежедневный дайджест в выбранное время и часовом поясе:
  - текущие цены;
  - изменение за сутки в деньгах и процентах;
  - стоимость позиций и прибыль/убыток;
  - итоги портфеля: вложено, текущая стоимость, нереализованная и реализованная прибыль.
- Подробный портфель с разбивкой по типам активов.
- Список активов, карточка каждого актива, пагинация.
- Продажа позиции с фиксацией прибыли (по текущей или своей цене).
- Повторная покупка/докупка: несколько покупок одного актива объединяются
  по средневзвешенной цене.
- Удаление актива или отдельной позиции.
- Настройки: время дайджеста, смещение UTC (например, `UTC+3` для Москвы),
  комиссия по умолчанию, язык.
- ` /help `, `/start`, `/cancel`.
- `/delete_me` — удаление всех данных пользователя с двухшаговым подтверждением.
- Работа только в личных чатах по умолчанию; антифлуд и редактирование токена в логах.
- Все сообщения на русском; язык вынесен в `locales/*.json`.
- Если цена недоступна, показывается последняя известная с пометкой «данные устарели».

## Стек

- Python 3.11+
- aiogram 3 (long polling)
- SQLAlchemy 2 async + SQLite (aiosqlite)
- APScheduler 3
- httpx
- pydantic-settings

## Быстрый старт

1. Создайте бота у [@BotFather](https://t.me/BotFather) и получите токен.
2. Установите зависимости:

```bash
cd pricetracker
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # Linux/macOS
pip install -r requirements.txt
```

3. Скопируйте `.env.example` в `.env` и заполните токен:

```env
BOT_TOKEN=123456:ABC...
```

4. Запустите:

```bash
python run.py
```

База `pricetracker.db` создастся автоматически.

Для боевого Linux-сервера используйте Docker Compose или systemd-развёртывание
из раздела «Развёртывание на Linux» ниже.

## Развёртывание на Linux

Бот работает через long polling и не открывает входящих портов — достаточно
исходящего HTTPS. База SQLite хранится в отдельном каталоге/томе.

### Вариант 1 — Docker Compose (рекомендуется)

Требуется Linux с установленными Docker Engine и Compose plugin.

```bash
# в каталоге проекта
cp .env.example .env
nano .env                 # укажите BOT_TOKEN
chmod 600 .env

# каталог базы должен принадлежать UID/GID контейнера (10001)
mkdir -p data
sudo chown -R 10001:10001 data
chmod 700 data

docker compose up -d --build
docker compose logs -f
docker compose ps
```

Особенности:

- контейнер работает не от root;
- корневая файловая система контейнера read-only;
- порты наружу не пробрасываются;
- база лежит в `./data/pricetracker.db`, внутри контейнера — `/app/data/pricetracker.db`;
- все настройки, включая `DATABASE_URL` и `TELEGRAM_PROXY`, читаются из одного `.env`;
  `docker-compose.yml` их не переопределяет.

Если Docker работает в rootless-режиме, вместо `10001:10001` используйте UID/GID
вашего пользователя Docker.

Остановка и обновление:

```bash
docker compose stop
docker compose up -d --build
```

`docker compose down` останавливает контейнер; база в `./data` сохраняется.
Не удаляйте каталог `./data` вручную, если не хотите потерять данные.

Резервная копия в контейнере:

```bash
docker compose exec -T bot python -c \
  "import sqlite3; s=sqlite3.connect('/app/data/pricetracker.db'); d=sqlite3.connect('/app/data/backup.db'); s.backup(d); d.close(); s.close()"
cp ./data/backup.db ./pricetracker-backup.db
rm -f ./data/backup.db
```

### Вариант 2 — systemd, без Docker

Подходит для Debian 12 / Ubuntu 24.04+ (Python 3.11+), требуется systemd и root.
Проект должен быть скопирован на сервер целиком.

```bash
sudo bash deploy/install_linux.sh
```

Скрипт:

- создаёт системного пользователя `pricetracker`;
- копирует код в `/opt/pricetracker`;
- создаёт `.venv` и ставит зависимости;
- создаёт `/opt/pricetracker/.env` с правами `640` — это единственный файл настроек;
- создаёт `/opt/pricetracker/data` с правами `700`;
- устанавливает и включает systemd-юнит.

Если токен не был заполнен, укажите его и запустите сервис:

```bash
sudo nano /opt/pricetracker/.env
# BOT_TOKEN=...
sudo systemctl enable --now pricetracker
```

Управление:

```bash
sudo systemctl status pricetracker
sudo systemctl restart pricetracker
sudo journalctl -u pricetracker -f
```

Если в логах ошибка `TypeError: unhashable type: 'FailFast'` — это несовместимость
`aiogram` 3.33+ с Python 3.11. В проекте закреплена версия 3.32.0; обновите
зависимости и перезапустите сервис:

```bash
sudo /opt/pricetracker/.venv/bin/pip install "aiogram==3.32.0"
sudo systemctl restart pricetracker
```

Если в логах `ModuleNotFoundError: No module named '_sqlite3'`, Python собран без
SQLite. Проверьте системный Python и пересоздайте окружение:

```bash
/usr/bin/python3 --version
/usr/bin/python3 -c "import sqlite3; print('sqlite ok')"

sudo systemctl stop pricetracker
sudo rm -rf /opt/pricetracker/.venv
sudo /usr/bin/python3 -m venv /opt/pricetracker/.venv
sudo /opt/pricetracker/.venv/bin/python -m pip install \
  -r /opt/pricetracker/requirements.txt
sudo /opt/pricetracker/.venv/bin/python -m pip install "aiogram==3.32.0"
sudo chown -R root:pricetracker /opt/pricetracker/.venv
sudo chmod -R u=rwX,g=rX,o= /opt/pricetracker/.venv
sudo systemctl start pricetracker
```

Скрипт `install_linux.sh` сам предпочитает `/usr/bin/python3` и пересоздаёт
`.venv`, если в нём нет `sqlite3`.

Пути:

| Что | Где |
|---|---|
| Код и `.venv` | `/opt/pricetracker` |
| База | `/opt/pricetracker/data/pricetracker.db` |
| Конфиг и токен | `/opt/pricetracker/.env` |
| systemd-юнит | `/etc/systemd/system/pricetracker.service` |

Сервис работает не от root, код доступен только на чтение, запись разрешена
только в каталог `data`. Все настройки бота, включая `TELEGRAM_PROXY`, находятся
в `/opt/pricetracker/.env`; `pricetracker.service` их не дублирует.

Если база уже существовала в старом месте (`pricetracker.db` рядом с проектом
или в `/var/lib/pricetracker`), перенесите её до первого запуска новой версии:

```bash
mkdir -p data
sqlite3 /path/to/old/pricetracker.db ".backup 'data/pricetracker.db'"
```

Для systemd-развёртывания копию нужно положить в
`/opt/pricetracker/data/pricetracker.db` и выставить владельца:
`chown pricetracker:pricetracker /opt/pricetracker/data/pricetracker.db`.

Обновление после изменения проекта:

```bash
cd /path/к/проекту
git pull
sudo bash deploy/update_linux.sh
```

Скрипт `update_linux.sh` останавливает сервис, делает резервную копию базы в
`/var/backups/pricetracker` (хранятся последние 10 копий), копирует код в
`/opt/pricetracker`, обновляет зависимости (только если изменился
`requirements.txt`), сохраняет `.env`, `data/` и `.venv` и запускает сервис
обратно. Для полной переустановки по-прежнему подходит
`sudo bash deploy/install_linux.sh`.

Резервная копия:

```bash
sudo -u pricetracker sqlite3 /opt/pricetracker/data/pricetracker.db \
  ".backup '/opt/pricetracker/data/pricetracker-$(date +%F).db'"
```

Копию лучше сразу зашифровать и увезти с сервера.

Для других дистрибутивов установите Python 3.11+, `python3-venv`, `sqlite3`,
затем запустите `deploy/install_linux.sh` (без apt-шага) на машине с systemd.

### Стабильный доступ к Telegram из России

Если сервер в России, а `api.telegram.org` нестабилен, бот и базу можно оставить
в России, а наружу вывести только трафик Bot API. Все настройки бота при этом
остаются в одном `.env`; конфиг Xray — отдельный файл клиента. Для Xray-core:

1. Настройте Xray-core с VLESS/Reality outbound и SOCKS-inbound **только на
   localhost**, например `127.0.0.1:1080`. Конфиг Xray храните отдельно, права
   `600`; ключи не должны попадать в `.env` бота.
2. В единственном файле настроек `/opt/pricetracker/.env` укажите:

   ```env
   TELEGRAM_PROXY=socks5://127.0.0.1:1080
   ```

   Используйте именно `socks5://`. Схема `socks5h://` из curl не поддерживается
   `aiogram`; код автоматически приводит её к `socks5://` при загрузке настроек.

   Бот будет использовать прокси только для Telegram Bot API; запросы к
   биржам, Steam и Wildberries останутся прямыми.

   Если прокси не отвечает, бот по умолчанию пишет предупреждение и пробует
   прямое подключение. Для сервера, где Telegram должен работать только через
   Xray, установите `TELEGRAM_PROXY_FALLBACK=false`: тогда при недоступном
   прокси бот завершится с понятным сообщением, а не будет ходить напрямую.
   На Windows без локального Xray можно оставить `TELEGRAM_PROXY` пустым или
   положиться на fallback.

   Минимальный шаблон Xray-конфига (значения `<...>` заменить данными из
   VLESS-ключа):

   ```json
   {
     "inbounds": [{
       "tag": "socks-in",
       "listen": "127.0.0.1",
       "port": 1080,
       "protocol": "socks",
       "settings": {"auth": "noauth", "udp": false}
     }],
     "outbounds": [{
       "tag": "vless-out",
       "protocol": "vless",
       "settings": {
         "vnext": [{
           "address": "<SERVER>",
           "port": 443,
           "users": [{
             "id": "<UUID>",
             "encryption": "none",
             "flow": "xtls-rprx-vision"
           }]
         }]
       },
       "streamSettings": {
         "network": "tcp",
         "security": "reality",
         "realitySettings": {
           "serverName": "<SNI>",
           "fingerprint": "chrome",
           "publicKey": "<PUBLIC_KEY>",
           "shortId": "<SHORT_ID>"
         }
       }
     }]
   }
   ```

3. Xray-core не поддерживает Hysteria напрямую. Если нужен резервный канал,
   запустите отдельный Hysteria-клиент на другом локальном порту и
   переключайте `TELEGRAM_PROXY` вручную, либо используйте sing-box, который
   умеет объединять VLESS и Hysteria2 в `urltest`. Для стабильности обычно
   выбирают VLESS/Reality по TCP/443 как основной канал.
4. В systemd добавьте зависимость бота от Xray:

   ```ini
   [Unit]
   Wants=xray.service
   After=xray.service
   ```

   У `xray.service` должен быть `Restart=always`.
5. Проверьте:

   ```bash
   curl --socks5-hostname 127.0.0.1:1080 -sS -o /dev/null \
     -w '%{http_code}\n' https://api.telegram.org
   ```

   Любой HTTP-ответ означает, что прокси и VLESS-канал работают.

Если выбран Docker, локальный `127.0.0.1` хоста из контейнера недоступен:
запустите Xray отдельным compose-сервисом в той же сети и укажите
`TELEGRAM_PROXY=socks5://xray:1080`. Внутри контейнера Xray inbound должен
слушать `0.0.0.0:1080`, но порт нельзя публиковать через `ports`. Либо
используйте systemd-развёртывание без Docker с inbound на `127.0.0.1:1080`.

Альтернатива — запустить самого бота на зарубежном VPS. Это проще по сети, но
персональные данные пользователей окажутся за пределами РФ; учитывайте 152-ФЗ и
проконсультируйтесь с юристом.

Не используйте публичные прокси, бесплатные «зеркала Bot API» и сторонние
сервисы, принимающие ваш `BOT_TOKEN`: через них можно угнать бота. Прокси должен
быть вашим, доступ — только через локальный клиент/приватный туннель. Учитывайте,
что использование VPN/прокси в России регулируется; проверьте применимые нормы.

## Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `BOT_TOKEN` | — | Токен Telegram-бота |
| `TELEGRAM_PROXY` | — | Прокси только для Bot API: `socks5://127.0.0.1:1080` или `http://host:port` |
| `TELEGRAM_PROXY_FALLBACK` | `true` | При недоступном прокси пробовать прямое подключение; `false` — завершиться с ошибкой |
| `DATABASE_URL` | `sqlite+aiosqlite:///data/pricetracker.db` | Подключение к БД; каталог создаётся автоматически |
| `DEFAULT_TIMEZONE` | `UTC+3` | Смещение UTC по умолчанию для новых пользователей |
| `DEFAULT_LANGUAGE` | `ru` | Язык по умолчанию |
| `DIGEST_DEFAULT_HOUR` | `10` | Час дайджеста по умолчанию |
| `DIGEST_DEFAULT_MINUTE` | `0` | Минута дайджеста по умолчанию |
| `MAX_ASSETS_PER_USER` | `100` | Лимит активов на пользователя |
| `REQUEST_TIMEOUT` | `10` | Таймаут запросов к источникам, сек |
| `ALLOW_GROUP_CHATS` | `false` | Разрешить работу в группах (по умолчанию только личные чаты) |
| `RATE_LIMIT_PER_MINUTE` | `60` | Максимум апдейтов на пользователя в минуту, `0` — выключить |
| `LOG_LEVEL` | `INFO` | Уровень логирования |
| `SCHEDULER_ENABLED` | `true` | Включать планировщик |
| `ALERT_CHECK_INTERVAL_MINUTES` | `30` | Как часто проверять алерты и обновлять цены для них, минуты |

Часовой пояс в настройках задаётся смещением UTC: `UTC+3` для Москвы, `UTC-5`,
`UTC+5:30`. Для совместимости принимаются и IANA-имена (`Europe/Moscow`), они
отображаются как `UTC+3 (Europe/Moscow)`.

## Команды

- `/start` — главное меню.
- `/help` — справка.
- `/cancel` — отменить текущий диалог.
- `/delete_me` — удалить профиль, активы, алерты, позиции и запланированный дайджест.
  После команды нужно нажать «Продолжить удаление» и отправить точную фразу
  `УДАЛИТЬ ВСЁ`; любое другое сообщение отменяет удаление. Общая рыночная история
  цен и записи в логах/бэкапах могут сохраняться.

## Безопасность

- Бот по умолчанию отвечает только в личных чатах: портфель не попадёт в группу.
- Токен заменяется на `<BOT_TOKEN>` в сообщениях и traceback логов.
- Есть ограничение частоты апдейтов на пользователя.
- `.env` и база исключены из git и Docker-образа; на сервере ограничьте права
  на файлы и используйте отдельного непривилегированного пользователя.
- Не включайте `LOG_LEVEL=DEBUG` в production.

## Источники цен

| Тип | Источник | Особенности |
|---|---|---|
| Валютные пары | ЦБ РФ (XML), запасной — open.er-api.com | Кросс-курсы считаются через рубль; изменение за сутки — от предыдущего дня ЦБ |
| Крипта | Binance public API | 24/7, изменение за 24 ч отдаётся источником |
| Акции | MOEX ISS, Yahoo Finance | MOEX — российские бумаги; Yahoo — глобальные; учитывается закрытие биржи |
| Steam Market | неофициальный `priceoverview` | Лимиты запросов, кэш 10 минут, комиссия продажи 13% по умолчанию; поиск идёт по CS2 (appid 730), предметы других игр добавляются по ссылке; локализованное название подтягивается со страницы лота |
| Wildberries | `card.wb.ru`, резервный CDN `basket-*.wbbasket.ru` | При 403 от API цена и название берутся из CDN (`card.json`, `price-history.json`); последняя цена истории — в копейках |

Ozon и AliExpress в текущей версии не поддерживаются: у них нет стабильного публичного API,
а парсинг требует отдельного сервиса с Playwright/прокси и легко ломается. Архитектура
позволяет добавить их позже отдельными провайдерами.

Приведение единиц измерения:

- Steam отдаёт локализованную строку вида `2 576,84 руб.` — она разбирается как `2576.84`,
  а не `257684`;
- Wildberries отдаёт цены в копейках (`salePriceU`, `sizes[].price.*`) — делятся на 100,
  а устаревшие поля `salePrice`/`price` уже в рублях;
- Yahoo Finance для некоторых бирж отдаёт минорные единицы: `GBp`/`GBX` (пенсы),
  `ZAc` (центы рэнда), `ILA` (агороты) — приводятся к GBP/ZAR/ILS;
- ЦБ РФ отдаёт стоимость за номинал (например, 100 иен) — цена делится на номинал;
- Binance и MOEX возвращают цену сразу в единицах котировки, без масштабирования.

### Частота обновления и история

| Тип | TTL кэша | Запись в историю |
|---|---|---|
| Валюты | 1 час | 1 час |
| Крипта | 2 минуты | 1 час |
| Акции | 5 минут | 1 час |
| Steam | 10 минут | 1 час |
| Wildberries | 30 минут | **6 часов** |

История нужна для «изменения за сутки», когда источник его не отдаёт (Steam, Wildberries).
Для маркетплейса история пишется реже, как и требовалось.

## Как считается прибыль

```
вложено          = цена покупки × количество + комиссия покупки
стоимость сейчас = текущая цена × количество
комиссия продажи = стоимость сейчас × процент продажи
чистая стоимость = стоимость сейчас − комиссия продажи
нереализованная  = чистая стоимость − вложено
прибыль %        = нереализованная / вложено × 100
реализованная    = (цена продажи × количество − комиссия продажи) − вложено
```

Комиссия покупки вводится в процентах и сразу переводится в абсолютную сумму.
Комиссия продажи хранится отдельно: для Steam по умолчанию 13%, для остальных — равна
комиссии покупки. Портфель считается в рублях; валютные активы пересчитываются по курсу
ЦБ/ER-API, курс покупки фиксируется в момент добавления позиции.

## Локализация

Все строки лежат в `locales/ru.json`:

```json
{
  "menu.portfolio": "📊 Портфель"
}
```

Чтобы добавить язык, создайте `locales/en.json` с теми же ключами. Бот найдёт файл
автоматически, и новый язык появится в списке «Настройки → Язык»: список строится
по файлам каталога. Недостающие ключи автоматически берутся из русского каталога.
Не забудьте добавить в каталог ключ `language.en` с названием языка.

## Как добавить новый источник цен

1. Добавьте значение в `core/enums.py::AssetKind`.
2. Создайте провайдер в `core/assets/providers/`, унаследовавшись от `BaseProvider`,
   и реализуйте `resolve`, `search` (если нужен) и `get_quote`.
3. Зарегистрируйте провайдер в `core/assets/registry.py`.
4. Добавьте подписи `kind.<новый_тип>` в локали и кнопку в `bot/keyboards.py::add_kinds`.
5. Напишите тест на разбор ссылки/артикула и фикстуру ответа API.

Остальные слои — БД, портфель, дайджест, алерты — не меняются.

## Структура проекта

```
pricetracker/
├── bot/
│   ├── main.py              # запуск, роутеры, middleware
│   ├── config.py
│   ├── i18n.py              # JSON-каталоги и плюрализация
│   ├── formatting.py        # деньги, проценты, даты
│   ├── render.py            # тексты карточек, портфеля, дайджеста
│   ├── keyboards.py
│   ├── middleware.py        # сессия БД, пользователь, зависимости
│   ├── scheduler.py         # дайджесты и алерты
│   ├── digest.py
│   └── handlers/            # common, add_asset, my_assets, portfolio, settings
├── core/
│   ├── assets/              # унифицированные провайдеры цен
│   ├── services/            # price, fx, portfolio
│   ├── db/                  # модели и сессия
│   ├── calc.py              # P&L и условия алертов
│   ├── enums.py
│   └── utils.py
├── locales/ru.json
├── tests/
├── run.py
└── requirements.txt
```

## Тесты

```bash
pip install -r requirements-dev.txt
pytest
```

Тесты не ходят в сеть: проверяются формулы P&L, парсеры ввода, форматирование и
наличие всех статических ключей локализации.

## Ограничения текущей версии

- Базовая валюта портфеля — RUB (без переключателя).
- Одна открытая позиция на актив: докупка объединяется по средневзвешенной цене,
  частичная продажа — следующий шаг.
- «Изменение за сутки» для Steam и Wildberries появляется после накопления истории
  (у маркетплейса точки пишутся раз в 6 часов).
- SQLite и `create_all` вместо Alembic — для MVP; при переходе на PostgreSQL
  достаточно поменять `DATABASE_URL` и добавить миграции.
- Неофициальные API Steam/Wildberries могут меняться; при ошибке бот покажет
  последнюю цену с пометкой об устаревании. При 403 от Wildberries используется
  резервный CDN.
- Для Ozon/AliExpress нужен отдельный парсер-сервис (см. выше).
