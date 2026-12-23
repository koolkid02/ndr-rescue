"""The customer chat page: a private link per conversation; the whole thread; desk replies appear in it."""

from __future__ import annotations

from tests.integration.helpers import Env

TOKEN = "desk-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Desk-User": "asha"}


def env() -> tuple[Env, str, str]:
    e = Env(lang="en", console_token=TOKEN)
    cid = e.start()["conversation_id"]
    link = e.http.get(f"/api/console/cases/{cid}", headers=AUTH).json()["case"]["chat_link"]
    return e, cid, link


def thread(e: Env, link: str) -> list[dict]:  # type: ignore[type-arg]
    token = link.rsplit("/", 1)[1]
    r = e.http.get(f"/api/chat/{token}/messages")
    assert r.status_code == 200, r.text
    return r.json()["messages"]  # type: ignore[no-any-return]


def say(e: Env, link: str, text: str):  # type: ignore[no-untyped-def]
    return e.http.post(f"/api/chat/{link.rsplit('/', 1)[1]}/messages", json={"text": text})


def test_the_console_gives_a_private_link_and_the_page_opens_without_the_desk_token() -> None:
    e, _cid, link = env()
    assert link.startswith("/c/") and len(link.rsplit("/", 1)[1]) > 40
    page = e.http.get(link)
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "innerHTML" not in page.text and "http://" not in page.text and "https://" not in page.text


def test_the_thread_starts_with_the_opening_and_shows_both_sides() -> None:
    e, _cid, link = env()
    msgs = thread(e, link)
    assert (
        [m["from"] for m in msgs] == ["agent"] and "re-attempt" in msgs[0]["text"].lower() or msgs[0]["text"]
    )
    assert say(e, link, "tomorrow evening").status_code == 200
    msgs = thread(e, link)
    assert [m["from"] for m in msgs] == ["agent", "you", "agent"]
    assert msgs[1]["text"] == "tomorrow evening" and "Shall I book" in msgs[2]["text"]


def test_a_desk_reply_appears_in_the_customers_chat_as_written() -> None:
    e, cid, link = env()
    e.http.post(f"/api/console/cases/{cid}/takeover", headers=AUTH)
    r = e.http.post(
        f"/api/console/cases/{cid}/reply", json={"text": "Hi, this is Asha from the NDR desk."}, headers=AUTH
    )
    assert r.json() == {"status": "recorded", "delivered": True}
    msgs = thread(e, link)
    assert msgs[-1] == {**msgs[-1], "from": "desk", "text": "Hi, this is Asha from the NDR desk."}
    say(e, link, "ok, thanks")  # the agent is silent while the desk has the case
    assert [m["from"] for m in thread(e, link)][-2:] == ["desk", "you"]


def test_a_blocked_desk_reply_is_not_shown() -> None:
    e, cid, link = env()
    e.http.post(f"/api/console/cases/{cid}/takeover", headers=AUTH)
    e.http.post(
        f"/api/console/cases/{cid}/reply", json={"text": "x" * 900 + " 9876543210 " * 200}, headers=AUTH
    )
    assert all(m["from"] != "desk" for m in thread(e, link))


def test_the_console_view_of_a_desk_reply_stays_masked() -> None:
    e, cid, _link = env()
    e.http.post(f"/api/console/cases/{cid}/takeover", headers=AUTH)
    e.http.post(f"/api/console/cases/{cid}/reply", json={"text": "I will ring 9876543210"}, headers=AUTH)
    detail = e.http.get(f"/api/console/cases/{cid}", headers=AUTH).text
    assert "9876543210" not in detail


def test_a_wrong_or_tampered_link_is_a_404_and_shows_nothing() -> None:
    e, _cid, link = env()
    token = link.rsplit("/", 1)[1]
    for bad in ("nope", token[:-2] + "xx", token.split(".")[0] + ".", "a." + token.split(".")[1]):
        assert e.http.get(f"/api/chat/{bad}/messages").status_code == 404, bad
        assert e.http.post(f"/api/chat/{bad}/messages", json={"text": "hi"}).status_code == 404
        assert e.http.get(f"/c/{bad}").status_code == 404


def test_one_conversations_link_never_shows_another() -> None:
    e, _cid, link = env()
    e.fake.add_shipment("DLVHOOK0002")
    e.fake.add_ndr("DLVHOOK0002", "NDRHOOK0002")
    other = e.start("DLVHOOK0002")["conversation_id"]
    other_link = e.http.get(f"/api/console/cases/{other}", headers=AUTH).json()["case"]["chat_link"]
    assert other_link != link
    say(e, other_link, "kal shaam")
    assert [m["from"] for m in thread(e, link)] == ["agent"]


def test_an_over_long_message_is_refused_and_a_gone_conversation_is_410() -> None:
    e, cid, link = env()
    assert say(e, link, "x" * 1500).status_code == 422
    e.app.state.service._rt.conversations.pop(cid)
    assert say(e, link, "hello").status_code == 410
    assert thread(e, link)  # the history can still be read
