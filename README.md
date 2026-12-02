# SK Letáky Agent — PWA + мониторинг цен супермаркетов Словакии

Агент собирает актуальные акционные предложения для **Lidl, Kaufland, Tesco и Billa** в Словакии, нормализует фасовки (включая мультипаки `6 × 1,5 l` и словацкие единицы `30 kusov`, `20 kotúčikov`), пересчитывает цену за `1 kg / 1 l / 1 ks`, учитывает карты лояльности и работает как **PWA-приложение** (с оффлайном, светлой/тёмной темой и режимом *«Som v obchode»*).

## Бесплатный запуск 24/7 на GitHub Pages (0 €/мес)

Приложение умеет работать полностью статически на **GitHub Pages**, а **GitHub Actions** ([update-and-deploy.yml](.github/workflows/update-and-deploy.yml)) автоматически обновляет цены **каждое утро (06:00 UTC)**:

1. Создайте репозиторий на GitHub и запушьте в него папку `sk-letaky-agent` в ветку `main`:
   ```powershell
   cd C:\Users\buinytskar\.gemini\antigravity\scratch\sk-letaky-agent
   git init -b main
   git add .
   git commit -m "Initial SK Letaky PWA"
   git remote add origin https://github.com/<ВАШ-ЛОГИН>/sk-letaky-agent.git
   git push -u origin main
   ```
2. В настройках репозитория на GitHub откройте **Settings → Pages → Build and deployment → Source** и выберите **GitHub Actions**.
3. Откройте вкладку **Actions** и дождитесь зелёной галочки — вы получите постоянную HTTPS-ссылку `https://<ВАШ-ЛОГИН>.github.io/sk-letaky-agent/`, которую можно установить на главный экран телефона (Android/iPhone).

## Локальный запуск (по желанию)

```powershell
cd C:\Users\buinytskar\.gemini\antigravity\scratch\sk-letaky-agent
.\.venv\Scripts\python.exe -m src.cli run
.\.venv\Scripts\python.exe -m src.cli serve
```
После этого откройте `http://localhost:8000`.

### Дополнительные CLI-команды
- Обновить базу + `web/data/latest.json` + Markdown/HTML-отчёты: `.\.venv\Scripts\python.exe -m src.cli run --no-cache`
- Переэкспортировать `web/data/latest.json` из текущей SQLite-базы без интернета: `.\.venv\Scripts\python.exe -m src.cli export-static`
- Запустить тесты: `.\.venv\Scripts\pytest.exe -v`

## Конфигурация

- **[config/watchlist.yaml](config/watchlist.yaml)** — список продуктов (также можно добавлять/удалять прямо в PWA).
- **[config/stores.yaml](config/stores.yaml)** — сети и карты лояльности по умолчанию.
