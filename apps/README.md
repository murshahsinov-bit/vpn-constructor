# TASKO VPN clients

Единая семейство клиентов TASKO VPN: Android-конструктор живёт в `../ShieldVPN`,
а desktop/mobile-источники — в `tasko-app`. Все клиенты используют один бренд,
одну схему `taskovpn://`, один API `https://taskovpn-edge.tabasaranbusinessman.workers.dev` и общие тарифы
из `/api/plans`.

## Палитра

| Назначение | Цвет |
|---|---|
| Фон | `#090D16` |
| Карточка | `#111827` |
| Акцент | `#10B981` |
| Граница | `White @ 8%` |

## Каталоги

- `tasko-app/` — Flutter-клиенты Windows, Linux, macOS и iOS на базе brands Hiddify,
  с переработанной темой TASKO VPN и общим API-клиентом.
- `shared/tasko-brand.json` — машиночитаемый источник цветов, ссылок, схемы и ID.
- `windows-native/` — локальная нативная сборка Windows `.exe` без Flutter.

## Схема и API

- Схема: `taskovpn://activate?token=<license>`
- Кабинет/API: `https://taskovpn-edge.tabasaranbusinessman.workers.dev`
- Fallback API: `https://taskovpn.duckdns.org`,
  `https://taskovpn.212-193-3-178.nip.io`,
  `https://tasko.212-193-3-178.nip.io`,
  `https://taskovpn.212.193.3.178.sslip.io`
- Релизы (только Android APK): `https://github.com/murshahsinov-bit/tasko-vpn-releases/releases/latest`
- Десктоп (Windows/macOS/Linux): бесплатный открытый v2rayN `https://github.com/2dust/v2rayN/releases/latest`, импорт подписки из бота. Фирменных сборок нет.

## Сборки

Root workflows (`.github/workflows/`):

| Workflow | Артефакт |
|---|---|
| `build-windows.yml` | `TaskoVPN-Windows-x64.exe` |
| `build-linux.yml` | `TaskoVPN-Linux-x64.AppImage`, `TaskoVPN-Linux-x64.deb` |
| `build-macos.yml` | `TaskoVPN-macOS.dmg` |
| `build-ios.yml` | `TaskoVPN-iOS.ipa` |

Flutter-сборки требуют `PUB_HOSTED_URL=https://pub.flutter-io.cn` и
`FLUTTER_STORAGE_BASE_URL=https://storage.flutter-io.cn`, а для подписанных
`.ipa`/`.dmg`/`.exe` — секреты подписи в GitHub Actions. Без секретов workflow
останавливается на этапе подписи и создаёт unsigned-артефакт только там, где это
допустимо платформой.

## Доноры

Проекты в `../github/multi-os-apps/` используются только как справочник
архитектурных решений; их код и ассеты не копируются и не коммитятся.
