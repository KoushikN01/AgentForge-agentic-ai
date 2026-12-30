# Stage 2 — Sequential investigation in GitHub Codespaces

This branch builds on Stage 1 (PR #2). It adds one action to investigate the remaining new members of a batch, one at a time. Use the API docs to start a batch and the React UI to inspect individual incidents.

## Start once, reopen later

1. In GitHub, select `feat/sequential-investigations` in the branch menu. Choose **Code → Codespaces → Create codespace on feat/sequential-investigations**. Use the default Linux environment with Python 3.10+ and Node.js.
2. In the browser terminal at the repository root, run `bash scripts/codespaces.sh setup`. This installs a Python environment with CPU PyTorch and the frontend dependencies. Allow time for downloads.
3. Run `bash scripts/codespaces.sh check`. The four selected tests use scripted AI responses. They exercise real API calls, SQL state changes and temporary projects. No API key is needed.
4. For live AMD requests, create an AMD_API_KEY development environment secret at https://github.com/settings/codespaces and limit access to this repository. Restart the codespace after adding it. The launcher targets AMD Token Lab. Never paste credentials in repository files. Live usage may cost money.
5. Run `bash scripts/codespaces.sh run`. Wait for model loading and Vite startup. Keep that terminal open. In **Ports**, open the private forwarded address for 5173 for React, and append `/docs` to the private address for 8000 for FastAPI. Add the ports manually if needed. The frontend routes /api through Vite in Codespaces.
6. Stop with Ctrl+C, then stop the codespace at https://github.com/codespaces. Reopen that same environment next time. On a clean branch, run `git pull --ff-only` then repeat check or run. Repeat setup if dependencies changed or the environment was rebuilt. Keep work you need in Git. The local database and temporary workspaces are not durable backups.

## Exercise the live API

In Swagger, expand **POST /incident-batches**, choose **Try it out**, and execute this body.

```json
{
  "incidents": [
    {"title":"Order total","description":"Order 101 lacks tax","severity":"medium"},
    {"title":"Login","description":"POST /api/auth/login returns 500 for valid credentials","severity":"critical"}
  ]
}
```

Copy batch_id from the response. Execute **POST /incident-batches/{batch_id}/investigate** once with that ID. HTTP 202 returns the accepted queued_ids in execution order. Login runs first. Poll **GET /incident-batches/{batch_id}** for counts and open **GET /incidents/{incident_id}/timeline** for individual events after each run. A 404 means the group is unknown. A 409 means the group is busy, another request claimed a member, or nothing new remains.

The bundled project intentionally has multiple defects. A targeted test file can still fail because another bug remains. A passing targeted test does not guarantee all other tests pass. Review the diff before a decision. Approval writes to the sample project in your checkout. Reject demo patches to keep it unchanged.

## Workflow and design

```mermaid
flowchart TD
  A[Read batch in priority order] --> B[Reserve new members atomically]
  B --> C[Claim next queued ID]
  C --> D[Create fresh workspace and graph]
  D --> E{Investigation outcome}
  E -->|Failure| F[Record failure and clean up]
  E -->|Review passes| G[Wait for individual approval]
  F --> H{More queued IDs?}
  G --> H
  H -->|Yes| C
  H -->|No| I[Finish dispatch]
```

The database update checks the previous status and writes both status and state_json. A lost claim rolls back the whole reservation. The original single-start route uses the same conditional update. The runner commits each claim before the graph starts so model requests do not hold the reservation transaction open. Each case loads its own state, evidence, retrieval results, retry budget, events and workspace. The shared knowledge collection and AMD client are reused.

FastAPI BackgroundTasks runs in the API process. A crash or database outage can strand queued or in-progress rows. No durable worker, recovery lease, parallel execution within a batch, or patch conflict detection is included. Different batches can overlap. A waiting approval does not block dispatch. This API has no user authentication. Keep ports private and use trusted demo code only. Test subprocesses drop selected credentials, but a filesystem copy is not a security boundary.

## Interview practice

- **Why reserve all cases before dispatch?** A second request should see the queue before the first model call. If any conditional update loses a race, rollback prevents partial ownership.
- **What does 202 mean?** The API accepted work. Clients check group status and per-incident results to see what actually happened.
- **Why continue after failure?** Independent cases should retain their own outcomes. A workspace or graph error is recorded for that case before the next one starts.
- **How would you support restarts?** Add a persistent job queue, expiring worker leases, idempotent retries and reconciliation with stored incident state.

## Verification record

On branch `feat/sequential-investigations` based on `15fceb8`, the Python 3.12 SQLite suite passed 176 tests with one AnyIO deprecation warning. A local tokenizers version conflict was resolved before verification. The four launcher checks and a separate subprocess credential test passed. The three scripted evaluation cases reached individual approval with passing tests and no retries. The frontend built with Codespaces settings. A local startup probe with a placeholder key verified the Vite proxy, health endpoint and Swagger UI. Hosted Codespaces setup, live AMD generation and PostgreSQL remain unverified.
