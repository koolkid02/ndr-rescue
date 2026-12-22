"""A confident opt_out from the model is a real STOP; an unsure one pauses the conversation for the desk.

Also: yes/no words count as an answer only when we asked a yes/no question ("the size is wrong" is not a no).
"""

from __future__ import annotations

from app.llm.guarded import GuardedClassifier
from tests.fakes import FakeClassifier
from tests.integration.helpers import AWB, Env

LEAVE = {"in peace": "opt_out", "take it away": "refusal"}


def sure(conf: float) -> GuardedClassifier:
    return GuardedClassifier(FakeClassifier(LEAVE, confidence=conf))


def handoffs(e: Env) -> list[str]:
    return [r[0] for r in e.app.state.conn.execute("SELECT reason FROM handoffs")]


def test_a_confident_model_opt_out_is_a_real_stop() -> None:
    e = Env(lang="en", classifier=sure(0.95))
    cid = e.start()["conversation_id"]
    out = e.say(cid, "please just leave me in peace")
    assert len(out) == 1  # exactly one acknowledgement
    assert e.fake.opt_outs(AWB) == 1  # written to the TMS, once
    assert e.say(cid, "tomorrow evening") == []  # and never a message after it
    assert e.app.state.conn.execute("SELECT count(*) FROM opt_outs").fetchone()[0] == 1  # the local block
    assert handoffs(e) == []  # not a desk case: it is closed


def test_a_confident_opt_out_stays_blocked_when_the_chat_is_started_again() -> None:
    e = Env(lang="en", classifier=sure(0.95))
    cid = e.start()["conversation_id"]
    e.say(cid, "please just leave me in peace")
    assert e.start()["messages"] == []  # opted out: no opening


def test_an_unsure_model_opt_out_pauses_and_flags_the_desk_without_a_tms_write() -> None:
    for conf in (0.7, 0.4):  # above and below the confidence floor
        e = Env(lang="en", classifier=sure(conf))
        cid = e.start()["conversation_id"]
        assert e.say(cid, "please just leave me in peace") == []  # no more automatic messages
        assert e.fake.opt_outs(AWB) == 0 and e.fake.posts() == []
        assert handoffs(e) == ["llm_suspects_opt_out"], conf
        assert e.say(cid, "tomorrow evening") == []  # paused until the desk acts


def test_a_failed_model_call_never_stops_anyone() -> None:
    e = Env(lang="en", classifier=GuardedClassifier(FakeClassifier(LEAVE, status="timeout")))
    cid = e.start()["conversation_id"]
    assert e.say(cid, "please just leave me in peace")  # a clarifying reply, nothing written
    assert e.fake.opt_outs(AWB) == 0 and handoffs(e) == []


def test_wrong_in_a_sentence_is_not_a_no_when_we_asked_no_yes_no_question() -> None:
    clf = FakeClassifier(LEAVE)
    e = Env(lang="en", classifier=clf)
    cid = e.start()["conversation_id"]
    out = e.say(cid, "the size is wrong for me, take it away")
    assert len(clf.seen) == 1  # it reached the model
    assert "go back to the seller" in out[0] and e.fake.rtos(AWB) == 0  # proposed, not written


def test_no_is_still_an_answer_when_we_did_ask_yes_or_no() -> None:
    e = Env(lang="en", classifier=FakeClassifier(LEAVE))
    cid = e.start()["conversation_id"]
    assert "Shall I book" in e.say(cid, "tomorrow evening")[0]
    out = e.say(cid, "no, that is wrong")  # we asked "yes to confirm or no": this is a no
    assert "Shall I book" not in out[0] and e.fake.posts() == []
