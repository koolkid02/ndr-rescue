"""When the TMS cannot check a pincode, the typed address and pincode are kept and checked again (on the next
message and in the background loop). The customer is never asked again for a pincode already given. Once it is
verified the address is shown and YES is asked for."""

from __future__ import annotations

from tests.integration.helpers import AWB, Env

FULL = "Flat 302, Shanti Apartments, Sector 21, Bengaluru, pincode 560038"
DOWN_ONE_CHECK = 5  # one pincode check makes up to five attempts before it gives up


def env(remark: str = "Address incomplete, house number missing") -> tuple[Env, str]:
    e = Env(lang="en", reason="ADDRESS_ISSUE")
    e.fake.ndrs[0]["courier_remark"] = remark
    cid = e.start()["conversation_id"]
    e.say(cid, "No")  # the address on file is wrong: collect a new one
    return e, cid


def down(e: Env, checks: int) -> None:
    e.fake.inject("pincode", *["500"] * (DOWN_ONE_CHECK * checks))


def asks_for_pincode(text: str) -> bool:
    return "pincode" in text.lower() and "need" in text.lower() or "6-digit" in text.lower()


def typed(e: Env) -> tuple:  # type: ignore[type-arg]
    return e.app.state.conn.execute(
        "SELECT line1, pincode FROM pii_addresses WHERE source = 'typed'"
    ).fetchone()


def test_the_address_and_pincode_are_kept_and_never_asked_for_again_while_the_tms_is_down() -> None:
    e, cid = env()
    down(e, 3)  # the check on three messages in a row fails
    for text in (FULL, "hello?", "any news?"):
        out = " ".join(e.say(cid, text))
        assert "check" in out.lower() and not asks_for_pincode(out), out
        assert typed(e) == ("Flat 302, Shanti Apartments, Sector 21", "560038")  # kept, not dropped
    assert e.fake.address_updates(AWB) == 0  # nothing is written until the pincode is verified


def test_when_the_tms_recovers_the_next_message_shows_the_address_and_asks_for_yes() -> None:
    e, cid = env()
    down(e, 2)
    e.say(cid, FULL)
    e.say(cid, "hello?")  # still down
    out = " ".join(e.say(cid, "any update?"))  # up again: checked now
    assert "Flat 302" in out and "560038" in out and "Reply YES" in out, out
    assert e.fake.address_updates(AWB) == 0  # shown, not yet written
    done = e.say(cid, "yes")
    assert e.fake.address_updates(AWB) == 1 and e.fake.address(AWB)["pincode"] == "560038", done


def test_the_background_loop_checks_again_and_sends_the_address_to_confirm() -> None:
    e, cid = env()
    down(e, 1)
    e.say(cid, FULL)
    svc = e.app.state.service
    pushed: list[tuple[str, list[str]]] = []
    svc.on_system_message = lambda case_id, texts: pushed.append((case_id, texts))
    svc.recover()  # the TMS is up again: the loop verifies and moves the conversation on
    assert len(pushed) == 1 and pushed[0][0] == cid
    assert "Flat 302" in pushed[0][1][0] and "Reply YES" in pushed[0][1][0]
    token = svc.chat_token(cid)
    thread = [m["text"] for m in e.http.get(f"/api/chat/{token}/messages").json()["messages"]]
    assert "Reply YES" in thread[-1]  # also in the customer's chat thread
    svc.recover()
    assert len(pushed) == 1  # once only
    e.say(cid, "yes")
    assert e.fake.address_updates(AWB) == 1


def test_a_pincode_that_turns_out_not_to_be_served_is_asked_again_once_known() -> None:
    e, cid = env()
    e.fake.serviceable.discard("560038")
    down(e, 1)
    assert "check" in " ".join(e.say(cid, FULL)).lower()
    out = " ".join(e.say(cid, "hello?"))  # up: the answer is no
    assert "cannot deliver" in out
    assert typed(e)[1] is None  # the unserved pincode is dropped, so the next one is a fresh ask


def test_a_pincode_only_reply_that_could_not_be_checked_is_kept_too() -> None:
    e, cid = env("Pincode mismatch")
    down(e, 1)
    e.say(cid, "pincode 400021")  # same area as the address on file: no city needed
    out = " ".join(e.say(cid, "ok"))
    assert "108, Civil Lines" in out and "400021" in out and "Reply YES" in out, out


def test_a_newly_typed_pincode_replaces_the_unchecked_one() -> None:
    e, cid = env()
    down(e, 1)
    e.say(cid, FULL)
    out = " ".join(e.say(cid, "sorry it is pincode 400021"))
    assert "400021" in out and "Reply YES" in out and typed(e)[1] == "400021"
