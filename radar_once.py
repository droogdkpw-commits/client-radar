"""radar_once.py — one-shot client radar for GitHub Actions.

Runs every 5 minutes:
  * checks Gmail IMAP for new messages and forwards them to Telegram;
  * polls Telegram updates, forwards client messages to the owner,
    handles /start /status /mute /unmute /reply /email;
  * stores progress in state.json (committed by the workflow).

Secrets (GitHub Actions): TG_TOKEN, TG_CHAT (optional), EMAIL_USER, EMAIL_PASS.
"""

from __future__ import annotations

import email
import imaplib
import json
import os
import re
import smtplib
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from email.header import decode_header
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr
from pathlib import Path

from ai_reply import collect_sites, generate_reply

TOKEN = os.environ.get("TG_TOKEN", "").strip()
OWNER_ENV = os.environ.get("TG_CHAT", "").strip()
EMAIL_USER = os.environ.get("EMAIL_USER", "").strip()
EMAIL_PASS = os.environ.get("EMAIL_PASS", "").strip()
DEEPSEEK_KEY = os.environ.get("DEEPSEEK_API_KEY", "").strip()
AUTO_REPLY = os.environ.get("AUTO_REPLY", "1").strip() != "0"
STATE = Path("state.json")
PORTFOLIO = "https://droogdkpw-commits.github.io/my-portfolio/"


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def load_state() -> dict:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"last_uid": 0, "seen": [], "offset": 0, "muted": False,
            "emails": 0, "telegram": 0, "owner_chat_id": 0, "bot_username": ""}


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def tg(method: str, **params):
    if not TOKEN:
        return None
    url = f"https://api.telegram.org/bot{TOKEN}/{method}"
    data = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=35) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        log(f"telegram {method} HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:180]}")
    except Exception as exc:
        log(f"telegram {method} error: {type(exc).__name__}: {exc}")
    return None


def send(chat_id, text: str) -> bool:
    res = tg("sendMessage", chat_id=chat_id, text=text[:4000],
             parse_mode="HTML", disable_web_page_preview="true")
    return bool(res and res.get("ok"))


def esc(v: str) -> str:
    return str(v or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def decode_hdr(value):
    if not value:
        return ""
    out = []
    for part, enc in decode_header(value):
        if isinstance(part, bytes):
            try:
                out.append(part.decode(enc or "utf-8", "replace"))
            except Exception:
                out.append(part.decode("utf-8", "replace"))
        else:
            out.append(part)
    return "".join(out)


def plain_body(msg) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                try:
                    return part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                except Exception:
                    pass
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                try:
                    html = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
                except Exception:
                    pass
    else:
        try:
            return msg.get_payload(decode=True).decode(msg.get_content_charset() or "utf-8", "replace")
        except Exception:
            pass
    return ""


def email_watch(state: dict, owner: int) -> None:
    if not EMAIL_USER or not EMAIL_PASS:
        log("email secrets missing")
        return
    imap = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=40)
    imap.login(EMAIL_USER, EMAIL_PASS)
    imap.select("INBOX", readonly=True)
    typ, data = imap.uid("search", None, "ALL")
    uids = [int(x) for x in (data[0].split() if data and data[0] else []) if x.isdigit()]
    if not uids:
        imap.logout()
        return
    max_uid = max(uids)
    last = int(state.get("last_uid") or 0)
    if last == 0:
        targets = uids[-5:]
        log(f"first run: checking last {len(targets)} emails")
    else:
        targets = [u for u in uids if u > last]
    if not targets:
        imap.logout()
        return

    for uid in targets:
        try:
            typ, d = imap.uid("fetch", str(uid), "(RFC822)")
            if typ != "OK" or not d or not d[0]:
                continue
            msg = email.message_from_bytes(d[0][1])
            frm = decode_hdr(msg.get("From"))
            sender = parseaddr(frm)[1].lower()
            if sender == EMAIL_USER.lower():
                continue
            if sender in {"mailer-daemon@googlemail.com", "postmaster@googlemail.com"}:
                continue
            if sender.startswith(("no-reply", "noreply", "notifications@", "news@", "accounts@", "account@", "security@", "verify@", "support@", "mailer-daemon", "postmaster")):
                continue
            subj = decode_hdr(msg.get("Subject")) or "(без темы)"
            body = plain_body(msg)
            snippet = re.sub(r"\s+", " ", body).strip()[:700]
            mid = msg.get("Message-ID", "")
            seen = state.get("seen", [])
            if mid and mid in seen:
                continue
            if mid:
                state["seen"] = (seen + [mid])[-200:]
            if not state.get("muted") and owner:
                text = (
                    "📧 <b>НОВОЕ ПИСЬМО КЛИЕНТА</b>\n\n"
                    f"👤 <b>От:</b> {esc(frm)}\n"
                    f"✉️ <b>Тема:</b> {esc(subj)}\n"
                    f"🕐 {esc(msg.get('Date', ''))}\n\n"
                    f"{esc(snippet) or '—'}\n\n"
                    f"↩️ Ответить: <code>/email {esc(sender)} ваш текст</code>"
                )
                send(owner, text)
            if not state.get("muted"):
                try:
                    maybe_auto_reply(msg, sender, frm, subj, body, state, owner)
                except Exception as exc:
                    log(f"auto-reply error: {type(exc).__name__}: {exc}")
            state["emails"] = int(state.get("emails", 0)) + 1
            log(f"email from {sender}: {subj[:60]}")
        except Exception as exc:
            log(f"email uid {uid} error: {type(exc).__name__}: {exc}")
    state["last_uid"] = max_uid
    imap.logout()


def spam_watch(state: dict, owner: int) -> None:
    """FormSubmit notifications may land in Spam — forward only those."""
    if not EMAIL_USER or not EMAIL_PASS:
        return
    try:
        imap = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=40)
        imap.login(EMAIL_USER, EMAIL_PASS)
        selected = False
        for box in ('"[Gmail]/&BCEEPwQwBDw-"', '"[Gmail]/Spam"'):
            typ, _ = imap.select(box, readonly=True)
            if typ == "OK":
                selected = True
                break
        if not selected:
            imap.logout()
            return
        typ, data = imap.uid("search", None, "ALL")
        uids = [int(x) for x in (data[0].split() if data and data[0] else []) if x.isdigit()]
        if not uids:
            imap.logout()
            return
        max_uid = max(uids)
        last = int(state.get("spam_last_uid") or 0)
        if last == 0:
            state["spam_last_uid"] = max_uid
            imap.logout()
            return
        for uid in [u for u in uids if u > last]:
            typ, d = imap.uid("fetch", str(uid), "(RFC822)")
            if typ != "OK" or not d or not d[0]:
                continue
            msg = email.message_from_bytes(d[0][1])
            frm = decode_hdr(msg.get("From"))
            subj = decode_hdr(msg.get("Subject"))
            if "formsubmit" not in frm.lower() and "заявка" not in subj.lower():
                continue
            body = plain_body(msg)
            snippet = re.sub(r"\s+", " ", body).strip()[:700]
            mid = msg.get("Message-ID", "")
            seen = state.get("seen", [])
            if mid and mid in seen:
                continue
            if mid:
                state["seen"] = (seen + [mid])[-200:]
            if owner and not state.get("muted"):
                send(owner,
                     "🔥 <b>ЗАЯВКА С САЙТА</b>\n\n"
                     f"✉️ {esc(subj)}\n\n{esc(snippet) or '—'}\n\n"
                     "↩️ Ответить: <code>/email адрес@mail.ru текст</code>")
            state["emails"] = int(state.get("emails", 0)) + 1
            log(f"formsubmit lead: {subj[:60]}")
        state["spam_last_uid"] = max_uid
        imap.logout()
    except Exception as exc:
        log(f"spam watch error: {type(exc).__name__}: {exc}")


AUTO_REPLIES_THIS_RUN = 0
SKIP_AUTO_DOMAINS = {
    "formsubmit.co", "github.com", "github.io", "google.com", "googlemail.com",
    "firefox.com", "mozilla.org", "telegram.org", "t.me", "vk.com", "yandex.ru",
}
AUTO_SKIP_WORDS = (
    "unsubscribe", "отпис", "не беспоко", "удалите меня", "out of office",
    "автоответ", "delivery status", "undelivered", "spam",
)


def send_email_reply(original, to_addr: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"] = formataddr(("Владислав, DROOG.DIGITAL", EMAIL_USER))
    msg["To"] = to_addr
    msg["Subject"] = subject if subject.lower().startswith("re:") else "Re: " + subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="droog.digital")
    msg["Reply-To"] = EMAIL_USER
    original_id = original.get("Message-ID")
    if original_id:
        msg["In-Reply-To"] = original_id
        msg["References"] = original_id
    msg.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=45, context=ssl.create_default_context()) as s:
        s.login(EMAIL_USER, EMAIL_PASS)
        s.send_message(msg)


def maybe_auto_reply(original, sender: str, frm: str, subject: str, body: str, state: dict, owner: int) -> None:
    global AUTO_REPLIES_THIS_RUN
    if not AUTO_REPLY or state.get("autoreply_off") or not DEEPSEEK_KEY:
        return
    if not sender or "@" not in sender:
        return
    domain = sender.split("@")[-1].lower()
    if domain in SKIP_AUTO_DOMAINS:
        return
    low = (subject + " " + body).lower()
    if any(w in low for w in AUTO_SKIP_WORDS):
        log(f"auto-reply skipped (auto/negative content): {sender}")
        return
    now = int(time.time())
    replied = state.get("auto_replied", {})
    if now - int(replied.get(sender, 0)) < 86400:
        log(f"auto-reply skipped (already replied 24h): {sender}")
        return
    today = datetime.now().strftime("%Y-%m-%d")
    if state.get("auto_reply_day") != today:
        state["auto_reply_day"] = today
        state["auto_reply_count"] = 0
    if int(state.get("auto_reply_count", 0)) >= 20:
        log("auto-reply skipped (daily cap)")
        return
    if AUTO_REPLIES_THIS_RUN >= 3:
        log("auto-reply skipped (run cap)")
        return

    site_text = collect_sites(sender, body)
    result = generate_reply(sender, subject, body, site_text, DEEPSEEK_KEY)
    intent = result.get("intent", "question")
    try:
        confidence = float(result.get("confidence", 0))
    except Exception:
        confidence = 0.0
    reply_body = (result.get("reply_body") or "").strip()
    if intent not in ("interest", "question") or confidence < 0.55 or len(reply_body) < 80:
        log(f"auto-reply skipped: intent={intent} conf={confidence}")
        if owner and intent in ("negative", "unsubscribe"):
            send(owner, f"🤖 Автоответ не отправлен ({intent}) — {esc(sender)}")
        return

    send_email_reply(original, sender, result.get("reply_subject") or subject, reply_body)
    state.setdefault("auto_replied", {})[sender] = now
    state["auto_reply_count"] = int(state.get("auto_reply_count", 0)) + 1
    state["auto_replies"] = int(state.get("auto_replies", 0)) + 1
    AUTO_REPLIES_THIS_RUN += 1
    send(owner,
         "🤖 <b>АВТООТВЕТ ОТПРАВЛЕН КЛИЕНТУ</b>\n\n"
         f"👤 {esc(sender)}\n"
         f"✉️ {esc(result.get('reply_subject') or subject)}\n"
         f"🎯 intent={esc(intent)} · conf={confidence:.2f}\n\n"
         f"{esc(reply_body[:1300])}")
    log(f"auto-reply sent to {sender} (intent={intent}, conf={confidence:.2f})")


def email_reply(to_addr: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"] = formataddr(("Владислав, DROOG.DIGITAL", EMAIL_USER))
    msg["To"] = to_addr
    msg["Subject"] = "Ответ на ваше обращение — DROOG.DIGITAL"
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="droog.digital")
    msg["Reply-To"] = EMAIL_USER
    msg.set_content(body + "\n\n—\nВладислав, DROOG.DIGITAL\n" + PORTFOLIO)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=45, context=ssl.create_default_context()) as s:
        s.login(EMAIL_USER, EMAIL_PASS)
        s.send_message(msg)


def telegram_watch(state: dict) -> int:
    owner = int(state.get("owner_chat_id") or 0)
    if OWNER_ENV.isdigit():
        owner = int(OWNER_ENV)
    me = tg("getMe")
    if me and me.get("ok"):
        state["bot_username"] = me["result"].get("username", "")
    offset = int(state.get("offset") or 0)
    res = tg("getUpdates", offset=offset, timeout=0, allowed_updates=json.dumps(["message"]))
    if not res or not res.get("ok"):
        return owner
    for upd in res.get("result", []):
        state["offset"] = max(offset, int(upd["update_id"]) + 1)
        offset = state["offset"]
        msg = upd.get("message") or {}
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        text = msg.get("text") or ""
        frm = msg.get("from") or {}
        name = " ".join(filter(None, [frm.get("first_name"), frm.get("last_name")])) or str(chat_id)
        username = frm.get("username") or ""
        if not chat_id:
            continue

        if not owner:
            owner = int(chat_id)
            state["owner_chat_id"] = owner
            send(owner,
                 "🛰 <b>DROOG CLIENT RADAR ПОДКЛЮЧЁН</b>\n\n"
                 "Теперь я слежу за почтой и сообщениями.\n"
                 "Команды: /status, /mute, /unmute, /reply, /email.\n\n" + PORTFOLIO)
            log(f"owner registered: {owner} ({name})")
            continue

        if chat_id != owner:
            state["telegram"] = int(state.get("telegram", 0)) + 1
            send(owner,
                 "💬 <b>СООБЩЕНИЕ В БОТА</b>\n\n"
                 f"👤 <b>{esc(name)}</b> {('@' + esc(username)) if username else ''} · <code>{chat_id}</code>\n\n"
                 f"{esc(text) or '[не текст]'}\n\n"
                 f"↩️ <code>/reply {chat_id} ваш текст</code>")
            send(chat_id, "Спасибо! Передал Владиславу — ответит здесь.")
            log(f"client message from {chat_id}")
            continue

        cmd, _, rest = text.partition(" ")
        cmd = cmd.strip().lower()
        rest = rest.strip()
        if cmd in ("/start", "start"):
            send(owner, "🛰 <b>DROOG CLIENT RADAR</b>\n\n/status — статус\n/mute — тишина\n/unmute — включить\n/autoreply on|off — умные автоответы\n/reply &lt;id&gt; текст\n/email адрес текст\n\n" + PORTFOLIO)
        elif cmd == "/status":
            send(owner,
                 "📊 <b>СТАТУС</b>\n\n"
                 f"Почта: {'muted' if state.get('muted') else 'включена'}\n"
                 f"Автоответы: {'OFF' if state.get('autoreply_off') else 'ON'} · отправлено {state.get('auto_replies', 0)}\n"
                 f"Писем: {state.get('emails', 0)}\n"
                 f"Сообщений: {state.get('telegram', 0)}\n"
                 f"Бот: @{state.get('bot_username', '')}")
        elif cmd == "/autoreply":
            if rest in ("on", "off"):
                state["autoreply_off"] = rest == "off"
                send(owner, f"🤖 Умные автоответы: {'ON' if rest == 'on' else 'OFF'}")
            else:
                send(owner, f"Автоответы: {'OFF' if state.get('autoreply_off') else 'ON'}")
        elif cmd == "/mute":
            state["muted"] = True
            send(owner, "🔕 Уведомления о почте выключены")
        elif cmd == "/unmute":
            state["muted"] = False
            send(owner, "🔔 Уведомления о почте включены")
        elif cmd == "/reply":
            target, _, body = rest.partition(" ")
            if target and body:
                ok = send(int(target), body)
                send(owner, "✅ Отправлено" if ok else "❌ Не удалось")
            else:
                send(owner, "Формат: /reply &lt;chat_id&gt; текст")
        elif cmd == "/email":
            target, _, body = rest.partition(" ")
            if "@" in target and body:
                try:
                    email_reply(target, body)
                    send(owner, f"✅ Письмо отправлено: {target}")
                except Exception as exc:
                    send(owner, f"❌ Ошибка: {type(exc).__name__}")
            else:
                send(owner, "Формат: /email адрес@mail.ru текст")
        else:
            send(owner, "Неизвестная команда. /start")
    return owner


def main() -> int:
    if not TOKEN:
        log("TG_TOKEN is empty")
        return 2
    state = load_state()
    owner = telegram_watch(state)
    if owner:
        try:
            email_watch(state, owner)
        except Exception as exc:
            log(f"email watch failed: {type(exc).__name__}: {exc}")
        try:
            spam_watch(state, owner)
        except Exception as exc:
            log(f"spam watch failed: {type(exc).__name__}: {exc}")
    else:
        log("owner not registered yet — waiting for /start")
    save_state(state)
    log(f"done: owner={state.get('owner_chat_id')} emails={state.get('emails')} last_uid={state.get('last_uid')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
