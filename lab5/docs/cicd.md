# CI/CD для Conveyor

## Конфигурация

Workflow находится в [`../.github/workflows/lab5.yml`](../.github/workflows/lab5.yml). Матрица содержит независимые образы `gateway`, `parcel_service`, `vision_service`, `flip_service` и `sorting_service`. Все они собираются из контекста `lab4` общим Dockerfile, выбранный модуль приложения передаётся через `APP_MODULE`.

## Этапы

1. `actions/checkout` получает исходный код.
2. `actions/setup-python` выбирает Python 3.12 и кэширует pip-зависимости по `lab4/requirements.txt`.
3. `python -m unittest discover -s tests -v` выполняет набор тестов микросервисов.
4. Docker Buildx собирает отдельный образ по каждому элементу матрицы.
5. Только при push в `main` `docker/login-action` входит в GHCR посредством `${{ secrets.GITHUB_TOKEN }}`, затем `docker/build-push-action` публикует образ. Тег коммита оставляет сборку воспроизводимой, `latest` указывает на последний успешный main build.

На Pull Request выполняются тесты и Docker-сборка без входа в registry и без публикации. Для job задано минимальное разрешение `packages: write`; токен не сохраняется в файлах проекта. Дополнительные Actions не используют внешние пользовательские секреты.

## Запуск и проверка

Обычный push в `main` и Pull Request запускают workflow автоматически; `workflow_dispatch` позволяет запустить его из вкладки **Actions** вручную. Результаты всех матричных сборок видны как отдельные jobs в одном запуске.

Локальная проверка:

```bash
cd lab4
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
docker build --build-arg APP_MODULE=services.gateway -t conveyor-gateway:local .
```

Пример неисправного прогона: тест падает на шаге `Run service tests`; job отмечается как failed, Docker build/publish для этого элемента матрицы не выполняется. Для документированной демонстрации компенсации резерва используйте тест `test_failed_sort_compensates_reservation_and_marks_parcel_manual` из ЛР4.

Скриншоты реальных GitHub Actions запусков добавляются после первого push workflow в GitHub; в локальном checkout удалённые логи недоступны, поэтому они не подменены демонстрационными изображениями.
