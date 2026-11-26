"""Test API for the sit-to-stand app: data entry (inbound), queries, and webhooks + FHIR export (outbound).

Run from the repo root:   python -m api        then open http://localhost:8000/docs
Fake data only: clients are pseudonymous codes such as C-001, never names.
"""

import hashlib
import hmac
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request, Security
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, Response
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

from . import rules, storage

AgeBand = Literal["60-64", "65-69", "70-74", "75-79", "80-84", "85-89", "90-94"]
CODE_PATTERN = r"^[A-Z]{1,4}-\d{1,6}$"

T_ENTRY = "1. Data entry (inbound)"
T_QUERY = "2. Query"
T_OUT = "3. Outbound"
T_MOCK = "4. Mock Spitex system"

DESCRIPTION = """
Test API for the EPFL sit-to-stand MVP. **Fake data only:** clients are codes such as `C-001`, never names.

**How to try it**
1. Click **Authorize** and enter the key (`test-key` unless the team set another one).
2. **Data entry:** create a client, then add a session (a 30-second chair stand result). The API works out the CDC reference and the suggested level, with the same rule as the app.
3. **Query:** a client's history, a summary with the change since last time, or all sessions of a Spitex organisation.
4. **Outbound:** each new session is pushed to the registered webhooks. A built-in mock Spitex inbox receives them, so you can see the round trip. A FHIR export gives a client's results in the health-data standard.

*Inbound* = someone sends data to us (our app, a nurse typing, a Spitex system). *Outbound* = we send data to someone (webhook, FHIR export).
"""

TAGS = [
    {"name": T_ENTRY, "description": "Data coming in: from our app, typed by hand, or pushed by a Spitex system."},
    {"name": T_QUERY, "description": "Follow a client over time."},
    {"name": T_OUT, "description": "Data going out: webhooks pushed on each new session, and a FHIR export."},
    {"name": T_MOCK, "description": "Stands in for a Spitex documentation system that receives our webhooks."},
    {"name": "Info"},
]


class Settings:
    def __init__(self, db_path=None, api_key=None, seed=None, port=None, inbox_secret=None):
        self.db_path = db_path or os.environ.get("DB_PATH") or str(Path(__file__).parent / "data" / "test-api.db")
        self.api_key = api_key or os.environ.get("API_KEY", "test-key")
        self.seed = seed if seed is not None else os.environ.get("SEED_DEMO", "1") != "0"
        self.port = port or int(os.environ.get("PORT", "8000"))
        self.inbox_secret = inbox_secret or os.environ.get("MOCK_INBOX_SECRET", "demo-secret")


# ------------------------------------------------------------------ models
class ClientIn(BaseModel):
    code: str = Field(pattern=CODE_PATTERN, description="Pseudonymous client code. Never a name.", examples=["C-004"])
    spitex_org: str = Field(min_length=2, max_length=80, examples=["Spitex Demo Lausanne"])
    age_band: AgeBand = Field(examples=["80-84"])
    sex: Literal["F", "M"] = Field(examples=["F"])


class Client(ClientIn):
    created_at: str


class SessionIn(BaseModel):
    stands: int = Field(ge=0, le=60, description="Stands counted in 30 seconds", examples=[9])
    reliable: bool = Field(True, description="False when the app could not see the person well enough")
    quality: float | None = Field(None, ge=0, le=1, description="Share of usable video frames, 0 to 1", examples=[0.92])
    arms_used_suspected: bool = Field(False, description="The app saw the wrists leave the chest")
    arms_used: bool = Field(False, description="Confirmed by the person entering the data: the arms were needed to stand (CDC scores 0)")
    hand_count: int | None = Field(None, ge=0, le=60, description="Stands counted by hand by the observer", examples=[9])
    needed_help: bool | None = Field(None, description="Needed help to place the phone")
    notes: str | None = Field(None, max_length=500, description="Fake data only: no names, no health details")
    measured_at: datetime | None = Field(None, description="When the test was done. Default: now")
    source: Literal["app", "manual", "spitex_system"] = Field("manual", description="Who sent the data")


class Session(BaseModel):
    id: int
    client_code: str
    test: str
    measured_at: str
    stands: int
    reliable: bool
    quality: float | None
    arms_used_suspected: bool
    arms_used: bool
    hand_count: int | None
    needed_help: bool | None
    notes: str | None
    source: str
    reference: int | None = Field(description="CDC below-average cut-off for the client's age band and sex")
    suggested_level: int | None = Field(description="Same rule as the app. None when tracking was poor")
    suggested_exercise: str | None
    created_at: str


class SessionWithClient(Session):
    spitex_org: str
    age_band: str
    sex: str


class WebhookIn(BaseModel):
    url: str = Field(pattern=r"^https?://\S+$", examples=["https://webhook.site/your-own-id"])
    event: Literal["session.created"] = "session.created"
    secret: str | None = Field(None, max_length=200, description="Signs each delivery: header X-Signature: sha256=<hmac>")


# ------------------------------------------------------------------ helpers
def utc_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def session_out(row) -> dict:
    d = dict(row)
    for k in ("reliable", "arms_used_suspected", "arms_used"):
        d[k] = bool(d[k])
    if d["needed_help"] is not None:
        d["needed_help"] = bool(d["needed_help"])
    d["suggested_exercise"] = rules.LEVELS.get(d["suggested_level"]) if d["suggested_level"] else None
    return d


def client_or_404(con, code: str):
    row = con.execute("SELECT * FROM clients WHERE code = ?", (code,)).fetchone()
    if not row:
        raise HTTPException(404, f"No client {code}")
    return row


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def deliver(db_path: str, event: str, payload: dict) -> None:
    """Outbound: POST the event to every webhook registered for it, and log each attempt."""
    body = json.dumps(payload, separators=(",", ":")).encode()
    with storage.db(db_path) as con:
        hooks = con.execute("SELECT * FROM webhooks WHERE event = ?", (event,)).fetchall()
    for hook in hooks:
        headers = {"Content-Type": "application/json", "X-Event": event}
        if hook["secret"]:
            headers["X-Signature"] = sign(hook["secret"], body)
        status_code, error = None, None
        try:
            status_code = httpx.post(hook["url"], content=body, headers=headers, timeout=5).status_code
        except httpx.HTTPError as e:
            error = f"{type(e).__name__}: {e}"[:300]
        with storage.db(db_path) as con:
            con.execute(
                "INSERT INTO deliveries (webhook_id, event, url, status_code, error, sent_at) VALUES (?, ?, ?, ?, ?, ?)",
                (hook["id"], event, hook["url"], status_code, error, storage.now()),
            )


def fhir_bundle(client, rows) -> dict:
    """A FHIR R4-shaped Bundle: the client as a Patient (code only) and each reliable result as an Observation."""
    entries = [{"resource": {
        "resourceType": "Patient",
        "id": client["code"],
        "identifier": [{"system": "urn:epfl-aipm:spitex-client-code", "value": client["code"]}],
        "gender": "female" if client["sex"] == "F" else "male",
    }}]
    for r in rows:
        code, display = rules.LOINC_SIT_TO_STAND_30S_ARMS if r["arms_used"] else rules.LOINC_SIT_TO_STAND_30S
        obs = {
            "resourceType": "Observation",
            "id": f"chair-stand-{r['id']}",
            "status": "final",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "exam", "display": "Exam"}]}],
            "code": {"coding": [{"system": "http://loinc.org", "code": code, "display": display}], "text": "30-second chair stand"},
            "subject": {"reference": f"Patient/{client['code']}"},
            "effectiveDateTime": r["measured_at"],
            "valueQuantity": {"value": r["stands"], "unit": "stands in 30 s", "system": "http://unitsofmeasure.org", "code": "{#}/(30.s)"},
        }
        if r["suggested_level"]:
            obs["note"] = [{"text": f"Suggested exercise: level {r['suggested_level']}, {rules.LEVELS[r['suggested_level']]}"}]
        entries.append({"resource": obs})
    return {"resourceType": "Bundle", "type": "collection", "timestamp": storage.now(), "entry": entries}


# ------------------------------------------------------------------ app
def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    storage.init(settings.db_path)
    if settings.seed:
        storage.seed_demo(settings.db_path, f"http://127.0.0.1:{settings.port}/mock/spitex-inbox", settings.inbox_secret)

    app = FastAPI(title="Sit-to-stand test API", version="0.1.0", description=DESCRIPTION, openapi_tags=TAGS)
    app.state.settings = settings
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Default test key: test-key")

    def require_key(key: str | None = Security(api_key_header)):
        if not key or not hmac.compare_digest(key, settings.api_key):
            raise HTTPException(401, "Missing or wrong X-API-Key")

    def get_con():
        con = storage.connect(settings.db_path)
        try:
            yield con
            con.commit()
        finally:
            con.close()

    key = [Depends(require_key)]

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/docs")

    @app.get("/health", tags=["Info"])
    def health():
        return {"status": "ok", "time": storage.now()}

    # ---- 1. data entry (inbound)
    @app.post("/clients", status_code=201, response_model=Client, tags=[T_ENTRY], dependencies=key,
              summary="Create a client (pseudonymous code)")
    def create_client(body: ClientIn, con=Depends(get_con)):
        try:
            con.execute("INSERT INTO clients VALUES (?, ?, ?, ?, ?)", (body.code, body.spitex_org, body.age_band, body.sex, storage.now()))
        except sqlite3.IntegrityError:
            raise HTTPException(409, f"Client {body.code} already exists")
        return dict(client_or_404(con, body.code))

    @app.post("/clients/import", tags=[T_ENTRY], dependencies=key,
              summary="Import a client list, as a Spitex system would push it")
    def import_clients(body: list[ClientIn], con=Depends(get_con)):
        created, skipped = [], []
        for c in body:
            try:
                con.execute("INSERT INTO clients VALUES (?, ?, ?, ?, ?)", (c.code, c.spitex_org, c.age_band, c.sex, storage.now()))
                created.append(c.code)
            except sqlite3.IntegrityError:
                skipped.append(c.code)
        return {"created": created, "skipped_existing": skipped}

    @app.post("/clients/{code}/sessions", status_code=201, response_model=Session, tags=[T_ENTRY], dependencies=key,
              summary="Add a test result (30-second chair stand)")
    def add_session(code: str, body: SessionIn, background: BackgroundTasks, con=Depends(get_con)):
        client = client_or_404(con, code)
        s = body.model_dump()
        s["measured_at"] = utc_iso(body.measured_at or datetime.now(timezone.utc))
        sid = storage.insert_session(con, client, s)
        con.commit()
        out = session_out(con.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone())
        payload = {
            "event": "session.created",
            "sent_at": storage.now(),
            "client": {k: client[k] for k in ("code", "spitex_org", "age_band", "sex")},
            "session": out,
        }
        background.add_task(deliver, settings.db_path, "session.created", payload)
        return out

    # ---- 2. query
    @app.get("/clients", response_model=list[Client], tags=[T_QUERY], dependencies=key, summary="List clients")
    def list_clients(spitex_org: str | None = None, con=Depends(get_con)):
        if spitex_org:
            rows = con.execute("SELECT * FROM clients WHERE spitex_org = ? ORDER BY code", (spitex_org,)).fetchall()
        else:
            rows = con.execute("SELECT * FROM clients ORDER BY code").fetchall()
        return [dict(r) for r in rows]

    @app.get("/clients/{code}", response_model=Client, tags=[T_QUERY], dependencies=key, summary="One client")
    def get_client(code: str, con=Depends(get_con)):
        return dict(client_or_404(con, code))

    @app.get("/clients/{code}/sessions", response_model=list[Session], tags=[T_QUERY], dependencies=key,
             summary="A client's history, newest first")
    def client_sessions(code: str, since: datetime | None = None, until: datetime | None = None,
                        limit: int = Query(50, ge=1, le=500), con=Depends(get_con)):
        client_or_404(con, code)
        sql, params = "SELECT * FROM sessions WHERE client_code = ?", [code]
        if since:
            sql += " AND measured_at >= ?"
            params.append(utc_iso(since))
        if until:
            sql += " AND measured_at <= ?"
            params.append(utc_iso(until))
        sql += " ORDER BY measured_at DESC, id DESC LIMIT ?"
        params.append(limit)
        return [session_out(r) for r in con.execute(sql, params).fetchall()]

    @app.get("/clients/{code}/summary", tags=[T_QUERY], dependencies=key,
             summary="Latest result, change since the previous one, suggested exercise")
    def client_summary(code: str, con=Depends(get_con)):
        client = client_or_404(con, code)
        total = con.execute("SELECT COUNT(*) FROM sessions WHERE client_code = ?", (code,)).fetchone()[0]
        rows = con.execute(
            "SELECT * FROM sessions WHERE client_code = ? AND reliable = 1 ORDER BY measured_at DESC, id DESC LIMIT 2", (code,)
        ).fetchall()
        latest = session_out(rows[0]) if rows else None
        previous = session_out(rows[1]) if len(rows) > 1 else None
        return {
            "client": dict(client),
            "sessions": total,
            "latest": latest,
            "previous": previous,
            "change_in_stands": latest["stands"] - previous["stands"] if previous else None,
            "reference": rules.reference(client["age_band"], client["sex"]),
            "suggested_level": latest["suggested_level"] if latest else None,
            "suggested_exercise": latest["suggested_exercise"] if latest else None,
        }

    @app.get("/sessions", response_model=list[SessionWithClient], tags=[T_QUERY], dependencies=key,
             summary="Sessions across clients, filtered")
    def all_sessions(spitex_org: str | None = None, since: datetime | None = None,
                     level: int | None = Query(None, ge=1, le=4, description="Only this suggested level"),
                     reliable_only: bool = False, limit: int = Query(100, ge=1, le=1000), con=Depends(get_con)):
        sql = "SELECT s.*, c.spitex_org, c.age_band, c.sex FROM sessions s JOIN clients c ON c.code = s.client_code WHERE 1 = 1"
        params: list = []
        if spitex_org:
            sql += " AND c.spitex_org = ?"
            params.append(spitex_org)
        if since:
            sql += " AND s.measured_at >= ?"
            params.append(utc_iso(since))
        if level:
            sql += " AND s.suggested_level = ?"
            params.append(level)
        if reliable_only:
            sql += " AND s.reliable = 1"
        sql += " ORDER BY s.measured_at DESC, s.id DESC LIMIT ?"
        params.append(limit)
        return [session_out(r) for r in con.execute(sql, params).fetchall()]

    # ---- 3. outbound
    @app.post("/webhooks", status_code=201, tags=[T_OUT], dependencies=key,
              summary="Register a URL that receives every new session")
    def add_webhook(body: WebhookIn, con=Depends(get_con)):
        cur = con.execute("INSERT INTO webhooks (url, event, secret, created_at) VALUES (?, ?, ?, ?)",
                          (body.url, body.event, body.secret, storage.now()))
        return {"id": cur.lastrowid, "url": body.url, "event": body.event, "signed": bool(body.secret)}

    @app.get("/webhooks", tags=[T_OUT], dependencies=key, summary="Registered webhooks")
    def list_webhooks(con=Depends(get_con)):
        rows = con.execute("SELECT id, url, event, secret IS NOT NULL AS signed, created_at FROM webhooks ORDER BY id").fetchall()
        return [{**dict(r), "signed": bool(r["signed"])} for r in rows]

    @app.delete("/webhooks/{hook_id}", status_code=204, tags=[T_OUT], dependencies=key, summary="Remove a webhook")
    def delete_webhook(hook_id: int, con=Depends(get_con)):
        if not con.execute("DELETE FROM webhooks WHERE id = ?", (hook_id,)).rowcount:
            raise HTTPException(404, f"No webhook {hook_id}")
        return Response(status_code=204)

    @app.get("/webhooks/deliveries", tags=[T_OUT], dependencies=key, summary="Log of outbound deliveries, newest first")
    def list_deliveries(limit: int = Query(20, ge=1, le=200), con=Depends(get_con)):
        return [dict(r) for r in con.execute("SELECT * FROM deliveries ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]

    @app.get("/clients/{code}/fhir", tags=[T_OUT], dependencies=key,
             summary="Export a client's reliable results as FHIR (Patient + Observations, LOINC 66247-8)")
    def client_fhir(code: str, con=Depends(get_con)):
        client = client_or_404(con, code)
        rows = con.execute(
            "SELECT * FROM sessions WHERE client_code = ? AND reliable = 1 ORDER BY measured_at, id", (code,)
        ).fetchall()
        return fhir_bundle(client, rows)

    # ---- 4. mock Spitex system
    @app.post("/mock/spitex-inbox", status_code=202, tags=[T_MOCK],
              summary="Receives webhooks like a Spitex system would, and checks the signature")
    async def mock_inbox_receive(request: Request, x_signature: str | None = Header(None), x_event: str | None = Header(None)):
        body = await request.body()
        ok = hmac.compare_digest(sign(settings.inbox_secret, body), x_signature) if x_signature else None
        with storage.db(settings.db_path) as con:
            con.execute("INSERT INTO mock_inbox (received_at, event, signature_ok, body) VALUES (?, ?, ?, ?)",
                        (storage.now(), x_event, None if ok is None else int(ok), body.decode("utf-8", "replace")))
        return {"received": True, "signature_ok": ok}

    @app.get("/mock/spitex-inbox", tags=[T_MOCK], dependencies=key, summary="What the mock Spitex system received")
    def mock_inbox_list(limit: int = Query(20, ge=1, le=200), con=Depends(get_con)):
        out = []
        for r in con.execute("SELECT * FROM mock_inbox ORDER BY id DESC LIMIT ?", (limit,)).fetchall():
            try:
                body = json.loads(r["body"])
            except ValueError:
                body = r["body"]
            out.append({"id": r["id"], "received_at": r["received_at"], "event": r["event"],
                        "signature_ok": None if r["signature_ok"] is None else bool(r["signature_ok"]), "body": body})
        return out

    return app


app = create_app()
