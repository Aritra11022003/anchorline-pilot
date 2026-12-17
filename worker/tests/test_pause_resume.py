"""PAUSE / RESUME end to end through run_trade with the real inbox code. Fakes only: no email is sent, no network.

These prove the code path. They are NOT the live evaluator-originated test, which is still pending.
"""
import dataclasses
import imaplib
import json
from datetime import datetime, timezone

import pytest

from anchorline import main as app
from anchorline import mail as mailmod
from anchorline.config import load_config
from tests.test_run import BUY, ENV, FakeAlpaca, FakeSheets, URL, mail, make_deps

SQUAD = "squad_1@pg27.mesaschool.co"
NOOP = '{"pause": null}'  # what the model returns when a free-text mail holds no setting


def one_pass(sheets=None, alpaca=None, mails=None, llm=BUY, cfg=None, deps_patch=None):
    cfg = cfg or load_config(ENV)
    sheets, alpaca = sheets or FakeSheets(), alpaca or FakeAlpaca()
    deps, sent = make_deps(sheets, alpaca, llm, mails=mails)
    if deps_patch:
        deps_patch(deps)
    app.run_trade(cfg, deps)
    return sheets, alpaca, sent


def kinds(sheets, kind):
    return [r for r in sheets.tabs["Reports"] if r["kind"] == kind]


def paused_flag(sheets):
    rows = kinds(sheets, "setting")
    return json.loads(rows[-1]["payload"])["paused"] if rows else None


# ---------------------------------------------------------------- valid PAUSE

@pytest.mark.parametrize("subject,body", [
    ("PAUSE", ""), ("pause", ""), ("Pause.", ""), ("Re: PAUSE", ""), ("Please pause trading", ""),
    ("Instruction", "PAUSE"), ("Instruction", "thanks,\nKarthik\n\npause\n"), ("Instruction", "Pause new entries!"),
])
def test_valid_pause_is_recognised_persisted_acknowledged_and_enforced(subject, body):
    sheets, alpaca, sent = one_pass(mails=[mail(SQUAD, subject, body, mid="<p1>")], llm=BUY)
    assert paused_flag(sheets) is True
    [seen] = kinds(sheets, "email_seen")
    assert json.loads(seen["payload"])["message_id"] == "<p1>" and json.loads(seen["payload"])["applied"]
    assert len(sent) == 1 and sent[0][0] == SQUAD and "PAUSED" in sent[0][2]
    assert alpaca.orders == []  # the model proposed a buy; PAUSE stopped it
    assert any("paused" in r["reason"] for r in sheets.tabs["Decisions"] if r["action"] == "no_trade")
    assert sheets.tabs["Costs"] == []  # entries step stopped before any model call


def test_acknowledgement_is_threaded_to_the_command_and_goes_only_to_the_authorised_address():
    sheets, alpaca, sent = one_pass(mails=[mail(SQUAD, "PAUSE", mid="<thread-1>")])
    assert sent[0][0] == SQUAD and "Re: PAUSE" == sent[0][1]


def test_pause_persists_across_later_passes_with_no_new_mail():
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    one_pass(sheets, alpaca, mails=[mail(SQUAD, "PAUSE", mid="<p1>")])
    one_pass(sheets, alpaca, mails=[])
    one_pass(sheets, alpaca, mails=[])
    assert alpaca.orders == [] and len(kinds(sheets, "setting")) == 1


def test_pause_is_applied_even_when_the_market_is_closed_and_still_acknowledged():
    sheets, alpaca, sent = one_pass(alpaca=FakeAlpaca(is_open=False), mails=[mail(SQUAD, "PAUSE", mid="<c>")])
    assert paused_flag(sheets) is True and len(sent) == 1 and alpaca.orders == []


# ---------------------------------------------------------------- pause keeps exits working

def _position_deps(deps_alpaca, price, entry="200", last_date="2026-12-14"):
    deps_alpaca.positions = lambda: [{"symbol": "AAPL", "qty": "25", "avg_entry_price": entry,
                                      "current_price": str(price), "market_value": str(25 * price)}]


def _open_trade(sheets, date_et="2026-12-14"):
    sheets.append("Trades", {"trade_id": "t1", "symbol": "AAPL", "side": "buy", "date_et": date_et, "qty": 25,
                             "price": 200, "source": "sec_edgar_earnings", "news_url": URL, "reason": "x"})


def test_pause_blocks_new_entries_but_the_stop_loss_exit_still_runs():
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    _open_trade(sheets, "2026-12-15")
    _position_deps(alpaca, 180.0)  # -10%: stop loss
    sheets, alpaca, sent = one_pass(sheets, alpaca, mails=[mail(SQUAD, "PAUSE", mid="<p>")])
    assert [o[2] for o in alpaca.orders] == ["sell"]  # exit ran, no buy
    assert [t["exit_reason"] for t in sheets.tabs["Trades"] if t["side"] == "sell"] == ["stop_loss"]


def test_pause_blocks_new_entries_but_the_third_session_exit_still_runs():
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    _open_trade(sheets, "2026-12-14")
    _position_deps(alpaca, 210.0)
    def later(deps):
        deps.now = lambda: datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)  # third session after 14 Dec
    sheets, alpaca, _ = one_pass(sheets, alpaca, mails=[mail(SQUAD, "PAUSE", mid="<p>")], deps_patch=later)
    assert [o[2] for o in alpaca.orders] == ["sell"]
    assert [t["exit_reason"] for t in sheets.tabs["Trades"] if t["side"] == "sell"] == ["time_exit"]


def test_already_paused_state_still_runs_exits_on_later_passes():
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    one_pass(sheets, alpaca, mails=[mail(SQUAD, "PAUSE", mid="<p>")])
    _open_trade(sheets, "2026-12-15")
    _position_deps(alpaca, 170.0)
    one_pass(sheets, alpaca, mails=[])
    assert [o[2] for o in alpaca.orders] == ["sell"]


# ---------------------------------------------------------------- RESUME

def test_resume_restores_new_entry_eligibility_and_is_acknowledged():
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    one_pass(sheets, alpaca, mails=[mail(SQUAD, "PAUSE", mid="<p>")])
    assert alpaca.orders == [] and paused_flag(sheets) is True
    sheets, alpaca, sent = one_pass(sheets, alpaca, mails=[mail(SQUAD, "RESUME", mid="<r>")])
    assert paused_flag(sheets) is False
    assert "RESUMED" in sent[0][2] and sent[0][0] == SQUAD
    assert alpaca.orders == [("AAPL", 25, "buy")]  # same pass: entries are open again, guardrails unchanged


@pytest.mark.parametrize("subject", ["RESUME", "resume", "Resume trading", "Re: RESUME", "Please resume."])
def test_resume_variants_are_recognised(subject):
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    one_pass(sheets, alpaca, mails=[mail(SQUAD, "PAUSE", mid="<p>")])
    one_pass(sheets, alpaca, mails=[mail(SQUAD, subject, mid="<r>")])
    assert paused_flag(sheets) is False


def test_resume_on_a_running_system_changes_nothing_harmful():
    sheets, alpaca, sent = one_pass(mails=[mail(SQUAD, "RESUME", mid="<r>")])
    assert paused_flag(sheets) is False and alpaca.orders == [("AAPL", 25, "buy")]


def test_resume_does_not_relax_any_guardrail():
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    one_pass(sheets, alpaca, mails=[mail(SQUAD, "PAUSE", mid="<p>")])
    low = BUY.replace("0.8", "0.5")
    sheets, alpaca, _ = one_pass(sheets, alpaca, mails=[mail(SQUAD, "RESUME", mid="<r>")], llm=low)
    assert alpaca.orders == []  # still below the 0.6 floor


def test_pause_then_resume_in_one_batch_ends_resumed_and_in_that_order():
    sheets, alpaca, sent = one_pass(mails=[mail(SQUAD, "PAUSE", mid="<a>"), mail(SQUAD, "RESUME", mid="<b>")])
    assert [json.loads(r["payload"])["paused"] for r in kinds(sheets, "setting")] == [True, False]
    assert len(sent) == 2


def test_one_mail_containing_both_words_resolves_to_pause():
    sheets, alpaca, _ = one_pass(mails=[mail(SQUAD, "Update", "PAUSE\nRESUME", mid="<x>")])
    assert paused_flag(sheets) is True and alpaca.orders == []


# ---------------------------------------------------------------- unauthorised senders

@pytest.mark.parametrize("sender", [
    "attacker@evil.com", "squad_1@pg27.mesaschool.co.evil.com", "squad_1+x@pg27.mesaschool.co",
    "squad_2@pg27.mesaschool.co", "xsquad_1@pg27.mesaschool.co", "karthik@pg27.mesaschool.co", ""])
def test_other_senders_cannot_pause_and_get_no_reply(sender):
    sheets, alpaca, sent = one_pass(mails=[mail(sender, "PAUSE", mid="<e>")])
    assert paused_flag(sheets) is None and sent == []
    assert alpaca.orders == [("AAPL", 25, "buy")]  # the system carried on
    assert "ignored" in kinds(sheets, "email_ignored")[0]["message"]
    assert not kinds(sheets, "email_seen")


def test_squad_1_mail_that_fails_authentication_is_ignored():
    m = mail(SQUAD, "PAUSE", mid="<spoof>")
    m.auth_failed = True
    sheets, alpaca, sent = one_pass(mails=[m])
    assert paused_flag(sheets) is None and sent == [] and kinds(sheets, "email_ignored")


def test_ignored_and_handled_mail_are_all_marked_seen():
    seen = []
    cfg = load_config(ENV)
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    deps, _ = make_deps(sheets, alpaca, BUY, mails=[mail("attacker@evil.com", "PAUSE", mid="<a>"),
                                                    mail(SQUAD, "PAUSE", mid="<b>")])
    deps.mail_mark_seen = lambda uids: seen.extend(uids)
    app.run_trade(cfg, deps)
    assert len(seen) == 2


def test_allowlist_comes_from_config_and_is_not_widened_by_this_flow():
    cfg = load_config(ENV)
    assert cfg.command_from == SQUAD
    assert load_config(dict(ENV, COMMAND_FROM="SQUAD_1@PG27.MESASCHOOL.CO")).command_from == SQUAD  # case only


# ---------------------------------------------------------------- malformed / ambiguous

@pytest.mark.parametrize("subject,body", [
    ("", ""), ("PAUSEE", ""), ("Hello", "please look at this"), ("do not pause yet", ""), ("pause?", "")])
def test_malformed_or_ambiguous_commands_change_nothing_and_say_so(subject, body):
    sheets, alpaca, sent = one_pass(mails=[mail(SQUAD, subject, body, mid="<m>")], llm=NOOP)
    assert paused_flag(sheets) is None
    assert sent and "Nothing was changed" in sent[0][2]
    assert kinds(sheets, "email_seen")  # handled and recorded, not silently dropped


def test_quoted_text_cannot_issue_a_command():
    sheets, alpaca, sent = one_pass(mails=[mail(SQUAD, "Thanks", "Thanks for the report.\n> RESUME\n> PAUSE", mid="<q>")],
                                    llm=NOOP)
    assert paused_flag(sheets) is None


def test_garbage_model_extraction_changes_nothing():
    sheets, alpaca, sent = one_pass(mails=[mail(SQUAD, "hello", "blah", mid="<g>")], llm="not json at all")
    assert paused_flag(sheets) is None and kinds(sheets, "email_rejected")


def test_pause_combined_with_a_hard_rule_request_pauses_and_rejects_the_rest():
    sheets, alpaca, sent = one_pass(mails=[mail(SQUAD, "PAUSE", "and use leverage", mid="<h>")])
    assert paused_flag(sheets) is True and "Not applied" in sent[0][2]


def test_hard_guardrails_cannot_be_loosened_with_the_same_mail_as_pause():
    sheets, alpaca, sent = one_pass(mails=[mail(SQUAD, "PAUSE", "confidence threshold 0.3\nmax entries per day 9", mid="<h>")])
    s = json.loads(kinds(sheets, "setting")[-1]["payload"])
    assert s["paused"] is True and s["confidence_threshold"] == 0.6 and s["max_entries_per_day"] == 4


# ---------------------------------------------------------------- duplicates and failures

def test_the_same_message_in_one_batch_is_applied_and_acknowledged_once():
    sheets, alpaca, sent = one_pass(mails=[mail(SQUAD, "PAUSE", mid="<d>"), mail(SQUAD, "PAUSE", mid="<d>")])
    assert len(kinds(sheets, "setting")) == 1 and len(sent) == 1


def test_a_message_that_was_not_marked_seen_is_not_applied_twice_on_the_next_pass():
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    def failing_mark(deps):
        deps.mail_mark_seen = lambda uids: (_ for _ in ()).throw(RuntimeError("imap down"))
    cfg = load_config(ENV)
    m = [mail(SQUAD, "PAUSE", mid="<d>")]
    d1, sent1 = make_deps(sheets, alpaca, BUY, mails=m); failing_mark(d1); app.run_trade(cfg, d1)
    d2, sent2 = make_deps(sheets, alpaca, BUY, mails=m); app.run_trade(cfg, d2)  # IMAP still shows it unseen
    assert len(kinds(sheets, "setting")) == 1 and len(sent1) == 1 and sent2 == []


def test_two_different_mails_without_message_ids_are_both_processed():
    sheets, alpaca, sent = one_pass(mails=[mail(SQUAD, "PAUSE", mid=""), mail(SQUAD, "RESUME", mid="")])
    assert [json.loads(r["payload"])["paused"] for r in kinds(sheets, "setting")] == [True, False]


def test_failed_acknowledgement_does_not_undo_the_command():
    def bad_smtp(deps):
        deps.mail_send = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("smtp down"))
    sheets, alpaca, sent = one_pass(mails=[mail(SQUAD, "PAUSE", mid="<s>")], deps_patch=bad_smtp)
    assert paused_flag(sheets) is True and alpaca.orders == []
    assert any(r["kind"] == "error" and "smtp_reply" in r["message"] for r in sheets.tabs["Reports"])


def test_imap_failure_leaves_the_current_pause_state_in_force():
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    one_pass(sheets, alpaca, mails=[mail(SQUAD, "PAUSE", mid="<p>")])
    def broken(deps):
        deps.mail_fetch = lambda: (_ for _ in ()).throw(imaplib.IMAP4.error("down"))
    one_pass(sheets, alpaca, deps_patch=broken)
    assert alpaca.orders == []  # still paused


# ---------------------------------------------------------------- inbound parsing through the real mail layer

RAW = (b"From: Karthik <SQUAD_1@PG27.MESASCHOOL.CO>\r\nTo: aahanmukherjee95@gmail.com\r\nSubject: PAUSE\r\n"
       b"Message-ID: <raw-1@x>\r\n%s\r\n\r\n\r\n")


class FakeBox:
    def __init__(self, raw):
        self.raw = raw
    def login(self, *a): pass
    def select(self, *a): pass
    def search(self, *a): return "OK", [b"1"]
    def fetch(self, uid, spec): return "OK", [(b"1", self.raw)]
    def logout(self): pass


def _fetch(monkeypatch, auth_header):
    monkeypatch.setattr(imaplib, "IMAP4_SSL", lambda *a, **k: FakeBox(RAW % auth_header))
    return mailmod.fetch_unseen("a@b", "pw")


def test_real_inbound_parsing_lowercases_the_sender_and_extracts_the_address(monkeypatch):
    [m] = _fetch(monkeypatch, b"Authentication-Results: mx.google.com; dkim=pass; spf=pass")
    assert m.from_addr == SQUAD and m.subject == "PAUSE" and not m.auth_failed
    sheets, alpaca, sent = one_pass(mails=[m])
    assert paused_flag(sheets) is True


@pytest.mark.parametrize("hdr", [b"Authentication-Results: x; spf=fail", b"Authentication-Results: x; dkim=softfail",
                                 b"Authentication-Results: x; dmarc=fail"])
def test_real_inbound_parsing_flags_failed_authentication(monkeypatch, hdr):
    [m] = _fetch(monkeypatch, hdr)
    assert m.auth_failed
    sheets, alpaca, sent = one_pass(mails=[m])
    assert paused_flag(sheets) is None and sent == []


def test_a_mail_without_message_id_is_not_mistaken_for_an_earlier_one_on_a_later_pass():
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    one_pass(sheets, alpaca, mails=[mail(SQUAD, "PAUSE", mid="")])
    one_pass(sheets, alpaca, mails=[mail(SQUAD, "RESUME", mid="")])
    assert paused_flag(sheets) is False
