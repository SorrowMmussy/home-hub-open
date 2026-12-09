"""Proof images and decisions."""

from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient
from homehub.core.security import utcnow
from sqlalchemy import select
from sqlalchemy.orm import Session, undefer

from homehub_tasks.roadmaps.models import Decision, ProofImage
from tests.conftest import TOKEN, bearer
from tests.roadmap_samples import BASE, PNG, detail, kinds, milestone, part, put, sample

IMAGES = f"{BASE}/demo/parts/docs/proof-images"
QUESTION: dict[str, Any] = {
    "question": "Go live this week?",
    "context": "All checks pass on the test site.",
    "options": ["Yes", "Stay in test"],
    "default": 1,
    "meanwhile": "Agents keep running the test site.",
    "by": "planner",
}


def ask(client: TestClient, key: str = "go-live", **changes: Any) -> Any:
    return client.put(f"{BASE}/demo/decisions/{key}", json=QUESTION | changes, headers=bearer())


# --------------------------------------------------------------------------- proof images


def test_ac19_png_upload_is_stored_and_served(logged_in: TestClient) -> None:
    put(logged_in, sample())
    logged_in.cookies.clear()
    response = logged_in.post(
        f"{IMAGES}?label=dark&by=lane%20t1",
        content=PNG,
        headers=bearer() | {"Content-Type": "image/png"},
    )
    assert response.status_code == 201, response.text
    image = response.json()
    assert image["label"] == "dark" and image["expired"] is False
    assert image["url"] == f"{BASE}/proof-images/{image['id']}"
    # Reading the picture needs the Hub login.
    assert logged_in.get(image["url"]).status_code == 401
    assert logged_in.get(image["url"], headers=bearer()).status_code == 401


def test_ac19_the_picture_is_served_safely_and_counts_as_proof(logged_in: TestClient) -> None:
    put(logged_in, sample())
    image = logged_in.post(f"{IMAGES}?label=light", content=PNG).json()
    served = logged_in.get(image["url"])
    assert served.status_code == 200 and served.content == PNG
    assert served.headers["content-type"] == "image/png"
    assert served.headers["x-content-type-options"] == "nosniff"
    assert "private" in served.headers["cache-control"]

    roadmap = detail(logged_in)
    assert [i["label"] for i in part(roadmap, "docs")["proof"]["images"]] == ["light"]
    assert kinds(roadmap)[0] == "part_proof"
    # A live screenshot is proof enough for "done".
    assert logged_in.patch(f"{BASE}/demo/parts/docs", json={"status": "done"}).status_code == 200


def test_ac19_the_type_comes_from_the_bytes_not_the_header(logged_in: TestClient) -> None:
    put(logged_in, sample())
    html = b"<html><script>alert(1)</script></html>"
    response = logged_in.post(IMAGES, content=html, headers={"Content-Type": "image/png"})
    assert response.status_code == 415
    jpeg = logged_in.post(IMAGES, content=b"\xff\xd8\xff\xe0" + b"\x00" * 16)
    assert jpeg.status_code == 201
    assert logged_in.get(jpeg.json()["url"]).headers["content-type"] == "image/jpeg"
    webp = logged_in.post(IMAGES, content=b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"\x00" * 8)
    assert webp.status_code == 201


def test_ac19_limits(logged_in: TestClient) -> None:
    put(logged_in, sample())
    too_big = PNG + b"\x00" * (2 * 1024 * 1024)
    assert logged_in.post(IMAGES, content=too_big).status_code == 413
    assert logged_in.post(f"{BASE}/demo/parts/nope/proof-images", content=PNG).status_code == 404
    assert logged_in.post(IMAGES, content=PNG, headers=bearer("wrong")).status_code == 201  # login
    logged_in.cookies.clear()
    assert logged_in.post(IMAGES, content=PNG, headers=bearer("wrong")).status_code == 403
    assert logged_in.post(IMAGES, content=PNG).status_code == 401
    for _ in range(5):
        assert logged_in.post(IMAGES, content=PNG, headers=bearer()).status_code == 201
    response = logged_in.post(IMAGES, content=PNG, headers=bearer())
    assert response.status_code == 422 and "at most 6" in response.json()["detail"]


def test_ac19_milestone_images(logged_in: TestClient) -> None:
    put(logged_in, sample())
    path = f"{BASE}/demo/milestones/M0/proof-images"
    assert logged_in.post(path, content=PNG).status_code == 201
    assert len(milestone(detail(logged_in), "M0")["proof"]["images"]) == 1
    # The screenshot is the proof, so the exit can be marked as met.
    assert logged_in.patch(f"{BASE}/demo/milestones/M0", json={"exit_met": True}).status_code == 200


def test_ac20_images_expire_after_30_days(logged_in: TestClient, db: Session) -> None:
    put(logged_in, sample())
    image = logged_in.post(f"{IMAGES}?label=dark", content=PNG).json()
    created = utcnow()
    expires = created + timedelta(days=30)
    assert abs((_parse(image["expires_at"]) - expires).total_seconds()) < 60

    row = db.get(ProofImage, image["id"])
    assert row is not None
    row.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()

    assert logged_in.get(image["url"]).status_code == 410
    shown = part(detail(logged_in), "docs")["proof"]["images"][0]
    assert (shown["expired"], shown["url"], shown["label"]) == (True, None, "dark")
    # An expired picture is no proof.
    assert logged_in.patch(f"{BASE}/demo/parts/docs", json={"status": "done"}).status_code == 422

    # A part that was done on the strength of a screenshot stays done after the picture expires.
    logged_in.post(f"{BASE}/demo/items:done", json={"keys": ["AC-04", "AC-05"]})
    web_images = f"{BASE}/demo/parts/web/proof-images"
    web_image = logged_in.post(web_images, content=PNG).json()
    assert part(detail(logged_in), "web")["status"] == "done"
    web_row = db.get(ProofImage, web_image["id"])
    assert web_row is not None
    web_row.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    web = part(detail(logged_in), "web")
    assert (web["status"], web["needs_proof"]) == ("done", False)
    assert web["proof"]["images"][0]["expired"] is True

    # The next write deletes the bytes; the row stays.
    assert logged_in.post(IMAGES, content=PNG).status_code == 201
    db.expire_all()
    old = db.scalar(
        select(ProofImage).where(ProofImage.id == image["id"]).options(undefer(ProofImage.data))
    )
    assert old is not None and old.data is None


def _parse(value: str) -> Any:
    from datetime import datetime

    return datetime.fromisoformat(value)


# --------------------------------------------------------------------------- decisions


def test_ac21_decisions_are_upserted_by_key(logged_in: TestClient, db: Session) -> None:
    put(logged_in, sample())
    response = ask(logged_in)
    assert response.status_code == 201
    first = response.json()
    assert (first["project"], first["key"], first["default"], first["asked_by"]) == (
        "demo",
        "go-live",
        1,
        "alice",  # a logged-in writer is recorded under their own name
    )
    reworded = ask(logged_in, question="Go live on Monday?")
    assert reworded.status_code == 200 and reworded.json()["id"] == first["id"]
    assert len(db.scalars(select(Decision)).all()) == 1

    roadmap = detail(logged_in)
    assert roadmap["needs_you"] == 1
    assert [d["question"] for d in roadmap["decisions"]["open"]] == ["Go live on Monday?"]
    assert roadmap["decisions"]["open"][0]["meanwhile"] == QUESTION["meanwhile"]
    assert kinds(roadmap).count("decision_asked") == 1
    assert logged_in.get(BASE).json()[0]["needs_you"] == 1


def test_ac21_decision_shape(logged_in: TestClient) -> None:
    put(logged_in, sample())
    assert ask(logged_in, options=["Only one"]).status_code == 422
    assert ask(logged_in, options=list("abcdefghij")).status_code == 422
    assert ask(logged_in, options=["Yes", "yes"]).status_code == 422
    assert ask(logged_in, default=2).status_code == 422
    assert ask(logged_in, question="  ").status_code == 422
    assert logged_in.put(f"{BASE}/nope/decisions/x", json=QUESTION).status_code == 404
    assert ask(logged_in, options=["a", "b", "c", "d"], default=3).status_code == 201


def test_ac22_only_the_hub_login_answers(logged_in: TestClient) -> None:
    put(logged_in, sample())
    ask(logged_in)
    answer = f"{BASE}/demo/decisions/go-live/answer"
    assert logged_in.post(answer, json={}).status_code == 422
    assert logged_in.post(answer, json={"option": 0, "text": "both"}).status_code == 422
    assert logged_in.post(answer, json={"option": 5}).status_code == 422
    assert logged_in.post(answer, json={"text": "   "}).status_code == 422
    assert (
        logged_in.post(f"{BASE}/demo/decisions/nope/answer", json={"option": 0}).status_code == 404
    )

    response = logged_in.post(answer, json={"option": 0})
    assert response.status_code == 200
    answered = response.json()
    assert (answered["answer"], answered["answer_option"], answered["answered_by"]) == (
        "Yes",
        0,
        "alice",
    )
    roadmap = detail(logged_in)
    assert roadmap["needs_you"] == 0 and roadmap["decisions"]["open"] == []
    assert [d["answer"] for d in roadmap["decisions"]["answered"]] == ["Yes"]
    assert roadmap["events"][0]["kind"] == "decision_answered"

    logged_in.cookies.clear()
    assert logged_in.post(answer, json={"option": 1}, headers=bearer()).status_code == 401
    assert logged_in.post(answer, json={"option": 1}).status_code == 401


def test_ac22_other_answers_with_text(logged_in: TestClient) -> None:
    put(logged_in, sample())
    ask(logged_in)
    answer = f"{BASE}/demo/decisions/go-live/answer"
    answered = logged_in.post(answer, json={"text": "Wait for the audit"}).json()
    assert (answered["answer"], answered["answer_option"]) == ("Wait for the audit", None)


def test_ac23_agents_read_unseen_answers_and_mark_them_seen(logged_in: TestClient) -> None:
    put(logged_in, sample())
    put(logged_in, sample() | {"name": "Other"}, slug="other")
    ask(logged_in)
    ask(logged_in, key="pick-font", question="Which font?")
    logged_in.put(f"{BASE}/other/decisions/colour", json=QUESTION)
    logged_in.post(f"{BASE}/demo/decisions/go-live/answer", json={"option": 0})
    logged_in.post(f"{BASE}/other/decisions/colour/answer", json={"text": "Blue"})
    logged_in.cookies.clear()

    assert logged_in.get(f"{BASE}/decisions").status_code == 401
    assert logged_in.get(f"{BASE}/decisions", headers=bearer("wrong")).status_code == 403
    unseen = logged_in.get(f"{BASE}/decisions?answered=unseen", headers=bearer())
    assert unseen.status_code == 200 and TOKEN not in unseen.text
    assert [(d["project"], d["key"], d["answer"]) for d in unseen.json()] == [
        ("demo", "go-live", "Yes"),
        ("other", "colour", "Blue"),
    ]
    only = logged_in.get(f"{BASE}/decisions?answered=unseen&project=other", headers=bearer())
    assert [d["key"] for d in only.json()] == ["colour"]
    waiting = logged_in.get(f"{BASE}/decisions?answered=no", headers=bearer()).json()
    assert [d["key"] for d in waiting] == ["pick-font"]
    assert len(logged_in.get(f"{BASE}/decisions", headers=bearer()).json()) == 3
    assert logged_in.get(f"{BASE}/decisions?answered=maybe", headers=bearer()).status_code == 422

    ids = [d["id"] for d in unseen.json()] + [waiting[0]["id"], 9999]
    seen = logged_in.post(f"{BASE}/decisions:seen", json={"ids": ids}, headers=bearer())
    assert seen.status_code == 200 and seen.json() == {"seen": 2}  # unanswered ones are skipped
    assert logged_in.get(f"{BASE}/decisions?answered=unseen", headers=bearer()).json() == []
    answered = logged_in.get(f"{BASE}/decisions?answered=yes", headers=bearer()).json()
    assert all(d["seen_at"] for d in answered) and len(answered) == 2
    assert logged_in.post(f"{BASE}/decisions:seen", json={"ids": ids}).status_code == 401


def test_ac41_the_hub_login_reads_every_open_question_oldest_first(
    logged_in: TestClient, db: Session
) -> None:
    """The "Needs you" inbox: one read with the Hub login, all roadmaps, oldest first."""
    put(logged_in, sample())
    put(logged_in, sample() | {"name": "Other"}, slug="other")
    ask(logged_in)
    logged_in.put(f"{BASE}/other/decisions/colour", json=QUESTION)
    ask(logged_in, key="answered", question="Already answered?")
    logged_in.post(f"{BASE}/demo/decisions/answered/answer", json={"option": 0})
    older = db.scalars(select(Decision).where(Decision.key == "colour")).one()
    older.created_at = utcnow() - timedelta(days=2)
    db.commit()

    response = logged_in.get(f"{BASE}/decisions?answered=no")
    assert response.status_code == 200
    assert [(d["project"], d["key"]) for d in response.json()] == [
        ("other", "colour"),
        ("demo", "go-live"),
    ]
    logged_in.cookies.clear()
    assert logged_in.get(f"{BASE}/decisions?answered=no").status_code == 401


def test_ac24_an_answer_can_change_until_agents_have_seen_it(logged_in: TestClient) -> None:
    put(logged_in, sample())
    decision = ask(logged_in).json()
    answer = f"{BASE}/demo/decisions/go-live/answer"
    assert logged_in.post(answer, json={"option": 0}).json()["answer"] == "Yes"
    assert logged_in.post(answer, json={"option": 1}).json()["answer"] == "Stay in test"

    logged_in.post(f"{BASE}/decisions:seen", json={"ids": [decision["id"]]}, headers=bearer())
    response = logged_in.post(answer, json={"option": 0})
    assert response.status_code == 409
    roadmap = detail(logged_in)
    assert roadmap["decisions"]["answered"][0]["answer"] == "Stay in test"
    assert roadmap["decisions"]["answered"][0]["seen_at"] is not None
    assert kinds(roadmap)[0] == "decision_seen"

    # Asking the same thing again changes nothing; a different question needs a new key.
    assert ask(logged_in).status_code == 200
    assert ask(logged_in, question="Something else?").status_code == 409


def test_answered_list_keeps_the_latest_six(logged_in: TestClient) -> None:
    put(logged_in, sample())
    for n in range(8):
        ask(logged_in, key=f"q{n}", question=f"Question {n}?")
        logged_in.post(f"{BASE}/demo/decisions/q{n}/answer", json={"option": 0})
    answered = detail(logged_in)["decisions"]["answered"]
    assert [d["key"] for d in answered] == ["q7", "q6", "q5", "q4", "q3", "q2"]
