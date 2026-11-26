# Test API (fake data only)

A small API to try how data would come **in** to our app (inbound: from the phone, typed by a nurse, or pushed by a Spitex system) and go **out** (outbound: webhooks to a Spitex system, FHIR export). It keeps everything in one SQLite file. Nothing is shared unless you share the URL.

## Start it

**On your laptop** (Python 3.10 or newer), from the repo root:

```bash
pip install -r api/requirements.txt
python -m api
```

Then open http://localhost:8000/docs

**In GitHub Codespaces** (nothing to install):

1. On the repo page: **Code > Codespaces > Create codespace on main**.
2. In the terminal: `API_KEY=pick-a-key python -m api`
3. Open the **Ports** tab, open port 8000 in the browser and add `/docs` to the address.
4. To let teammates use your running API: right-click the port, **Port visibility > Public**, and send them the address (`https://<codespace-name>-8000.app.github.dev/docs`) and the key. The codespace stops after a while without use; start the API again when you come back.

## Try it in five minutes (in /docs)

1. Click **Authorize** and enter the key (`test-key` if you did not set one).
2. `GET /clients`: three demo clients, C-001 to C-003, with a few weeks of results.
3. `POST /clients/{code}/sessions` on `C-001` with `{"stands": 9}`: the answer includes the CDC reference and the suggested level, same rule as the app.
4. `GET /mock/spitex-inbox`: the mock Spitex system has received that new session, with `signature_ok: true`. That is the outbound round trip.
5. `GET /clients/C-001/summary`, `GET /clients/C-001/sessions?since=2026-11-01T00:00:00Z`, `GET /sessions?level=2`: following clients over time.
6. `GET /clients/C-001/fhir`: the same results as FHIR (Patient + Observations, LOINC 66247-8).
7. Optional: `POST /webhooks` with your own https://webhook.site address to watch the data leave the machine (fake data only).

## Endpoints

| Group | Endpoint | What it does |
| --- | --- | --- |
| Data entry (inbound) | `POST /clients` | Create a client: code such as C-004, Spitex organisation, age band, sex |
| | `POST /clients/import` | Bulk import, as a Spitex system would push its client list |
| | `POST /clients/{code}/sessions` | Add a 30-second chair stand result; returns reference and suggested level; triggers webhooks |
| Query | `GET /clients`, `GET /clients/{code}` | Clients, optionally one Spitex organisation |
| | `GET /clients/{code}/sessions` | History, newest first, with `since` / `until` / `limit` |
| | `GET /clients/{code}/summary` | Latest result, change since the previous one, suggested exercise |
| | `GET /sessions` | Across clients: filter by organisation, date, suggested level, reliable only |
| Outbound | `POST /webhooks`, `GET /webhooks`, `DELETE /webhooks/{id}` | URLs that receive every new session, signed with HMAC-SHA256 if a secret is set |
| | `GET /webhooks/deliveries` | Log of every delivery attempt with its HTTP status |
| | `GET /clients/{code}/fhir` | FHIR R4-shaped Bundle of the reliable results |
| Mock Spitex system | `POST /mock/spitex-inbox`, `GET /mock/spitex-inbox` | Stands in for a Spitex system: receives webhooks and checks the signature |

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `API_KEY` | `test-key` | Key expected in the `X-API-Key` header. Change it before sharing a public URL |
| `DB_PATH` | `api/data/test-api.db` | The SQLite file. Delete it to start again from the demo data |
| `SEED_DEMO` | `1` | `0` starts with an empty database |
| `PORT` / `HOST` | `8000` / `127.0.0.1` | Where the server listens |
| `MOCK_INBOX_SECRET` | `demo-secret` | Secret of the demo webhook to the mock inbox |

## Rules for this test

- **Fake data only.** Clients are codes such as `C-001`; the API refuses anything else as a code. No names and no health details in notes.
- The level rule is a copy of the one in `logic.js`. A test fails if the two CDC tables ever differ.
- This is not a production service. Before any real client data it would need: login per Spitex organisation instead of one shared key, an audit log, encryption and backups, hosting in Switzerland, a data processing agreement with each Spitex organisation, and the FHIR output checked against the Swiss profiles.

## Tests

```bash
python -m pytest api/tests -q
```

They cover data entry and queries, the level rule against `logic.js`, the FHIR export, and a live webhook round trip to the mock inbox.
