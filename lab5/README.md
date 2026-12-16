# Лабораторная работа №5. Реализация CI/CD для микросервисной системы

[![Lab4 services CI/CD](https://github.com/kirillcmd/conveyor/actions/workflows/lab5.yml/badge.svg?branch=main)](https://github.com/kirillcmd/conveyor/actions/workflows/lab5.yml)

**Цель:** автоматически проверять, собирать и публиковать контейнерные образы сервисов из лабораторной №4.

## Выбранная платформа

GitHub Actions встроен в GitHub-репозиторий проекта, запускает проверки на Pull Request и push в `main`, а GitHub Container Registry (GHCR) позволяет публиковать образы с использованием `GITHUB_TOKEN` без хранения пароля в репозитории.

## Пайплайн

Workflow: [`.github/workflows/lab5.yml`](../.github/workflows/lab5.yml); [запуски GitHub Actions](https://github.com/kirillcmd/conveyor/actions/workflows/lab5.yml). Проверки запускаются для пяти отдельных образов: Gateway, parcel, vision, flip и sorting.

| Этап | Что выполняется |
|---|---|
| Проверка | Установка Python 3.12 и зависимостей, запуск unit/integration-тестов ЛР4 |
| Сборка | Сборка Docker-образа выбранного сервиса из `lab4/Dockerfile` |
| Публикация | На push в `main` образ отправляется в GHCR с тегами `sha-<commit>` и `latest` |

На Pull Request тесты и сборки выполняются, но публикация не запускается. Секреты не добавляются в код: `GITHUB_TOKEN` выдаётся GitHub Actions и используется только job с разрешением `packages: write`.

## Проверка

- Откройте вкладку **Actions** репозитория и выберите workflow **Lab4 services CI/CD**.
- Pipeline автоматически стартует на Pull Request в `main`, push в `main`, push тега `v*` или вручную через **Run workflow**.
- Локально выполните тесты и сборку сервиса:

```bash
cd lab4
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
docker build --build-arg APP_MODULE=services.parcel_service -t conveyor-parcel:local .
```

Для проверки обработки ошибки теста намеренно внесите временное нарушение проверяемого поведения и откройте Pull Request: тестовый job завершится с ошибкой, а публикация образа не будет выполнена. Не отправляйте намеренно сломанный код в основную ветку.

Подготовка образов при push в `main` не выполняет деплой в работающую среду; CD в этой работе ограничен публикацией артефактов в GHCR.
