"""Outgoing SMTP acceptance, sent-message evidence, IMAP timeout and bounce handling. Fakes only: nothing is sent."""
import imaplib
import json
import smtplib
from types import SimpleNamespace

import pytest

from anchorline import mail as mailmod
from anchorline import main as app
from anchorline.config import load_config
from tests.test_run import BUY, ENV, FakeAlpaca, FakeSheets, mail, make_deps

SQUAD = "squad_1@pg27.mesaschool.co"
ME = "aahanmukherjee95@gmail.com"


# ---------------------------------------------------------------- SMTP

class FakeSMTP:
    instances = []
    refused = {}

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.timeout, self.calls, self.msg = host, port, timeout, [], None
        FakeSMTP.instances.append(self)

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def starttls(self): self.calls.append("starttls")
    def login(self, u, p): self.calls.append(("login", u))

    def send_message(self, msg):
        self.calls.append("send"); self.msg = msg
        return dict(FakeSMTP.refused)


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.instances, FakeSMTP.refused = [], {}
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    return FakeSMTP


def test_send_mail_uses_starttls_587_timeout_login_then_send_in_that_order(smtp):
    mid = mailmod.send_mail(ME, "pw", SQUAD, "Subject", "Body")
    [s] = smtp.instances
    assert (s.host, s.port, s.timeout) == ("smtp.gmail.com", 587, 30)
    assert s.calls == ["starttls", ("login", ME), "send"]
    assert s.msg["From"] == ME and s.msg["To"] == SQUAD and s.msg["Subject"] == "Subject"


def test_send_mail_returns_the_message_id_it_put_on_the_message(smtp):
    mid = mailmod.send_mail(ME, "pw", SQUAD, "S", "B")
    assert mid.startswith("<") and mid.endswith("@gmail.com>") and smtp.instances[0].msg["Message-ID"] == mid


def test_replies_are_threaded(smtp):
    mailmod.send_mail(ME, "pw", SQUAD, "Re: PAUSE", "ok", in_reply_to="<orig@x>")
    m = smtp.instances[0].msg
    assert m["In-Reply-To"] == "<orig@x>" and m["References"] == "<orig@x>"


def test_a_refused_recipient_raises_instead_of_looking_sent(smtp):
    smtp.refused = {SQUAD: (550, b"no such user")}
    with pytest.raises(smtplib.SMTPRecipientsRefused):
        mailmod.send_mail(ME, "pw", SQUAD, "S", "B")


def test_smtp_login_failure_propagates(monkeypatch):
    class Bad(FakeSMTP):
        def login(self, u, p): raise smtplib.SMTPAuthenticationError(535, b"bad credentials")
    monkeypatch.setattr(smtplib, "SMTP", Bad)
    with pytest.raises(smtplib.SMTPAuthenticationError):
        mailmod.send_mail(ME, "pw", SQUAD, "S", "B")


# ---------------------------------------------------------------- IMAP timeout

def test_imap_connections_have_a_timeout(monkeypatch):
    seen = []
    class Box:
        def __init__(self, host, port, timeout=None): seen.append(timeout)
        def login(self, *a): pass
        def select(self, *a): pass
        def search(self, *a): return "OK", [b""]
        def store(self, *a): pass
        def logout(self): pass
    monkeypatch.setattr(imaplib, "IMAP4_SSL", Box)
    assert mailmod.fetch_unseen(ME, "pw") == []
    mailmod.mark_seen(ME, "pw", [b"1"])
    assert seen == [30, 30]


# ---------------------------------------------------------------- sent-message evidence rows

def run(mails=None, llm=BUY, mail_send=None, alpaca=None):
    cfg = load_config(ENV)
    sheets = FakeSheets()
    deps, sent = make_deps(sheets, alpaca or FakeAlpaca(), llm, mails=mails)
    if mail_send:
        deps.mail_send = mail_send
    app.run_trade(cfg, deps)
    return cfg, deps, sheets, sent


def rows(sheets, kind):
    return [r for r in sheets.tabs["Reports"] if r["kind"] == kind]


def test_accepted_acknowledgement_is_recorded_with_message_id_recipient_and_subject():
    sent = []
    def send(to, subject, body, in_reply_to=None):
        sent.append((to, subject, in_reply_to)); return "<ack-1@gmail.com>"
    _, _, sheets, _ = run(mails=[mail(SQUAD, "PAUSE", mid="<cmd>")], mail_send=send)
    [r] = rows(sheets, "email_sent")
    p = json.loads(r["payload"])
    assert p == {"message_id": "<ack-1@gmail.com>", "to": SQUAD, "subject": "Re: PAUSE", "purpose": "command_ack"}
    assert sent == [(SQUAD, "Re: PAUSE", "<cmd>")]


def test_a_failed_send_records_an_error_and_no_sent_row():
    def boom(*a, **k): raise smtplib.SMTPRecipientsRefused({SQUAD: (550, b"x")})
    _, _, sheets, _ = run(mails=[mail(SQUAD, "PAUSE", mid="<c>")], mail_send=boom)
    assert rows(sheets, "email_sent") == []
    assert any(r["kind"] == "error" and "smtp_reply" in r["message"] for r in sheets.tabs["Reports"])


def test_daily_report_records_sent_row_and_stores_the_message_id_in_the_daily_row():
    cfg = load_config(ENV)
    sheets = FakeSheets()
    deps, _ = make_deps(sheets, FakeAlpaca(), BUY)
    deps.mail_send = lambda to, subject, body, **k: "<rep-1@gmail.com>"
    app.run_report(cfg, deps, force=True)
    [daily] = rows(sheets, "daily")
    assert json.loads(daily["payload"])["message_id"] == "<rep-1@gmail.com>"
    [sent] = rows(sheets, "email_sent")
    assert json.loads(sent["payload"])["purpose"] == "daily_report" and json.loads(sent["payload"])["to"] == SQUAD


def test_report_that_fails_to_send_writes_no_daily_row():
    cfg = load_config(ENV)
    sheets = FakeSheets()
    deps, _ = make_deps(sheets, FakeAlpaca(), BUY)
    deps.mail_send = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("smtp down"))
    app.run_report(cfg, deps, force=True)
    assert rows(sheets, "daily") == [] and rows(sheets, "email_sent") == []


def test_guardrail_alert_is_recorded_as_sent():
    def cheap(deps):
        deps.alpaca.latest_prices = lambda syms: {s: 6000.0 for s in syms}
    cfg = load_config(ENV)
    sheets = FakeSheets()
    deps, sent = make_deps(sheets, FakeAlpaca(), BUY)
    cheap(deps)
    app.run_trade(cfg, deps)
    assert [json.loads(r["payload"])["purpose"] for r in rows(sheets, "email_sent")] == ["guardrail_alert"]


# ---------------------------------------------------------------- bounces

GMAIL_DSN = ("Your message wasn't delivered to squad_1@pg27.mesaschool.co because the address couldn't be found, "
             "or is unable to receive mail.\n\nThe response was:\n550 5.1.1 The email account that you tried to reach does not exist.\n"
             "Final-Recipient: rfc822; squad_1@pg27.mesaschool.co\n")


def bounce(mid="<dsn-1>", sender="mailer-daemon@googlemail.com", subject="Delivery Status Notification (Failure)", body=GMAIL_DSN):
    return SimpleNamespace(uid=b"9", message_id=mid, from_addr=sender, subject=subject, body=body, auth_failed=False)


def test_bounce_is_recorded_as_a_warning_with_recipient_and_reason():
    _, _, sheets, sent = run(mails=[bounce()])
    [r] = rows(sheets, "email_bounce")
    p = json.loads(r["payload"])
    assert r["level"] == "warn" and p["recipient"] == SQUAD and "wasn't delivered" in p["reason"]
    assert sent == [] and not rows(sheets, "email_ignored") and not rows(sheets, "email_seen")


def test_bounce_is_never_treated_as_a_command_or_acknowledged():
    _, deps, sheets, sent = run(mails=[bounce(subject="PAUSE", body="PAUSE")])  # from mailer-daemon, subject PAUSE
    assert rows(sheets, "setting") == [] and sent == []


@pytest.mark.parametrize("sender,subject", [
    ("mailer-daemon@googlemail.com", "Anything"), ("postmaster@pg27.mesaschool.co", "x"),
    ("someone@x.com", "Undeliverable: Anchorline report"), ("someone@x.com", "Mail delivery failed: returning message to sender"),
    ("someone@x.com", "Returned mail: see transcript for details")])
def test_bounce_classification(sender, subject):
    assert mailmod.is_bounce(sender, subject)


@pytest.mark.parametrize("sender,subject", [
    (SQUAD, "PAUSE"), ("karthik@x.com", "Re: report"), ("a@b.com", "Delivery of your order")])
def test_ordinary_mail_is_not_a_bounce(sender, subject):
    assert not mailmod.is_bounce(sender, subject)


def test_authorised_sender_is_never_classified_as_a_bounce():
    _, _, sheets, sent = run(mails=[mail(SQUAD, "Delivery failure", "PAUSE", mid="<z>")])
    assert rows(sheets, "email_bounce") == [] and rows(sheets, "setting")  # handled as a command, not a bounce


def test_the_same_bounce_is_not_recorded_twice():
    cfg = load_config(ENV)
    sheets = FakeSheets()
    d1, _ = make_deps(sheets, FakeAlpaca(), BUY, mails=[bounce()])
    app.run_trade(cfg, d1)
    d2, _ = make_deps(sheets, FakeAlpaca(), BUY, mails=[bounce()])
    app.run_trade(cfg, d2)
    assert len(rows(sheets, "email_bounce")) == 1


def test_bounce_details_handles_unparseable_bodies_without_raising():
    assert mailmod.bounce_details("", ME) == {"recipient": "", "reason": ""}
    assert mailmod.bounce_details("garbage \x00 text", ME)["recipient"] == ""
    d = mailmod.bounce_details("Message to %s failed. bob@example.org mailbox full" % ME, ME)
    assert d["recipient"] == "bob@example.org" and "full" in d["reason"]


def test_bounce_is_marked_seen_so_it_is_not_refetched():
    seen = []
    cfg = load_config(ENV)
    deps, _ = make_deps(FakeSheets(), FakeAlpaca(), BUY, mails=[bounce()])
    deps.mail_mark_seen = lambda uids: seen.extend(uids)
    app.run_trade(cfg, deps)
    assert seen == [b"9"]


def test_a_bounce_does_not_stop_trading_logic():
    _, deps, sheets, _ = run(mails=[bounce()])
    assert deps.alpaca.orders == [("AAPL", 25, "buy")]
