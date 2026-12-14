# Sales Command Centre

Local sales workspace. It runs on this machine, uses fictional demo data, and does not call Outlook, Gong, HubSpot, Excel, Calendly, or any external AI service. A local model is optional.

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

Optional overrides live in `config/local.yaml` (gitignored). Copy values from `config/default.yaml`. Environment variables `WATSON_HOST`, `WATSON_PORT`, `WATSON_DATABASE`, `WATSON_LOG_LEVEL`, `WATSON_NO_BROWSER=1`, `WATSON_OLLAMA_URL`, and `WATSON_OLLAMA_MODEL` override the file.

The dashboard starts when no local model is running. It does not download one. If Ollama is already running on this machine, Settings lists the models it has installed and you choose one. The default address is `http://127.0.0.1:11434`. Only loopback addresses are accepted.

## What you can do

The sidebar covers Overview, Daily Briefing, Deals, Customers, Commitments, Approvals, Forecast, Files & Reports, Activity, Integrations, HubSpot, and Settings.

Filters for date, owner, pipeline, region, business unit, product, customer, opportunity, and stage are shared across the portfolio views. Open a customer or a deal for the people, commitments, and timeline. The Approvals page can approve, reject, edit, or defer. Those decisions are stored in the local database and do not leave the machine.

HubSpot is optional and read-only. Save a private app token in Settings on this machine. It is not shown again and it is not sent to an AI service. Refresh on the HubSpot page copies contacts, companies, deals, stages, values, close dates, forecast categories, owners, and associations into a local snapshot. If no token is saved, the dashboard still starts and says HubSpot is not connected. The fictional Helios portfolio stays on the other pages. Nothing is written back to HubSpot. Outlook, Gong, Excel, and Calendly stay simulated.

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

- No outbound email. Outlook, Gong, Excel, and Calendly are not live. HubSpot is read-only and only runs when you refresh.
- No external AI API. The local model client refuses any host other than this machine and never downloads a model.
- No encryption. The SQLite file holds fictional data only.
- No sign-in. Actions are recorded as Alex Harrington, the demo user.
