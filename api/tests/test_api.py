"""Run from the repo root:  python -m pytest api/tests -q"""

import re
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from api import rules
from api.main import Settings, create_app

KEY = {"X-API-Key": "k-test"}
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "t.db"), api_key="k-test", seed=False))
    with TestClient(app) as c:
        yield c


def make_client(c, code="C-100", age="75-79", sex="F", org="Spitex Test"):
    r = c.post("/clients", json={"code": code, "spitex_org": org, "age_band": age, "sex": sex}, headers=KEY)
    assert r.status_code == 201, r.text
    return r.json()


def test_cdc_table_matches_the_app():
    js = (ROOT / "logic.js").read_text()
    block = js.split("export const CHAIR_STAND_BELOW_AVERAGE = {", 1)[1].split("};", 1)[0]
    table = {band: {"M": int(m), "F": int(f)}
             for band, m, f in re.findall(r"'(\d\d-\d\d)': \{ M: (\d+), F: (\d+) \}", block)}
    assert len(table) == 7
    assert table == rules.CHAIR_STAND_BELOW_AVERAGE


def test_level_rule_is_the_app_rule():
    assert rules.suggested_level(0, True, "75-79", "F") == 1
    assert rules.suggested_level(9, True, "75-79", "F") == 2
    assert rules.suggested_level(10, True, "75-79", "F") == 3
    assert rules.suggested_level(12, True, "75-79", "F", arms_used=True) == 1  # CDC: arms needed = 0
    assert rules.suggested_level(12, False, "75-79", "F") is None
    assert rules.suggested_level(3, True, "90-94", "F") == 2
    assert rules.suggested_level(4, True, "90-94", "F") == 3


def test_key_is_required(client):
    assert client.get("/clients").status_code == 401
    assert client.get("/clients", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/health").status_code == 200


def test_names_are_refused_as_client_codes(client):
    r = client.post("/clients", json={"code": "Maria Rossi", "spitex_org": "Spitex Test", "age_band": "80-84", "sex": "F"},
                    headers=KEY)
    assert r.status_code == 422


def test_entry_then_query(client):
    make_client(client)
    dup = client.post("/clients", json={"code": "C-100", "spitex_org": "Spitex Test", "age_band": "75-79", "sex": "F"},
                      headers=KEY)
    assert dup.status_code == 409
    for when, n in [("2026-10-01T10:00:00Z", 6), ("2026-10-22T10:00:00Z", 9), ("2026-11-12T10:00:00+01:00", 11)]:
        r = client.post("/clients/C-100/sessions", json={"stands": n, "measured_at": when, "hand_count": n, "source": "app"},
                        headers=KEY)
        assert r.status_code == 201, r.text

    hist = client.get("/clients/C-100/sessions", headers=KEY).json()
    assert [s["stands"] for s in hist] == [11, 9, 6]
    assert [s["suggested_level"] for s in hist] == [3, 2, 2]
    assert hist[0]["measured_at"] == "2026-11-12T09:00:00+00:00"  # stored in UTC
    assert hist[0]["suggested_exercise"] == rules.LEVELS[3]

    recent = client.get("/clients/C-100/sessions", params={"since": "2026-10-15T00:00:00Z"}, headers=KEY).json()
    assert [s["stands"] for s in recent] == [11, 9]

    summary = client.get("/clients/C-100/summary", headers=KEY).json()
    assert (summary["change_in_stands"], summary["reference"], summary["suggested_level"]) == (2, 10, 3)

    level2 = client.get("/sessions", params={"level": 2}, headers=KEY).json()
    assert len(level2) == 2 and all(s["spitex_org"] == "Spitex Test" for s in level2)
    assert client.get("/clients/C-999/sessions", headers=KEY).status_code == 404


def test_unreliable_result_gets_no_level(client):
    make_client(client)
    s = client.post("/clients/C-100/sessions", json={"stands": 7, "reliable": False, "quality": 0.5}, headers=KEY).json()
    assert s["suggested_level"] is None and s["suggested_exercise"] is None
    assert client.get("/clients/C-100/summary", headers=KEY).json()["latest"] is None


def test_import_from_a_spitex_system(client):
    make_client(client, code="C-100")
    rows = [{"code": c, "spitex_org": "Spitex Test", "age_band": "80-84", "sex": "M"} for c in ("C-100", "C-101")]
    assert client.post("/clients/import", json=rows, headers=KEY).json() == {"created": ["C-101"], "skipped_existing": ["C-100"]}


def test_fhir_export(client):
    make_client(client)
    for body in ({"stands": 9}, {"stands": 12, "arms_used": True}, {"stands": 5, "reliable": False}):
        client.post("/clients/C-100/sessions", json=body, headers=KEY)
    bundle = client.get("/clients/C-100/fhir", headers=KEY).json()
    assert bundle["resourceType"] == "Bundle" and bundle["type"] == "collection"
    assert [e["resource"]["resourceType"] for e in bundle["entry"]] == ["Patient", "Observation", "Observation"]
    assert [e["resource"]["code"]["coding"][0]["code"] for e in bundle["entry"][1:]] == ["66247-8", "93125-3"]
    assert bundle["entry"][1]["resource"]["valueQuantity"]["value"] == 9


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_outbound_webhook_round_trip(tmp_path):
    """Live server with demo data: a new session is pushed to the mock Spitex inbox, signed, and logged."""
    port = free_port()
    app = create_app(Settings(db_path=str(tmp_path / "live.db"), api_key="k-test", seed=True, port=port, inbox_secret="s3cret"))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    base = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(base_url=base, headers=KEY, timeout=10, trust_env=False) as h:
            assert [c["code"] for c in h.get("/clients").json()] == ["C-001", "C-002", "C-003"]
            assert h.get("/webhooks").json()[0]["url"] == f"{base}/mock/spitex-inbox"
            assert h.get("/mock/spitex-inbox").json() == []

            assert h.post("/clients/C-001/sessions", json={"stands": 12, "source": "app"}).status_code == 201
            inbox = []
            for _ in range(50):
                inbox = h.get("/mock/spitex-inbox").json()
                if inbox:
                    break
                time.sleep(0.1)
            assert inbox, "the webhook never arrived"
            msg = inbox[0]
            assert msg["event"] == "session.created" and msg["signature_ok"] is True
            assert msg["body"]["client"]["code"] == "C-001" and msg["body"]["session"]["stands"] == 12
            assert msg["body"]["session"]["suggested_level"] == 3

            assert h.get("/webhooks/deliveries").json()[0]["status_code"] == 202
            tampered = h.post("/mock/spitex-inbox", content=b'{"x": 1}', headers={"X-Signature": "sha256=00", "X-Event": "test"})
            assert tampered.json()["signature_ok"] is False
    finally:
        server.should_exit = True
        thread.join(timeout=5)
