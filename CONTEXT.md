# Контекст проекта WardMD

## Назначение

WardMD — публичный сайт с опциональной парольной защитой и Telegram-бот `@WrdMD_bot` для мониторинга PropTech, девелопмента, умных домов и зданий, BMS, эксплуатации, СКУД, домофонии, IoT и цифровизации ЖКХ.

В общей ленте сохраняются все найденные материалы: категории работают как фильтры, а не как основание скрывать публикации. Короткий Markdown-дайджест формируется автоматически, без галочек и необходимости отмечать статьи прочитанными. Международные материалы выводятся отдельным блоком. Telegram-бот поддерживает персональные фильтры, автоматическую рассылку и выдачу ссылок по номерам статей из дайджеста.

## Репозиторий и production

- Приватный репозиторий: `github.com/affy3308/wardMD`.
- Сайт: `https://wardmd.ru`, также поддерживается `www.wardmd.ru`.
- VPS общий с vanguardMD, но WardMD развёрнут строго рядом и изолированно.
- Каталог: `/opt/wardmd`; база: `/opt/wardmd/data/wardmd.db`; резервные копии: `/opt/wardmd-backups/`.
- Локальная модель перевода: `/opt/wardmd/data/translation-model/`.
- Служба: `wardmd.service`; один Uvicorn worker слушает только `127.0.0.1:8001` от системного пользователя `wardmd`.
- Caddy: отдельный `/etc/caddy/wardmd.caddy`, подключён через отдельный import. Перед reload выполняется `caddy validate`.
- Локальная проверка: `curl http://127.0.0.1:8001/healthz`; логи: `journalctl -u wardmd -n 200`.
- Ресурсы WardMD: `MemoryMax=768M`, `CPUQuota=150%`, `Nice=10`.

## Жёсткая изоляция от мониторинга

- Мониторинг vanguardMD не должен быть задет.
- Не изменять код, DB, каталоги, настройки и расписание vanguardMD.
- Не останавливать и не перезапускать `monitor.service` при работе WardMD.
- Интервал vanguardMD — строго 3600 секунд.
- Не выполнять дополнительные опросы оборудования vanguardMD.
- Для vanguardMD допустимы только безопасные GET/HEAD; никогда не отправлять команду открытия двери.
- Не переносить настройки и задачи WardMD в репозиторий vanguardMD.
- Deploy записывает только `/opt/wardmd`, `/opt/wardmd-backups`, `wardmd.service` и отдельный site-block Caddy.
- Deploy снимает состояние и время старта мониторинга до/после и завершается ошибкой при их изменении.

## Стек и функции

- FastAPI, SQLite WAL, APScheduler AsyncIOScheduler, один Uvicorn worker.
- Лёгкий HTML/CSS/JavaScript frontend без npm runtime и внешних CDN; шрифты IBM Plex Sans/Mono хранятся локально, включая кириллицу.
- В `app/keywords.py` настроены 49 источников: профильные медиа, PropTech/ЖКХ-порталы, производители оборудования, девелоперы и международные первоисточники.
- Официальные сайты PropTech-команд добавлены в обычный опрос: Домиленд (`domyland.ru/news`), Ujin (WordPress RSS), Profitbase (Ghost RSS), Диспетчер 24 / OICO и Becar. Их бренды также учитываются при PropTech-классификации. Парковочные домены и страницы без новостного раздела в каталог не включались.
- Семь Telegram-источников: ПИК, ГК ФСК, Первый ДСК, STONE, А101, Брусника и ДОМ.РФ Тех. `gk_samolet` не добавлен: проверенный адрес вёл на посторонний канал.
- Парсеры: RSS/Atom, feed autodiscovery, HTML-карточки, Tilda JSON feed и публичные страницы `https://t.me/s/<channel>`.
- Для каждого HTTP-запроса используется direct-first подход, затем по очереди отдельные HTTP/SOCKS5-прокси WardMD. Системная маршрутизация и трафик vanguardMD не меняются.
- Если прямой Telegram-запрос и прокси не дали публикаций, используется резервный Atom-feed официального RSS-Bridge. Адрес задаётся `TELEGRAM_RSS_BRIDGE_URL`, по умолчанию `https://rss-bridge.org/bridge01/`; пустое значение отключает резерв.
- Диагностика Telegram сохраняется во время обычного сбора без отдельного Python-процесса: способ получения, HTTP-статус, число узлов и валидных публикаций, ошибки direct/fallback. `/api/status` возвращает `telegram_source_diagnostics` и время диагностики. URL в диагностике очищаются от credentials и query.
- Long polling бота записывает `poll_error` и `last_poll_success_at`; `/api/status` возвращает их вместе с `delivery=long_polling`. Токен удаляется из текста ошибки перед логированием и публикацией в API. Эти поля предназначены для различения сетевого таймаута, ошибки токена, конфликта webhook/polling и ошибки исходящей отправки.
- Отдельный `deploy/diagnose_telegram.py` сохранён для ручной диагностики, но не запускается автоматически при старте или deploy.
- Первичный backfill с `2026-01-01`; регулярное обновление каждые 2 часа; повторный ручной запуск во время сбора запрещён.
- Fingerprint каталога и версии сборщика сохраняется в SQLite после успешного run. При изменении каталога или схемы Telegram-fallback после restart автоматически запускается catch-up update.
- Habr keyword search использует `https://habr.com/ru/rss/search/` и 23 запроса, поэтому находит материалы независимо от хабов и тегов на площадке. Подтверждено нахождение статьи `https://habr.com/ru/articles/1119348/` и поиск по «Домиленд».
- Дедупликация по URL и нормализованному заголовку; классификация не отбрасывает материалы, fallback-тег — `разное`.
- Вкладки «Россия» и «Другие страны», периоды/месяц/тип/теги/поиск, избранное и прочитанное в `localStorage` текущего браузера.
- Полный `/api/sources` включает все настроенные источники, в том числе с нулём статей.

## Перевод и дайджесты

- Иностранные заголовки, анонсы и тексты переводятся на русский после сохранения оригинала. Ошибка перевода не удаляет публикацию; готовый перевод не затирается повторным парсингом.
- Основной бесплатный перевод — Google web endpoint без API-ключа, последовательно и с chunking.
- Offline-fallback English→Russian — CTranslate2 + SentencePiece, Argos `translate-en_ru_1_9`, CPU int8, `inter_threads=1`, `intra_threads=1`.
- Локальная модель загружается лениво один раз в процессе. `max_batch_size=1` ограничивает рабочую память при переводе сегментов.
- Production: `TRANSLATION_BATCH_SIZE=3`, `TRANSLATION_CONCURRENCY=1`, `TRANSLATION_CONTENT_CHARS=3000`. Это снижает очередь и объём одновременно обрабатываемых текстов.
- Routine deploy не запускает тяжёлый self-test, если модель уже установлена. Полный self-test остаётся только при первой установке или отсутствии модели. Это устраняет одновременную загрузку модели работающим сайтом и вторым Python-процессом.
- Полный список собранных статей освобождается сразу после сохранения в SQLite и до загрузки локальной модели перевода. Постоянная RSS уже загруженной модели ожидаема и сама по себе не является утечкой.
- История rate-limit и входов ограничена TTL 600 секунд и максимум 1024 ключами на каждое хранилище; устаревшие записи удаляются при обращениях. Это устраняет неограниченный рост по уникальным IP.
- `/api/status.process` возвращает текущую и пиковую RSS WardMD (`rss_mb`, `peak_rss_mb`) и число фоновых задач. Deploy дополнительно выводит read-only `WARDMD_MEMORY_BEFORE/AFTER`: `free -m`, RSS процессов без аргументов командной строки и `MemoryCurrent/MemoryPeak/NRestarts` WardMD. Утечку можно считать устранённой только после сравнения RSS между несколькими циклами, а не по одному замеру.
- Дайджест: Kimi при доступности API, бесплатный резерв — из заголовков и анонсов. Отдельный международный блок обязателен.
- После сбора с новыми материалами автоматически обновляется дайджест и отправляются персональные дайджесты каждого Telegram-чата с включённой авторассылкой. Fingerprint списка ID предотвращает повторную отправку того же набора.
- После Start бот предлагает inline-настройки периода `day/week/month/all`, нескольких тем, географии `all/russia/international`, типа `all/industry/ux` и авторассылки.
- После дайджеста бот выдаёт ссылки по номерам, включая множественные запросы вида «ссылки 1 3 5».
- Длинный отчёт делится на сообщения до 3900 символов. Для первой привязки чата пользователь нажимает Start в `@WrdMD_bot`.

## Секреты и настройки

Production secrets находятся только в `/opt/wardmd/.env` (`root:wardmd`, `0640`) или GitHub repository secrets. Пароли, tokens, API keys, proxy credentials и connection strings не хранить в Git или `CONTEXT.md`. Telegram token не повторять в ответах и не коммитить.

- `PUBLIC_ACCESS=1`: сайт и API открыты без логина. Для закрытого режима установить `PUBLIC_ACCESS=0`.
- `APP_PASSWORD`, `SESSION_SECRET`: только закрытый режим. Cookie HttpOnly, SameSite=Lax, Secure на production, срок 30 дней. Публичные POST-действия ограничены по частоте.
- `PARSER_PROXY_URLS`: необязательные HTTP/SOCKS5-прокси через запятую; `PARSER_DPI_PROXY_URL`: дополнительный DPI-канал.
- `TELEGRAM_RSS_BRIDGE_URL`: публичный RSS-Bridge для Telegram-fallback, секрет не требуется.
- `MOONSHOT_API_KEY`: необязательный ключ Kimi для основного дайджеста; бесплатные перевод и дайджест работают без него.
- `TELEGRAM_BOT_TOKEN`: токен `@WrdMD_bot`; `TELEGRAM_CHAT_ID` необязателен, чаты сохраняются после Start.

GitHub Actions использует `VPS_PASSWORD`, `TELEGRAM_BOT_TOKEN`, `MOONSHOT_API_KEY`, необязательный `WARDMD_APP_PASSWORD`, `WARDMD_PARSER_PROXY_URLS` и `WARDMD_DPI_PROXY_URL`. Пустые необязательные secrets не перезаписывают существующий production `.env`.

## Обновление

1. Выполнить `python3 -m unittest discover -s tests`, `python3 -m compileall -q app deploy tests`, `bash -n deploy/production-deploy.sh deploy/github-actions-deploy.sh`, `node --check static/app.js` и `git diff --check`.
2. Push в `main` запускает только `Deploy WardMD production`. Workflow также поддерживает ручной `workflow_dispatch` с выбором ветки.
3. Workflow копирует код в `/opt/wardmd/.deploy-incoming` и запускает `deploy/production-deploy.sh`.
4. До выкладки создаётся резервная копия кода и SQLite WardMD. Перезапускается только `wardmd.service`; при неудачной проверке healthz предыдущий выпуск WardMD восстанавливается автоматически.
5. После выкладки проверить healthz, HTTPS, `/api/status`, число публикаций каждого Telegram-источника и неизменность `ActiveEnterTimestamp` мониторинга. Не запускать проверки оборудования vanguardMD.

## Текущий статус на 2026-12-18

- Production успешно обновлён через GitHub Actions run #30 из ветки `fix/telegram-rss-and-memory`, итоговый commit `943f1a21d7596f4f238f822685beb6668f01d670`. Deploy занял 36 секунд и завершился успешно.
- Catch-up `update id=8` завершился со статусом `success`: собрано 895, добавлен 71 материал, переведено 3, сформирован дайджест из 12 материалов. Старт `2026-12-17T15:50:31Z`, завершение `2026-12-17T15:54:46Z`.
- Production после сбора: 912 материалов, 844 российских и 68 международных; `running=false`, `translation_local_ready=true`, `digest_error` пустой. Одна иностранная публикация осталась `pending` после безопасного пакета из трёх и будет обработана следующим автоматическим циклом; ошибок перевода нет.
- Все семь Telegram-источников дали публикации: ПИК — 7, ГК ФСК — 7, Первый ДСК — 8, STONE — 4, А101 — 6, Брусника — 10, ДОМ.РФ Тех — 12.
- Диагностика production подтвердила причину прежних нулевых counts: direct `t.me` завершался `ConnectTimeout`. Все семь каналов успешно получены через `rss-bridge`, для каждого `status=ok`, HTTP 200 и валидные записи.
- Для выпуска пройдены 59 автотестов, compileall, shell syntax, JavaScript syntax и `git diff --check`. Сайт и API остаются доступными после сбора, повторного тяжёлого self-test модели не было.
- `proxy_channels=0`, `telegram.configured=true`, `telegram.chat_ready=false`. Для персональных дайджестов пользователю нужно повторно нажать Start в `@WrdMD_bot`.
- В ветке `fix/telegram-rss-and-memory` подготовлен следующий release candidate, ещё не развёрнутый на production: диагностика Bot API, ограничение памяти служебных хранилищ, метрики RSS, read-only замеры памяти сервера до/после deploy и пять официальных PropTech-сайтов в опросе. Для него пройдены 62 автотеста, compileall, shell syntax, JavaScript syntax и `git diff --check`.
- Причина неработающего Start на production будет определена по `telegram.poll_error` после deploy. Успешный unit-test `/start` подтверждает регистрацию чата и отправку inline-настроек, но не заменяет проверку сетевого long polling. Webhook сам по себе не решит проблему исходящих `sendMessage/editMessageText`, если Bot API недоступен с VPS.
- Сразу после deploy проверить `telegram.poll_error`, `telegram.last_poll_success_at`, `telegram.chat_ready`, `process.rss_mb`, `process.peak_rss_mb`, `process.background_tasks` и deploy-логи `WARDMD_MEMORY_BEFORE/AFTER`. Затем повторно нажать Start и сравнить RSS между циклами; заранее утечку памяти устранённой не считать.
