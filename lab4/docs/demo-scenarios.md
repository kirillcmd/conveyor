# Проверенные сценарии

## Успешная обработка

1. Клиент отправляет `POST /api/v1/parcels` через Gateway с `Idempotency-Key`.
2. `parcel-service` регистрирует посылку и синхронно вызывает `vision-service`.
3. Первая попытка сканирования возвращает `found: false`; `parcel-service` синхронно проверяет манипулятор и публикует `flip.requested`.
4. `flip-service` забирает команду из брокера, сохраняет операцию и публикует `flip.completed`.
5. После повторного сканирования код `PKG-482913` найден. `parcel-service` синхронно резервирует ячейку в `sorting-service`.
6. `parcel-service` публикует `sort.requested`; `sorting-service` выполняет сброс и публикует `sort.completed`. Статус посылки становится `SORTED`.

Проверка:

```bash
curl -H "Authorization: Bearer demo-token" \
  -H "Idempotency-Key: 7b1f3c52-2d0a-4f7e-9a53-0c8d6a1e2f10" \
  -H "Content-Type: application/json" \
  -d "{\"weightKg\":2.4,\"sizeCm\":{\"length\":40,\"width\":30,\"height\":20}}" \
  http://localhost:8080/api/v1/parcels
```

Ответ содержит `status: SORTED`, `flips: 1`, `qrCode` и `binCode`. Повтор запроса с тем же ключом возвращает ту же посылку.

## Сбой сброса с компенсацией

Отправить тот же запрос с дополнительным демонстрационным заголовком `X-Demo-Fail-Sort: true`. `sorting-service` имитирует сбой после получения резерва и публикует `sort.failed`. Оркестратор вызывает `DELETE /internal/v1/reservations/{reservationId}`, освобождает ячейку и переводит посылку в `MANUAL`.

В тесте `test_failed_sort_compensates_reservation_and_marks_parcel_manual` проверяется, что при `sort.failed` оркестратор вызывает компенсацию и фиксирует статус `MANUAL`.

## Компоненты и границы моков

Все четыре бизнес-сервиса запущены как отдельные реальные процессы и имеют отдельные SQLite-файлы. Gateway — реальная точка входа; сервисные REST-вызовы выполняются по внутренней сети Compose. Брокер сообщений реализован как in-memory mock: он принимает конверты событий, дедуплицирует `eventId` и выдаёт команды соответствующему сервису-исполнителю. WMS замокан встроенной таблицей маршрутизации в `sorting-service`; камера, манипулятор и физический сброс имитируются кодом сервисов.
