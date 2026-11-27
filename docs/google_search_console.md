# Google Search Console — что сделать после регистрации

Сайт уже готов к подтверждению: повторно загружать файлы и пересобирать воркер **не нужно**.

1. Откройте https://search.google.com/search-console/welcome и войдите в свой Google-аккаунт.
2. Добавьте **URL-свойство**: `https://vpn-auth.de1.netrun.io/`.
3. Выберите способ подтверждения **«HTML-файл»**. Google покажет имя вида `googleXXXXXXXXXXXX.html`.
4. Скопируйте это имя (без кавычек) и проверьте адрес:
   `https://vpn-auth.de1.netrun.io/googleXXXXXXXXXXXX.html`
   В ответе должно быть `google-site-verification: googleXXXXXXXXXXXX.html`.
5. Нажмите «Подтвердить» в кабинете Search Console. Роут на сайте отвечает корректным содержимым для любого корректного токена.
6. После подтверждения:
   - «Карты сайта» → добавьте `sitemap.xml` (файл уже отдаётся на `/sitemap.xml`);
   - в поле проверки адреса введите `https://vpn-auth.de1.netrun.io/` → «Запросить индексирование».

Яндекс.Вебмастер и RuStore в работу не включаем.
