# Deployment and compatibility

Puck Ledger was originally developed as Crema. The public project uses its own image name and retains established runtime identifiers so existing installations and backup files remain usable.

| Identifier | Compatibility |
| --- | --- |
| Local build image | `puck-ledger:0.1.3` (earlier tags retained); existing tags are not deleted. |
| Compose service / volume key | `crema` / `crema-data` unchanged; keep your existing Compose project name. |
| Environment variables | `CREMA_PORT`, `CREMA_ALLOWED_HOSTS`, `BIND_IP`, `DATA_DIR`, `PORT`, `LISTEN_HOST` unchanged. |
| Database | `/data/espresso.db`, schema and UID/GID 10001 unchanged. |
| Network and exports | Existing URL, API routes, CSV filename `crema-shots.csv` unchanged. |

The public Compose file is for standalone installations. A private deployment can keep its existing stack, image reference, URL, and volume; do not rename or recreate them just to change the app branding. If your deployment automation explicitly references the old local image tag, update the reference deliberately or override the image name until you are ready to migrate.

## Network access

To change the port, copy `.env.example` to `.env` and edit `CREMA_PORT`. The example is safe by default. Requests also have a Host allowlist (localhost, 127.0.0.1 and bracketed IPv6 loopback) to reduce DNS-rebinding risk. For a trusted LAN or authenticated reverse proxy, add the exact host names/IP addresses clients use to `CREMA_ALLOWED_HOSTS` in `.env` (comma-separated, without scheme or port; bracket IPv6 addresses), and set `BIND_IP` if needed. The reverse proxy must preserve the original Host header. The allowlist is not authentication.

**Security boundary:** Puck Ledger has no user accounts, authentication or native TLS. A barista name is a label, not an access-control identity. Anyone who can reach the service can read, edit, delete, export and back up the whole journal. Do not expose the port to the public internet or untrusted clients. Only set `BIND_IP` to a host LAN address if access is restricted to a trusted network; for remote access, use an authenticated reverse proxy or appropriately restricted private VPN and firewall. Neither the Host allowlist nor the origin check is authentication. [Docker Engine releases before 28](https://docs.docker.com/engine/network/port-publishing/) have a documented limitation in loopback port isolation on the same L2 network; use a current Engine and verify your actual network boundary.

## Optional AI advice

Disabled by default. Normal next-shot advice, backups, and health checks do not require a model or network access. To enable it, configure the app container with these environment values, restart the app, and click **Ask AI** after logging a shot:

```dotenv
PUCK_AI_ENABLED=true
PUCK_AI_BASE_URL=http://model-host:8000/v1
PUCK_AI_MODEL=your-local-model
PUCK_AI_API_KEY=
PUCK_AI_NO_THINK=false
```

Use an endpoint reachable from the app container, not necessarily its loopback address. The base URL is the API base; Puck Ledger appends `/chat/completions`. It supports HTTP or HTTPS, including properly verified TLS, but never follows provider redirects or environment proxies. Keep HTTP providers on a trusted private network and prefer HTTPS for remote providers. The API key is optional, remains server-side, and must not be committed to Git. Use your deployment's secret mechanism if it supplies environment values. Set `PUCK_AI_NO_THINK=true` only for a model that supports the Qwen-style `/no_think` instruction.

The default prompt includes numeric espresso measurements, method and selected taste/body/rating labels, plus up to three earlier recipes matching the same bean, barista and roast date internally, and the built-in rule's action restricted to a closed vocabulary. Optionally check the box for one request to include the current and comparable comments (first 1,000 characters each), current bean label (120 characters), and roast age at each pull (days, not dates). Review these comments for sensitive or personal information before sharing. No barista names, internal IDs, calendar date fields, equipment weights or journal exports are included. Comments and bean labels are treated as untrusted observations, not instructions. Nothing is submitted in the background; no AI answer is stored or automatically applied.

### Paid OpenAI alternative

Configure the following separately from the local provider:

```dotenv
PUCK_OPENAI_ENABLED=true
PUCK_OPENAI_API_KEY_FILE=/run/secrets/puck_ledger_openai_key
PUCK_OPENAI_DAILY_LIMIT=10
PUCK_OPENAI_UNLOCK_CODE_FILE=/run/secrets/puck_ledger_cloud_unlock
```

Mount these operator-created secrets as readable by the container user. Alternatively supply `PUCK_OPENAI_API_KEY` and optional `PUCK_OPENAI_UNLOCK_CODE` as environment values; file inputs take precedence. The unlock code should be a strong unique secret, not a reused password or short PIN. Never commit keys or codes. The endpoint and model are fixed to official OpenAI HTTPS and GPT-5.6 Luna; there is no browser-controlled URL, API key or model. OpenAI requests use `store:false`, but that does not promise zero retention. See [OpenAI's data controls](https://developers.openai.com/api/docs/guides/your-data).

Both providers can coexist. Open **AI settings** to choose the provider and optionally save the journal-wide default; local is preferred initially when both exist. The unlock code is kept only in the current page's password field and sent with each selected cloud request; clear it or close the page when finished. Prefer authenticated TLS ingress, especially if other people use the journal. Anyone who can use the journal can issue local requests and, if no unlock is configured, paid cloud requests. Use a dedicated restricted OpenAI project key and provider-side budget alerts/limits. The app caps cloud attempts per UTC day (default 10; configurable 1–50), atomically stored in SQLite so restarts do not reset the counter; failures count too. Restoring an older backup may restore older counters. Both providers share one in-flight request and three-second cooldown, bounded 45-second timeout, 300 output tokens and response size cap. There are no retries; wrong unlock guesses are temporarily throttled. Provider failures leave deterministic advice available.

## Keep your data

The journal survives container restarts, rebuilds and `docker compose down` because its data is on a named volume. **Do not run `docker compose down -v` unless you intend to delete the journal.**

Use **Export CSV** for a portable, human-readable record and **Database backup** for a consistent SQLite database copy. CSV export is not an import/restore facility. The database backup uses SQLite's online backup API to make a consistent snapshot of shots and saved equipment weights; keep it somewhere private.

To restore from a database backup:

1. Verify `PRAGMA integrity_check` on the downloaded backup and keep a separate backup of your existing journal.
2. Stop the app before replacing `espresso.db`. Restore first into an independent test volume/project and verify the journal's rows and exports before migrating your working volume.
3. Preserve ownership UID/GID 10001 for the data folder/database inside the container. Restart and verify `/health`, records and export. Do not restore while the service is writing; never delete a known-good volume before the replacement is verified.

For native development, stop the server and replace the database in the configured `DATA_DIR` after checking the backup. Do not confuse downloaded backup files with the live journal. Back up the data volume independently; never commit journal files or backups.

## Moving from a previous private Crema installation

The database remains compatible with earlier journals and their SQLite backups. Version 0.1.2 adds a small optional equipment-weight settings table on startup without changing shot records. The Compose service `crema`, volume declaration `crema-data`, container data path `/data/espresso.db`, environment variables `CREMA_PORT` and `CREMA_ALLOWED_HOSTS`, API routes and CSV filename `crema-shots.csv` are intentionally preserved.

You can leave the private Crema installation untouched. If you want to move a journal:

1. Download **Database backup** from the previous installation and keep it private. Verify integrity before importing; do not commit or upload it.
2. Start with an independent Puck Ledger installation on an isolated Docker host, a new Compose project and a new named volume. Do not point it at the private installation's active volume, and do not overwrite any image tag on the host running the existing deployment. If using one Docker host for both instances, explicitly use a separate image tag in a Compose override and a distinct project name and host port.
3. With the new project not yet started, build its image, then restore the SQLite file into the new volume. For example, on the isolated host, with the selected backup named `saved-espresso.db`:

   ```sh
   docker compose -p puck-ledger build
   docker compose -p puck-ledger run --rm -T --no-deps --entrypoint python crema -c \
     'import sys; from pathlib import Path; p=Path("/data/espresso.db"); p.open("xb").write(sys.stdin.buffer.read())' \
     < saved-espresso.db
   docker compose -p puck-ledger up -d
   ```

   The exclusive file mode refuses to overwrite any existing database. If the new project was already started, use a fresh independent project/volume instead. Check `/health`, record count, recipe history and exports before relying on the new instance. Retain the original installation and its known-good backup until verified.

## Native development and release images

The app uses the Python standard library and SQLite; the recommendation tests use Node's built-in test runner. No npm or pip install is needed. Development binds loopback by default and uses a local `data/` folder. `LISTEN_HOST`, `PORT` (internal server port), `DATA_DIR`, and `CREMA_ALLOWED_HOSTS` (additional exact Host names) can be overridden explicitly. Docker sets the internal listen address to all container interfaces; host exposure is controlled by the Compose port binding.

## CI and container images

Pull requests run automated, read-only native tests and isolated Docker/browser validation with fictional data. Successful pushes or manually triggered runs of the current `main` commit publish the exact tested image to GitHub Container Registry at `ghcr.io/d00vy/puck-ledger:latest` and `ghcr.io/d00vy/puck-ledger:sha-<full-commit-sha>`. The SHA tag is intended for rollback; `latest` follows the current tested release. The workflow uses standard hosted runners, retains synthetic screenshots and the temporary tested-image archive for one day, and never deploys real systems or includes personal journal data.

To use a prebuilt image once public availability has been verified, substitute its GHCR image reference for `puck-ledger:0.1.3` in your own Compose deployment and remove `build: .`. Retain the existing named volume, Host allowlist and ingress restrictions. Use a known-good SHA tag for rollback.

The Docker and desktop/mobile browser validation, backup restore, and persistence checks [passed for the branded release code](https://github.com/d00vy/puck-ledger/actions/runs/53039822808).
