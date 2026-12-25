"""Email notifications about anomalies.

Uses only the standard library (smtplib). SMTP settings live in the ``settings``
table and are edited by the administrator. Sending never blocks saving a
reading: anomaly emails are dispatched in a daemon thread.
"""

from __future__ import annotations

import logging
import re
import smtplib
import ssl
import threading
from email.message import EmailMessage
from email.utils import parseaddr

logger = logging.getLogger(__name__)
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
SPLIT_RE = re.compile(r"[,;\s]+")

DEFAULTS = {
    "smtp_host": "",
    "smtp_port": "587",
    "smtp_security": "starttls",
    "smtp_user": "",
    "smtp_password": "",
    "smtp_from": "",
    "alert_recipients": "",
}


def valid_email(value: str) -> bool:
    text = (value or "").strip()
    if ".." in text or text.startswith(".") or "@." in text:
        return False
    return bool(EMAIL_RE.match(text))


def valid_sender(value: str) -> bool:
    """Allow either a plain address or the usual ``Name <address>`` form."""
    text = (value or "").strip()
    if not text or "\r" in text or "\n" in text:
        return False
    if valid_email(text):
        return True
    name, address = parseaddr(text)
    return bool(name and address and text.endswith(">") and valid_email(address))


def split_recipients(raw: str) -> list[str]:
    """Return valid unique addresses from a comma/semicolon/space separated list."""
    result: list[str] = []
    for part in SPLIT_RE.split(raw or ""):
        address = part.strip()
        if address and valid_email(address) and address not in result:
            result.append(address)
    return result


def invalid_recipients(raw: str) -> list[str]:
    return [
        part.strip()
        for part in SPLIT_RE.split(raw or "")
        if part.strip() and not valid_email(part)
    ]


def get_settings(db) -> dict:
    rows = db.execute(
        "SELECT key, value FROM settings WHERE key LIKE 'smtp_%' OR key = 'alert_recipients'"
    ).fetchall()
    data = {row["key"]: row["value"] for row in rows}
    config = {key: data.get(key, default) for key, default in DEFAULTS.items()}
    config["host"] = config["smtp_host"].strip()
    config["user"] = config["smtp_user"].strip()
    config["password"] = config["smtp_password"]
    config["sender"] = config["smtp_from"].strip()
    config["security"] = config["smtp_security"] if config["smtp_security"] in (
        "starttls",
        "ssl",
        "none",
    ) else "starttls"
    try:
        config["port"] = int(str(config["smtp_port"]).strip() or "587")
    except (TypeError, ValueError):
        config["port"] = 587
    config["recipients_raw"] = config["alert_recipients"]
    config["recipients"] = split_recipients(config["alert_recipients"])
    return config


def send_email(
    config: dict,
    recipients,
    subject: str,
    body: str,
    timeout: int = 10,
) -> tuple[bool, str]:
    """Send a plain-text email; return (ok, human-readable status)."""
    if isinstance(recipients, str):
        addresses = split_recipients(recipients)
    else:
        addresses = [a for a in recipients if valid_email(a)]
    if not config.get("host"):
        return False, "SMTP не настроен: укажите сервер."
    if not addresses:
        return False, "Не указаны получатели писем."

    sender = config.get("sender") or config.get("user") or "meter@localhost"
    # SMTP needs the bare address in MAIL FROM; the display name stays in From.
    envelope_sender = parseaddr(sender)[1] or sender
    try:
        message = EmailMessage()
        message["Subject"] = " ".join(str(subject).splitlines())
        message["From"] = sender
        message["To"] = ", ".join(addresses)
        message.set_content(body)
    except Exception as exc:
        return False, f"Ошибка формирования письма: {exc}"

    server = None
    try:
        if config.get("security") == "ssl":
            context = ssl.create_default_context()
            server = smtplib.SMTP_SSL(
                config["host"], config["port"], timeout=timeout, context=context
            )
        else:
            server = smtplib.SMTP(config["host"], config["port"], timeout=timeout)
        if config.get("security") == "starttls":
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
        if config.get("user"):
            server.login(config["user"], config.get("password", ""))
        server.send_message(message, from_addr=envelope_sender, to_addrs=addresses)
        return True, f"Письмо отправлено: {', '.join(addresses)}"
    except Exception as exc:  # network/auth errors should never crash the request
        return False, f"Ошибка отправки письма: {exc}"
    finally:
        if server is not None:
            try:
                server.quit()
            except Exception:
                pass


def _anomaly_message(config: dict, device: dict, events: list[dict]) -> tuple[str, str]:
    serial = device["serial"]
    subject = f"Аномалия показаний: {serial}"
    lines = [
        f"Прибор: {serial}",
        f"Тип: {'вода' if device['kind'] == 'water' else 'электроэнергия'}",
        f"Место установки: {device['location']}",
        "",
        "Обнаружены аномалии:",
    ]
    for event in events:
        lines.append(
            f"- {event['reading_at']}: показание {float(event['value']):.10g} — {event['message']}"
        )
    lines += ["", "Это автоматическое уведомление системы «Счётчики.online»."]
    return subject, "\n".join(lines)


def notify_anomaly(
    db,
    device_id: int,
    events: list[dict],
    background: bool = True,
) -> tuple[bool, str]:
    """Send an anomaly email to the device owner and configured recipients."""
    if not events:
        return False, "Нет новых аномалий для отправки."
    config = get_settings(db)
    if not config["host"]:
        return False, "SMTP не настроен."
    device = db.execute(
        """SELECT d.id, d.serial, d.location, d.kind, u.email AS owner_email
           FROM devices d JOIN users u ON u.id = d.owner_id WHERE d.id = ?""",
        (device_id,),
    ).fetchone()
    if device is None:
        return False, "Прибор не найден."
    recipients = list(config["recipients"])
    owner_email = (device["owner_email"] or "").strip()
    if owner_email and valid_email(owner_email) and owner_email not in recipients:
        recipients.insert(0, owner_email)
    if not recipients:
        return False, "Не указаны получатели писем."
    subject, body = _anomaly_message(config, device, events)
    if background:
        def _send_logged() -> None:
            try:
                ok, status = send_email(config, recipients, subject, body)
            except Exception as exc:  # never let a daemon thread fail silently
                logger.warning("Background anomaly email crashed: %s", exc)
                return
            if not ok:
                logger.warning("Background anomaly email failed: %s", status)

        thread = threading.Thread(target=_send_logged, daemon=True)
        thread.start()
        return True, "Письмо об аномалии поставлено в очередь."
    return send_email(config, recipients, subject, body)
