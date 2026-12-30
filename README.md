# Sales Command Centre

Local sales workspace. It runs on this machine. Helios demo data stays labelled as demo. Phase 2 can read HubSpot when the disk is encrypted, the operating-system credential store holds the token, and the decision-history schema is applied. HubSpot is read-only. Excel, Outlook, Gong, Calendly, and external AI stay disconnected. A local model is optional.

## Requirements

- Python 3.10 or newer
- Node.js 20 or newer (used once, to build the dashboard)

## Run

From the repository root:

```bash
python3 main.py
```

If `python` on your PATH is Python 3.10 or newer, `python main.py` does the same thing.

The first launch:

1. Checks the Python version and configuration.
2. Creates `.venv` and installs `requirements.txt`. If that Python has no `ensurepip` module, pip is installed into the environment first. A failed install prints the pip output and stops, instead of ending on a traceback.
3. Installs the dashboard dependencies and builds the React app when the build is missing or stale.
4. Creates `data/command.db`, applies the schema, and loads the fictional Helios Industrial portfolio.
5. Serves the API and the dashboard on [http://127.0.0.1:8741/](http://127.0.0.1:8741/).
6. Opens that address in the default browser.

Press Ctrl+C to stop. The process logs the shutdown.

Useful flags:

```bash
python3 main.py --no-browser
python3 main.py --port 8742
python3 main.py --database data/other.db
python3 main.py --log-level DEBUG
```

The server only binds to `127.0.0.1`, `localhost`, or `::1`. A public host is refused.

Optional overrides live in `config/local.yaml` (gitignored). Copy values from `config/default.yaml`. Environment variables `WATSON_HOST`, `WATSON_PORT`, `WATSON_DATABASE`, `WATSON_LOG_LEVEL`, `WATSON_NO_BROWSER=1`, `WATSON_AI_PROVIDER`, `WATSON_OLLAMA_URL`, and `WATSON_OLLAMA_MODEL` override the file.

The dashboard starts when no local model is running. It does not download one. Local AI sits behind a provider interface. Ollama is the initial provider. If that provider is already running on this machine, Settings lists the models it has installed and you choose one. The default address is `http://127.0.0.1:11434`. Only loopback addresses are accepted. There is no cloud AI fallback.

## What you can do

The sidebar starts the cockpit reshape: Today, Activity, Opportunities, Customers, Insights, CRM updates, System status, and Settings. Helios demo fixture pages remain available for Daily Briefing, Commitments, Forecast, Files & Reports, and Integrations.

Filters for date, owner, pipeline, region, business unit, product, customer, opportunity, and stage are shared across the portfolio views. Open a customer or a deal for the people, commitments, and timeline. The Approvals page can approve, reject, edit, or defer. Those decisions are stored in the local database and do not leave the machine. Integrations can be refreshed; the refresh writes a local log and fetches nothing.

Everything on screen is labelled demo data. Stored forecast figures stay simulated placeholders. When you choose an installed local model, the overview, forecast, and opportunity pages also show an answer from that model. If nothing is running, those lines say so and the rest of the dashboard still works.

## Tests

After the first launch, the project virtual environment can run the tests:

```bash
.venv/bin/python -m pytest
```

Or, without using that environment:

```bash
pip install -r requirements.txt
python3 -m pytest
```

The dashboard build is `npm run build` inside `frontend/`.

## What this phase does not do

- HubSpot is read-only. Create, update, and delete requests are not sent.
- Live HubSpot customer data is stored only when full-disk encryption is confirmed on the volume that holds the data directory.
- Live HubSpot credentials use the operating-system credential store only. There is no plaintext-file fallback.
- Excel, matching, write-back, multi-user administration, and commercial licensing are not in this phase.
- No external AI API. The local model client refuses any host other than this machine and never downloads a model.
- No sign-in. Actions are recorded as Alex Harrington, the demo user.
