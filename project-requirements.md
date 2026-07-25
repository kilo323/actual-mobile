# Actual Mobile - Project Requirements

## Overview
A modern, mobile-first web application that provides a user-friendly interface for viewing and interacting with **Actual Budget** data. Built with a focus on envelope budgeting, transaction categorization, and clean mobile UX.

---

## Tech Stack

### Backend
- **Python 3.12** with **FastAPI**
- **SQLModel** (SQLAlchemy + Pydantic) for ORM and validation
- **SQLite** for local development database
- **Celery + Redis** for background tasks (sync)
- **HTTPX** for async HTTP client (Actual API)
- **python-jose** for JWT authentication
- **cryptography** (Fernet) for encrypting stored credentials

### Frontend
- **HTMX** for server-driven partial page updates
- **Alpine.js** for client-side interactivity
- **Tailwind CSS** for styling
- **Jinja2** templates

### Infrastructure
- **Docker Compose** for development and production
- **Redis 7** for Celery broker and caching
- **Cloudflare Zero Trust** for SSL (app runs HTTP only)

---

## Core Features

### 1. Authentication
- User registration and login with email/password
- JWT-based authentication (access + refresh tokens)
- HTTP-only cookie support for web sessions
- Role-based access (admin/user)

### 2. Actual Budget Integration
- Connect to self-hosted Actual Budget server
- Store server URL and encrypted password
- Sync accounts, categories, transactions, and budgets
- Support both full and incremental sync

### 3. Accounts
- List all synced accounts with balances
- Filter transactions by account
- Account type indicators (checking, savings, credit, investment)

### 4. Transactions
- Paginated transaction list with search
- Filter by account, category, date range
- Quick categorization with category picker
- Bulk categorization support
- Mark as cleared/pending
- Edit payee, notes, amount, date

### 5. Budgets (Envelope View)
- Monthly budget overview with envelope metaphor
- Budgeted vs. spent with progress bars
- Remaining amount per category
- Color-coded status (green < 80%, yellow 80-100%, red > 100%)
- Edit budgeted amounts inline
- Month picker navigation
- Group by category groups

### 6. Reports
- Spending by category (pie chart data)
- Spending trends (monthly, by group)
- Income vs. expense comparison
- Net worth tracking
- Budget variance analysis
- Category detail drill-down

### 7. Sync System
- Automatic sync every 5 minutes (full)
- Incremental sync every minute
- Offline mutation queue
- Manual sync trigger
- Sync status and history
- **CRDT-based write-back** for safe multi-user editing (see below)

### 8. PWA Support
- Service Worker for offline capability
- Web app manifest
- Add to home screen

---

## API Design

### Auth Endpoints
- `POST /auth/register` - Create account
- `POST /auth/login` - Login (returns JWT)
- `POST /auth/refresh` - Refresh token
- `POST /auth/logout` - Clear cookies
- `GET /auth/me` - Current user info
- `POST /auth/actual-credentials` - Save Actual creds
- `GET /auth/actual-credentials` - Get connection status
- `DELETE /auth/actual-credentials` - Remove creds

### Data Endpoints
- `GET /api/accounts` - List accounts
- `GET /api/accounts/{id}` - Account detail
- `GET /api/transactions` - List (paginated, filtered)
- `GET /api/transactions/{id}` - Transaction detail
- `PATCH /api/transactions/{id}` - Update transaction
- `POST /api/transactions/bulk-categorize` - Bulk categorize
- `GET /api/budgets` - List budget months
- `GET /api/budgets/{month}` - Budget detail
- `GET /api/budgets/{month}/envelopes` - Envelope view
- `PATCH /api/budgets/{month}/items/{category_id}` - Update budget
- `GET /api/reports/*` - Various reports
- `POST /api/sync` - Trigger sync
- `GET /api/sync/status` - Sync status
- `GET /api/sync/logs` - Sync history

### HTMX Partials
- `GET /partials/dashboard` - Dashboard content
- `GET /partials/accounts` - Accounts list
- `GET /partials/transactions` - Transactions list
- `GET /partials/budgets/{month}` - Budget envelopes
- `GET /partials/settings` - Settings page

---

## Database Schema

### Core Tables
- **users** - email, hashed_password, full_name, is_superuser, is_active
- **actual_credentials** - user_id, actual_url, encrypted_password, sync_enabled, last_sync_at
- **accounts** - actual_id, name, type, currency, balance, closed, off_budget
- **category_groups** - actual_id, name, is_income, sort_order
- **categories** - actual_id, group_id (FK), name, is_income, sort_order
- **budgets** - actual_id, name, month (YYYY-MM)
- **budget_items** - budget_id (FK), category_id (FK), budgeted (cents), spent (cents)
- **transactions** - actual_id, account_id (FK), category_id (FK nullable), payee_name, notes, amount (cents), date, cleared, pending
- **sync_logs** - user_id, action, status, error, timestamps
- **offline_mutations** - user_id, entity_type, entity_id, action, payload (JSON), synced_at

All monetary values stored in **cents** (integer).

---

## Project Structure

```
actual-mobile/
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI app, lifespan, routers
│   ├── config.py             # Pydantic Settings
│   ├── database.py           # SQLModel engine, sessions
│   ├── api/
│   │   ├── __init__.py
│   │   ├── deps.py           # Auth dependencies
│   │   ├── auth.py           # Auth routes
│   │   ├── accounts.py       # Account routes
│   │   ├── transactions.py   # Transaction routes
│   │   ├── budgets.py        # Budget routes
│   │   ├── reports.py        # Report routes
│   │   ├── sync.py           # Sync routes
│   │   └── partials.py       # HTMX partial routes
│   ├── models/
│   │   ├── __init__.py
│   │   ├── user.py           # User, ActualCredentials
│   │   ├── financial.py      # Account, Category, Budget, Transaction
│   │   └── sync.py           # SyncLog, OfflineMutation
│   ├── schemas/
│   │   └── __init__.py       # All Pydantic schemas
│   ├── services/
│   │   ├── __init__.py
│   │   ├── auth_service.py   # JWT, password hashing, user CRUD
│   │   ├── actual_client.py  # Actual Budget API client + CRDT sync
│   │   ├── sync_service.py   # Full/incremental sync logic
│   │   ├── transaction_service.py
│   │   ├── budget_service.py
│   │   ├── report_service.py
│   │   └── offline_service.py
│   ├── sync/
│   │   ├── __init__.py
│   │   ├── timestamp.py      # HLC clock for CRDT timestamps
│   │   ├── protobuf_codec.py # Manual protobuf wire-format encoder/decoder
│   │   └── crdt_sync.py      # High-level CRDT sync client
│   └── tasks/
│       ├── __init__.py
│       ├── celery_app.py     # Celery configuration
│       └── sync_tasks.py     # Scheduled sync tasks
├── scripts/
│   └── init_db.py            # Database initialization
├── static/
│   ├── manifest.json         # PWA manifest
│   └── sw.js                 # Service worker
├── templates/
│   ├── base.html             # Base layout
│   ├── index.html            # Main page
│   ├── login.html            # Login form
│   └── partials/
│       ├── dashboard.html
│       ├── accounts.html
│       ├── transactions.html
│       ├── budgets.html
│       └── settings.html
├── docker-compose.yml
├── Dockerfile
├── pyproject.toml
├── .env.example
└── README.md
```

---

## Development Commands

```bash
# Start development environment
docker-compose up -d

# Run database initialization
docker-compose exec app python scripts/init_db.py

# View logs
docker-compose logs -f app

# Run tests
docker-compose exec app pytest

# Lint
docker-compose exec app ruff check .
```

---

## CRDT Sync Protocol

Actual Budget uses a **Conflict-free Replicated Data Type (CRDT)** protocol for syncing changes between clients. This app implements the full protocol for safe multi-user write-back.

### How It Works

1. Each change is a single **cell-level message** (one column, one row)
2. Messages are tagged with **Hybrid Logical Clock (HLC)** timestamps
3. The server stores messages in `messages_binary` and relays to other clients
4. Conflicts resolve by **last-writer-wins** using HLC timestamps
5. The SQLite file is a derived view updated when clients apply CRDT messages

### Message Format

Messages are encoded as protobuf binary (`SyncRequest`/`SyncResponse`) and sent to `POST /sync` with `Content-Type: application/actual-sync`.

```
SyncRequest {
  messages: MessageEnvelope[]  // Each envelope wraps one cell change
  fileId: string               // Budget file UUID
  groupId: string              // Sync group ID
  since: string                // HLC timestamp — receive messages since this time
}

MessageEnvelope {
  timestamp: string            // HLC: "2015-04-24T22:23:42.123Z-1000-0123456789ABCDEF"
  content: bytes               // Encoded Message protobuf
  isEncrypted: bool
}

Message {
  dataset: string              // Table name (e.g., "transactions", "payees")
  row: string                  // Row UUID
  column: string               // Column name (e.g., "category", "description")
  value: string                // Serialized: "0:" (null), "N:123" (number), "S:text" (string)
}
```

### Write-Back Flow

```
1. Download current budget SQLite (for local consistency)
2. Apply changes to the SQLite file directly
3. Send CRDT messages via POST /sync (for multi-user safety)
4. Upload modified SQLite back to server (immediate consistency)
```

### Key Design Decisions

- **Manual protobuf encoding**: Avoids requiring `protoc` — the wire format is simple enough for a hand-rolled encoder
- **HLC timestamps**: Monotonic, globally unique, 46-character collatable strings
- **Payee resolution**: `transactions.description` is a payee UUID (FK to `payees` table), not a name. New payees are created via CRDT `create_payee` message
- **No protobuf dependency**: The codec uses pure Python varint/length-delimited encoding

---

## Design Decisions

1. **Cents for money**: All monetary values stored as integers (cents) to avoid floating point issues
2. **Fernet encryption**: Actual API passwords encrypted at rest using Fernet (AES-128-CBC)
3. **HTTP-only cookies**: JWT tokens stored in HTTP-only cookies for XSS protection
4. **HTMX + Alpine.js**: Server-driven UI with client-side enhancements - no build step needed
5. **SQLite + StaticPool**: Single-file database with connection pooling for threaded FastAPI
6. **Offline-first**: Mutation queue allows changes offline, syncs when connected
7. **Cloudflare Zero Trust**: Handles SSL termination externally, app runs plain HTTP
