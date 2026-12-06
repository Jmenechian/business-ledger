# Backend API

Python 3.11+, FastAPI, Pydantic and SQLite 3.37+. Run commands from the repository root with an activated virtual environment. No database is opened when importing the application factory. Only an explicit startup or a test lifespan initializes the selected database.

## Structure

```text
backend/
  main.py                  Application factory, lifespan and error handling
  server.py                HTTP/HTTPS server entry point
  drive.py                 Google Drive authorization, publish and download CLI
  router/                  Small routers and HTTP dependencies
  controllers/             Use cases and transaction boundaries
  models/                  Typed request/response models
  database/                Connections, repositories and SQL migrations
  services/                Exact calculations and independent domain rules
  tests/                   Synthetic fixtures and behavioral tests
```

Pydantic models describe API contracts. Parameterized SQLite repositories preserve historical numeric types without ORM coercion. Controllers own write transactions; routers never commit database changes. Each connection enables foreign keys and a busy timeout. Immediate transactions serialize balance reads, retry checks and changes across threads/processes. WAL is enabled only on the identified ledger schema.

## Run and check

```sh
python -m pip install -r backend/requirements-dev.txt
python -m pytest -q
python -m ruff check backend
python -m ruff format --check backend
```

The server requires an explicit origin and configured password. HTTPS is the default; plaintext HTTP is available only with explicit opt-in on private/loopback addresses. LAN access requires an explicit private IP. There is no open CORS, API documentation route or proxy trust. All API validation/errors are Spanish. Unexpected failures return a generic error without database details or request data.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | /api/health | Public service status over the configured transport |
| POST | /api/auth/login | Password login and session rotation |
| POST | /api/auth/logout | Revoke session and expire cookie |
| POST | /api/clients | Create client |
| GET | /api/clients | Clients and balances |
| GET | /api/clients/{id} | Client and current balance |
| GET | /api/clients/{id}/movements | Visible history in accounting order |
| GET | /api/clients/{id}/price-suggestions?q=... | Customer-only product and price references |
| GET | /api/clients/{id}/reports/statement.pdf?from_movement_id=... | Download statement from selected row to end |
| POST | /api/clients/{id}/deliveries | Record delivery |
| POST | /api/clients/{id}/payments | Record payment |
| PUT | /api/clients/{id}/movements/{movement}/delivery | Replace native delivery |
| PUT | /api/clients/{id}/movements/{movement}/payment | Replace native payment |
| DELETE | /api/clients/{id}/movements/{movement} | Delete native movement |

Requests with JSON bodies require Content-Type: application/json. Logout has no request body. Bodies are limited to 16 KiB; unknown fields, numeric strings and non-finite numbers are rejected. JSON decimal literals are decoded exactly before rounding. Empty lists return []. Errors use {"error":"mensaje en español"}; invalid input returns 400, missing records 404, conflicts 409 and unexpected failures 500.

Create a client: `{"nombre":"Cuenta de ejemplo"}`.

Record a delivery:

```json
{"detalle":"Prenda de ejemplo","cant":3,"precio_unitario":1000.5,"n_remito":"R-001","fecha":"2026-10-25"}
```

Detail, positive integer quantity and positive unit price are required. Unit price rounds first to whole currency units, with halves away from zero, then multiplies by quantity. A total charge cannot replace the unit price. New money/balances stay within ±9,007,199,254,740,991. Optional fecha uses YYYY-MM-DD; it never changes accounting order. Automatic added_date is UTC and separate from the commercial date. Presentation formatting remains an interface/reporting concern.

Record a payment: `{"haber":2000,"fecha":"2026-10-26","detalle":"Pago de ejemplo"}`. Positive haber and a valid commercial date are required when creating or correcting payments; detail defaults to Pago and the reference is optional. Delivery dates remain optional. Balance is previous balance + debit - credit: positive debt, negative credit, zero settled.

## Retries and corrections

Both creation routes require Idempotency-Key, with 1–128 printable ASCII characters without spaces. The key scope is per client and shared across movement kinds. A new request returns 201; the same normalized data returns the current saved row with 200 and Idempotency-Replayed: true; different data with that key returns 409. Identical intentional entries need distinct keys. Keys and original creation fingerprints survive restart, edits and deletion.

PUT replaces the complete payload without changing movement kind, order, creation timestamp or original retry fingerprint. DELETE hides the movement while retaining an internal tombstone. Both require a quoted revision, for example `If-Match: "1"`, taken from the latest history response. Missing/invalid preconditions return 428; stale revisions and attempts to correct imported rows return 409. Explicit edits/deletions set modified_at. All affected native balances/revisions update in one transaction; overflow or SQL failure rolls back the complete operation. Refresh history after corrections. A repeated correction with an old revision cannot overwrite newer state; after an uncertain response, read history to resolve the outcome.

A deleted creation retry returns 410; different data with its key still returns 409. Physical deletion is blocked so old requests cannot recreate deleted movements. Native tombstones also preserve the import boundary when all visible native rows are gone. Retrying an edited creation returns the current row and never undoes the edit.

## Historical values and upgrades

Imported rows are immutable by SQLite triggers. Inconsistent quantities, unit prices, amounts and stored balances remain unchanged; missing prices/timestamps remain missing. New rows continue from the last visible stored balance. Fractional imported balances are preserved; only the next native balance is rounded. There is no import HTTP endpoint.

Versioned migrations recognize only the ledger application ID and supported schema versions. Fresh databases and schema-v1/v2 upgrades reach v3 atomically. Original Go creation fingerprints remain compatible, including Unicode/HTML escaping; tests use an original Go-generated synthetic fingerprint. Unrelated databases and future versions are rejected. Code support for schema upgrades does not authorize opening an actual business database; deployment/import is a separate explicit task.


## Password and HTTPS setup

All paths below are examples relative to the repository root. Create a private directory and restrict it to the server account and necessary administrators before creating deployment credentials:

```sh
mkdir private
python -m backend.password --out private/password.json
```

The command prompts and confirms without echo. It requires an interactive terminal, at least 4 characters and at most 1024 UTF-8 bytes. There are no plaintext command arguments, environment passwords, piped-password input, default passwords or automatic credential creation. Existing files are never overwritten. The private versioned file stores only a standard Argon2id PHC hash. Fixed costs are 64 MiB, three passes, four lanes, a random 16-byte salt and a 32-byte output, using [argon2-cffi](https://argon2-cffi.readthedocs.io/en/stable/api.html). Unrecognized cost parameters are rejected when loading the file.

Provision a server certificate from a trusted local or administrator-managed CA. Its Subject Alternative Names must cover the exact DNS name or IP used by clients. Install the CA public certificate in each intended client's trust store, including Firefox's configuration where needed. Keep the CA signing key separate from the server. Keep the server private key, certificate chain, password file and databases outside Git. Do not bypass certificate warnings or disable client certificate verification.

On Windows, configure NTFS ACLs for the private and ledger directories; Unix-style creation modes do not replace Windows permissions. Restrict access to the server account and necessary administrators, reviewing inherited permissions. The application does not modify ACLs, firewall rules, system trust or network settings.

After providing private certificate and key files:

```sh
python -m backend.server --db data/ledger.db --bind 127.0.0.1 --port 8443 --origin https://localhost:8443 --tls-cert private/server.pem --tls-key private/server.key --password-file private/password.json
```

For LAN use, bind one stable RFC1918/ULA private IP and configure the origin to its certificate-covered name or IP, including the same port. For example, `--bind 192.168.50.10 --origin https://ledger.example.test:8443` requires configuring that synthetic example name to resolve to the chosen private address. Wildcard/public bind addresses are rejected. Limit the Windows Firewall inbound rule to the intended executable/port, Private profile and local subnet. Do not configure router port forwarding.

In HTTPS mode, TLS 1.2 or later is required on every interface. Startup checks certificate validity, SAN coverage, key pairing and the private password file before opening the ledger. Clients must validate chain trust themselves. Forwarded headers never establish HTTPS or Host trust; reverse-proxy TLS termination is unsupported. Use one server process: authentication sessions are held in its memory. Uvicorn access logging is disabled and concurrency is bounded. No service is deployed by installing or testing this code.

Validate certificate trust and login from each target device before deployment. The synthetic backend tests do not establish compatibility or performance on the legacy viewer's actual hardware/browser. The read-only viewer (see below) is a separate application, not part of this writer API.

## Windows local launcher

Run `actualizar.bat` from the repository root to install the Python runtime and
locked frontend dependencies and build the frontend. Run it again after
downloading a new version; it refuses to run while the server is listening.
`iniciar.bat` never installs or downloads anything: it prepares the application
only when it is missing, warns when `requirements.txt` or `package-lock.json`
changed since the last update, and runs a single HTTPS backend that serves the
compiled interface. Python 3.11+ and Node.js 22.12+ must be on PATH. The console
stays open; Ctrl+C stops the server.

On Windows the server uses a Selector event loop for socket-based HTTP/TLS,
avoiding Proactor shutdown callback failures after a peer resets a connection.
It does not use asynchronous subprocesses or pipes. The server's 64-connection
limit stays below the Windows selector socket limit. Other event-loop errors
retain their normal reporting; no global exception filter is installed.

The first run creates a private local evaluation directory, restricts inherited
NTFS permissions to the current user and SYSTEM, and provisions a one-year
self-signed **leaf** certificate for localhost/127.0.0.1. It is not a CA and cannot
issue certificates. The launcher displays its fingerprint and asks before adding
this specific certificate to the current user's Windows trusted root store. It
does not modify machine-wide trust, firewall rules or LAN settings. Firefox may
require importing this public certificate separately. To revoke trust later,
remove the displayed certificate from the current user's Trusted Root
Certification Authorities using `certmgr.msc`. Delete/reprovision expired TLS
files explicitly; existing files are never silently replaced.

You choose the password interactively without echo; there is no default.
Certificates, keys, password file, evaluation database and source archives stay
under `private/local-test/`, outside Git. The launcher always uses
`private/local-test/ledger.db`. If absent it starts an empty evaluation ledger;
it never searches for or imports another database automatically. Changes persist
between runs. Authentication sessions are revoked when the server stops.

### Explicit legacy import

Before the first launch, import only an explicitly selected source into a new,
independent destination. Close the evaluation server before importing. The
source is opened read-only and SQLite's backup API captures a consistent private
archive including committed WAL data; a filesystem copy of the main file is not
used. Never overwrite an existing destination or archive.

```powershell
.\.venv\Scripts\python.exe -m backend.import_legacy --source C:\private\legacy.db --destination private/local-test/ledger.db --archive private/local-test/legacy-source.db
```

Create/restrict the private directory before importing sensitive data. Import
first with synthetic fixtures when adapting a new schema. The supported legacy
layout has `clients(id,name[,created_at])` and
`movements(id,client_id,detalle,cant,precio_unitario,n_remito,fecha,debe,haber,saldo,added_date)`.
Client and movement IDs, order, names, descriptions, references, commercial
dates and numeric values/types are verified without rounding or recomputing
balances. All imported movements become immutable history. New movements remain
editable. Original `added_date` values stay in the source archive because they
may be bulk-import timestamps rather than actual event times; no historical
recency is inferred. A missing client creation timestamp is represented by an
empty value rather than an invented date.

Legacy PDF markers and transaction summaries remain in the complete private
source archive; they are not interpreted as new work-session activity. Import
validation is atomic: failures retain the archive but never publish a partial
ledger. Error output contains no business records. The independent copy does
not synchronize changes back to its source. A later production cutover requires
a fresh source snapshot and an explicit plan for any evaluation changes.

## Authentication session behavior

The public API routes are GET /api/health and POST /api/auth/login over the configured origin. The compiled interface at / and its /assets/ files are also public; account data remains authenticated. Every ledger read/write requires a valid session. Every mutation, including login and logout, requires Origin to match the configured origin exactly. Browser requests from other origins are rejected. Command-line clients must send the same Origin header and retain cookies; they must perform normal certificate verification in HTTPS mode.

Login body: `{"password":"<configured password>"}`. Success sets an opaque __Host-ledger cookie with Secure, HttpOnly, SameSite=Strict, Path=/ and no Domain. Passwords and cookies are never returned as JSON or logged by the authentication code. The server retains only token hashes. A successful login rotates any presented prior session.

Sessions expire after 30 minutes idle or eight hours total. POST /api/auth/logout revokes the current session and expires the cookie. Restarting the server revokes all sessions without altering ledger entries or request keys. Authentication sessions do not implement commercial sessions.

Login hashing is serialized with a global budget of five attempts per minute; exhaustion returns 429 with Retry-After. At most 64 active sessions are retained. Missing/expired sessions return 401. The global budget can temporarily deny legitimate login under repeated attempts; this single-account baseline is intended for a private LAN, not Internet exposure.

To change or recover a password, stop the server, explicitly remove the old private password file, run the password setup command again, and restart. This revokes existing sessions without deleting or changing the ledger. There is no remote password-reset endpoint.


## Local work transfers and activity journal

Work transfers are commercial work sessions, separate from authentication sessions and SQL transactions. One manual group can be open per ledger, shared across devices and customers. Entries confirmed outside a manual group receive individual closed work sessions automatically. Migrated native rows retain membership in an explicit legacy session; imported rows are untouched and no missing historical timestamps are fabricated.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | /api/work-sessions | Start a group; Idempotency-Key required |
| GET | /api/work-sessions/active | Recover the active group or null |
| GET | /api/work-sessions | Latest 50 manual groups, newest first |
| GET | /api/work-sessions/{id} | Full activity and summary |
| POST | /api/work-sessions/{id}/finish | Close once and return its frozen summary |

These routes require authentication; mutation routes require the configured Origin. Start/finish have no JSON body. Creation retries reuse their start key, including after closure. Finishing is idempotent, preserves the first closure timestamp and never reapplies any movements. An open group survives server restart and login expiration.

While a group is active, movement creation/corrections must send X-Work-Session with its ID. A missing or closed group reference returns 409 so a stale device cannot silently assign work to a different group. An original creation retry is resolved before checking current group status: it never creates another movement or journal entry, including after the group closes. An edit/delete records its activity in the current work session while retaining the movement's original session membership.

Every native create/edit/delete and its journal event commit in the same immediate transaction. Events retain customer identity, target values before/after, affected native balance/revision snapshots, accounting deltas and UTC timestamps. SQLite triggers prohibit journal updates/deletions and changes to closed summaries. Failure to save the journal rolls back the ledger write. This is a local application audit trail in the authoritative SQLite file, not an independent backup of that file. Runtime journals and ledger files remain private and outside Git. Retention/backup policy is a later task.

Summaries include activity counts, deliveries, payments, edits, deletions, per-customer details, debit/credit changes and their net. Aggregate money is returned as decimal integer strings so totals remain exact beyond JavaScript's safe integer range. Corrections contribute their difference; deletion removes the deleted amount from the group's net. The net describes this set of actions, not the full balance of all accounts. Closed summaries remain unchanged when later work corrects an earlier entry. Automatic rollback and cloud publication are separate features.

The backend serves the compiled frontend from frontend/dist on the same configured origin. Build it first as described in [frontend setup](../frontend/README.md). An absent build returns an explicit 503 at / while the API remains available. API authentication is enforced independently of the interface.

## Price references

Suggestions are authenticated and scoped to the selected customer, with no fallback to other accounts. Queries are at most 500 characters; fewer than three normalized nonspace characters produce an empty list. Up to five products expose three references each. Normalization ignores accents, case and punctuation; matching compares original and sorted token order, with a prefix boost. The initial similarity threshold is 0.65, evaluated with synthetic typos, reordered words and distinct product numbers. Numeric tokens in a query must match the candidate's numeric tokens exactly.

Products sort by similarity, reliable creation recency and a stable normalized name. References sort by reliable creation time, then accounting order; missing historical timestamps remain unknown. Existing historical prices remain preserved. Suggested new-entry prices use exact whole-number rounding; a missing price can be derived from positive debit/quantity and is explicitly identified. Deleted rows and unusable prices are excluded. Selecting a price never writes a movement.

## PDF statements

Authenticated statement downloads accept a movement belonging to the selected customer and include that visible row through the end of accounting order. One explicit read transaction captures the report before rendering, preserving historical discrepancies and the last stored balance. Deleted rows are excluded; another customer's or a missing starting row returns 404.

The compact A4 portrait layout contains only the customer name, issue date, eight accounting columns and final balance. It uses green headings, blue payment rows, repeating table headers and wrapped descriptions. Descriptions have no added row numbers; prices have no markers, and no range, opening-balance line, footnotes or page numbers are printed. Missing historical unit prices can be derived for display without changing stored values. Historical decimals remain visible. Spanish dates use the report timezone, initially America/Buenos_Aires; missing/invalid historical dates are never fabricated. Common Spanish text uses Helvetica; embedded fallback fonts cover additional glyphs, with otherwise unsupported characters explicitly represented as Unicode codes rather than missing-glyph boxes.

The response is an attachment with a safe filename and no-store caching. Downloading, opening or printing never marks movements or changes work sessions. The read-only viewer below produces the same statement from a snapshot without the main server. Development tests extract text and exercise long multi-page reports; rendered synthetic samples are reviewed locally and remain outside Git.

## Windows LAN HTTP mode

`iniciar-lan.bat` starts the existing evaluation ledger on a selected private IPv4 interface over HTTP port 8443. It uses the same database as `iniciar.bat` but its own password file, `password-lan.json`, without generating or installing certificates. Because HTTP exposes the password to anyone observing the network, the first LAN start asks for a separate password and rejects one equal to the HTTPS password. Only one instance should run; stop the current server before switching modes. The original `iniciar.bat` remains the loopback HTTPS launcher.

The LAN launcher selects active RFC1918 IPv4 addresses from network adapters that are up; it does not require Windows to label the network **Private**. An adapter that is up without a usable IPv4 address is skipped. When several addresses are available, hardware Wi-Fi/Ethernet adapters are preferred over VPN and virtual adapters, then the adapter with the best active default route; the console prints the automatic choice. It asks only if Windows has no clear preferred route. Arguments given to `iniciar-lan.bat` and `habilitar-lan.bat` are forwarded, so `iniciar-lan.bat -DireccionLAN 192.168.50.10` also works. To select explicitly:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/iniciar.ps1 -Lan -DireccionLAN 192.168.50.10
```

The console prints the exact URL. Open that same URL on the server PC, other PCs or Android browsers on the same local network. Password entry remains required. HTTP transmits credentials, cookies and account data without transport encryption; use this explicit mode only where that tradeoff is accepted. It does not enable Internet access or router port forwarding.

If Windows Firewall blocks inbound access, run `habilitar-lan.bat` as administrator on the server after its Python environment exists. This creates an application-specific rule for TCP 8443, Private profile and local subnet only. It is not tied to one local address, so a DHCP address change does not silently block access. If Windows labels the selected network **Public**, the rule will not apply until that trusted network is manually changed to Private in Windows settings. The rule targets the actual base Python process image used by the virtual environment. It does not change the network profile, disable the firewall or modify router settings. The script prints the exact removal command. Re-run it if the Python installation changes. Failure while replacing the application rule can leave LAN access disabled; rerun after correcting the reported issue. Reserving the server address in the router can prevent URL changes, but router configuration is separate.

Without the Windows launcher, opt in explicitly:

```sh
python -m backend.server --db data/ledger.db --bind 192.168.50.10 --port 8443 --origin http://192.168.50.10:8443 --allow-http --password-file private/password-lan.json
```

HTTP mode rejects public/wildcard bind addresses, public origins and TLS file arguments. HTTPS continues to require its certificate and key. Both modes enforce the configured Host/Origin, password, session expiry and SameSite/HttpOnly cookies. HTTP uses a distinct `ledger-http` cookie without Secure; HTTPS retains `__Host-ledger` with Secure. Restarting revokes all authentication sessions.

### Client archive

`PUT /api/clients/{id}/archive` accepts `{"archived": true}` or `{"archived": false}` under the existing authenticated, same-origin boundary. Setting the same state again is safe. Schema v4 adds an archive flag with existing clients active by default; movement history, balances and imported protections are unchanged. Client lists include the flag so the interface can separate active accounts from the reversible archive. Archived accounts remain available for history and PDF queries.

## Local backups

With `--backup-dir`, the server copies the ledger with SQLite's online backup
API when it starts, after each finished work transfer and on a clean stop. Each
copy is a single self-contained file that must pass `integrity_check`,
`foreign_key_check` and an application check before it is kept, with a SHA-256
file beside it. A copy identical to the latest one is discarded. A failed backup
never undoes a committed change; the interface warns after finishing a transfer
and `GET /api/backups/status` reports the latest copy and error.

Retention keeps at most four copies: the latest one and the newest copy made
before the start of the current week, month and year (America/Buenos_Aires).
Every retained copy was the latest one when its boundary passed, so a slot is
never lost by pruning intermediate copies.

The launchers store copies in `private/local-test/backups`. Restore with the
server stopped:

```sh
python -m backend.backup listar --db private/local-test/ledger.db --dir private/local-test/backups
python -m backend.backup restaurar --db private/local-test/ledger.db --dir private/local-test/backups --archivo <name>
```

Restore verifies the checksum and integrity first and keeps the replaced ledger
as `antes-de-restaurar-*.db`, outside retention. `restaurar-backup.bat` runs the
same steps interactively. These copies live on the same disk as the ledger; the
latest one can also be published off-machine to Google Drive.

## Google Drive publication

The PC publishes its latest verified backup to the owner's Google Drive as a
single private file, `business-ledger-snapshot.db`; a read-only viewer
downloads it. Only the standard library is used and the only OAuth scope is
`drive.file`, so the app sees nothing but the files it created. There are no
public links.

One-time Google Cloud console setup (free tier):

1. Create a project at console.cloud.google.com.
2. APIs & Services → Library → enable **Google Drive API**.
3. OAuth consent screen: user type **External**, fill the app name and contact
   email, add the scope `https://www.googleapis.com/auth/drive.file` only, then
   **Publish app** to *In production* (testing-mode tokens expire after 7 days).
   An unverified-app warning during authorization is expected for personal use.
4. Credentials → Create credentials → OAuth client ID → **Desktop app**.
5. Copy the client ID and secret into a private config file outside Git, for
   example `private/local-test/drive.json`:

   ```json
   {"client_id": "<id>.apps.googleusercontent.com", "client_secret": "<secret>"}
   ```

6. Authorize once on each machine (PC and viewer), each with its own copy of the
   file. A browser opens on a `127.0.0.1` loopback redirect with PKCE; the
   refresh token is stored in the same file:

   ```sh
   python -m backend.drive autorizar --config private/local-test/drive.json
   ```

With `--drive-config`, the server marks a publication pending and uploads the
latest backup in a background thread after finishing a transfer and on a clean
stop; at start it retries a pending or failed publication. Finishing never waits
for the network and a Drive failure never affects ledger writes. State lives in
`<backup-dir>/publicacion.json` and `GET /api/backups/status` reports it under
`publicacion` (`estado`: `pendiente`, `publicado` or `error`, `sha256`,
`intento`, `error`). The first upload creates the file; later ones update the
same file id, recreating it only if it was deleted. An unchanged backup is not
uploaded again. `iniciar.bat` passes the flag when `private/local-test/drive.json`
exists. Manual commands:

```sh
python -m backend.drive publicar --config private/local-test/drive.json --db private/local-test/ledger.db --dir private/local-test/backups
python -m backend.drive descargar --config <viewer>/drive.json --dest <viewer-dir>
```

`descargar` locates the file by its stored id or by name and app properties,
checks its SHA-256, integrity, application id and schema version, and only then
atomically replaces `<dest>/snapshot.db` and writes `<dest>/snapshot.json`
(`published_at`, `sha256`, `schema_version`, `downloaded_at`). On any failure the
previous snapshot is kept and the command exits with status 1. An expired or
revoked authorization asks to run `autorizar` again.

## Read-only viewer

A separate application shows a verified snapshot to one local user without
login, for example on a laptop while the main PC is off:

```sh
python -m backend.viewer --snapshot-dir DIR [--bind 127.0.0.1] [--port 8080] [--frontend frontend/dist]
```

It listens on a loopback address only (127.0.0.1 or ::1, default port 8080);
other addresses are rejected. Open `http://127.0.0.1:8080/` exactly: the Host
and Origin checks of the writer server apply. The compiled interface comes from
`frontend/dist` unless `--frontend` points to another build.

`DIR` contains `snapshot.db`, a complete single-file ledger, and
`snapshot.json` with `published_at`, `sha256`, `schema_version`,
`downloaded_at` and optionally `checked_at`. The downloader verifies the copy
and replaces both files by atomic rename only. The viewer never runs
migrations or creates files: each request opens `snapshot.db` with
`mode=ro&immutable=1` and `PRAGMA query_only=ON`, so a replaced copy is used
without restarting and no `-wal`/`-shm` files appear. A copy with another
application ID or schema version, a damaged copy or a missing copy returns a
Spanish 503 error.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | /api/health | Service status |
| GET | /api/viewer/info | `solo_lectura`, `publicado`, `descargado`, `desactualizado`, `sin_copia`, `error` |
| GET | /api/clients | Clients and balances, archived included |
| GET | /api/clients/{id}/movements | Client history |
| GET | /api/clients/{id}/reports/statement.pdf?from_movement_id=... | Same handler and PDF as the writer |

No other route is registered, so every write method returns 404 or 405. The
copy is `desactualizado` when it is missing or unusable, when no download or
check is recorded, or when the latest one predates the current system boot
(Linux `/proc/stat`, Windows uptime) or is older than seven days. The interface
detects the viewer through `/api/viewer/info`, skips login, hides all write
controls and shows the publication date, with a warning for stale copies.
