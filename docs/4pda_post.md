# 4PDA — готовый пост

Публикация после регистрации аккаунта. Раздел: Android → Приложения → Интернет → VPN (или «Сетевые утилиты»). Текст ниже можно копировать как есть (BBCode 4PDA).

## Заголовок темы

TASKO VPN — VPN-клиент на базе Xray с автовыбором узла по пингу (Android, 3 дня бесплатно)

## Сообщение

[color=#2E7CF6][size=large][b]TASKO VPN[/b][/size][/color] — Android-клиент на открытом ядре [url=https://github.com/murshahsinov-bit/vpn-constructor]Xray/v2rayNG[/url] с одной большой кнопкой «Подключиться».

[list]
[*][b]Автовыбор узла.[/b] При запуске приложение пингует серверы из подписки и подключается к самому быстрому доступному; в списке видны флаг страны, название узла и пинг с цветовой подсветкой.
[*][b]Протоколы.[/b] VLESS + XHTTP + Reality, legacy-профили TCP + Reality + Vision для iOS-клиентов Happ/INCY.
[*][b]YouTube.[/b] Трафик идёт через один зашифрованный туннель, блокировка QUIC для доменов YouTube встроена в маршрутизацию.
[*][b]Без лишнего.[/b] Ни рекламы, ни аналитики, ни регистрации на сайте, ни Firebase/Google Play SDK в приложении.
[*][b]Пробный период.[/b] 3 дня на устройство без карты, дальше — подписка от 149 ₽, оплата звёздами Telegram.
[*][b]Управление.[/b] Всё в боте: [url=https://t.me/taskovpnbot]@taskovpnbot[/url]. Активация по ссылке `taskovpn://activate?token=...`.
[/list]

[spoiler=Скриншоты]
[url=https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/docs/screenshots/app-main.png][img]https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/docs/screenshots/app-main.png[/img][/url]
[url=https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/docs/screenshots/app-servers.png][img]https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/docs/screenshots/app-servers.png[/img][/url]
[url=https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/docs/screenshots/device-activation-required.png][img]https://raw.githubusercontent.com/murshahsinov-bit/vpn-constructor/main/docs/screenshots/device-activation-required.png[/img][/url]
[/spoiler]

[url=https://github.com/murshahsinov-bit/tasko-vpn-releases/releases/tag/v1.1.0][b]Скачать APK v1.1.0 (arm64-v8a)[/b][/url] · [url=https://vpn-auth.de1.netrun.io/]Сайт[/url] · [url=https://t.me/taskovpn_official]Канал[/url]

Исходный код и история сборки — в публичном репозитории выше. Прошу обратную связь по работе туннеля и автовыбору: что увидите в логах/пинге — пишите в тему.

## Важно перед публикацией

- Не писать «не арендованные VPS» и «исключительно собственные серверы»: часть узлов подписки формируется из внешних списков. Нейтральная формулировка выше уже выверена.
- Ссылки на скриншоты ведут на `raw.githubusercontent.com` — они доступны без авторизации.
- Регистрация и отправка темы — за вами.
