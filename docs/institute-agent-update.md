# Задание агенту на ПК ИЗК СО РАН

Обнови установленный «Цифровой учёный» до актуальной ветки main репозитория
https://github.com/VeronikaLiskina/digital-scientiest и запусти приложение.
Установка сделана из распакованного переносимого бэкапа через Install.cmd.
Сохрани рабочую базу, PDF, пользователей, API-ключи и настройки ИИ.

## 1. Найди рабочую установку

Найди папку с Install.cmd, compose.yaml, .env и project. Проверь работающие
контейнеры и их compose project / working_dir через docker inspect. Работай
из этой же папки с тем же compose project. Не запускай Install.cmd повторно,
не восстанавливай старый SQL-дамп и не используй down -v или удаление томов.

Сохрани локальную резервную копию compose.yaml, .env и private_config.
До изменения схемы сделай свежий pg_dump действующей базы в отдельный файл
и проверь успешное завершение. Уточни имя сервиса, БД и пользователя из текущей
конфигурации; не печатай секреты в чат или логи. Зафиксируй количество публикаций,
пользователей и фрагментов, пути PDF и реальные подключённые тома.

## 2. Получи код отдельно от данных

Из папки установленного комплекта:

```powershell
git clone https://github.com/VeronikaLiskina/digital-scientiest.git github-source
```

Если github-source уже является клоном этого репозитория, проверь локальные
изменения и выполни `git -C github-source pull --ff-only origin main`.
Не затирай чужие изменения. Запиши итоговый `git -C github-source rev-parse HEAD`.

## 3. Сохрани настройки и обнови образы

В существующем .env рядом с compose.yaml установи следующие значения,
не меняя остальные строки, пароли и ключи:

```dotenv
AUTH_LOCAL_LOGIN_ENABLED=true
AUTH_LOCAL_LOGIN_USERNAME=
RERANKER_CPU_THREADS=4
LLM_LOCAL_FALLBACK_ENABLED=false
```

Не запускай локальную генеративную модель Ollama: она перегружает ПК.
Существующий настроенный Cloud.ru/GigaChat должен сохраниться.
EXTERNAL_AI_ALLOWED больше не используется как запрет ИИ.

Проверь image/build/volumes текущего compose.yaml: переносимый комплект обычно
использует теги ниже. Если там другие теги, собери именно их или аккуратно
обнови только ссылки на образы. Сохрани монтирование uploads/private_config
и имена томов. Если старый код смонтирован поверх /app/app или /app/scripts,
убери или обнови только эти монтирования исходников, чтобы они не перекрывали
новую сборку. Не используй docker-compose.yml из github-source для запуска.

```powershell
docker build -t digital-scientiest-backend:latest ./github-source/backend
docker build -t digital-scientiest-frontend:latest ./github-source/frontend
docker compose -f compose.yaml up -d
docker compose -f compose.yaml exec -T backend alembic upgrade head
docker compose -f compose.yaml exec -T backend python -m app.scripts.ensure_institute_admin
docker compose -f compose.yaml exec -T backend python -m app.scripts.migrate_project_ai
```

Выполняй последовательно; при ошибке не переходи дальше. Если compose содержит
build из старой папки project, замени только соответствующие build-контексты
на github-source, сохранив остальную конфигурацию, и пересобери нужные сервисы.
Celery-worker должен использовать тот же новый backend-код.

## 4. Проверь результат

```powershell
docker compose -f compose.yaml ps
docker compose -f compose.yaml logs --tail 100 backend
docker compose -f compose.yaml exec -T backend python -m scripts.check_assistant_readiness --check-api
```

Открой http://localhost:5173. Проверь вход без пароля и учётку
«Администратор ИЗК СО РАН», открытие каталога и PDF. Сравни количество
публикаций/пользователей/фрагментов до и после. Ключи повторно не вводи,
если сохранённое подключение работает.

Задай «Выдай мне публикации о вулканизме»: ожидается список из каталога,
а не отказ о недостатке данных. Затем «Расскажи о вулканизме»: ожидается
содержательный ответ со ссылками; сверь каждое утверждение с указанной
цитатой, особенно возраст, объект, причинность и научные оговорки.
Холодное ранжирование на CPU может занимать около двух минут; это не ошибка
API и не доказательство отсутствия статей. Не запускай массовый прогон.

Отчёт пользователю: установленный коммит, адрес приложения, сохранность данных,
результат двух вопросов и оставшиеся ошибки. Не обещай отсутствие галлюцинаций
по одному успешному ответу. Если обновление не удалось, восстанови прежние
образы/compose; рабочие данные и конфигурацию не заменяй старым бэкапом.
