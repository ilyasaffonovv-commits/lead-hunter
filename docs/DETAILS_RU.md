Короткая инструкция в [README](../README.md). Здесь подробности.

# WEBSITE LEAD HUNTER

Автономный агент поиска клиентов на разработку/редизайн сайтов. Старт: Алматы.

```
FIND (2GIS API) → ANALYZE (сайт есть/слаб?) → QUALIFY → DEDUPE → CRM
   → GENERATE SHORT MESSAGE → SEND QUEUE (guards + limits) → SEND → SAVE STATE → DASHBOARD
```

Один прогон = `python run.py cycle`. По расписанию (Task Scheduler) — автономно.

**Ограничение бесплатного 2GIS API:** отдаёт название/адрес/рейтинг/рубрику/юр.лицо, но НЕ
сайт и НЕ контакты. Поэтому автономно достигается статус `RESEARCHED` (кандидат); шаг
«узнать сайт + WhatsApp/email» требует платного тарифа 2GIS API (`contact_groups`) —
см. `SETUP.md`.

## Каналы первого контакта

| Канал | Статус | Причина |
|---|---|---|
| **WhatsApp Desktop — ассистированно** | рабочий | система открывает чат с предзаполненным текстом (офиц. click-to-chat), **ты жмёшь Send** |
| **Email** (B2B, официально) | рабочий (нужен SMTP) | легально на опубликованный бизнес-адрес; подпись, физ.адрес, отписка, лимиты |
| WhatsApp — **автоотправка** через твой номер | **НЕДОПУСТИМО** | только через ToS-нарушающую UI-автоматизацию/бота → бан номера. Не делаем. |
| WhatsApp Cloud API — холодное 1-е сообщение | **ЗАБЛОКИРОВАН** | политика Meta: нужен opt-in |
| WhatsApp Cloud API — ответ ≤24ч | рабочий | `messaging/whatsapp_cloud.py`, только для ответивших |

Полный аудит вариантов работы с WhatsApp → **`docs/WHATSAPP_AUDIT.md`**. Настройка → **`SETUP.md`**.

## Цикл работы с WhatsApp (ассистированный)

```
python run.py outreach          # по одному: показывает лид -> открывает чат (текст набран)
                                # -> ты жмёшь Send в WhatsApp -> Enter в терминале -> CONTACTED
                                #    -> сразу следующий лид   (стоп по дневному лимиту / Ctrl+C)
                                # задержку после отправки: config.yaml -> limits.pause_seconds (default 0)

# ... клиент отвечает ...
# WhatsApp -> чат -> Экспорт чата -> Без медиа -> .txt в папку inbox/
python run.py inbox             # матчит с лидом, классифицирует ответ, пишет переписку, обновляет CRM
# либо быстро, без экспорта:
python run.py reply "Компания" "текст ответа клиента"
```

Минимальный ручной шаг: **нажать Send в WhatsApp** (+ экспорт входящих). Всё остальное — система.

## Код

```
autobot/
  config.py        загрузка config.yaml + .env, отчёт о готовности
  crm.py           leads.csv + history.jsonl, state machine, дедуп
  finder.py        2GIS Places API (catalog.api.2gis.com/3.0/items)
  qualify.py       проверка сайта (http) + решение "нужен ли сайт"
  message_gen.py   генератор короткого 1-го сообщения + линтер запрещённых фраз
  messaging/       каналы: dry_run (по умолч.) · email_smtp · whatsapp_cloud
  sendqueue.py     очередь отправки + предохранители + rate limit
  worker.py        оркестратор одного cycle
  dashboard.py     пересборка reports/dashboard.md
  migrate.py       апгрейд старого leads.csv
run.py             CLI: status | find | send | cycle | dashboard | reply | migrate
config.yaml        режим, гео, запросы, лимиты, креды каналов (секреты — в .env)
```

## CRM (`leads/leads.csv`)
Состояния: `NEW → RESEARCHED → QUALIFIED → READY_TO_CONTACT → CONTACTED → REPLIED →
INTERESTED / NOT_INTERESTED / WON`, плюс `DO_NOT_CONTACT`, `REJECTED`, `CLOSED_NO_RESPONSE`.
Дедуп-ключи: имя компании · номер WhatsApp · e-mail · домен сайта · Instagram · id фирмы 2GIS.

## Первое сообщение
Одно предложение, только вопрос «нужен ли сайт». Линтер блокирует: отзывы/филиалы/проблемы клиента,
критику их сайта, «делаю современные сайты», перечисление функций, продажу, обещания, «бесплатно».
Follow-up отключён (`follow_up.enabled: false`).

## Когда клиент ответил
Владелец вставляет переписку → `python run.py reply "<Компания>" "<текст>"` классифицирует и логирует,
затем ассистент поднимает research по лиду и готовит ОДИН короткий ответ (`config/settings.md`).

## Предохранители
- `mode: dry_run` + `i_authorize_live_sending: false` по умолчанию → только SIMULATED.
- `MAX_NEW_CONTACTS_PER_DAY = 10`, дедуп, `do_not_contact`, защита от повторной отправки.
- Assisted outreach: задержки нет (default `pause_seconds: 0`), темп задаёт человек.
- Никакого Selenium/WhatsApp Web/эмуляции/обхода антиспама.
