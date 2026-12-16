# Architecture

## Overview

```text
Browser (React SPA, PWA)  ──/api/v1──▶  FastAPI (single worker)
                                         ├─ XunleiApi (httpx, async)  ──▶ xluser-ssl.xunlei.com (auth)
                                         │                            ──▶ api-pan.xunlei.com (drive, pinned IP)
                                         ├─ TransferManager           ──▶ VIP CDN (Range downloads)
                                         │                            ──▶ Aliyun OSS (STS uploads)
                                         └─ SQLite (settings, account, transfers)
```

The backend talks to the Xunlei API directly (typed async client) and supervises the official
`xunlei-pan-cli` engine for downloads; endpoints and payloads were verified against the live
API on 2026-10-23/24.

## Xunlei protocol used

| Feature | Endpoint |
|---|---|
| QR login | Engine `/auth/qrlogin` and `/auth/qrlogin/status`, exposed under `/api/v1/engine/login/*` |
| Session | Encrypted InnerWeb `POST /fetch`, `action.get_token`; OAuth refresh is owned exclusively by the engine |
| Profile / VIP | `GET /v1/user/me` (auth host) |
| Quota | `GET /drive/v1/about` |
| List | `GET /drive/v1/files` with `filters` (`trashed`, `starred`, `mime_type.prefix`, `category`); `parent_id=*` searches all folders |
| Details / link | `GET /drive/v1/files/{id}` → `web_content_link`, `links` |
| Folder / rename | `POST /drive/v1/files` (drive#folder), `PATCH /drive/v1/files/{id}` |
| Batch | `POST /drive/v1/files:batchMove|batchCopy|batchTrash|batchUntrash|batchDelete`, `files:star|unstar` |
| Empty trash | `PATCH /drive/v1/files/trash:empty` (PikPak-compatible, not live-tested) |
| Upload | `POST /drive/v1/files` (`UPLOAD_TYPE_RESUMABLE`, GCID) → `PHASE_TYPE_COMPLETE` = instant, else `resumable.params` STS → OSS PUT / multipart |
| Cloud add | `POST /drive/v1/files` (`UPLOAD_TYPE_URL`; BT sub-files via `url.files: ["0","2"]`), list `GET /drive/v1/tasks?type=offline`, delete `DELETE /drive/v1/tasks?task_ids=&delete_files=` |
| Engine download | `POST /drive/v1/task` (`user#download-url` link / `user#download` cloud file, space and `params.target` = `device_id#<id>`, `sub_file_index: "0-2,5"`, `parent_folder_id` = engine folder); pause/resume `PATCH /drive/v1/task` `set_params.spec = {"phase":"pause"\|"running"}`; list/delete with `space` |
| Link sub-files | `POST /v1/shield/captcha/init` (action `POST:/drive/v1/resource/list`, `meta.captcha_sign` = 10-round salted MD5, token cached ~300 s) → `POST /drive/v1/resource/list` with `X-Captcha-Token`; leaf `file_index` is the BT file index |
| Shares | `POST /drive/v1/share` (`restore_limit: "-1"` is required for unlimited restores), `GET /drive/v1/share/list`, `POST /drive/v1/share:batchDelete` |
| Events | `GET /drive/v1/events` |

## Networking

- `custom_host_to_ip` pinning: the URL host is replaced with the IP while `Host` and the
  TLS SNI/verification name (`sni_hostname` extension) stay on the original domain.
- IPv4-only sockets (`local_address=0.0.0.0`), bounded retries with exponential backoff.
  Non-idempotent requests are retried only when nothing reached the server.
- API calls share a pooled client; CDN downloads, OSS uploads and the stream proxy use a
  client without keep-alive because those nodes drop idle connections.
- CDN links are bound to the requesting public IP. `download.proxy_browser_downloads`
  streams browser downloads/playback through `/api/v1/files/{id}/stream` (Range aware).

## Transfers

- Rows live in the `transfers` table; in-memory runtime state (bytes, speed, segments) is
  flushed every second and on pause/stop, so downloads resume from their segments.
- Downloads: `<name>.xltd` pre-allocated file, N segments with `os.pwrite`, global token
  bucket rate limiter, link refresh on 403/410 and after repeated network errors, atomic
  rename on completion, conflict policy applied once.
- Uploads: GCID (cached per size+mtime) → create → instant or OSS (single PUT with retries,
  or multipart with per-part retries and abort on failure). A retry first checks the cloud
  entry of the previous attempt to avoid empty `PENDING` duplicates named `x(1)`.

## Download engine

```text
EngineService ──spawn──▶ engine/xunlei-pan-cli -q run runner   (HOME=data/engine, PLATFORM=qnap,
     │                     ALLOW_CUSTOM_PLATFORM=true, DriveListen=127.0.0.1:<control_port>)
     ├─ LauncherServer 127.0.0.1:<launcher_port>  ◀── engine asks /launcher/auth
     └─ EngineClient ──▶ engine loopback API (status, local_config, QR login, folders, trial)
cloud task (POST /drive/v1/task, target device_id#<id>) ──MQTT──▶ engine ──▶ xldownloadlib
```

- Process: `ALLOW_CUSTOM_PLATFORM` skips hardware detection; the watchdog restarts the engine
  with exponential backoff, adopts a running engine through `pan.pid`, restarts it when launch
  settings change and pushes runtime settings to `/device/local_config`. Other runners on the
  host are reported because one device id may only be online once (MQTT kick-out).
- Platform configuration: `engine.platform` accepts `qnap` (default), `synology`, `docker`,
  and `linux`. Saving a different platform restarts the engine. The launch environment
  passes the configured device identity through `DeviceId`; `--info` writes device
  information and cannot set that identity. Linux exposes local configuration and QR
  login, and HTTP download plus proxy pause/resume were verified on 3.23.3. The observed
  account had `PLATFORM_LINUX=UNSUBMITTED` and ran under a protection period, so this does
  not establish lasting platform authorization. Its enabled VFS can also create cloud
  drive placeholders in the download directory.
- Platform-specific startup, capability-aware settings, separate device spaces, remote
  task controls, storage mounts and HTTP webhook delegation are documented in
  [platform-integration.md](platform-integration.md). Linux and Docker skip the Launcher;
  unsupported runtime controls are disabled and rejected by the settings API.
- Readiness: `/device/healthz` is probed independently from optional `/device/status`.
  A healthy local API means `running` even when the platform omits detailed status (observed
  on Synology). `login_status_known=false` distinguishes unavailable account information from
  a confirmed logout; QR polling is login-attempt progress, not proof of current account state.
  Missing status/config routes are cached until the next launch. Diagnostics are returned in
  `EngineStatus.message`; unsupported runtime configuration is explicitly reported as unapplied.
  Failed probes retain the last good observation for at most 12 seconds before reporting that
  the process is alive but its local API is not ready.
- Local auth: `.drive/26ebb6810d1737970457e6a91cdbd3d2` holds the JWT HMAC secret, AES-128-ECB
  with key `08e8a6fbfba6fbd6`. Local control routes take `LocalToken: LocalToken <jwt>` with
  claim `key=LocalToken`; the device API takes `pan-auth: <jwt>` with `key=UIAuth`, then calls
  `<LauncherAddress>/launcher/auth` and requires `{"key": StaticKey(token)}`
  (`utils.StaticKey`, see `app/services/engine/tokens.py`).
- Login: one engine session serves both the backend and downloads. The engine owns its
  rotating Refresh Token. `EngineService.access_credentials` reads its active Access Token
  through encrypted InnerWeb `POST /fetch` / `action.get_token` on the configured public
  port. `expire_at` is UNIX seconds; device identity comes from that engine home's
  `info.file` because `cli.device_space` can be empty. Tokens stay in backend memory;
  SQLite retains only the engine source and account/device metadata. Every authenticated
  request re-reads the engine session; a cloud 401 retries once with the latest token.
  Failed engine reads clear the in-memory token. Logout through either account or engine
  routes signs out the shared engine session. Login/import/password/device-edit APIs for
  independent backend sessions have been removed, and legacy app tokens are cleared on
  startup. Account switches clear captcha caches and retain the running launch identity
  to avoid restarting the engine just because its active user changed.
- Task observations: `RunnerTasks` merges the account-scoped local Bolt/Gob database,
  `/device/debug` memory snapshot, application-owned SQLite history and optional background
  cloud enrichment. List, detail, summary and compatibility live responses use one version.
  Filtering happens after merge; missing memory entries do not imply completion or deletion.
  The frontend shares one TanStack Query snapshot and polls at the configured live interval.
  Native progress/speed still comes from debug memory (approximately one-second sampling).
  Local queries do not wait for cloud enrichment; failed sources and stale history remain
  explicit. Account/home changes invalidate mappings, observations and operation state.
- 403 root cause & auto-unlock: `registerDebugApis.func7` checks `ClientIP == 127.0.0.1`,
  `utils.CheckDebugPasswd`, and `*(logger.Level) == 5 (DebugLevel)`. On restart, the engine resets
  level to 4 (info) because loglevel is not persisted. The supervisor injects `DriveLogLevel=debug`
  into the engine environment on launch, and the client auto-calls `/device/debug/loglevel/debug`
  on 403 to guarantee recovery.
- Task creation: the backend sends `POST /drive/v1/task` to the loopback Runner proxy,
  retaining link/cloud-file type, target, engine folder ID and BT file selection. The proxy
  still depends on the cloud. A lost response triggers observation/reconciliation rather
  than an automatic POST retry; if the task is not observed, the failure is returned so the
  caller can retry immediately without lockout.
- Task controls: mapped `touch_dltask` sends local stop/start/delete events. Some platforms
  (including the observed Synology instance) omit that route, and queued/synced tasks may
  lack a DLTaskId. `local_control_fallback` therefore enables Runner proxy PATCH/DELETE by
  default. Responses report per-task transport and confirmation; `{}` is never proof of a
  transition. Resume to queued is a valid scheduling outcome. Timeouts include HTTP time.
- Deletion: preserve associated file paths before mutation, observe local removal, then
  reconcile cloud persistence and optionally unlink only associated files under configured
  roots. Directories are removed only when empty. Partial cleanup remains retryable.
  Successful cloud deletion plus fresh absence from both `Process` and `Running` can also
  retire an unmapped LocalTaskInfo history record. SQLite stores that native record's
  fingerprint, so unchanged native history cannot resurrect the deleted list item after
  refresh or restart. Changed native records or live reappearance expose it again. The API
  reports `local_history_retained` separately from `locally_removed`; native Bolt records
  are never edited. A remaining kernel mapping or live task still prevents confirmation
  and file cleanup. File cleanup has a separate `cleanup_status`. On late confirmation,
  polling resumes requested cleanup once using the persisted pre-delete device, inode
  and change time. Missing files count as cleared. Changed files and legacy records
  without file identities require explicit review if files remain. Operations without
  cleanup intent preserve files. A retry can include previously offered `partial_files`
  for empty, regular .xltd files directly inside a task directory. The service checks
  type, size, approved paths and other active owners again before removal. It does not
  recurse. Delayed cloud enrichment cannot reopen confirmed deletions.
- The database adapter validates Bolt metadata checksums/transaction IDs and decodes Gob
  wire descriptors. It uses exact `<user>.taskinfo.db/LocalTaskInfo` and
  `<user>.files/files/LocalFile` buckets, explicit device/client identity, worker-thread reads
  and bounded capture retries. It never writes engine databases. App history uses an
  append-only SQLite migration and includes operation state, mappings and file paths.
- Known protocol capabilities such as streaming Wget, pprof and trial controls remain
  distinct from the task integration. InnerWeb is not integrated.

Reproducible test commands and evidence are in [runner-integration.md](runner-integration.md);
independent review findings and native-engine limitations are in
[runner-acceptance.md](runner-acceptance.md).

## Frontend

- `components/AppLayout.tsx`: desktop sidebar (collapsible, with a 新建 menu) / phone
  floating glass tab bar (下载 · 云盘 · + · 云添加 · 我的). The center + opens a create sheet;
  the dialogs it opens (new download, cloud add, browser upload) are global and exposed to
  pages through `lib/createContext.ts`. Secondary pages (传输, 引擎, 分享, 动态, 回收站, 设置)
  are reached from 我的 (`/`) on phones and show a back button in `PageHeader`.
  `UploadDock` shows the browser → server leg of uploads.
- Phone list pattern: tap a row for its action sheet (`BottomSheet`), long-press to enter
  multi-select; selection swaps the tab bar for an `ActionBar`. Ant Design modals render as
  bottom sheets on phones (CSS in `src/index.css`). A phone is a viewport under 768px or a
  small touch screen (`device-width` < 600px); the Tailwind breakpoints are redefined so a
  zoomed-out phone still gets the phone layout. `lib/viewport.ts` pins a phone's viewport
  meta to its screen width (so it is never laid out wider and shrunk) and disables pinch zoom.
- Server state via TanStack Query; polling intervals come from settings and speed up only
  while there is activity.
- Lists display newest records first: drive files and cloud folder pickers use modification
  time, trash uses deletion time (falling back to modification time), and downloads,
  cloud-add tasks, shares, events and browser uploads use creation time. Paginated lists
  sort all loaded pages together; upstream pagination still determines which records have
  been loaded. Overview previews sort before truncating. Drive sorting remains editable
  in Settings and the drive menu; a one-time migration updates the previous defaults
  (name ascending, folders first) while preserving other stored sorting choices.
- Neumorphic design tokens plus frosted glass (`glass`, `glass-card`), the `hero-gradient`
  accent surface and tinted tiles (`tint`, `IconTile`) in `src/index.css`; `--accent-2` is a
  companion hue derived from the configured accent. Ant Design is themed in
  `components/ThemedApp.tsx` and rendered into the `antd` CSS layer.
