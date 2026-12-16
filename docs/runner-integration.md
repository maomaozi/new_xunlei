# Runner integration implementation evidence

## 2026-10-25: source and protocol validation

The download lifecycle is being consolidated into one application snapshot. The Runner loopback proxy is the only creation channel. Local Bolt task records, per-file records and `/device/debug` are the primary query sources; cloud task listing is optional background enrichment.

The root demonstration client is a protocol reference only and is never imported. The production adapter uses `cryptography`, explicit instance/account identity, checksummed Bolt metadata, the actual transaction ID offset (48 bytes within metadata), inline buckets and Gob wire type descriptors. Reads run in worker threads and never write the engine database. Account isolation uses exact paths `<user>.taskinfo.db/LocalTaskInfo` and `<user>.files/files/LocalFile`.

The parent reviewer exercised the production reader against both existing Runner homes without changing their settings. Initial parsing recovered 10 tasks / 42 files on QNAP and 28 tasks / 900 files on Synology. Subsequent scoped-bucket validation identified the extra `files` hierarchy, now handled explicitly. All sampled existing task records omitted the zero-valued `DLTaskId`; `ResourceId` is not assumed to be a substitute.

Dedicated real protocol probes, run by the parent reviewer, established:

- Synology does not expose `/device/v1/touch_dltask` (HTTP 404).
- QNAP returns HTTP 200 `{}` for an unknown kernel ID; this cannot prove success.
- Loopback `POST /drive/v1/task` created a dedicated controlled HTTP task immediately in `Process`, initially queued and without a kernel mapping.
- Loopback `PATCH /drive/v1/task` with `spec.phase=pause` changed that task to `PHASE_TYPE_PAUSED` within one second; `running` returned it to `PHASE_TYPE_PENDING` within one second. Queued means runnable, not downloading.
- Only dedicated probe tasks were deleted. Existing workload, credentials and engine settings were preserved.

The supported policy therefore tries touch only with a trustworthy per-instance mapping and uses the configured Runner proxy fallback when needed. Proxy fallback remains dependent on the cloud. Per-item action results include transport and confirmation status; local `{}` acknowledgements are never treated as state transitions.

Implementation and application-level acceptance are complete. Backend lint, formatting, type checks and 61 tests pass; frontend and browser evidence follows below. Native-engine limitations remain explicitly documented. No production deployment, commit or push was performed.

## 2026-10-25: frontend and reproducible browser validation

The frontend now uses one TanStack Query key (`downloads`) for navigation, overview, filtered task lists and task details. Every transport request asks for the complete shared inventory; filtering happens after observation. Actions immediately mark affected rows pending, disable repeat controls, apply per-item confirmed/partial results to the shared inventory, recalculate counts and refresh. Details and phone action sheets follow the current shared row. Unsupported controls are disabled. The existing sidebar, mobile tab bar, BottomSheet, long-press ActionBar, neumorphism, frosted surfaces and accents are retained.

Observation ordering uses `(epoch, version)`: lower versions within the same epoch cannot roll back a newer query/action; a new epoch replaces an older cached snapshot after a backend restart or instance switch. An action response from a different epoch is ignored by the cache. The next authoritative query supplies the new instance's inventory. The UI gives brief Chinese messages for stale local/live sources and failed or partial operations; it adds no protocol choice or InnerWeb integration.

Frontend checks completed with Bun:

- `bun --bun run lint`: passed.
- `bun --bun run test`: 23 tests passed in 7 files. New cases cover action capability/pending behavior, mixed batch feedback, partial deletion retention, merged filtering/counts, local-only observations, stale response rejection and epoch changes.
- `bun --bun run build`: passed (TypeScript and Vite production build).

The browser harness in `backend/tests/browser_runner_app.py` runs the actual built frontend, FastAPI routes, production Runner service, local JWT/EngineClient transport and app SQLite history. Native engine/cloud requests use deterministic `FakeRunner` HTTP transport. It uses an automatically created temporary directory, does not launch an engine, and never contacts Xunlei. Test resets are serialized against snapshot collection and clear only its own temporary history. This is simulated E2E, separate from the parent's native Runner protocol probes.

The eight browser scenarios passed against a freshly restarted isolated API:

1. Desktop, light theme: pending pause, observed pause, queued resume, updated filters/counts, fresh details and local-proxy creation.
2. Desktop, dark theme: the same workflow.
3. 390px touch phone, light theme: pending pause/resume, fresh BottomSheet/details and a physical long press followed by ActionBar control.
4. 390px touch phone, dark theme: the same workflow.
5. Partial delete sync failure: the row and useful failure message remain visible.
6. Unconfirmed touch acknowledgement: timeout feedback, retained task and no success claim.
7. Unreadable persisted records with valid memory telemetry: useful live progress remains visible.
8. A newly constructed production observer with a different epoch and a lower version: the already open browser accepts and displays a newly added task.

The theme/viewport scenarios checked for horizontal overflow and browser runtime/API 5xx errors; none were found. Each screen used `/downloads?status=all` with no separate browser `/downloads/live` poll. The epoch scenario observed a real UUID change and a version decrease before checking the new row.

Artifacts for this run are `/tmp/xunlei-runner-browser-e2e/results.json` and screenshots in the same directory, including `desktop-light-initial.png`, `desktop-dark-initial.png`, `phone-390-light-initial.png`, `phone-390-dark-initial.png`, `partial_delete.png`, `timeout.png`, `degraded.png` and `new-epoch.png`. Temporary files are excluded from Git.

Reproduce from two terminals after installing project dependencies and building the frontend:

```bash
cd backend
uv run uvicorn tests.browser_runner_app:app --host 127.0.0.1 --port 8019 --no-access-log
```

```bash
cd frontend
bun --bun run test:e2e:runner
```

The frontend pins `playwright-core` as a dev dependency. Install its matching Chromium using `bunx playwright-core install chromium`, or set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to an existing compatible Chromium. This host used `/home/maozi/.cache/ms-playwright/chromium-1234/chrome-linux/chrome`. `RUNNER_E2E_URL` and `RUNNER_E2E_OUTPUT` optionally select the isolated server URL and artifact directory. Stop the test server after the run; its lifespan removes the temporary data directory.

## Native verification limitation

The parent reviewer confirmed that deleting the dedicated native task's cloud record can return HTTP 200 and subsequent cloud lookup HTTP 404 while its queued `Process` entry remains locally present. The implementation consequently does not equate successful proxy deletion with confirmed local removal: it reports an unconfirmed outcome and preserves files until fresh local sources prove the engine has stopped retaining the task. No actual native download or mapped pure-touch workflow was proven in the available live environment. The simulated E2E exercises those controlled state transitions reproducibly; it is not evidence of native throughput or offline-control support on Synology.

## 2026-10-25: persistent deletion reconciliation

The list previously kept timeout operations indefinitely, even after local removal settled.
An unmapped native LocalTaskInfo record could also keep an obsolete RUNNING/ERROR phase after
successful cloud deletion and disappearance from both Process and Running. That historical
record is distinct from a live or mapped kernel task.

Deletion now reconciles late outcomes on observation. For an unmapped native history record,
successful cloud deletion and fresh absence from both live inventories retire the application
row with a SHA-256 fingerprint of the native record. The native database remains read-only;
`local_history_retained=true` reports that its metadata still exists, without falsely setting
`locally_removed=true`. An identical record stays retired across polling and history reloads;
a changed record, new kernel mapping, or live reappearance exposes the task again. Confirmed
deletions cannot be reopened by delayed optional cloud enrichment. A new append-only SQLite
migration persists the fingerprint without resetting existing data.

File deletion remains explicit and bounded to associated paths. Cleanup intent persists with
the operation; late confirmation leaves requested cleanup retryable rather than unlinking files
during a GET. Legacy operations that did not store cleanup intent preserve their files.
Native batch deletion encodes repeated `task_ids` query parameters rather than comma joining.

Regression coverage in `backend/tests/test_runner_tasks.py` includes delayed deletion after a
history reload, failed local sources, cloud-only history, stale cloud enrichment, native history
retirement with/without file cleanup, repeated deletion, changed native mappings, and retained
Process/Running/kernel state that must prevent confirmation and cleanup.

Read-only verification used a temporary private SQLite backup and the actual Runner debug/Bolt
snapshots, with cloud requests disabled. All 17 pre-existing timeout deletions disappeared from
the copied inventory and remained absent after history reload; 9 retained unmapped native
records, 8 had no local record. Both local sources were available. Only the temporary copy was
migrated/updated and it was removed afterward. The production database, downloaded files and
running services were unchanged. This verifies reconciliation against observed native data;
it does not claim physical removal of the engine's historical metadata.

Final checks: backend Ruff lint/format, mypy and all 87 pytest tests passed; frontend Bun
lint, all 23 Vitest tests, TypeScript and Vite build passed. No service restart or deployment
was performed; the running backend needs to load these changes before production history
is reconciled.

## 2026-10-25 deployment verification

Deployed on explicit user request through the existing `xunlei-web.service` user service.
A private SQLite backup and file baseline were saved under the ignored `backend/data/backups/`
directory before restart. Startup applied schema migration 4 without resetting data. The
frontend responds successfully, the engine is running and logged in, and local observations
report no source errors. All 17 previously visible timeout deletions are absent from the live
inventory; the total changed from 293 to 276. All 18 associated existing files retained their
size, inode and modification time, and files up to 1 MiB also retained their SHA-256 digest.

The exact deletion-fix commit contents were also exported over `main` into a temporary
checkout, excluding unrelated pre-existing worktree changes. Backend Ruff lint/format,
mypy and all 75 tests passed there; frontend lint, all 23 tests and production build passed.
Post-restart polling confirmed list/live totals of 276 and HTTP 404 for all 17 deleted details.

## 2026-10-25: unfinished-file cleanup

A second reproduction used the movie task whose final `.mkv` path was absent while the exact
`<filename>.mkv.xltd` sibling still contained unfinished data. Checking only the recorded final
path had incorrectly treated physical cleanup as complete. Native task deletion does not
substitute for application cleanup of that partial file.

Engine cleanup now includes the exact `.xltd` sibling of each associated non-directory path.
It uses no filename glob and no recursive directory deletion, and the existing root/symlink
checks also apply to derived partial paths. Filenames containing brackets are covered.
An explicit `delete_files=true` retry of an already retired task rechecks both local sources
and performs cleanup without resubmitting a confirmed cloud deletion. Success clears any
previous pending-cleanup message. Preserving files still preserves partial files as well.

Regression coverage includes absent/present final files, partial cleanup after history reload,
retries of previously confirmed deletions, failed local observations, unrelated siblings,
symlinks outside the download roots, and partial files inside a multi-file task folder.
Cleanup also protects paths referenced by another live task or native kernel mapping, so
retrying an old deletion cannot remove a new download that reuses the same final filename.

Validation: the current backend passed Ruff lint/format, mypy and all 103 tests. The exact
cleanup-fix contents, exported over `main` without unrelated worktree changes, independently
passed the same checks and all 82 backend tests. No frontend change was needed.

Deployment/recovery: after backing up SQLite and the reported 12,487,960-byte partial file
under ignored private backups, restarted the existing user service. Retried only the task
whose persisted operation already requested file deletion, using the normal delete endpoint
with `delete_files=true`. It returned confirmed with an empty message and no cleanup errors;
both the final and exact partial paths are absent, and the private backup is retained.

## File cleanup after delayed removal

The delete action owns its in-flight status. A poll can resume previously requested cleanup
after timeout or restart once the cloud has acknowledged deletion and both local sources
confirm removal. Schema version 6 adds a per-task file identity snapshot. A delayed pass
only removes unchanged files within configured roots. An old row with no snapshot can
retire automatically when the files are already missing. Existing unverified files need
an explicit retry. A failed cleanup keeps its diagnostic across polls.

When a task directory remains nonempty, the response lists eligible zero-byte .xltd
files directly inside it under `cleanup_candidates`. A retry may include reviewed paths
in `partial_files` with `delete_files=true`. Approval applies to that request only.
The service checks the previous candidate list, directory membership, current file type,
size and competing active tasks. A retry with `delete_files=false` leaves the remaining
files in place. The browser harness exercises the review flow in the `cleanup` scenario.
