# DROOG CLIENT RADAR

Telegram-бот, который присылает заявки и сообщения клиентов:

- 📧 новые письма Gmail → Telegram;
- 💬 сообщения, написанные боту → владельцу (ответ через `/reply`);
- ✉️ ответ клиенту на почту через `/email`;
- 🔁 работает каждые 5 минут через GitHub Actions, VPN не нужен.

## Команды бота

`/start` `/status` `/mute` `/unmute`
`/reply <chat_id> текст`
`/email адрес@mail.ru текст`

## Секреты репозитория

Settings → Secrets and variables → Actions:

- `TG_TOKEN` — токен от @BotFather
- `TG_CHAT` — (необязательно) chat_id владельца, определяется автоматически после `/start`
- `EMAIL_USER` — Gmail-адрес
- `EMAIL_PASS` — пароль приложения Gmail

## Запуск

Actions → client-radar → Run workflow. Первый запуск записывает `bot_username`
и ждёт `/start` от владельца. После `/start` следующий запуск включает уведомления.

Сайт: https://droogdkpw-commits.github.io/my-portfolio/
