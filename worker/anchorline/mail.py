"""Gmail over IMAP (read) and SMTP (send)."""
from __future__ import annotations

import imaplib
import re
import smtplib
from dataclasses import dataclass
from email import message_from_bytes
from email.message import EmailMessage
from email.utils import parseaddr
from typing import List, Optional


@dataclass
class Inbound:
    uid: bytes
    message_id: str
    from_addr: str
    subject: str
    body: str
    auth_failed: bool  # SPF/DKIM/DMARC explicitly failed according to Gmail's header


def _body(msg) -> str:
    part = None
    for p in msg.walk() if msg.is_multipart() else [msg]:
        if p.get_content_type() == "text/plain":
            part = p
            break
    if part is None:
        for p in msg.walk() if msg.is_multipart() else [msg]:
            if p.get_content_type() == "text/html":
                part = p
                break
    if part is None:
        return ""
    text = (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", "replace")
    if part.get_content_type() == "text/html":
        text = re.sub(r"<[^>]+>", " ", text)
    return text[:4000]


def fetch_unseen(address: str, app_password: str, limit: int = 20) -> List[Inbound]:
    out: List[Inbound] = []
    box = imaplib.IMAP4_SSL("imap.gmail.com", 993)
    try:
        box.login(address, app_password)
        box.select("INBOX")
        _, data = box.search(None, "UNSEEN")
        for uid in data[0].split()[-limit:]:
            _, parts = box.fetch(uid, "(BODY.PEEK[])")
            msg = message_from_bytes(parts[0][1])
            auth = (msg.get("Authentication-Results") or "").lower()
            out.append(Inbound(
                uid=uid,
                message_id=(msg.get("Message-ID") or "").strip(),
                from_addr=parseaddr(msg.get("From") or "")[1].lower(),
                subject=str(msg.get("Subject") or "")[:200],
                body=_body(msg),
                auth_failed=bool(re.search(r"\b(spf|dkim|dmarc)=(fail|softfail)", auth)),
            ))
    finally:
        try:
            box.logout()
        except Exception:
            pass
    return out


def mark_seen(address: str, app_password: str, uids: List[bytes]) -> None:
    if not uids:
        return
    box = imaplib.IMAP4_SSL("imap.gmail.com", 993)
    try:
        box.login(address, app_password)
        box.select("INBOX")
        for uid in uids:
            box.store(uid, "+FLAGS", "\\Seen")
    finally:
        try:
            box.logout()
        except Exception:
            pass


def send_mail(address: str, app_password: str, to: str, subject: str, body: str,
              in_reply_to: Optional[str] = None) -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = address, to, subject
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body)
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as s:
        s.starttls()
        s.login(address, app_password)
        s.send_message(msg)
