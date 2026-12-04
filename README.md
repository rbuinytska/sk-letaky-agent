# SK Letáky Agent — PWA + мониторинг цен супермаркетов Словакии

Агент собирает актуальные акционные предложения для **Lidl, Kaufland, Tesco и Billa** в Словакии, нормализует фасовки (включая мультипаки `6 × 1,5 l` и словацкие единицы `30 kusov`, `20 kotúčikov`), пересчитывает цену за `1 kg / 1 l / 1 ks`, учитывает карты лояльности и работает как **PWA-приложение** (с оффлайном, светлой/тёмной темой и режимом *«Som v obchode»*).

## Бесплатный запуск 24/7 на Vercel (0 €/мес)

Сайт: **https://sk-letaky.vercel.app**

Приложение полностью статическое (папка `web/`). **GitHub Actions** ([update-and-deploy.yml](.github/workflows/update-and-deploy.yml)) **каждое утро (06:00 UTC)** и при каждом пуше в `main` запускает парсер и выкладывает `web/` со свежим `web/data/latest.json` на Vercel.

Проект на Vercel специально **не подключён к Git**: сборка из репозитория выложила бы устаревший `latest.json`, а свежие цены появляются только во время прогона Actions.

Нужны три секрета в **Settings → Secrets and variables → Actions**:
- `VERCEL_TOKEN` — токен с https://vercel.com/account/tokens (scope: команда, где лежит проект);
- `VERCEL_ORG_ID` — ID команды Vercel (`team_…`);
- `VERCEL_PROJECT_ID` — ID проекта `sk-letaky` (`prj_…`, виден в Project Settings → General).

Если у токена истёк срок, шаг «Deploy to Vercel» упадёт — создайте новый токен и замените секрет `VERCEL_TOKEN`.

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
