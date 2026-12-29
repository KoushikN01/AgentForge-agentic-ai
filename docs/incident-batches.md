# Stage 1 — Incident batches

The request was to manage several reports without changing the single-case investigation or approval path. This is the backend intake stage. Branch `feat/incident-batches` starts at `4633672` after PR #1.

## Try it in FastAPI /docs

Submit this JSON to `POST /incident-batches` once.

```json
{
  "incidents": [
    {"title":"Tax mismatch","description":"Order 101 excludes tax","category":"billing"},
    {"title":"Login outage","description":"Valid logins return 500","category":"auth","severity":"critical"}
  ]
}
```

A 201 response includes batch_id, created_at, total, status_counts and incidents. Both start as new. Login appears first because critical defaults to priority 1 and medium to 3. High maps to 2 and low to 4. A strict integer priority from 1 to 4 overrides severity ordering. Equal priorities retain submission order. Category defaults to general. Severity defaults to medium. These fields come from the caller or defaults, without model inference.

1. Find recent groups via `GET /incident-batches?limit=20&offset=0`.
2. Read `GET /incident-batches/{batch_id}` for the live breakdown. Unknown groups return 404.
3. Read one full state via `GET /incidents/{id}`. Start a selected case using `POST /incidents/{id}/investigate` only against an appropriately prepared project.
4. Inspect the evidence, tests and patch. Approve or reject each case independently through the existing routes. Read the batch again to see updated counts.

## Design and failure handling

The new router validates 1–100 reports before writing. Blank text, unsupported severity, unknown fields and invalid priorities yield 422. The cap bounds transaction size. It is a starting policy, not a throughput measurement.

The repository opens one transaction, flushes independent incident rows and adds membership rows. A failed insert rolls back the group. The composite unique constraint protects original positions. The incident primary key on membership allows one group per incident. The join reads current status and skips state_json. Group metadata is available through the batch API. Legacy state and API shapes remain unchanged.

Startup creates the additional table via SQLAlchemy create_all. Existing cases remain ungrouped. Back up persistent data before rollout and ensure the service can create the new table. No existing columns change. An older server can still read individual rows but does not expose grouping.

## Checks and limits

Run `python -m pytest -q` from the repository root. The new tests exercise invalid submissions, tie ordering, the 100-item boundary, a reopened SQLite file, rollback after flush, and a scripted investigation plus approval with an untouched sibling. Run `python evaluation/run_evaluation.py` with both AMD_API_KEY and OPENAI_API_KEY unset for scripted evaluation.

A submission creates records only. There is no batch worker, dedicated UI, idempotency key, access control or cross-patch conflict check in this change. Repeating a POST creates another batch. Keep this API in a trusted environment. Future work includes sequential dispatch with isolated context. Parallel execution and production rollout require additional safeguards.

Verified locally on Python 3.12 with SQLite: 171 backend tests passed, including 14 new cases. One AnyIO pytest deprecation warning remains. All three scripted scenarios reached human approval with passing sandbox tests and zero retries. The unchanged frontend built successfully. PostgreSQL and live model calls were not tested.
