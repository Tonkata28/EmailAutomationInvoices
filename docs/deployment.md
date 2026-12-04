# Деплой: Render (free) + Neon + подновяване на Gmail watch

## Защо безплатният Render е достатъчен

Render free заспива след ~15 минути без заявки и се събужда при следващата (около 30–60 секунди).
Pub/Sub push изпраща известието отново, ако не получи отговор навреме, с нарастваща пауза между опитите,
и пази съобщението до 7 дни. Значи първият опит може да изтече, докато сървърът се събужда,
но някой от следващите опити ще мине. Закъснението обикновено е от секунди до няколко минути.

Двойна обработка няма: курсорът (historyId) се пази в базата, а писмо, за което вече има запис
в `InvoiceRecord`, се пропуска.

## 1. Neon

Отвори проекта в Neon Console → бутон **Connect** → копирай connection string-а
(`postgresql://...?sslmode=require`). Сложи го в Render като `DATABASE_URL`.
Таблиците се създават автоматично при старт. Не слагай connection string-а в репото.

## 2. Render

- **Build command:** `pip install -r requirements.txt`
- **Start command:** `uvicorn main:app --host 0.0.0.0 --port $PORT`
- **Environment variables:** виж `app/.env.example`. Важните:
  - `DATABASE_URL` – от Neon
  - `PUBSUB_TOPIC` – `projects/<project-id>/topics/<topic>`
  - `CRON_SECRET` – дълъг случаен низ
  - `GOOGLE_TOKEN_JSON` – цялото съдържание на `token.json` (файловата система на Render се изтрива при всеки деплой)

## 3. Pub/Sub абонамент (push)

В Google Cloud Console → Pub/Sub → Subscriptions → твоя push абонамент:
- **Endpoint URL:** `https://<твоето-приложение>.onrender.com/api/v1/invoices/email`
- **Acknowledgement deadline:** вдигни го на **60–120 секунди**, за да има време сървърът да се събуди
- **Retry policy:** „Retry after exponential backoff delay“ (минимум 10 s, максимум 600 s)
- **Message retention:** 7 дни (по подразбиране)

Topic-ът трябва да дава роля **Pub/Sub Publisher** на `gmail-api-push@system.gserviceaccount.com`.

## 4. Подновяване на watch() всеки ден

`users.watch()` изтича след 7 дни. Подновява се на две места:
- при всяко стартиране на приложението (вкл. при събуждане на Render);
- всеки ден от GitHub Actions (`.github/workflows/renew-watch.yml`), който вика `POST /api/v1/watch/renew`.

В GitHub → Settings → Secrets and variables → Actions добави:
- `APP_URL` – `https://<твоето-приложение>.onrender.com`
- `CRON_SECRET` – същата стойност като в Render

Можеш да го пуснеш ръчно от таба Actions → „Renew Gmail watch“ → Run workflow.

## 5. OAuth: махни режим Testing

Ако OAuth приложението е в режим **Testing**, refresh токенът изтича след **7 дни** и всичко спира,
независимо от watch(). Оправя се така:

Google Cloud Console → APIs & Services → OAuth consent screen (Google Auth Platform → Audience) →
**Publish app** → In production.

След това генерирай `token.json` наново с `python tools/generate_token.py` (старият refresh токен още е с 7-дневен срок)
и сложи новото съдържание в `GOOGLE_TOKEN_JSON`. За личен акаунт не е нужна верификация от Google,
само ще видиш предупреждение „Google hasn't verified this app“ при входа.

## 6. ЕВН фактури (efaktura.bg)

ЕВН не праща фактурите по имейл, затова `POST /api/v1/evn/scrape` влиза в efaktura.bg
(потребител `GMAIL`, парола `PASS_EVN`), взима новите фактури от ЕВН, пристигнали от `EVN_START_DATE` насам (по подразбиране 01.12.2026,
всичко преди това се счита за вече пратено),
сваля PDF-ите и прави **една чернова** в Gmail с всички тях. Записва ги в базата,
така че следващото пускане не ги взима отново.

`.github/workflows/scrape-evn.yml` го вика веднъж месечно, на 20-о число (използва същите `APP_URL` и `CRON_SECRET`).
Можеш да го пуснеш и ръчно от Actions → „Scrape EVN invoices“ → Run workflow.
