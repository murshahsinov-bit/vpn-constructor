# RUNBOOK — TASKO VPN / ShieldVPN

Команды ниже выполняются после каждого этапа. Все команды запускаются из корня репозитория `C:\Users\el\Desktop\vpn-constructor`, если указано иначе. Секреты и реальные лицензии не выводить.

## 0. Общие проверки (быстрый гейт)

```powershell
python -m pytest tests -q
python -m compileall -q billing_bot netrun_worker scripts tests
node --check site/app.js
git status -s
```

`pytest` — основной набор тестов воркера, лицензий, триала, бота и сайта. Сетевые предупреждения резервных списков агрегатора не являются падениями.

## 1. Сайт (`site/`)

Статический сайт без package.json; JS проверяется синтаксически:

```powershell
node --check site/app.js
```

Дополнительно после деплоя проверить live:

```powershell
python -c "import requests; u='https://taskovpn-edge.tabasaranbusinessman.workers.dev'; print(requests.get(u+'/healthz', timeout=20).status_code); print(requests.get(u+'/api/plans', timeout=20).status_code); print(requests.get(u+'/robots.txt', timeout=20).status_code); print(requests.get(u+'/sitemap.xml', timeout=20).status_code)"
```

## 2. Бэкенд (`netrun_worker/`) и общие тесты

```powershell
python -m pytest tests -q
python -m compileall -q netrun_worker
python -m compileall -q billing_bot
```

Отдельный smoke-тест MTProto-агрегатора:

```powershell
python -m pytest tests/test_worker_proxies.py -q
```

Локальный запуск воркера (при необходимости):

```powershell
python -m flask --app netrun_worker.app run --host 127.0.0.1 --port 8098
```

## 3. Telegram-бот (`billing_bot/`)

```powershell
python -m compileall -q billing_bot
python -m pytest tests/test_billing_bot.py -q
```

## 4. Агрегатор (`aggregator/`)

```powershell
python -m compileall -q aggregator
# Полный прогон агрегатора запускать только при явной необходимости:
# python aggregator/run.py
```

## 5. Android (`ShieldVPN/`)

Используется JDK 17. Команды выполняются в каталоге `ShieldVPN`.

Unit-тесты ShieldVPN:

```powershell
cd ShieldVPN
$env:JAVA_HOME='C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot'
.\gradlew.bat testPlaystoreDebugUnitTest --tests "com.v2ray.ang.shield.*" --no-daemon
```

Release-сборка под arm64-v8a:

```powershell
cd ShieldVPN
$env:JAVA_HOME='C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot'
.\gradlew.bat assemblePlaystoreRelease "-PABI_FILTERS=arm64-v8a" --no-daemon
```

Копирование артефакта в `assets/` (из корня проекта):

```powershell
Copy-Item ShieldVPN\app\build\outputs\apk\playstore\release\TaskoVPN_1.1.0_arm64-v8a.apk assets\TaskoVPN.apk -Force
```

Установка и запуск:

```powershell
adb devices -l
adb install -r assets\TaskoVPN.apk
adb shell am force-stop io.netrun.taskovpn
adb shell am start -n io.netrun.taskovpn/com.v2ray.ang.ui.shield.ShieldActivity
```

Проверка туннеля и логов:

```powershell
adb shell dumpsys connectivity | findstr /i "VPN CONNECTED tun0 10.10.14.1"
adb logcat -d -t 200 | findstr /i "taskovpn AndroidRuntime FATAL GoLog"
```

Линтер/проверка типов Kotlin отдельной задачей не настроены (`ktlint`, `detekt`, `spotless` в Gradle не найдены; `:app:tasks --all` падает из-за Compose Preview при `isIncludeAndroidResources=false`). Поэтому гейтом являются JVM-юнит-тесты и release-сборка; Android lint не запускать без исправления конфигурации Compose Preview.

## 6. Netrun 5849

Проверка состояния (не заменяет деплой):

```powershell
# через MCP: netrun_status / netrun_logs для project_id 5849
```

Сборка архива и деплой выполняются по сценарию из `DEPLOY_NETRUN.md`; перед деплоем обязательно `python scripts\build_worker_zip.py`.

## 7. Git

```powershell
git status -s
git pull origin main --rebase
git push origin <branch>
```

В коммит никогда не добавлять `opencode.json`, `.opencode/`, `.secrets/`, `.env`; `github/` если появится — READ-ONLY и не коммитится.
