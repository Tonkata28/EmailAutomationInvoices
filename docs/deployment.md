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

## 6. Месечният пакет до счетоводството

Приложението работи само с фактури от `START_DATE` нататък (по подразбиране 01.01.2027; декември 2026
и по-рано са пратени ръчно). Писма, получени преди тази дата, и фактури на ЕВН, доставени преди нея,
се пропускат – и при Pub/Sub, и при бутона Recover.

Фактурите само се **събират** в базата, когато пристигнат:
- Виваком и ВиК – по имейл (Pub/Sub). Разпознават се по точния адрес (noreply@vivacom.bg, fakturi@vik.bg),
  без AI. PDF-ът се търси навсякъде в писмото (и като application/octet-stream с име .pdf);
  ако няма прикачен файл, приложението отваря бутона/линка за изтегляне в писмото (както е при ВиК);
  ако писмото има няколко PDF-а, се записват всички;
- ЕВН – от efaktura.bg, само когато пристигне имейлът от notify@efaktura.bg (без ежедневна проверка;
  потребител `EVN_USERNAME` или `GMAIL`, парола `PASS_EVN`). Ръчно: `POST /api/v1/evn/scrape`.

Колко фактури праща всеки доставчик на месец е в `EXPECTED_INVOICES` (по подразбиране
Виваком 1, ВиК 8, ЕВН 2). Щом има толкова непратени фактури от **всеки** от трите доставчика, се прави **една чернова**
в Gmail с всички тях (или имейл, ако `SEND_EMAILS=true`) и те се отбелязват като пратени.

Ако някой доставчик закъснее, на 25-о `.github/workflows/bundle-deadline.yml` прави черновата
с каквото е събрано, а в текста пише кой липсва. Закъснялата фактура влиза в следващия месец.

Ръчно:
- `GET /api/v1/bundle/status` (header `X-Cron-Secret`) – кои са събрани и кои липсват;
- `POST /api/v1/bundle/send?force=true` – прави черновата веднага;
- GitHub → Actions → **Recover invoice emails (no draft)** → Run workflow – обработва наново последните
  N писма с етикета (вече записаните се пропускат), проверява ЕВН веднъж и показва кои доставчици са
  събрани. Никога не прави чернова. С отметка `check_only` нищо не записва, а само показва какво
  би намерило (и за стари писма) – за проверка дали PDF-ите се намират;
- GitHub → Actions → **Make invoices draft now** → Run workflow – прави черновата веднага от всичко
  събрано и непратено, само ако и трите доставчика са събрани; с отметка `allow_missing` – и ако липсва някой;
- `POST /api/v1/invoices/recover?count=10` – същото като бутона за възстановяване;
- `POST /api/v1/invoices/reprocess/<id на писмото>` – обработва отново писмо, което е гръмнало
  (не прави чернова, освен с `?bundle=true`).

Доставчикът се разпознава по адреса или името на подателя (`app/services/bundle.py`, `PROVIDERS`).
