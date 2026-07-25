# Actual Frontend — Self-hosted mobile-first frontend for Actual Budget

A modern, mobile-first web app that provides a user-friendly interface for **Actual Budget**. Features envelope budgeting, transaction categorization, comprehensive reports, and safe multi-user sync via CRDT.

## Quick Start

```bash
# Copy environment file
cp .env.example .env
# Edit .env with your Actual server URL and password

# Start development stack
docker-compose up -d

# Run migrations
docker-compose exec app alembic upgrade head

# Create admin user
docker-compose exec app python scripts/init_db.py
```

## Services

| Service | Port | Description |
|---------|------|-------------|
| **app** | 8000 | FastAPI + HTMX frontend |
| **redis** | 6379 | Celery broker |
| **worker** | — | Background sync tasks |
| **scheduler** | — | Periodic sync jobs |
| **actual** | 5006 | Actual Budget server (optional, can use external) |

## Features

- **Mobile-first PWA** — installable, offline-capable
- **Bidirectional sync** — reads from and writes back to Actual Budget
- **CRDT sync** — safe multi-user editing via Actual's binary sync protocol
- **Envelope budgeting** — monthly budget view with progress bars
- **Reports** — spending by category, trends, income vs. expense (Plotly)
- **Transaction management** — categorize, edit payee/notes, bulk operations
- **JWT authentication** — secure with HTTP-only cookies

## Architecture

```
┌──────────────┐     ┌──────────────┐     ┌──────────────────┐
│  Mobile PWA  │────▶│  FastAPI App  │────▶│  Actual Server   │
│  (HTMX+Alpine)│     │  (port 8000)  │     │  (port 5006)     │
└──────────────┘     └──────┬───────┘     └──────────────────┘
                            │                        ▲
                            ▼                        │
                     ┌──────────────┐         ┌─────┴──────────┐
                     │  Local SQLite │         │  CRDT Sync     │
                     │  (SQLModel)   │         │  (POST /sync)  │
                     └──────────────┘         └────────────────┘
```

### Sync Flow

1. **Download** — fetches budget SQLite from Actual server
2. **Merge** — upserts accounts, categories, transactions, budgets into local DB
3. **Push mutations** — sends offline changes back to Actual:
   - Applies changes to the SQLite file (immediate consistency)
   - Sends CRDT messages with HLC timestamps (multi-user safety)
   - Uploads modified SQLite back to server

### CRDT Protocol

Actual Budget uses a CRDT (Conflict-free Replicated Data Type) protocol for syncing. Each change is a single cell-level message tagged with an HLC timestamp. The server stores and relays messages to other clients. Conflicts resolve by last-writer-wins.

This is implemented in `app/sync/`:
- `timestamp.py` — Hybrid Logical Clock for monotonic timestamps
- `protobuf_codec.py` — manual protobuf wire-format encoder (no `protoc` needed)
- `crdt_sync.py` — high-level client for queuing and sending CRDT messages

## Configuration

### Environment Variables

```bash
# Actual Budget server
ACTUAL_API_URL=https://budget.example.com
ACTUAL_API_PASSWORD=your-password
ACTUAL_BUDGET_ID=My-Finances          # Budget name or fileId UUID

# App
SECRET_KEY=your-secret-key
DATABASE_URL=sqlite:///./data/app.db
REDIS_URL=redis://redis:6379/0
```

### Actual Credentials

Users configure their Actual server connection in **Settings** → **Actual Connection**. The password is encrypted at rest using Fernet (AES-128-CBC).

## API Endpoints

### Authentication
- `POST /auth/register` — Create account
- `POST /auth/login` — Login (returns JWT)
- `POST /auth/actual-credentials` — Save Actual creds
- `GET /auth/actual-credentials` — Connection status

### Data
- `GET /api/accounts` — List accounts
- `GET /api/transactions` — List (paginated, filtered)
- `PATCH /api/transactions/{id}` — Update transaction
- `POST /api/transactions/bulk-categorize` — Bulk categorize
- `GET /api/budgets/{month}/envelopes` — Envelope view
- `POST /api/sync` — Trigger sync
- `GET /api/sync/status` — Sync status

## Project Structure

```
app/
├── api/              # FastAPI route handlers
├── models/           # SQLModel ORM models
├── schemas/          # Pydantic request/response schemas
├── services/         # Business logic
│   ├── actual_client.py   # Actual server client + CRDT sync
│   ├── sync_service.py    # Download/merge/push sync logic
│   └── offline_service.py # Offline mutation queue
├── sync/             # CRDT sync protocol
│   ├── timestamp.py        # HLC clock
│   ├── protobuf_codec.py   # Protobuf encoder/decoder
│   └── crdt_sync.py        # CRDT sync client
└── tasks/            # Celery background tasks
```

## Deployment (Unraid + Cloudflare Zero Trust)

1. Build production image: `docker build -t actual-frontend .`
2. Deploy via Unraid Docker Compose
3. Configure Cloudflare Tunnel to port 80
4. No SSL needed on app — Cloudflare handles it

## Development Commands

```bash
docker-compose up -d              # Start stack
docker-compose logs -f app        # View app logs
docker-compose exec app pytest    # Run tests
docker-compose exec app ruff check .  # Lint
```
