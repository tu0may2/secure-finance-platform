# Secure Finance Data Platform

Локальная финансовая платформа с FastAPI, PostgreSQL, импортом операций, audit trail и встроенным создателем спецификаций.

## Автоматическая проверка

Каждый push в main запускает GitHub Actions:

- проверка Docker Compose;
- сборка API;
- запуск PostgreSQL и API;
- smoke-тесты;
- Trivy security scan.

## Локальный запуск

```bash
docker compose up --build
```

- Платформа: http://localhost:8000
- API: http://localhost:8000/docs
- Создатель спецификаций: http://localhost:8000/specifications
