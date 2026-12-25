# Схема базы данных

## Таблицы

| Таблица | Назначение | Ключевые поля |
|---|---|---|
| `users` | Пользователи и администраторы | `id` PK, `username` UNIQUE, `password_hash`, `email`, `role` (`user`/`admin`), `is_blocked`, `created_at` |
| `devices` | Справочник приборов | `id` PK, `owner_id` → `users.id`, `kind` (`water`/`electricity`), `serial`, `location`, `digits` (1–12), `dials` (1–12), `created_at` |
| `readings` | История показаний | `id` PK, `device_id` → `devices.id`, `user_id` → `users.id`, `reading_at`, `value`, `original_value`, `manually_edited`, `image_path`, `note`, `created_at` |
| `anomalies` | Обнаруженные аномалии (одна строка на показание) | `id` PK, `reading_id` UNIQUE → `readings.id`, `kind`, `severity` (`info`/`warning`/`danger`), `message`, `created_at` |
| `notifications` | Уведомления в интерфейсе | `id` PK, `reading_id` → `readings.id`, `title`, `message`, `is_read`, `created_at` |
| `settings` | Настройки администратора | `key` PK, `value` — пороги аномалий и параметры SMTP |
| `login_attempts` | Защита от перебора паролей | `identifier` PK (логин + IP), `attempts`, `locked_until` |

Значения `settings` по умолчанию: `growth_percent = 30`, `min_interval_hours = 1`, `max_interval_days = 120`, `smtp_port = 587`, `smtp_security = starttls`; остальные ключи SMTP (`smtp_host`, `smtp_user`, `smtp_password`, `smtp_from`, `alert_recipients`) пустые. Таблица `login_attempts` не имеет внешних ключей — ключ формируется из логина и IP-адреса и очищается после успешного входа или истечения блокировки (20 неудачных попыток, блокировка 30 минут).

## ER-диаграмма

<!-- diagram: 06_er | Рисунок 5. ER-диаграмма базы данных -->
```mermaid
erDiagram
    USERS ||--o{ DEVICES : owns
    USERS ||--o{ READINGS : enters
    DEVICES ||--o{ READINGS : has
    READINGS ||--o| ANOMALIES : may_have
    READINGS ||--o{ NOTIFICATIONS : produces
    USERS {
        INTEGER id PK
        TEXT username UK
        TEXT password_hash
        TEXT email
        TEXT role
        INTEGER is_blocked
    }
    DEVICES {
        INTEGER id PK
        INTEGER owner_id FK
        TEXT kind
        TEXT serial
        TEXT location
        INTEGER digits
        INTEGER dials
    }
    READINGS {
        INTEGER id PK
        INTEGER device_id FK
        INTEGER user_id FK
        TEXT reading_at
        REAL value
        REAL original_value
        INTEGER manually_edited
        TEXT image_path
        TEXT note
    }
    ANOMALIES {
        INTEGER id PK
        INTEGER reading_id FK
        TEXT kind
        TEXT severity
        TEXT message
    }
    NOTIFICATIONS {
        INTEGER id PK
        INTEGER reading_id FK
        TEXT title
        TEXT message
        INTEGER is_read
    }
    SETTINGS {
        TEXT key PK
        TEXT value
    }
    LOGIN_ATTEMPTS {
        TEXT identifier PK
        INTEGER attempts
        TEXT locked_until
    }
```

## Индексы

- `idx_devices_owner` — выборка приборов пользователя;
- `idx_readings_device_date` — история и график в порядке даты;
- `idx_readings_device_created` — резервный порядок по моменту создания;
- `UNIQUE` на `users.username` (без учёта регистра через `COLLATE NOCASE`), `anomalies.reading_id` и первичные ключи остальных таблиц.

## Каскадирование и ограничения

- Удаление пользователя удаляет его приборы и его показания (`ON DELETE CASCADE` на `users` → `devices` и `users` → `readings`);
- удаление прибора удаляет его показания, аномалии и уведомления;
- `value ≥ 0`, `digits` и `dials` от 1 до 12, `kind` и `role`/`severity` ограничены `CHECK`;
- `anomalies.reading_id` имеет `UNIQUE`: на одно показание хранится не более одной объединённой записи об аномалиях;
- `settings` заполняется через `INSERT OR IGNORE`, поэтому существующие значения при старте не перезаписываются.

## Как пересчитываются аномалии и уведомления

Вопреки первоначальной версии документации, аномалии **не добавляются** через `INSERT OR IGNORE` к старым записям. Функция `recompute_device_anomalies()` в `app/anomalies.py` работает так:

1. читает историю прибора в порядке `reading_at, id` и запоминает старые пары `(kind, message)` по каждому показанию;
2. для каждого показания удаляет старую строку `anomalies` и уведомление с заголовком «Обнаружена аномалия»;
3. если `detect_anomalies()` нашёл аномалии, объединяет их в одну строку (`kind` или `combined`, максимальная `severity`, сообщения через `;`) и вставляет новую строку `anomalies`, а также уведомление `notifications` с тем же текстом;
4. считает событие новым, если для показания раньше не было аномалии или изменились `kind`/`message`; при `notify=True` такие события передаются в почтовый модуль.

При изменении порогов и при сохранении/правке показаний пересчёт идёт по всей истории прибора; при смене порогов `notify` не включается, поэтому письма не рассылаются. Пользовательские уведомления (если появятся в будущем с другим заголовком) этим механизмом не затрагиваются, так как удаление ограничено заголовком «Обнаружена аномалия».

## Резервное копирование

Для резервной копии достаточно сохранить `data/meter.db` (при остановленном сервисе — вместе с `-wal`/`-shm`, при работающем — через `sqlite3 ... ".backup"`), каталог `data/uploads/`, а также `/etc/meter-digitization.env` и `/etc/meter-digitization-tls/` при HTTPS.
