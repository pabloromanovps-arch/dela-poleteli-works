# Работы студии «Дела полетели» — сайт отбора и сборка презентаций

Сайт (GitHub Pages) показывает все ролики из Boomstream: кадр — ссылка на ролик. Отметьте «да»,
выберите обложку («Кадр»), нажмите «Отправить» → выберите вид презентации → откроется GitHub с готовой
заявкой → «Create». Робот соберёт PDF + PPTX и положит в **Releases**; ссылки появятся на сайте.

## Настройка (один раз)
1. Settings → Secrets and variables → Actions → New repository secret:
   - `BOOMSTREAM_API_KEY` — ключ API Boomstream;
   - `PRICING_YAML` — прайс для «КП с ценами» (необязательно), формат:
     ```yaml
     rows:
       - {service: "Отчётный ролик", note: "до 3 минут", price: "от … ₽"}
     ```
2. Settings → Pages → Source: **GitHub Actions**.
3. Actions → «Сайт из Boomstream» → Run workflow (дальше — сам раз в день).
4. Логотип для подписи «Мой логотип»: PNG в `brands/studio/logos/`, путь — в `brands/studio/brand.yaml` → `logos.primary.png`.

Сборку запускают только задачи владельца репозитория с заголовком «КП: …».
Сайт и Releases публичные: всё, что здесь лежит, видно по ссылке. Папки Boomstream с «реф» в названии на сайт не попадают.
Исходники инструментов — приватный репозиторий студии (`tools/site/export_site.py` переносит их сюда).
