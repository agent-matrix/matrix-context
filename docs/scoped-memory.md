# Scoped procedure review

This optional local profile runs beside the original service. It has a separate SQLite file and a loopback listener. No existing UI, manager method, retrieval index or console route exposes the ledger.

PR #5 at `6bb8aae38aad0393b406df312b32c0832e5341eb` targets `master` from the same source as this branch. It proposes similarity-based deduplication and tags for supersession. This profile retains the predecessor and the proposed successor. Exact source event replay is idempotent and changed content under the same event conflicts. Similar text alone cannot establish that two observations are interchangeable. Reconcile this adapter with any later landing of #5 before sharing storage.

## Local integration

1. Construct `lifecycle.reviewed.Lessons(path, evidence)` with a private file and a fast local lookup of previously authenticated, independently assessed MatrixLab bundles by evidence ID. A missing or replaced proof suppresses recall. Never source this lookup from the writer or a request body.
2. Pass the ledger and a token-to-`Member` resolver to `serve.rest.reviewed.create_reviewed_app`. Revalidate membership on each request. Require an exact tenant, workspace, actor and non-root scope. A host must provide real authentication, timeouts, isolation and storage controls before any deployment.
3. Use the OS adapter with explicit scope. POST /v1/remember accepts an episodic or procedural item with one source event, also accepted as a single `source:` tag. Use the run ID for procedure proposals. Record failures as separate episodic events and query them with `pin_experts` set to `["episodic"]`. POST /v1/recall returns both item shapes. The profile uses exact case-folded word overlap and a conservative UTF-8 byte budget.
4. Only a trusted operator may invoke `grant` in process after reviewing the exact text against the event, actor, scope, trusted proof and expiry. The hello fixture proves the observation only. The reviewer determines whether it supports that lesson. The proof must belong to the same run, tenant and project. A worker cannot grant itself access via HTTP. Enable procedure reads explicitly with `store.procedures = True`.
5. A pending successor leaves the active version in place. Granting it removes its predecessor from the active index in the same transaction. `revoke` deletes the index entry and retains the history. It never reactivates a predecessor. Responses use no-store and every read checks the proof again. For rollback disable procedure reads, retain the ledger privately, and close the optional listener. The original service is unchanged.

## Independent check

Run `python -m pytest -q tests/test_lm_memory_scope.py`. For the additional offline replay, place Matrix OS at `02880eb2e4d20caffa37be8c1275608104854a6e` and MatrixLab's `hf` directory at `636e32ecdaab58a944eb3844515d2562e1c638f2` on PYTHONPATH. Set `MATRIX_LAB_CHECKS` to the trusted checkout's `hf/tests/test_lm_independent_check.py` and `MATRIX_HELLO_ROOT` to the hello checkout at `28c4056f5d7e9f6f38e5289cdd933419ce76cd00`. This test executes local fixture code in the MatrixLab environment and needs Linux user and network namespaces. It uses one isolated stdio call and two synthetic memberships. No live identity, service, inference or production authorization participates.
