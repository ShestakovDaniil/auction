# Диагностика и восстановление staging

Инструкция относится к staging на VM auction-app (172.16.10.10).
Команды диагностики выполняются на VM от пользователя deploy.

## Проверить состояние

1. Перейти в /opt/auction-staging.
2. Выполнить: docker compose --env-file .env.container ps -a
   Ожидается: app и db здоровы, migrate завершён с кодом 0.
3. Выполнить: curl -i --max-time 5 http://172.16.10.10:8011/health
   Норма: HTTP 200 и {"status":"ok"}. Ошибка БД: HTTP 503.
4. Выполнить: curl -fsS http://172.16.10.10:8011/version
   Ответ показывает образ текущего релиза.
5. Выполнить: docker compose --env-file .env.container logs --since=10m --tail=100 app db
   Сопоставить время ошибки и request_id в структурированном журнале.

## Найти причину

Панель: http://172.16.10.10:3000/d/auction-staging/auction-staging
Правила Prometheus: http://127.0.0.1:9090/alerts (открывать на VM).
up=0 означает, что Prometheus не смог получить метрики приложения.
auction_app_ready=0 означает ошибку последней проверки приложения и БД.
Сравнить время события с графиками ошибок, p95, памяти и диска.

Для диагностики ресурсов: df -h / /var/lib/docker; docker system df
Для диагностики контейнера:
docker inspect auction-staging-app-1 --format 'health={{.State.Health.Status}} restarts={{.RestartCount}} oom={{.State.OOMKilled}}'
Для проверки конфигурации:
docker compose --env-file .env.container config --quiet
Для проверки порта: ss -lntp | grep ':8011'

## Восстановить по причине

- Остановлена staging-БД: в /opt/auction-staging выполнить
  docker compose --env-file .env.container up -d --wait --no-deps db
  Затем повторить проверку /health.
- Неверная конфигурация или права: исправить установленную причину,
  повторить docker compose config --quiet до запуска приложения.
  Содержимое .env.container не выводить в отчёт.
- Нехватка места: определить источник через df и docker system df.
  Не удалять тома БД или резервные копии общей очисткой Docker.
- Перезапуск или OOM: изучить журналы, RestartCount, OOMKilled и график
  памяти; устранить причину, а не только увеличить лимит.
- Ошибка новой версии: сверить /version и .previous-image. При
  совместимых миграциях выполнить из /opt/auction-staging:
  previous=$(cat .previous-image)
  ./deploy_tag.sh "${previous##*:}"
  Скрипт проверяет образ, здоровье и smoke-тест. Откат образа не
  откатывает изменения схемы и данные БД.
- Секрет в журнале: ограничить доступ к журналу, сменить секрет,
  выяснить источник утечки и добавить проверку против повторения.

## Подтвердить восстановление

Повторить ps -a, /health и /version. Выполнить:
docker compose --env-file .env.container exec -T app python -m scripts.release_smoke </dev/null

Ожидается Smoke OK. Записать время, причину, действия и состояние
метрик до и после восстановления.
