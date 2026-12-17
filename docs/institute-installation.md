# Установка на ПК ИЗК СО РАН

## Новая установка на ноутбук из ZIP исходников

Это вариант для нового локального приложения на Windows. ZIP с названием
`digital-scientiest-<коммит>-source.zip` содержит исходники указанного коммита.
В нём нет рабочей базы, PDF, личного `.env`, API-ключей и настроек ИИ.
Каталог после установки будет пустым; публикации нужно загрузить через интерфейс.
Для переноса существующего каталога нужна отдельная резервная копия базы и PDF.
На ноутбуке с уже установленным приложением используйте раздел обновления ниже,
сохраняя прежние данные и `.env`.

1. Установите [Docker Desktop для Windows](https://docs.docker.com/desktop/setup/install/windows-install/)
   с WSL 2, запустите его в режиме Linux containers. На первом запуске нужен интернет
   для загрузки образов и поисковых моделей. Python, Node.js и Git отдельно не нужны.
2. Распакуйте ZIP в постоянную папку, например `C:\DigitalScientist`.
   Откройте PowerShell в папке, где лежат `docker-compose.yml` и `.env.example`.
3. Выполните блок ниже один раз. Он создаст собственный пароль БД и ключ шифрования,
   не выводя их на экран. Существующий `.env` не заменяется. Включён локальный
   выбор учётной записи без пароля, как в текущем пилоте.

```powershell
if (Test-Path -LiteralPath '.env') { throw '.env уже существует: используйте инструкцию обновления.' }
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $passwordBytes = New-Object byte[] 24
    $rng.GetBytes($passwordBytes)
    $databasePassword = -join ($passwordBytes | ForEach-Object { $_.ToString('x2') })
    $keyBytes = New-Object byte[] 32
    $rng.GetBytes($keyBytes)
    $encryptionKey = [Convert]::ToBase64String($keyBytes).Replace('+','-').Replace('/','_')
} finally { $rng.Dispose() }
$config = Get-Content -Raw -Encoding UTF8 '.env.example'
$config = $config.Replace('REPLACE_WITH_RANDOM_PRIVATE_PASSWORD', $databasePassword)
$config = $config -replace '(?m)^LLM_ENCRYPTION_KEY=.*$', ('LLM_ENCRYPTION_KEY=' + $encryptionKey)
$config = $config -replace '(?m)^AUTH_LOCAL_LOGIN_ENABLED=.*$', 'AUTH_LOCAL_LOGIN_ENABLED=true'
$config += "`nRERANKER_CPU_THREADS=4`n"
[IO.File]::WriteAllText((Join-Path $PWD '.env'), $config, [Text.UTF8Encoding]::new($false))
```

4. Выполните команды по очереди. Если команда завершилась ошибкой, остановитесь;
   не переходите к следующей. Команды миграции предназначены для базы приложения.

```powershell
docker compose build
docker compose up -d --wait db redis
docker compose run --rm --no-deps backend alembic upgrade head
docker compose run --rm --no-deps backend python -m app.scripts.ensure_institute_admin
docker compose up -d
```

5. Откройте <http://localhost:5173>, выберите «Администратор ИЗК СО РАН» и войдите.
   В «Настройках ИИ» подключите свой API. Для повторения проверенной конфигурации:
   поставщик «Другой совместимый API», Base URL `https://foundation-models.api.cloud.ru/v1`,
   модель `ai-sage/GigaChat3.5-432B-A28B`. Введите свой ключ, включите подключение,
   проверьте его и сохраните. Затем загрузите PDF и дождитесь обработки.

Проверка работы: <http://localhost:8000/health>. Если приложение ещё запускается,
подождите и проверьте `docker compose ps` и `docker compose logs --tail 100 backend`.
Первый поиск может занять больше времени из-за загрузки моделей.

Для последующих запусков откройте Docker Desktop и выполните в той же папке
`docker compose up -d`. Остановка с сохранением данных: `docker compose stop`.
Не используйте `down -v`: эта команда удаляет тома с данными.

## Обновление установленного бэкапа через GitHub

Если вы распаковали переносимый комплект и запускали `Install.cmd`, рабочая установка использует `compose.yaml` рядом с `Install.cmd`. Обычный `git pull` внутри `project` не работает: эта папка содержит снимок исходников без служебной папки `.git`.

Обновляйте образы приложения, сохраняя прежний `compose.yaml`, `.env`, папку `project` и Docker-тома. Так приложение продолжит использовать установленную базу, PDF и настройки.

Запустите Docker Desktop. Откройте PowerShell в папке установленного комплекта — там должны находиться `compose.yaml`, `.env` и `project`. Получите код в отдельную папку `github-source`:

```powershell
git clone https://github.com/VeronikaLiskina/digital-scientiest.git github-source
```

Если папка `github-source` уже была создана этой командой, вместо повторного клонирования выполните:

```powershell
git -C github-source pull --ff-only origin main
```

В существующем `.env` рядом с `compose.yaml` установите следующие значения, сохранив все остальные строки, пароли и ключи:

```dotenv
AUTH_LOCAL_LOGIN_ENABLED=true
AUTH_LOCAL_LOGIN_USERNAME=
RERANKER_CPU_THREADS=4
LLM_LOCAL_FALLBACK_ENABLED=false
```

Строку `EXTERNAL_AI_ALLOWED` можно удалить: её прежнее значение больше не блокирует ИИ. Выполняйте следующие команды по порядку из папки установленного комплекта. При ошибке остановитесь и сохраните сообщение:

```powershell
docker build -t digital-scientiest-backend:latest ./github-source/backend
docker build -t digital-scientiest-frontend:latest ./github-source/frontend
docker compose -f compose.yaml up -d
docker compose -f compose.yaml exec -T backend alembic upgrade head
docker compose -f compose.yaml exec -T backend python -m app.scripts.ensure_institute_admin
docker compose -f compose.yaml exec -T backend python -m app.scripts.migrate_project_ai
```

Учётка «Администратор ИЗК СО РАН» (`izk-admin`) создаётся или обновляется без повторного ввода пароля. Последняя команда переносит прежнее рабочее подключение активного администратора в общие настройки, если общих настроек ещё нет. Обе Python-команды допускают повторный запуск. Если ИИ ещё не настраивали, подключите его один раз через интерфейс администратора.

Откройте http://localhost:5173, выйдите из текущей учётки и выберите нужную в списке входа. Для последующих обновлений повторите `git -C github-source pull --ff-only origin main`, пересборку образов и команды существующего `compose.yaml`.

Не запускайте приложение через `github-source/docker-compose.yml`: он относится к другому варианту установки. Не запускайте `Install.cmd` повторно и не восстанавливайте базу поверх рабочей для обновления.

## Обновление приложения, изначально установленного из клона GitHub

Этот вариант относится только к установке, которая уже использует `docker-compose.yml` из корня клона. В существующей папке клона выполните `git pull --ff-only origin main`, сохраните те же четыре настройки входа и CPU в существующем `.env`, затем:

```powershell
docker compose up -d --build
docker compose exec -T backend alembic upgrade head
docker compose exec -T backend python -m app.scripts.ensure_institute_admin
docker compose exec -T backend python -m app.scripts.migrate_project_ai
```

При ошибке не переходите к следующей команде. Существующие `.env`, `backend/uploads`, `backend/private_config` и Docker-тома сохраняются.

## Новая установка из переносимого комплекта

Установите и запустите Docker Desktop в режиме Linux containers. Распакуйте актуальный комплект в постоянную папку, например C:\DigitalScientistIZK; оставьте не менее 25 ГБ свободного места.

На новой установке запустите Install.cmd без дополнительных параметров. После установки откройте http://localhost:5173, выберите «Администратор ИЗК СО РАН» и нажмите «Войти без пароля».

В области «Администратор» откройте «Настройки ИИ». Укажите поставщика, Base URL, точный ID модели и API-ключ; включите подключение, проверьте его и сохраните. Для Cloud.ru используется «Другой совместимый API» и Base URL https://foundation-models.api.cloud.ru/v1. Ранее выбранная модель: ai-sage/GigaChat3.5-432B-A28B; для другой модели скопируйте её ID из кабинета провайдера.

Подключение общее для проекта: новые учётки используют его автоматически. В старых установках ранее сохранённое личное подключение может оставаться индивидуальным переопределением. При сохранении общих настроек прежнее личное переопределение редактирующего администратора снимается.

Серверный запрет EXTERNAL_AI_ALLOWED, согласия на уровне учётки и отметки разрешения отдельной статьи больше не участвуют в работе ИИ. Старая переменная и поля принимаются для совместимости; значения false в прежних установках не блокируют запросы. Для ответа нужны включённое рабочее подключение и доступные материалы статьи. Проверка фактов, цитат и чисел сохраняется.

## Уже установленное приложение

Используйте файл обновления для имеющегося переносимого комплекта. Распакуйте его в папку приложения и выполните Update.cmd внутри папки обновления. Он сохраняет базу, PDF и настройки, создаёт/обновляет учётку izk-admin и при необходимости переносит старое подключение администратора в общее.

Install.cmd поверх существующей системы не запускайте. Повторное восстановление базы не требуется.

## Последующие запуски

Запустите Docker Desktop, затем Start.cmd. Для остановки используйте Stop.cmd: данные сохраняются. Адрес localhost работает на компьютере с установленным приложением; доступ с других ПК настраивается отдельно.

При первом научном запросе загружаются локальные поисковые модели; первый ответ может занять больше времени. Последующие запросы используют уже загруженные модели. Сортировка работает в FP32 с четырьмя потоками CPU и группировкой близких по длине фрагментов; исходные тексты и проверки точности сохранены.

Временно включён выбор из всех активных учёток без проверки пароля, включая администраторов. Чтобы вернуть пароль, установите AUTH_LOCAL_LOGIN_ENABLED=false и выполните:

```powershell
docker compose -f compose.yaml up -d --no-deps backend
```

## Проверка после установки

Откройте каталог и несколько PDF. Задайте проверяемый вопрос по точному названию статьи в режиме «По публикациям». Сверьте ответ с источниками. Если PDF не прикреплён или обработка не создала фрагменты, администратору нужно проверить карточку и журнал обработки.

Из папки переносимого комплекта:

```powershell
docker compose -f compose.yaml ps
docker compose -f compose.yaml logs --tail 100 backend
```

В репозитории используется docker-compose.yml, поэтому для него параметр -f compose.yaml опускается. Для диагностики готовности:

```powershell
docker compose exec -T backend python -m scripts.check_assistant_readiness --check-api
```

Проверка API отправляет короткий служебный запрос и не проверяет научную корректность ответа. API-ключи не включайте в переписку и отчёты. Не выполняйте docker compose down -v: это удаляет тома с данными.
