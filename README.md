# Puck Ledger 0.1.2

A small, local-first espresso journal: log pulls, compare recipes, and get a suggestion for the next shot. Python 3.12, SQLite, plain HTML/CSS/JavaScript, no app-level third-party dependencies or cloud accounts.

Puck Ledger is the public name for an espresso-journal project originally called Crema. This standalone version is based on the original 0.1.1 application and separates it from that earlier private deployment.

## Start with Docker Compose

Prerequisites: Docker Engine and the Docker Compose v2 plugin. The initial build downloads the Python 3.12 slim base image; the running application makes no external service calls.

```sh
docker compose up -d --build
docker compose ps
curl -f http://127.0.0.1:8088/health
```

Open **http://127.0.0.1:8088/**. The default port is published on loopback only. The named volume stores your journal at `/data/espresso.db` in the container. The versioned standalone image is `crema:0.1.2`. The image runs as UID/GID 10001, with a read-only root filesystem, dropped capabilities, a small writable temporary filesystem and a health check.

To change the port, copy `.env.example` to `.env` and edit `CREMA_PORT`. The example is safe by default. Requests also have a Host allowlist (localhost, 127.0.0.1 and bracketed IPv6 loopback) to reduce DNS-rebinding risk. For a trusted LAN or authenticated reverse proxy, add the exact host names/IP addresses clients use to `CREMA_ALLOWED_HOSTS` in `.env` (comma-separated, without scheme or port; bracket IPv6 addresses), and set `BIND_IP` if needed. The reverse proxy must preserve the original Host header. The allowlist is not authentication.

**Security boundary:** Puck Ledger has no user accounts, authentication or native TLS. A barista name is a label, not an access-control identity. Anyone who can reach the service can read, edit, delete, export and back up the whole journal. Do not expose the port to the public internet or untrusted clients. Only set `BIND_IP` to a host LAN address if access is restricted to a trusted network; for remote access, use an authenticated reverse proxy or appropriately restricted private VPN and firewall. Neither the Host allowlist nor the origin check is authentication. [Docker Engine releases before 28](https://docs.docker.com/engine/network/port-publishing/) have a documented limitation in loopback port isolation on the same L2 network; use a current Engine and verify your actual network boundary.

## Log a shot

- Enter a barista name, coffee/blend, grind setting, dose and measured beverage yield. Optionally record roast date, inner burr setting, extraction time, method, taste, body, rating and notes.
- Open **Forgot to tare?** to save the empty basket or portafilter and cup weights in grams. If the scale was not tared, enter the corresponding total weights and select **Use net dose** or **Use net yield**. Only the calculated net weights enter the shot and the recommendation; equipment weights are saved separately for future use. Change the reference weight if you switch equipment.
- Measure extraction time from when you start the brew to when you stop it. Use the built-in timer if convenient.
- The ratio is yield divided by dose. A 1:2 ratio is a reference point, not a universal target or a score.
- The next-shot panel uses measurements, taste if recorded, and earlier comparable shots. Change one variable per comparison. It can recommend grind, dose, yield or repeating a recent successful recipe; it cannot determine flavor from measurements or guarantee a result.
- Grind numbers in the guidance assume higher settings mean coarser grinding (as on a Breville Barista Express). Other grinders can use different directions or step sizes. Adapt the guidance to your grinder instead of copying a setting.
- Use `Repeat` to load a recipe with output, time, taste and notes cleared, or use the edit/delete actions to correct history. Filter by bean or barista.

The starting values, outer grind 8 and 16.5 g dose, are illustrative defaults, not a calibrated recipe. Nothing is seeded automatically.

## Try a synthetic example

For a fresh **empty test** journal, optionally load the example shots from the included fixture:

```sh
python3 examples/load_demo.py
```

The script refuses to load into a non-empty or non-loopback journal. All example records are fictitious. Avoid loading them into your real journal.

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
2. Start with an independent Puck Ledger installation on an isolated Docker host, a new Compose project and a new named volume. Do not point it at the private installation's active volume, and do not overwrite the old image tag on the host running the existing deployment. If using one Docker host for both instances, explicitly use a separate image tag in a Compose override and a distinct project name and host port.
3. With the new project not yet started, build its image, then restore the SQLite file into the new volume. For example, on the isolated host, with the selected backup named `saved-espresso.db`:

   ```sh
   docker compose -p puck-ledger build
   docker compose -p puck-ledger run --rm -T --no-deps --entrypoint python crema -c \
     'import sys; from pathlib import Path; p=Path("/data/espresso.db"); p.open("xb").write(sys.stdin.buffer.read())' \
     < saved-espresso.db
   docker compose -p puck-ledger up -d
   ```

   The exclusive file mode refuses to overwrite any existing database. If the new project was already started, use a fresh independent project/volume instead. Check `/health`, record count, recipe history and exports before relying on the new instance. Retain the original installation and its known-good backup until verified.

## Development

```sh
python3 app.py
# http://127.0.0.1:8080/
python3 -m unittest discover -s tests -v
node --test tests/test_advice.cjs
```

The app uses the Python standard library and SQLite; the recommendation tests use Node's built-in test runner. No npm or pip install is needed. Development binds loopback by default and uses a local `data/` folder. `LISTEN_HOST`, `PORT` (internal server port), `DATA_DIR`, and `CREMA_ALLOWED_HOSTS` (additional exact Host names) can be overridden explicitly. Docker sets the internal listen address to all container interfaces; host exposure is controlled by the Compose port binding.

## Source and project status

This is a standalone, self-hosted project. No hosted demo is provided. The code originated in a personal AI-assisted project. The original source and documentation are provided under the MIT License; see [LICENSE](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md).

## CI and container images

Pull requests run automated, read-only native tests and isolated Docker/browser validation with fictional data. Successful pushes or manually triggered runs of the current `main` commit publish the exact tested image to GitHub Container Registry at `ghcr.io/d00vy/puck-ledger:latest` and `ghcr.io/d00vy/puck-ledger:sha-<full-commit-sha>`. The SHA tag is intended for rollback; `latest` follows the current tested release. The workflow uses standard hosted runners, retains synthetic screenshots and the temporary tested-image archive for one day, and never deploys real systems or includes personal journal data.

To use a prebuilt image once public availability has been verified, substitute its GHCR image reference for `crema:0.1.2` in your own Compose deployment and remove `build: .`. Retain the existing named volume, Host allowlist and ingress restrictions. Use a known-good SHA tag for rollback.

The Docker and desktop/mobile browser validation, backup restore, and persistence checks [passed for the branded release code](https://github.com/d00vy/puck-ledger/actions/runs/53039822808).
