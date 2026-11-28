# DROOG CLIENT RADAR

Telegram-бот, который присылает заявки и сообщения клиентов:

- 📧 новые письма Gmail → Telegram;
- 💬 сообщения, написанные боту → владельцу (ответ через `/reply`);
- ✉️ ответ клиенту на почту через `/email`;
- 🤖 **умный автоответ**: DeepSeek анализирует письмо и сайт клиента и сам
  отправляет уникальный ответ на почту (можно выключить `/autoreply off`);
- 🔁 работает каждые 5 минут через GitHub Actions, VPN не нужен.

## Команды бота

`/start` `/status` `/mute` `/unmute`
`/autoreply on|off`
`/reply <chat_id> текст`
`/email адрес@mail.ru текст`

## Автоответы

- Анализ: тема/текст письма + домен отправителя и ссылки из подписи;
  загружается homepage клиента (title, description, текст).
- Генерация: DeepSeek (`deepseek-chat`) возвращает JSON с intent/confidence;
  отправляются только `interest`/`question` с confidence ≥ 0.55.
- Защита: не более 1 ответа на адрес в 24 часа, 20 в день, 3 за запуск;
  пропуск unsubscribe/negative/автоответов и служебных адресов.
- Письмо уходит через Gmail SMTP с `In-Reply-To`/`References` (в той же ветке).
- Копия каждого автоответа приходит владельцу в Telegram.

## Секреты репозитория

Settings → Secrets and variables → Actions:

- `TG_TOKEN` — токен от @BotFather
- `TG_CHAT` — (необязательно) chat_id владельца, определяется автоматически после `/start`
- `EMAIL_USER` — Gmail-адрес
- `EMAIL_PASS` — пароль приложения Gmail
- `DEEPSEEK_API_KEY` — ключ DeepSeek для умных автоответов

## Запуск

Actions → client-radar → Run workflow. Первый запуск записывает `bot_username`
и ждёт `/start` от владельца. После `/start` следующий запуск включает уведомления.

Сайт: https://droogdkpw-commits.github.io/my-portfolio/
