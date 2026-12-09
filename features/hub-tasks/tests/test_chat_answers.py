"""Structured asks on chats and decisions, owner answers and the relay."""

from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import bearer
from tests.roadmap_samples import BASE, PNG, put, sample
from tests.test_chats import CHATS, upsert

OPTIONS = [
    {"key": "auto", "label": "Plant all", "detail": "Fast", "price": "≈ €20", "recommended": True},
    {"key": "week", "label": "One bed only", "price": "≈ €5"},
]


def ask(client: TestClient, chat_id: str = "chat_1", **changes: Any) -> Any:
    body = {
        "question": "How should I plant the beds?",
        "context": "Seeds need 3 days.",
        "options": OPTIONS,
    }
    return upsert(client, chat_id, **(body | changes))


def answers(client: TestClient, state: str = "pending") -> Any:
    return client.get(f"{CHATS}/answers?state={state}", headers=bearer()).json()


def test_structured_ask_round_trips(logged_in: TestClient) -> None:
    out = ask(logged_in).json()
    assert out["kind"] == "choice" and out["question"] == "How should I plant the beds?"
    assert out["options"][0]["recommended"] and out["options"][1]["detail"] is None
    assert out["answer"] is None
    steps = upsert(logged_in, "chat_2", steps=["Open the bank", "Click send"]).json()
    assert steps["kind"] == "do_it" and steps["steps"] == ["Open the bank", "Click send"]


def test_legacy_row_without_ask_is_free_text(logged_in: TestClient) -> None:
    row = upsert(logged_in).json()
    assert row["kind"] == "free" and row["options"] == [] and row["question"] is None
    out = logged_in.post(f"{CHATS}/chat_1/answer", json={"text": "Use bank A"})
    assert out.status_code == 200 and out.json()["answer"]["text"] == "Use bank A"


def test_bad_options_are_refused(logged_in: TestClient) -> None:
    two = [
        {"key": "a", "label": "A", "recommended": True},
        {"key": "b", "label": "B", "recommended": True},
    ]
    assert ask(logged_in, options=two).status_code == 422
    dup = [{"key": "a", "label": "A"}, {"key": "a", "label": "B"}]
    assert ask(logged_in, options=dup).status_code == 422
    assert ask(logged_in, kind="maybe").status_code == 422


def test_option_pick_goes_to_the_relay_once(logged_in: TestClient) -> None:
    ask(logged_in)
    assert answers(logged_in) == []
    out = logged_in.post(f"{CHATS}/chat_1/answer", json={"option_key": "auto"}).json()
    assert out["answer"]["option_label"] == "Plant all" and out["answer"]["delivered_at"] is None
    [pending] = answers(logged_in)
    assert pending["chat_id"] == "chat_1" and pending["option_key"] == "auto"
    assert pending["question"] == "How should I plant the beds?" and pending["media_url"] is None
    # The owner can change it until the relay delivers it.
    logged_in.post(f"{CHATS}/chat_1/answer", json={"option_key": "week", "text": "and ask me"})
    assert answers(logged_in)[0]["option_label"] == "One bed only"
    done = logged_in.post(f"{CHATS}/chat_1/answer/delivered", headers=bearer())
    assert done.status_code == 200 and done.json()["answer"]["delivered_at"] is not None
    assert logged_in.post(f"{CHATS}/chat_1/answer/delivered", headers=bearer()).status_code == 200
    assert answers(logged_in) == [] and len(answers(logged_in, "delivered")) == 1
    again = logged_in.post(f"{CHATS}/chat_1/answer", json={"option_key": "auto"})
    assert again.status_code == 409


def test_unknown_option_and_empty_answer_refused(logged_in: TestClient) -> None:
    ask(logged_in)
    assert logged_in.post(f"{CHATS}/chat_1/answer", json={"option_key": "nope"}).status_code == 422
    assert logged_in.post(f"{CHATS}/chat_1/answer", json={}).status_code == 422
    assert logged_in.post(f"{CHATS}/chat_x/answer", json={"text": "x"}).status_code == 404


def test_not_needed_and_done_need_no_text(logged_in: TestClient) -> None:
    ask(logged_in)
    upsert(logged_in, "chat_2", steps=["Pay the invoice"])
    logged_in.post(f"{CHATS}/chat_1/answer", json={"action": "not_needed"})
    logged_in.post(f"{CHATS}/chat_2/answer", json={"action": "done"})
    assert sorted(a["action"] for a in answers(logged_in)) == ["done", "not_needed"]


def test_own_answer_with_attachment(logged_in: TestClient) -> None:
    ask(logged_in)
    put_media = logged_in.put(f"{CHATS}/chat_1/answer/media", content=PNG)
    assert put_media.status_code == 200
    logged_in.post(f"{CHATS}/chat_1/answer", json={"text": "Like this picture"})
    [pending] = answers(logged_in)
    assert pending["text"] == "Like this picture" and pending["media_url"]
    # The relay reads it with the token; the chat's own media is untouched.
    got = logged_in.get(pending["media_url"], headers=bearer())
    assert got.status_code == 200 and got.content == PNG
    assert logged_in.get(CHATS).json()[0]["media"] is None
    assert logged_in.get(CHATS).json()[0]["answer"]["has_media"] is True


def test_snooze_hides_for_a_day_without_relay(logged_in: TestClient) -> None:
    ask(logged_in)
    out = logged_in.post(f"{CHATS}/chat_1/snooze").json()
    assert out["snoozed_until"] is not None and out["answer"] is None
    assert answers(logged_in) == []


def test_new_question_clears_old_answer(logged_in: TestClient) -> None:
    ask(logged_in)
    logged_in.post(f"{CHATS}/chat_1/answer", json={"option_key": "auto"})
    logged_in.post(f"{CHATS}/chat_1/answer/delivered", headers=bearer())
    # Same ask again (the sender repeats it): the answer stays.
    assert ask(logged_in).json()["answer"] is not None
    # Done waiting: the answer stays visible as "Seen".
    assert upsert(logged_in, waiting_on=None).json()["answer"] is not None
    assert ask(logged_in, waiting_on="Next one").json()["answer"] is None


def test_answer_needs_login_relay_needs_token(logged_in: TestClient) -> None:
    ask(logged_in)
    assert logged_in.post(f"{CHATS}/chat_1/answer/delivered").status_code == 403
    assert logged_in.get(f"{CHATS}/answers").status_code == 403
    logged_in.cookies.clear()
    assert (
        logged_in.post(f"{CHATS}/chat_1/answer", json={"text": "x"}, headers=bearer()).status_code
        == 401
    )
    assert logged_in.post(f"{CHATS}/chat_1/snooze", headers=bearer()).status_code == 401


# ----------------------------------------------------------------------------- decisions


def test_decision_structured_options_and_snooze(logged_in: TestClient) -> None:
    put(logged_in, sample())
    path = f"{BASE}/demo/decisions/plant"
    body = {"question": "Plant?", "options": OPTIONS[::-1], "price": "€2/mo"}
    out = logged_in.put(path, json=body, headers=bearer()).json()
    assert out["options"] == ["One bed only", "Plant all"] and out["default"] == 1
    assert out["option_details"][1] == {"detail": "Fast", "price": "≈ €20"}
    assert out["kind"] == "choice" and out["price"] == "€2/mo"
    assert logged_in.post(f"{path}/snooze").json()["snoozed_until"] is not None


def test_decision_do_it_needs_no_options(logged_in: TestClient) -> None:
    put(logged_in, sample())
    path = f"{BASE}/demo/decisions/pay"
    body = {"question": "Pay it", "kind": "do_it", "steps": ["Open bank", "Pay"]}
    out = logged_in.put(path, json=body, headers=bearer()).json()
    assert out["steps"] == ["Open bank", "Pay"] and out["options"] == []
    assert logged_in.post(f"{path}/answer", json={"text": "Done"}).json()["answer"] == "Done"
    assert (
        logged_in.put(
            path, json={"question": "Pick", "options": ["A"]}, headers=bearer()
        ).status_code
        == 422
    )


def test_decision_not_needed_and_done_are_actions(logged_in: TestClient) -> None:
    put(logged_in, sample())
    path = f"{BASE}/demo/decisions/plant"
    logged_in.put(path, json={"question": "Plant?", "options": OPTIONS}, headers=bearer())
    out = logged_in.post(f"{path}/answer", json={"action": "not_needed"}).json()
    assert (out["answer"], out["answer_option"]) == ("Not needed", None)
    pay = f"{BASE}/demo/decisions/pay"
    body = {"question": "Pay it", "kind": "do_it", "steps": ["Open bank"]}
    logged_in.put(pay, json=body, headers=bearer())
    assert logged_in.post(f"{pay}/answer", json={"action": "done"}).json()["answer"] == "Done"
    # An action carries nothing else; a plain answer still needs an option or text.
    bad = logged_in.post(f"{pay}/answer", json={"action": "done", "text": "x"})
    assert bad.status_code == 422
    assert logged_in.post(f"{pay}/answer", json={"action": "answer"}).status_code == 422
    # Old clients send the words as text; that keeps working.
    assert logged_in.post(f"{pay}/answer", json={"text": "Done"}).json()["answer"] == "Done"


def test_snoozed_decisions_leave_the_needs_you_count(logged_in: TestClient) -> None:
    put(logged_in, sample())
    path = f"{BASE}/demo/decisions/plant"
    logged_in.put(path, json={"question": "Plant?", "options": OPTIONS}, headers=bearer())

    def counts() -> tuple[int, int]:
        (listed,) = logged_in.get(BASE).json()
        return listed["needs_you"], logged_in.get(f"{BASE}/demo").json()["needs_you"]

    assert counts() == (1, 1)
    logged_in.post(f"{path}/snooze")
    assert counts() == (0, 0)
    # Still listed (and marked), so the inbox can show it under "Snoozed".
    (open_one,) = logged_in.get(f"{BASE}/decisions?answered=no").json()
    assert open_one["key"] == "plant" and open_one["snoozed_until"] is not None
