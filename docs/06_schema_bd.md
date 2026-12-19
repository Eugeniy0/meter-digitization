# Схема базы данных

## Таблицы

| Таблица | Назначение | Ключевые поля |
|---|---|---|
| `users` | Пользователи и администраторы | `id`, `username` (UNIQUE), `password_hash`, `role`, `is_blocked` |
| `devices` | Справочник приборов | `id`, `owner_id` → users, `kind`, `serial`, `location`, `digits`, `dials` |
| `readings` | История показаний | `id`, `device_id` → devices, `user_id`, `reading_at`, `value`, `original_value`, `manually_edited`, `image_path`, `note` |
| `anomalies` | Обнаруженные аномалии | `id`, `reading_id` UNIQUE → readings, `kind`, `severity`, `message` |
| `settings` | Пороги администратора | `key`, `value` |
| `notifications` | Уведомления в интерфейсе | `id`, `reading_id`, `title`, `message`, `is_read` |

## Связи

```mermaid
erDiagram
    USERS ||--o{ DEVICES : owns
    USERS ||--o{ READINGS : enters
    DEVICES ||--o{ READINGS : has
    READINGS ||--o| ANOMALIES : may_have
    READINGS ||--o{ NOTIFICATIONS : produces
```

## Индексы

- `idx_devices_owner` — выборка приборов пользователя;
- `idx_readings_device_date` — история и график по дате;
- `idx_readings_device_created` — резервный порядок вставки.

## Каскадирование

- Удаление пользователя удаляет его приборы (`ON DELETE CASCADE`);
- удаление прибора удаляет историю, аномалии и уведомления;
- `anomalies.reading_id` имеет `UNIQUE`, поэтому повторная вставка той же аномалии не дублируется (`INSERT OR IGNORE`).
