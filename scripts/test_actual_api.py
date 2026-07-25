"""
Standalone test script to verify Actual Budget server connectivity.
Reads configuration from .env — read-only, no database, no writes.

Actual Budget is LOCAL-FIRST: there are no REST API endpoints for querying data.
The server only provides:
  - POST /account/login         → authenticate, get session cookie
  - GET  /account/validate      → validate session
  - GET  /sync/list-user-files  → list budget files
  - GET  /sync/download?fileId= → download budget as SQLite file

This script tests all of these endpoints, then opens the downloaded
SQLite file and queries it directly.

Usage:
    python scripts/test_actual_api.py

Requires: httpx, python-dotenv  (pip install httpx python-dotenv)
"""

import asyncio
import os
import sys
import zipfile
import io
from pathlib import Path
from datetime import datetime

# ---------------------------------------------------------------------------
# 1. Load .env from project root (standalone, no app imports needed)
# ---------------------------------------------------------------------------
def load_dotenv():
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        print(f"ERROR: .env not found at {env_path}")
        sys.exit(1)

    settings = {}
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                # Remove inline comments
                if " #" in value:
                    value = value[: value.index(" #")].strip()
                settings[key] = value
                os.environ.setdefault(key, value)
    return settings


# ---------------------------------------------------------------------------
# 2. Minimal Actual API client (async, read-only)
# ---------------------------------------------------------------------------
import httpx


class ActualTestClient:
    """
    Thin async client for Actual Budget sync server — reads only.

    Uses the CORRECT endpoints:
      POST /account/login
      GET  /account/validate
      GET  /sync/list-user-files
      GET  /sync/download?fileId=xxx
    """

    def __init__(self, base_url: str, password: str):
        self.base_url = base_url.rstrip("/")
        self.password = password
        self.client: httpx.AsyncClient | None = None
        self._cookie: str | None = None

    async def __aenter__(self):
        self.client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(60.0, connect=10.0),
            follow_redirects=True,
        )
        return self

    async def __aexit__(self, *exc):
        if self.client:
            await self.client.aclose()

    # -- low-level helpers ---------------------------------------------------

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        headers = kwargs.pop("headers", {})
        if self._cookie:
            headers["x-actual-token"] = self._cookie
        kwargs["headers"] = headers

        resp = await self.client.request(method, path, **kwargs)

        resp.raise_for_status()
        return resp

    # -- auth -----------------------------------------------------------------

    async def login(self) -> bool:
        """POST /account/login with JSON body {"password": "..."}"""
        print(f"  Connecting to {self.base_url} ...")
        resp = await self._request(
            "POST", "/account/login", json={"password": self.password}
        )
        data = resp.json()
        ok = resp.status_code == 200 and data.get("status") == "ok"
        # The token is in the response body, not in a cookie
        if ok and isinstance(data.get("data"), dict):
            token = data["data"].get("token")
            if token:
                self._cookie = token
        print(f"  Login: {'OK' if ok else f'FAILED — {data}'}")
        return ok

    async def validate(self) -> bool:
        """GET /account/validate"""
        resp = await self._request("GET", "/account/validate")
        data = resp.json()
        ok = resp.status_code == 200 and data.get("status") == "ok"
        print(f"  Validate: {'OK' if ok else f'FAILED ({resp.status_code})'}")
        return ok

    # -- file operations ------------------------------------------------------

    async def list_files(self) -> list:
        """GET /sync/list-user-files"""
        resp = await self._request("GET", "/sync/list-user-files")
        data = resp.json()
        if resp.status_code == 200 and data.get("status") == "ok":
            return data.get("data", [])
        print(f"  list-files FAILED: {data}")
        return []

    async def download_file(self, file_id: str) -> bytes:
        """GET /sync/download-user-file with x-actual-file-id header — returns raw SQLite bytes"""
        resp = await self._request(
            "GET", "/sync/download-user-file",
            headers={"x-actual-file-id": file_id},
        )
        print(f"  Download: status={resp.status_code}, content-type={resp.headers.get('content-type', '?')}, length={len(resp.content)}")
        return resp.content


# ---------------------------------------------------------------------------
# 3. Pretty-print helpers
# ---------------------------------------------------------------------------
SEPARATOR = "-" * 60


def fmt_cents(cents: int | None) -> str:
    if cents is None:
        return "—"
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) / 100:,.2f}"


def query_budget_file(db_path: str) -> None:
    """Open the downloaded SQLite budget file and print a summary."""
    import sqlite3

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    # List tables
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()]
    print(f"  Tables: {', '.join(tables)}")
    print()

    # -- Accounts ---------------------------------------------------------------
    print(f"{'ACCOUNTS':^60}")
    print(SEPARATOR)
    # Try different balance column names (varies by Actual version)
    try:
        rows = conn.execute(
            "SELECT id, name, type, balance_current, closed, offbudget "
            "FROM accounts WHERE tombstone = 0 ORDER BY sort_order, name"
        ).fetchall()
    except Exception:
        rows = conn.execute(
            "SELECT id, name, type, 0 as balance_current, closed, offbudget "
            "FROM accounts WHERE tombstone = 0 ORDER BY sort_order, name"
        ).fetchall()
    if not rows:
        print("  (none)")
    else:
        print(f"  {'Name':<25} {'Type':<12} {'Balance':>12}  {'ID'}")
        print(f"  {'─' * 24} {'─' * 11} {'─' * 12}  {'─' * 12}")
        for r in rows:
            balance = r['balance_current'] if r['balance_current'] is not None else 0
            atype = r['type'] or ("offbudget" if r['offbudget'] else "onbudget")
            print(f"  {r['name']:<25} {atype:<12} {fmt_cents(balance):>12}  {r['id']}")

    # -- Category Groups --------------------------------------------------------
    print(f"\n{'CATEGORY GROUPS':^60}")
    print(SEPARATOR)
    groups = conn.execute(
        "SELECT id, name, is_income FROM category_groups WHERE tombstone = 0 ORDER BY sort_order, name"
    ).fetchall()
    if not groups:
        print("  (none)")
    else:
        for g in groups:
            tag = " [income]" if g["is_income"] else ""
            print(f"  • {g['name']}{tag}  ({g['id']})")

    # -- Categories -------------------------------------------------------------
    print(f"\n{'CATEGORIES':^60}")
    print(SEPARATOR)
    cats = conn.execute(
        "SELECT id, name, cat_group FROM categories WHERE tombstone = 0 ORDER BY sort_order, name"
    ).fetchall()
    if not cats:
        print("  (none)")
    else:
        # build group lookup
        gmap = {g["id"]: g["name"] for g in groups}
        for c in cats:
            gname = gmap.get(c["cat_group"], "?")
            print(f"  • {c['name']:<25} (group: {gname})")

    # -- Budget months (zero_budgets or reflect_budgets) ------------------------
    print(f"\n{'BUDGET MONTHS':^60}")
    print(SEPARATOR)
    # Actual uses zero_budgets or reflect_budgets depending on budget type
    budget_table = None
    for candidate in ["zero_budgets", "reflect_budgets", "budgets"]:
        if candidate in tables:
            budget_table = candidate
            break
    if not budget_table:
        print("  (no budget table found)")
    else:
        months = conn.execute(
            f"SELECT DISTINCT month FROM {budget_table} ORDER BY month DESC LIMIT 6"
        ).fetchall()
        if not months:
            print("  (no budget months)")
        else:
            cat_map = {c["id"]: c["name"] for c in cats}
            for m_row in months:
                month = m_row["month"]
                items = conn.execute(
                    f"SELECT category, amount FROM {budget_table} WHERE month = ? ORDER BY category",
                    (month,),
                ).fetchall()
                print(f"\n  {month}  ({len(items)} items)")
                print(f"    {'Category':<25} {'Budgeted':>12}")
                print(f"    {'─' * 24} {'─' * 12}")
                total = 0
                for item in items:
                    cname = cat_map.get(item["category"], item["category"])
                    amt = item["amount"]
                    total += amt
                    print(f"    {cname:<25} {fmt_cents(amt):>12}")
                print(f"    {'TOTAL':<25} {fmt_cents(total):>12}")

    # -- Recent Transactions ----------------------------------------------------
    print(f"\n{'RECENT TRANSACTIONS':^60}")
    print(SEPARATOR)
    txns = conn.execute(
        "SELECT t.id, t.date, t.amount, t.description, t.notes, t.cleared, t.reconciled, "
        "       a.name AS account_name, c.name AS category_name, p.name AS payee_name "
        "FROM transactions t "
        "LEFT JOIN accounts a ON t.acct = a.id "
        "LEFT JOIN categories c ON t.category = c.id "
        "LEFT JOIN payees p ON t.description = p.id "
        "WHERE t.tombstone = 0 "
        "ORDER BY t.date DESC, t.sort_order DESC "
        "LIMIT 25"
    ).fetchall()
    if not txns:
        print("  (none)")
    else:
        print(f"  {'Date':<12} {'Description':<22} {'Amount':>12}  {'Category'}")
        print(f"  {'─' * 11} {'─' * 21} {'─' * 12}  {'─' * 16}")
        for t in txns:
            date = t["date"] or "?"
            desc = (t["payee_name"] or t["description"] or t["notes"] or "?")[:21]
            amount = t["amount"]
            category = t["category_name"] or "uncategorized"
            print(f"  {date:<12} {desc:<22} {fmt_cents(amount):>12}  {category}")

    conn.close()


# ---------------------------------------------------------------------------
# 4. Main test runner
# ---------------------------------------------------------------------------
async def main():
    print("=" * 60)
    print(f"{'Actual Budget API Test':^60}")
    print(f"{'(read-only — downloads SQLite, queries locally)':^60}")
    print("=" * 60)

    # Load config from .env
    env = load_dotenv()
    base_url = env.get("ACTUAL_API_URL", "").strip()
    if not base_url:
        print("ERROR: ACTUAL_API_URL is not set in .env")
        sys.exit(1)

    password = env.get("ACTUAL_API_PASSWORD", "").strip()
    if not password:
        print("ERROR: ACTUAL_API_PASSWORD is not set in .env")
        sys.exit(1)

    async with ActualTestClient(base_url, password) as client:
        # --- Authenticate ---
        print("\n[1/4] Authenticating...")
        try:
            ok = await client.login()
            if not ok:
                print("  Login failed — check password.")
                sys.exit(1)
        except httpx.HTTPStatusError as e:
            print(f"  FAILED: {e.response.status_code} — {e.response.text[:200]}")
            sys.exit(1)
        except Exception as e:
            print(f"  CONNECTION ERROR: {e}")
            sys.exit(1)

        # --- Validate session ---
        print("\n[2/4] Validating session...")
        try:
            await client.validate()
        except Exception as e:
            print(f"  WARNING: validate failed ({e}) — continuing anyway")

        # --- List files ---
        print("\n[3/4] Listing budget files...")
        files = await client.list_files()
        if not files:
            print("  No budget files found!")
            sys.exit(1)
        for f in files:
            print(f"  • {f.get('name', '?')}  (fileId={f.get('fileId', '?')})")

        # Use first file (or ACTUAL_BUDGET_ID if set)
        budget_id = env.get("ACTUAL_BUDGET_ID", "").strip()
        if budget_id:
            target = next((f for f in files if f.get("fileId") == budget_id), None)
            if not target:
                print(f"  WARNING: ACTUAL_BUDGET_ID={budget_id} not found, using first file")
                target = files[0]
        else:
            target = files[0]
            print(f"\n  Tip: Set ACTUAL_BUDGET_ID={target.get('fileId')} in .env to pin this file.")

        file_id = target["fileId"]
        file_name = target.get("name", "unknown")
        print(f"\n  Using: {file_name} ({file_id})")

        # --- Download & query ---
        print(f"\n[4/4] Downloading budget file...")
        try:
            raw = await client.download_file(file_id)
            print(f"  Downloaded {len(raw):,} bytes")
        except Exception as e:
            print(f"  DOWNLOAD FAILED: {e}")
            sys.exit(1)

        # Write to temp file and extract SQLite from ZIP
        import tempfile
        tmp_dir = os.path.join(tempfile.gettempdir(), "actual-budget-test")
        os.makedirs(tmp_dir, exist_ok=True)
        tmp_zip = os.path.join(tmp_dir, "budget.zip")
        with open(tmp_zip, "wb") as f:
            f.write(raw)

        # Extract db.sqlite from the ZIP
        with zipfile.ZipFile(tmp_zip) as zf:
            if "db.sqlite" in zf.namelist():
                zf.extract("db.sqlite", tmp_dir)
                db_path = os.path.join(tmp_dir, "db.sqlite")
                print(f"  Extracted to {db_path}")
            else:
                print(f"  ERROR: ZIP does not contain db.sqlite. Files: {zf.namelist()}")
                sys.exit(1)

        print()
        try:
            query_budget_file(db_path)
        except Exception as e:
            print(f"  QUERY FAILED: {e}")

    # --- Done ---
    print("\n" + "=" * 60)
    print(f"{'Test complete — all reads, no writes.':^60}")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    asyncio.run(main())