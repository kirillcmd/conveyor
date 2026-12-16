# Лабораторная работа №4. Реализация микросервисов

**Цель:** реализовать спроектированную в лабораторной №3 систему конвейера посылок и показать синхронные и асинхронные взаимодействия сервисов.

## Реализованные сервисы

| Сервис | Ответственность | Хранилище / интерфейс |
|---|---|---|
| `parcel-service` | регистрация, статусы и оркестрация саги | отдельный SQLite; `/api/v1/parcels` |
| `vision-service` | имитация сканирования QR | отдельный SQLite; `/internal/v1/scans`, `/api/v1/scans` |
| `flip-service` | обработка команды манипулятора | отдельный SQLite; `/api/v1/manipulator`, `/api/v1/flips` |
| `sorting-service` | ячейки, резервирование и компенсация | отдельный SQLite; `/internal/v1/reservations`, `/api/v1/bins` |
| `broker` | in-memory mock очереди команд и событий | память процесса; `flip.*`, `sort.*` |
| `gateway` | единственная публичная точка входа | HTTP `localhost:8080` |

Реализованы синхронные REST-вызовы: Gateway → сервис; parcel → vision (сканирование); parcel → flip (проверка готовности); parcel → sorting (резервирование и отмена резерва). Асинхронные команды `flip.requested` и `sort.requested` забирают соответствующие сервисы-исполнители из mock-брокера; ответы публикуются как `flip.completed`/`flip.failed` и `sort.completed`/`sort.failed`.

Для сервиса используются Python 3.12 и Flask: небольшой стек упрощает отдельный запуск, REST-контракты и тестирование. SQLite используется как независимое локальное хранилище каждого сервиса. Ошибки REST возвращаются в формате Problem Details; создание посылки и резерва идемпотентно.

## Запуск

Из каталога `lab4`:

```bash
docker compose up --build
```

Клиент обращается только к Gateway. Для учебного запуска используется токен `demo-token`:

```bash
curl -H "Authorization: Bearer demo-token" http://localhost:8080/api/v1/parcels
```

Создание посылки и сценарии со сбоем описаны в [docs/demo-scenarios.md](docs/demo-scenarios.md). Для демонстрации отказа сброса добавьте заголовок `X-Demo-Fail-Sort: true`; сага отменит резерв и оставит посылку в статусе `MANUAL`.

## Проверки

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Тесты проверяют идемпотентность, единый формат ошибок, обработку команды манипулятора, доставку команд брокером и компенсацию резерва. Postman-запросы находятся в [postman/conveyor-lab4.postman_collection.json](postman/conveyor-lab4.postman_collection.json).

Остановка без удаления данных: `docker compose down`. Для полного сброса локальных БД: `docker compose down -v`.
