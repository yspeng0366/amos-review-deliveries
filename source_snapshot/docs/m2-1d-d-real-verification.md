# M2-1D-D — Real Cue Verification Runbook

## Credential path (the only supported one)

The Manus Adapter resolves `secret_ref = env:MANUS_API_KEY` from the
**AMOS process environment** at request time. The database stores
only the `secret_ref` string. There is no file-based credential, no
`vault://` resolution (explicitly rejected by the adapter), and the
key never appears in logs, errors, reports, or packages — it is sent
only as the `x-manus-api-key` header to `api.manus.ai`.

The credential stored in the separate Manus connector belongs to the
connector's own client; AMOS cannot and must not extract or reuse it
from connector storage.

## Operator steps for the real run

1. In a shell you control, export the key from your own password
   manager (do not write it into any file in this repository):
   `export MANUS_API_KEY=<value>` and `export AMOS_REAL_MANUS=1`.
2. Run exactly one harness node:
   `.venv/bin/python -m pytest tests/test_m21dd_real_api.py -q`
   All local preflight (imports, TestClient, registry seeding) and
   the adapter's `health_check` + `check_binding` (agent.list: the
   configured Cue Agent must be visible in this account) complete
   BEFORE any real submission; a binding mismatch aborts the run.
3. Expected evidence on success: health check healthy and binding
   confirmed through the adapter; task created via the formal API
   (`POST /coordinator/plan`, Cue required); exactly ONE submit turn
   for the child task AND exactly ONE observed `task.sendMessage`
   HTTP call at the transport layer during the drive window (the
   harness counts method + endpoint category only — never headers,
   bodies, or credentials); child task `succeeded`; collected result
   contains the run's unique `AMOS-M21DD-…` marker; DispatchRecord
   `completed`; formal API read-back agrees. Evidence limitation:
   the transport counter observes the harness process during its
   single-task drive window — attribution rests on the run's
   exclusivity (one plan, one child), not on a production monitor.

## Rerun safety

If the harness fails AFTER the plan call, a real task may already
have been submitted. Do NOT rerun blindly: first inspect the original
AMOS task and the remote state. A re-drive of an existing task is
poll/collect-only by design (dispatch records), but a fresh harness
run creates a NEW plan and would submit again — only do that after
confirming the original task's final state.
4. Cost: exactly one task submission to the bound default Cue Agent.
   Whether Cue dispatch draws on Manus credits or the Cue weekly
   quota is undocumented; the earlier connector-level probe showed
   no credits change. Treat quota impact as unverified.

## What a successful run does and does not change

- It verifies the AMOS-internal real loop for THIS environment.
- The harness flips verification only inside its own scratch test
  database. Promoting the production seed's `cue` entry to verified
  is a separate, evidence-based registry update after the run.
- Artifact download/hash backfill is **not implemented and not
  verified** (discovery only). This is an AMOS implementation gap,
  not an official Manus product limitation; see the M2-1D-D
  report's capability classification.

## M2-1D-E — Credential injection paths (audited 2026-12-10)

One rule for every environment: AMOS stores only `env:MANUS_API_KEY`
in its database; the value lives in the process environment of BOTH
the API and the Worker. Never pass the key as a command-line
argument, never put it in a task body, an API response, a log line,
or any file tracked by git.

**Local development (no Docker).** The application reads the process
environment directly (it does not parse `.env` files itself). Either
export in your shell before starting each process:

    export MANUS_API_KEY=<value from your password manager>

or keep the value in a local `.env` file (chmod 600, git-ignored —
see `.gitignore`) and source it into the shell:

    set -a; . ./.env; set +a

**Docker Compose.** `docker-compose.yml` already passes
`MANUS_API_KEY: ${MANUS_API_KEY:-}` to BOTH the `amos-api` and the
`worker` services. Compose interpolates `${...}` from your shell
environment or from a `.env` file placed next to the compose file
(that file is git-ignored; `.env.example` documents the shape with
placeholders only). Start with `docker compose up` from a shell
where the variable is set, or with the `.env` file in place.

**Placeholder guard.** Copying `.env.example` without replacing the
placeholder does not create a working credential: the adapter
rejects known placeholder values (CHANGE_ME, your-…-here, all-x/all-*
strings, etc.) as a configuration error and never sends them to the
API. A missing variable likewise fails closed with a clear
configuration error — the adapter reports `unknown` health, it does
not guess.

**Preflight (presence only, prints nothing sensitive).**

    [ -n "${MANUS_API_KEY:-}" ] && echo present || echo absent

Run it in the shell of each process (API host, Worker host) before
the authorized real run.

**Authorization step.** The real harness
(`tests/test_m21dd_real_api.py`) runs only when the operator has set
`AMOS_REAL_MANUS=1` in addition to the key, after the preflight
shows `present` for both processes. Setting the key alone never
triggers a real run. Never send the key to Muse or ChatGPT.
