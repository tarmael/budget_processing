# Budgie 🦜

Self-hosted budgeting from your bank's CSV exports. No bank connection, no cloud: your
transactions stay in one SQLite file on your own computer.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/overview-dark.png">
  <img src="docs/screenshots/overview.png" alt="Overview: spending, income and balance for the month, a year of income against spending, and budget progress">
</picture>

- **Import any bank's CSV.** Columns are detected, with or without a header row. Several files at once.
- **Import again safely.** Transactions you already have are skipped, even when the bank changes the file's layout.
- **See where money goes.** Monthly overview, category trends, merchants, larger-than-usual payments, recurring bills and price rises.
- **Adjust your budget** beside what you really spend, for one month or from now on.
- **Sort once.** One rule categorises every past and future transaction from the same place.
- **Separate accounts for each person**, with a sign-in.
- **REST API and MCP server**, so scripts and AI assistants can use your data with a token you control.

[HOWTO.md](HOWTO.md) explains how to use it.

## Screenshots

The data shown is invented.

| Import: see what is new before adding it | Budget: plan beside real spending |
|---|---|
| ![Import preview listing 23 new transactions and 24 already here](docs/screenshots/import.png) | ![Budget table with progress, last month and 3-month average for each category](docs/screenshots/budget.png) |
| **Trends: every category by month** | **Recurring: bills, subscriptions and price rises** |
| ![Monthly spending chart above a category by month table](docs/screenshots/trends.png) | ![List of recurring payments with yearly cost and next expected date](docs/screenshots/recurring.png) |

## Run it

With Docker:

```bash
docker compose up -d --build
```

Open <http://localhost:8000> and create the first account. That account is the administrator and
can add other people in Settings.

Everything is stored in `./data`. The container runs as user 1000; if `id -u` prints something
else, put `BUDGIE_UID` and `BUDGIE_GID` in `.env`. `env.EXAMPLE` lists every setting.

### Without Docker

Needs Python 3.12+ and Node.js 22+.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
(cd frontend && npm ci && npm run build)
.venv/bin/python -m budgie
```

### Coming from Budgie 1.x

Your old `transactions.db` is copied into the first account you create: transactions, categories,
rules, budgets and balances. The old file is only read, never changed. With Docker, put it where the
container can see it before creating that account:

```bash
cp transactions.db data/legacy.db
```

`config.json` is no longer used.

### Using it from other devices

Only this computer can connect until you set `BUDGIE_BIND=0.0.0.0` in `.env`. Create the first
account before doing so, because whoever opens a new Budgie first becomes its administrator.

Budgie itself speaks plain HTTP. Outside a network you trust, put a reverse proxy with HTTPS in
front and set `BUDGIE_SECURE_COOKIES=true`.

### Backing up

```bash
sqlite3 data/budgie.db ".backup 'budgie-backup.db'"
```

Copying `budgie.db` on its own while Budgie is running can miss recent changes.

## API and AI assistants

Create a token under Settings. Tokens are read-only unless you choose otherwise, and can never manage
sign-ins or other tokens.

```bash
curl -H "Authorization: Bearer $TOKEN" "http://localhost:8000/api/transactions?q=coffee"
```

```bash
curl -H "Authorization: Bearer $TOKEN" -F files=@bank.csv -F dry_run=true http://localhost:8000/api/imports
```

The API is described at `/api/openapi.json`. Its amounts are in cents, with spending negative.

The MCP server is at `/mcp` and uses the same tokens. For Claude Code:

```bash
claude mcp add --transport http budgie http://localhost:8000/mcp --header "Authorization: Bearer $TOKEN"
```

It can search transactions, compare months, list recurring bills and read budgets. With a token that
can make changes it can also set budgets, categorise, add rules and import CSV text. Whatever an
assistant reads is sent to that assistant's provider.

## Development

```bash
.venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/pytest
```

Run `.venv/bin/python -m budgie` and, in `frontend/`, `npm run dev` for a live-reloading interface.

| Path | What it holds |
|---|---|
| `budgie/csvparse.py` | Reads any bank's CSV |
| `budgie/importer.py` | Decides what is new, a duplicate, or worth checking |
| `budgie/rules.py` | Fuzzy categorising and transfer matching |
| `budgie/analytics.py` | Overview, trends, recurring payments |
| `budgie/api.py`, `budgie/mcp_server.py` | The two ways in |
| `frontend/src/pages/` | One file per page |

## License

BSD 2-Clause. See [LICENSE](LICENSE).
