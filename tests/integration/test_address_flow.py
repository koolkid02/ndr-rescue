"""Address update, end to end through the hooks: confirm what is on file, fix it if wrong, then book.

Rules under test: on an ADDRESS_ISSUE case the address on file is confirmed before anything is booked;
a message with both an address and a date fixes the address first and keeps the date; every address
write is confirmed by the customer first, checked against the TMS pincode check, written once, and
read back; two bad pincodes go to the desk; no address ever appears in a log or the trail.
"""

from __future__ import annotations

import logging

import pytest

from tests.integration.helpers import AWB, Env

FILE_ADDR = "108, Civil Lines"  # what the fake TMS holds for the shipment


def addr_env(remark: str = "Address incomplete, house number missing", lang: str = "en") -> Env:
    e = Env(lang=lang, reason="ADDRESS_ISSUE")
    e.fake.ndrs[0]["courier_remark"] = remark
    return e


def test_the_opening_shows_the_address_on_file_and_asks_if_it_is_right() -> None:
    e = addr_env()
    text = e.start()["messages"][0]["text"]
    assert FILE_ADDR in text and "Reply YES if it is correct" in text and "Reply STOP to opt out" in text


def test_confirming_the_address_then_booking() -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    out = e.say(cid, "Yes, correct")
    assert "address is confirmed" in out[0] and "Which day" in out[1]
    assert e.fake.address_updates(AWB) == 0  # confirmed as it is: nothing to write
    assert "Shall I book" in e.say(cid, "Tomorrow evening")[0]
    e.say(cid, "Yes")
    assert e.fake.next_attempt(AWB) == ("2026-12-22", "evening")


def test_a_date_before_the_address_is_confirmed_asks_for_the_address_first_and_keeps_the_date() -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    first = e.say(cid, "Deliver tomorrow in the evening please")  # a booking claim on an address case
    assert "Before I book" in first[0] and FILE_ADDR in first[0] and e.fake.posts() == []
    second = e.say(cid, "Yes")
    assert "address is confirmed" in second[0] and "Tue 22 Dec" in second[1] and "Shall I book" in second[1]
    e.say(cid, "Yes")
    assert e.fake.next_attempt(AWB) == ("2026-12-22", "evening")


def test_not_correct_means_fix_it_first_then_book() -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    ask = e.say(cid, "No, that is wrong")
    assert "house or flat number" in ask[0]  # the courier remark decided what to ask for
    shown = e.say(cid, "Flat 302, Shanti Apartments, Sector 21")
    assert "update your delivery address to" in shown[0] and "Flat 302" in shown[0]
    assert e.fake.address_updates(AWB) == 0  # shown, not written
    done = e.say(cid, "Yes")
    assert "address is updated" in done[0] and "Which day" in done[1]
    assert e.fake.address(AWB)["line1"].startswith("Flat 302") and e.fake.address_updates(AWB) == 1
    e.say(cid, "tomorrow evening")
    e.say(cid, "yes")
    assert e.fake.next_attempt(AWB) == ("2026-12-22", "evening")


def test_address_and_date_in_one_message_address_first_then_the_kept_date_is_booked() -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    out = e.say(
        cid,
        "Tomorrow evening please. Address: Flat 12, Gandhi Nagar, near SBI ATM, Bengaluru, pincode 560038",
    )
    assert "update your delivery address" in out[0] and e.fake.posts() == []
    after = e.say(cid, "Yes")
    assert "address is updated" in after[0] and "Tue 22 Dec" in after[1] and "Shall I book" in after[1]
    e.say(cid, "Yes")
    assert e.fake.address(AWB)["pincode"] == "560038" and e.fake.next_attempt(AWB) == (
        "2026-12-22",
        "evening",
    )


def test_only_the_pincode_is_asked_for_when_the_courier_said_pincode_mismatch() -> None:
    e = addr_env("Pincode mismatch")
    cid = e.start()["conversation_id"]
    assert "6-digit pincode" in e.say(cid, "No")[0]
    out = e.say(cid, "It is 400021")  # same first three digits as the pincode on file: same city
    assert "update your delivery address to" in out[0] and FILE_ADDR in out[0] and "400021" in out[0]
    e.say(cid, "Yes")
    assert e.fake.address(AWB)["line1"] == FILE_ADDR and e.fake.address(AWB)["pincode"] == "400021"
    assert e.fake.address(AWB)["city"] == "Mumbai"  # unchanged: the city on file is still right


def test_the_city_is_asked_for_when_the_new_pincode_starts_differently() -> None:
    e = addr_env("Pincode mismatch")  # on file: Mumbai 400013
    cid = e.start()["conversation_id"]
    e.say(cid, "No")
    ask = e.say(cid, "It is 560038")  # 560 vs 400: another city, so the city on file cannot be trusted
    assert "the city" in ask[0] and e.fake.address_updates(AWB) == 0
    shown = e.say(cid, "Bengaluru")
    assert (
        "update your delivery address to" in shown[0] and "Bengaluru" in shown[0] and "Mumbai" not in shown[0]
    )
    e.say(cid, "Yes")
    assert e.fake.address(AWB)["city"] == "Bengaluru" and e.fake.address(AWB)["pincode"] == "560038"


def test_a_city_that_is_not_on_our_list_is_taken_as_typed_and_shown_for_confirmation() -> None:
    e = addr_env("Pincode mismatch")
    cid = e.start()["conversation_id"]
    e.say(cid, "No"), e.say(cid, "560038")
    shown = e.say(cid, "Tumakuru")
    assert "Tumakuru" in shown[0] and "update your delivery address" in shown[0]


def test_yes_or_no_is_never_taken_as_the_city() -> None:
    e = addr_env("Pincode mismatch")
    cid = e.start()["conversation_id"]
    e.say(cid, "No"), e.say(cid, "560038")  # now waiting for the city
    assert "the city" in e.say(cid, "Yes")[0]  # still asking for the city, not for the pincode again
    assert e.app.state.conn.execute("SELECT COUNT(*) FROM pii_addresses WHERE city = 'Yes'").fetchone() == (
        0,
    )


def test_the_city_is_given_with_the_address_no_question_is_needed() -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    e.say(cid, "No")
    out = e.say(cid, "Flat 302, Shanti Apartments, Sector 21, Bengaluru, pincode 560038")
    assert "update your delivery address to" in out[0] and "Bengaluru" in out[0]


# ---------------------------------------------------------------- corrections before the yes, then the desk


def test_corrections_before_the_yes_are_unlimited_and_the_yes_writes_once() -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    e.say(cid, "No")
    for i in range(1, 6):  # five corrections in a row: each replaces the last, none is written
        out = e.say(cid, f"Flat {i}0{i}, Shanti Apartments, Sector 21, Bengaluru, pincode 560038")
        assert f"Flat {i}0{i}" in out[0] and "update your delivery address to" in out[0]
        assert e.fake.address_updates(AWB) == 0
    e.say(cid, "No, wrong")  # declining restarts without using up anything
    e.say(cid, "Flat 77, Lane 4, Shivaji Colony, Bengaluru, pincode 560038")
    done = e.say(cid, "Yes")
    assert "address is updated" in done[0]
    assert e.fake.address_updates(AWB) == 1 and e.fake.address(AWB)["line1"].startswith("Flat 77")


def test_any_change_after_the_write_goes_to_the_desk_with_no_second_write() -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    e.say(cid, "No"), e.say(cid, "Flat 12, Lane 4, Bengaluru, pincode 560038"), e.say(cid, "Yes")
    after = e.say(cid, "Sorry, make it Flat 99, Lane 5, Bengaluru, pincode 560038")
    assert "cannot change" in after[0]
    assert e.fake.address_updates(AWB) == 1 and e.fake.address(AWB)["line1"].startswith("Flat 12")
    assert [r[0] for r in e.app.state.conn.execute("SELECT reason FROM handoffs")] == ["address_change_limit"]


def test_a_landmark_is_asked_for_when_the_courier_asked_for_one() -> None:
    e = addr_env("Could not locate, landmark needed")
    cid = e.start()["conversation_id"]
    assert "landmark" in e.say(cid, "No")[0]
    assert "update your delivery address" in e.say(cid, "near SBI ATM")[0]


def test_a_missing_part_is_asked_for_again_and_the_parts_add_up_across_messages() -> None:
    e = addr_env("Address incomplete, house number missing")
    cid = e.start()["conversation_id"]
    e.say(cid, "No")
    assert "house or flat number" in e.say(cid, "Gandhi Nagar, near SBI ATM")[0]  # no number yet
    assert "update your delivery address" in e.say(cid, "Flat 12")[0]  # now complete


# ------------------------------------------------------------------ pincodes


def test_a_five_digit_pincode_is_refused_and_two_bad_ones_go_to_the_desk() -> None:
    e = addr_env("Pincode mismatch")
    cid = e.start()["conversation_id"]
    e.say(cid, "No")
    assert "should be 6 digits" in e.say(cid, "pincode 56003")[0]
    assert "NDR team" in e.say(cid, "pincode 5600")[0]  # the second bad one: a person takes over
    assert e.fake.address_updates(AWB) == 0
    assert [r[0] for r in e.app.state.conn.execute("SELECT reason FROM handoffs")] == ["bad_pincode_limit"]


def test_a_pincode_we_do_not_serve_is_checked_with_the_tms_not_just_the_format() -> None:
    e = addr_env("Pincode mismatch")
    cid = e.start()["conversation_id"]
    e.say(cid, "No")
    assert "cannot deliver to that pincode" in e.say(cid, "pincode 999999")[0]
    assert "the city" in e.say(cid, "pincode 560038")[0]  # one retry is fine; 560 differs from 400 on file


def test_when_the_tms_cannot_check_a_pincode_nothing_is_guessed() -> None:
    e = addr_env("Pincode mismatch")
    cid = e.start()["conversation_id"]
    e.say(cid, "No")
    e.fake.inject("pincode", *["500"] * 5)
    assert "try again" in e.say(cid, "pincode 560038")[0]  # kept, and checked again later
    assert e.fake.address_updates(AWB) == 0


def test_confirming_an_address_on_file_whose_pincode_we_cannot_serve_asks_for_a_new_pincode() -> None:
    e = addr_env("Pincode mismatch")
    e.fake.serviceable.discard("400013")  # the pincode on file is not served
    cid = e.start()["conversation_id"]
    out = e.say(cid, "Yes, that is right")
    assert "cannot deliver to that pincode" in out[0] and "pincode" in out[1]


# ------------------------------------------------------------------ writing safely


def test_a_lost_response_to_the_address_write_still_writes_once() -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    e.say(cid, "No"), e.say(cid, "Flat 302, Shanti Apartments, Sector 21, Bengaluru, pincode 560038")
    e.fake.inject("address", *["drop"] * 5)  # the write lands, every answer is lost
    assert "address is updated" in e.say(cid, "Yes")[0]
    assert e.fake.address_updates(AWB) == 1


def test_when_the_tms_stays_down_the_address_is_not_claimed_as_updated() -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    e.say(cid, "No"), e.say(cid, "Flat 302, Shanti Apartments, Sector 21, Bengaluru, pincode 560038")
    e.fake.inject("address", *["timeout"] * 5)
    e.fake.inject("shipment", *["timeout"] * 5)
    out = e.say(cid, "Yes")
    assert "checking" in out[0] and "updated" not in out[0]
    assert "address is updated" in e.say(cid, "ok")[0]  # settled on the next message
    assert e.fake.address_updates(AWB) == 1


def test_a_second_address_change_goes_to_the_desk() -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    (
        e.say(cid, "No"),
        e.say(cid, "Flat 302, Shanti Apartments, Sector 21, Bengaluru, pincode 560038"),
        e.say(cid, "Yes"),
    )
    out = e.say(
        cid, "Sorry, the address is actually Flat 9, Lane 4, Shivaji Colony, Bengaluru, pincode 560038"
    )
    assert "cannot change" in out[0] and e.fake.address_updates(AWB) == 1


def test_nothing_is_written_until_the_customer_says_yes() -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    e.say(cid, "No"), e.say(cid, "Flat 302, Shanti Apartments, Sector 21, Bengaluru, pincode 560038")
    assert e.fake.address_updates(AWB) == 0
    e.say(cid, "No, wrong")  # declining throws the typed address away
    assert e.fake.address_updates(AWB) == 0 and e.app.state.conn.execute(
        "SELECT COUNT(*) FROM pii_addresses WHERE source = 'typed'"
    ).fetchone() == (0,)


# ------------------------------------------------------------------ privacy


def test_no_address_reaches_a_log_the_trail_or_a_non_pii_table(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    e = addr_env()
    cid = e.start()["conversation_id"]
    (
        e.say(cid, "No"),
        e.say(cid, "Flat 302, Shanti Apartments, Sector 21, near SBI ATM, Bengaluru, pincode 560038"),
        e.say(cid, "Yes"),
    )
    conn = e.app.state.conn
    secrets = ("Flat 302", "Shanti", "SBI", "560038", "Civil Lines")
    for secret in secrets:
        assert secret not in caplog.text
    trail = " ".join(str(r) for r in conn.execute("SELECT safe_details_json FROM audit_events"))
    masked = " ".join(str(r[0]) for r in conn.execute("SELECT masked_text FROM messages"))
    writes = " ".join(str(r[0]) for r in conn.execute("SELECT safe_payload_json FROM tms_writes"))
    for secret in secrets:
        assert secret not in trail and secret not in masked and secret not in writes
    assert "{address}" in masked  # agent messages keep the placeholder; the real text is in pii_messages
    rendered = " ".join(str(r[0]) for r in conn.execute("SELECT raw_text FROM pii_messages"))
    assert "Flat 302" in rendered


def test_the_address_write_payload_holds_no_address(caplog: pytest.LogCaptureFixture) -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    (
        e.say(cid, "No"),
        e.say(cid, "Flat 302, Shanti Apartments, Sector 21, Bengaluru, pincode 560038"),
        e.say(cid, "Yes"),
    )
    (payload,) = e.app.state.conn.execute(
        "SELECT safe_payload_json FROM tms_writes WHERE action = 'address'"
    ).fetchone()
    assert set(__import__("json").loads(payload)) == {"awb", "address_id", "change_no"}


def test_stop_works_in_the_middle_of_an_address_conversation() -> None:
    e = addr_env()
    cid = e.start()["conversation_id"]
    (
        e.say(cid, "No"),
        e.say(cid, "Flat 302, Shanti Apartments, Sector 21, Bengaluru, pincode 560038"),
    )  # confirm_new pending
    assert len(e.say(cid, "STOP")) == 1 and e.fake.opt_outs(AWB) == 1 and e.fake.address_updates(AWB) == 0
