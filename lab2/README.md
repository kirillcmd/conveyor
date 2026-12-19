# Лабораторная работа №2. Связанные контейнеры на Docker Compose

**Цель:** создать систему взаимосвязанных контейнеров с помощью Docker Compose.

## Что изменилось по сравнению с №1
Посылки сохраняются в PostgreSQL (таблица `parcels`), доступ к сайту идёт через Nginx.

```
браузер ──8082──> proxy (nginx) ──сеть front──> backend (Flask) ──сеть internal──> db (PostgreSQL)
```

| Контейнер | Образ | Порт наружу | Сети |
|---|---|---|---|
| proxy | nginx:1.27-alpine | 8082 | front |
| backend | свой (./backend) | нет | front, internal |
| db | postgres:16-alpine | нет | internal |

Сеть `internal` помечена `internal: true`: из неё нет выхода во внешнюю сеть.
В ней только backend и база данных.

## Запуск
```bash
cp .env.example .env        # в Windows: copy .env.example .env
docker compose up --build --pull always -d
```
Открыть http://localhost:8082.

## Проверка изоляции (показать на защите)
```bash
docker compose ps                       # порт опубликован только у proxy
curl http://localhost:5000              # ошибка: backend снаружи недоступен
docker compose exec db psql -U conveyor -d conveyor -c "SELECT * FROM parcels ORDER BY id DESC LIMIT 5;"
docker compose exec proxy ping -c1 db   # ошибка: proxy не видит базу
```

## Остановка
```bash
docker compose down       # данные сохраняются в томе pgdata
docker compose down -v    # удалить и данные
```
