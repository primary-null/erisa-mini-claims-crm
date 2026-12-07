"""Whitespace-only activity notes are rejected on create and update."""

import pytest
from sqlalchemy import select

from app.models.activity import Activity
from app.models.claim import Claim
from app.services.importer import import_directory
from tests.conftest import DATA_DIR


@pytest.fixture()
def claim_id(db) -> int:
    import_directory(db, DATA_DIR, source="cli")
    db.commit()
    return db.scalar(select(Claim.id).order_by(Claim.id).limit(1))


@pytest.mark.parametrize("blank", ["   ", "\t\n  ", ""])
def test_create_rejects_blank_note(auth_client, db, claim_id, blank):
    before = db.scalar(select(Activity.id).order_by(Activity.id.desc()).limit(1))
    resp = auth_client.post(
        f"/api/claims/{claim_id}/activities", json={"type": "Note", "note": blank}
    )
    assert resp.status_code == 422
    db.expire_all()
    assert db.scalar(select(Activity.id).order_by(Activity.id.desc()).limit(1)) == before


def test_create_trims_note(auth_client, claim_id):
    resp = auth_client.post(
        f"/api/claims/{claim_id}/activities", json={"type": "Note", "note": "  called payer \n"}
    )
    assert resp.status_code == 201
    assert resp.json()["note"] == "called payer"


def test_update_rejects_blank_note_and_keeps_original(auth_client, db, claim_id):
    created = auth_client.post(
        f"/api/claims/{claim_id}/activities", json={"type": "Note", "note": "original"}
    ).json()
    resp = auth_client.patch(f"/api/activities/{created['id']}", json={"note": "    "})
    assert resp.status_code == 422
    db.expire_all()
    activity = db.get(Activity, created["id"])
    assert activity.note == "original"
    assert activity.revisions == []


def test_update_still_accepts_trimmed_note_and_omitted_note(auth_client, claim_id):
    created = auth_client.post(
        f"/api/claims/{claim_id}/activities", json={"type": "Note", "note": "original"}
    ).json()
    edited = auth_client.patch(f"/api/activities/{created['id']}", json={"note": "  revised  "})
    assert edited.status_code == 200
    assert edited.json()["note"] == "revised"
    # note omitted: type-only edit is fine
    retyped = auth_client.patch(f"/api/activities/{created['id']}", json={"type": "Call"})
    assert retyped.status_code == 200
    assert retyped.json()["note"] == "revised"
