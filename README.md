# Puck Ledger

**A local-first espresso journal.** Record your shots, compare recipes, and make the next pull a little better.

Built for home baristas who want to understand what changed without turning every coffee into a science project. No account or cloud service required. Optional AI advice is disabled by default.

## What you can do

- Log beans, grind, dose, yield, time, taste and notes.
- Compare shots and get a practical next-shot suggestion based on your measurements and earlier recipes.
- Repeat a recipe, track different beans and baristas, and save equipment tare weights.
- Export CSV or download a consistent SQLite backup.

## Get started

Requires Docker Engine and Docker Compose v2.

```sh
docker compose up -d --build
```

Open **http://127.0.0.1:8088/**. Your journal lives in a persistent named volume. The default local build image is `puck-ledger:0.1.3`.

To try it with fictional shots, run `python3 examples/load_demo.py` against a fresh, empty local journal. No example data is added automatically.

**Keep it private.** Puck Ledger does not have user authentication or native TLS. It binds to loopback by default; anyone with access can manage the whole journal. Do not expose it to the public internet. See [deployment and compatibility](docs/deployment.md) for trusted-network access, container images and migration from the original Crema deployment.

## Dial in your coffee

Enter the actual ground coffee dose and beverage yield in grams, plus extraction time from brew start to stop. Use the built-in timer or the **Forgot to tare?** controls when needed. A 1:2 ratio is a starting point, not a rule.

The next-shot panel uses measured values, recorded taste and comparable history. It cannot taste your coffee. Change one variable at a time; the grind guidance assumes higher settings mean coarser (like the Breville Barista Express). Adapt it to your machine.

## Optional AI second opinion

The next-shot rules always work offline. Configure a local OpenAI-compatible provider and/or GPT-5.6 Luna on OpenAI. Choose the source in **AI settings**, then click **Ask AI** for the latest saved shot. It never changes a recipe or calls the provider automatically.

Only measurements and structured taste/body/rating labels from the selected shot and up to three comparable shots, along with the built-in rule action, are submitted. By default, names, bean labels, dates, and free-text journal notes stay local. For a single request, you can opt in to sending the selected and comparable shot comments, bean label and relative roast age. OpenAI is a paid cloud service; your chosen provider may retain the data it receives. The cloud option has a persistent daily attempt cap and supports a separate unlock code.

See [configuration](docs/deployment.md#optional-ai-advice) before enabling.

## Your data, your choice

Use **Export CSV** for readable shot records and **Database backup** for a consistent SQLite snapshot, including equipment weights. Keep backups private and verify them before restoring. Container restarts and rebuilds preserve the named volume; `docker compose down -v` deletes it.

[Backup, restore, and compatibility guide](docs/deployment.md)

## Development

Python 3.12, SQLite and plain HTML/CSS/JavaScript; no application-level third-party dependencies.

```sh
python3 app.py
# http://127.0.0.1:8080/
python3 -m unittest discover -s tests -v
node --test tests/test_advice.cjs
```

MIT licensed. See [LICENSE](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md).
