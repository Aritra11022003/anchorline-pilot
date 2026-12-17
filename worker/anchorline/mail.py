"""Gmail over IMAP (read) and SMTP (send)."""
from __future__ import annotations

import imaplib
import re
import smtplib
from dataclasses import dataclass
from email import message_from_bytes
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr
from typing import List, Optional


IMAP_TIMEOUT_S = 30  # a hung IMAP connection must not stall a worker pass (and the chain) for minutes
SMTP_TIMEOUT_S = 30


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
    box = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=IMAP_TIMEOUT_S)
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
    box = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=IMAP_TIMEOUT_S)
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
              in_reply_to: Optional[str] = None) -> str:
    """Send one message over SMTP (STARTTLS, authenticated). Returns the Message-ID we assigned.

    Raises if the server refuses the recipient. "Accepted" means Gmail took the message; it says nothing about
    delivery to the recipient's inbox (see README, "Email delivery evidence").
    """
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = address, to, subject
    msg["Message-ID"] = make_msgid(domain=address.rsplit("@", 1)[-1])
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body)
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=SMTP_TIMEOUT_S) as s:
        s.starttls()
        s.login(address, app_password)
        refused = s.send_message(msg)  # {recipient: (code, reason)} for any refused recipient
    if refused:
        raise smtplib.SMTPRecipientsRefused(refused)
    return msg["Message-ID"]


# ---- delivery-failure notices (bounces) that land in the worker mailbox

_BOUNCE_SENDERS = {"mailer-daemon", "postmaster"}
_BOUNCE_SUBJECT = re.compile(r"^\s*(delivery status notification|undeliverable|mail delivery (failed|subsystem)|"
                             r"returned mail|failure notice|delivery failure)", re.I)
_ADDR = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def is_bounce(from_addr: str, subject: str) -> bool:
    local = (from_addr or "").split("@", 1)[0].lower()
    return local in _BOUNCE_SENDERS or bool(_BOUNCE_SUBJECT.match(subject or ""))


def bounce_details(body: str, own_address: str) -> dict:
    """Best-effort: which recipient failed and why. Never raises."""
    skip = {own_address.lower(), "mailer-daemon@googlemail.com", "mailer-daemon@gmail.com"}
    recipients = [a for a in _ADDR.findall(body or "") if a.lower() not in skip and not a.lower().startswith(("mailer-daemon", "postmaster"))]
    reason = ""
    for line in (body or "").splitlines():
        if re.search(r"wasn.t delivered|couldn.t be found|doesn.t exist|rejected|refused|full|blocked|unable to deliver", line, re.I):
            reason = " ".join(line.split())[:160]
            break
    return {"recipient": recipients[0].lower() if recipients else "", "reason": reason}
