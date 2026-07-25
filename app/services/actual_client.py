"""
Actual Budget sync-server client.

Actual Budget is LOCAL-FIRST. It does NOT have REST API endpoints for querying data.
The server provides:
  - POST /account/login           → authenticate, get token in response body
  - GET  /account/validate        → validate session (x-actual-token header)
  - GET  /sync/list-user-files    → list budget files (fileId UUID, name)
  - GET  /sync/download-user-file → download budget as ZIP (x-actual-file-id header)
  - GET  /sync/get-user-file-info → get file metadata (groupId, name, encryptMeta)
  - POST /sync/upload-user-file   → upload modified budget file back to server
  - POST /sync                    → CRDT binary sync protocol (for safe multi-user writes)

The downloaded ZIP contains db.sqlite + metadata.json.
We extract db.sqlite and query it locally with sqlite3.

Actual DB schema notes:
  - accounts: id, name, type, offbudget, closed, balance_current, sort_order
  - transactions: id, acct (NOT account), description (payee ID, NOT payee),
    category, amount, date (YYYYMMDD int), cleared, reconciled, tombstone
  - category_groups/categories: sort_order (NOT sortorder)
  - budgets: zero_budgets table (flat), month as YYYYMM integer
  - payees: id, name — joined via transactions.description = payees.id
"""

import httpx
import sqlite3
import tempfile
import logging
import time
import zipfile
import io
from pathlib import Path
from typing import Optional, List, Dict, Any
from contextlib import contextmanager
from uuid import uuid4
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config import get_settings
from app.services.auth_service import decrypt_actual_password, get_actual_credentials

settings = get_settings()
logger = logging.getLogger(__name__)

# Cache directory for downloaded budget files
CACHE_DIR = Path(tempfile.gettempdir()) / "actual-mobile-cache"


class ActualAPIError(Exception):
    def __init__(self, message: str, status_code: int = None):
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class ActualClient:
    """
    Client for Actual Budget sync server.

    Downloads the budget SQLite file and provides methods to query it locally.
    Caches the file on disk with a configurable TTL.
    """

    def __init__(self, user_id: int):
        self.user_id = user_id
        self.base_url: Optional[str] = None
        self.password: Optional[str] = None
        self.budget_id: Optional[str] = None
        self.client: Optional[httpx.AsyncClient] = None
        self._session_cookie: Optional[str] = None
        self._cache_dir: Optional[Path] = None
        self._budget_path: Optional[Path] = None
        self._last_download: float = 0
        self._cache_ttl: int = 300  # 5 minutes
        self._load_credentials()

    def _load_credentials(self):
        """Load Actual server credentials from the database."""
        creds = get_actual_credentials(self.user_id)
        if creds:
            self.base_url = creds.actual_url.rstrip("/")
            self.password = decrypt_actual_password(creds.encrypted_password)
            # Use budget_id from credentials, fall back to settings
            self.budget_id = creds.budget_id or settings.actual_budget_id

        # Set up per-user cache directory
        self._cache_dir = CACHE_DIR / str(self.user_id)
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._budget_path = self._cache_dir / "budget.sqlite"

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create the HTTP client."""
        if self.client is None or self.client.is_closed:
            self.client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=httpx.Timeout(60.0, connect=10.0),
                follow_redirects=True,
            )
        return self.client

    async def close(self):
        """Close the HTTP client."""
        if self.client and not self.client.is_closed:
            await self.client.aclose()

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        """Make an authenticated request to the Actual server."""
        client = await self._get_client()

        # Actual server uses x-actual-token header for auth
        headers = kwargs.pop("headers", {})
        if self._session_cookie:
            headers["x-actual-token"] = self._session_cookie
        kwargs["headers"] = headers

        response = await client.request(method, path, **kwargs)

        return response

    # ============ Authentication ============

    async def login(self) -> bool:
        """
        Authenticate with the Actual sync server.

        POST /account/login with JSON body {"password": "..."}
        Returns session cookie used for subsequent requests.
        """
        if not self.password:
            raise ActualAPIError("No Actual password configured. Add credentials in Settings.")
        if not self.base_url:
            raise ActualAPIError("No Actual server URL configured. Add credentials in Settings.")

        response = await self._request(
            "POST",
            "/account/login",
            json={"password": self.password},
        )

        if response.status_code == 200:
            data = response.json()
            if data.get("status") == "ok":
                # Token is returned in response body, not as a cookie
                token = data.get("data", {}).get("token")
                if token:
                    self._session_cookie = token
                logger.info("Successfully authenticated with Actual server")
                return True
            else:
                raise ActualAPIError(f"Login failed: {data.get('data', 'Unknown error')}")

        raise ActualAPIError(
            f"Login failed with status {response.status_code}: {response.text}",
            status_code=response.status_code,
        )

    async def validate_session(self) -> bool:
        """Validate that the current session is still active."""
        try:
            response = await self._request("GET", "/account/validate")
            if response.status_code == 200:
                data = response.json()
                return data.get("status") == "ok"
            return False
        except Exception:
            return False

    async def ensure_authenticated(self):
        """Ensure we have a valid authenticated session."""
        if not self._session_cookie:
            await self.login()
        else:
            valid = await self.validate_session()
            if not valid:
                await self.login()

    # ============ Budget File Management ============

    async def list_files(self) -> List[Dict[str, Any]]:
        """
        List available budget files on the server.

        GET /sync/list-user-files
        Returns list of {"fileId": "...", "name": "...", "groupId": "..."}
        """
        await self.ensure_authenticated()
        response = await self._request("GET", "/sync/list-user-files")

        if response.status_code == 200:
            data = response.json()
            if data.get("status") == "ok":
                return data.get("data", [])

        raise ActualAPIError(
            f"Failed to list files: {response.text}",
            status_code=response.status_code,
        )

    async def get_budget_id(self) -> str:
        """
        Get the budget file ID (UUID) to use for downloading.

        The download endpoint needs the fileId UUID (e.g. 7177c49e-52cb-4d4c-b24c-35016f74cf9b),
        NOT the metadata ID (e.g. My-Finances-10b7830). This method resolves by name
        if the configured budget_id doesn't match a fileId directly.
        """
        files = await self.list_files()
        if not files:
            raise ActualAPIError("No budget files found on the Actual server.")

        # If budget_id is set, try to match it as a fileId first, then by name
        if self.budget_id:
            # Direct fileId match
            for f in files:
                if f["fileId"] == self.budget_id:
                    return self.budget_id
            # Match by name (case-insensitive)
            for f in files:
                if f["name"].lower() == self.budget_id.lower():
                    logger.info(
                        f"Resolved budget name '{self.budget_id}' to fileId '{f['fileId']}'"
                    )
                    return f["fileId"]
            # Match by partial name
            for f in files:
                if self.budget_id.lower() in f["name"].lower():
                    logger.info(
                        f"Resolved budget name '{self.budget_id}' to fileId '{f['fileId']}'"
                    )
                    return f["fileId"]
            logger.warning(
                f"ACTUAL_BUDGET_ID '{self.budget_id}' not found, using first file"
            )

        # Auto-discover: use the first (or only) file
        budget_id = files[0]["fileId"]
        logger.info(f"Using budget file: {files[0]['name']} ({budget_id})")
        return budget_id

    async def download_budget(self, force: bool = False) -> Path:
        """
        Download the budget SQLite file from the server.

        GET /sync/download-user-file with x-actual-file-id header

        The server returns a ZIP archive containing db.sqlite and metadata.json.
        We extract db.sqlite and cache it on disk.

        Re-downloads if cache is stale (>5 min) or if force=True.

        Returns the path to the downloaded SQLite file.
        """
        now = time.time()
        if (
            not force
            and self._budget_path.exists()
            and (now - self._last_download) < self._cache_ttl
        ):
            logger.debug("Using cached budget file")
            return self._budget_path

        await self.ensure_authenticated()
        budget_id = await self.get_budget_id()

        logger.info(f"Downloading budget file {budget_id}...")
        response = await self._request(
            "GET",
            "/sync/download-user-file",
            headers={"x-actual-file-id": budget_id},
        )

        if response.status_code != 200:
            raise ActualAPIError(
                f"Failed to download budget: HTTP {response.status_code}",
                status_code=response.status_code,
            )

        # Extract db.sqlite from the downloaded ZIP archive
        with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
            if "db.sqlite" in zf.namelist():
                zf.extract("db.sqlite", str(self._cache_dir))
                extracted = self._cache_dir / "db.sqlite"
                if self._budget_path.exists():
                    self._budget_path.unlink()
                extracted.rename(self._budget_path)
            else:
                raise ActualAPIError(
                    f"Downloaded file is not a valid budget ZIP. Files: {zf.namelist()}"
                )

        self._last_download = time.time()
        logger.info(
            f"Downloaded and extracted budget ({len(response.content)} bytes) "
            f"to {self._budget_path}"
        )

        return self._budget_path

    @contextmanager
    def open_budget(self):
        """
        Open the downloaded budget SQLite file as a read-only connection.

        Usage:
            with client.open_budget() as conn:
                rows = conn.execute("SELECT * FROM accounts").fetchall()

        The download must happen first via download_budget().
        """
        if not self._budget_path or not self._budget_path.exists():
            raise ActualAPIError(
                "Budget file not downloaded yet. Call download_budget() first."
            )

        conn = sqlite3.connect(str(self._budget_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    # ============ Data Query Methods ============

    def get_accounts(self) -> List[Dict[str, Any]]:
        """
        Get all accounts from the downloaded budget file.

        Actual schema: accounts(id, name, type, closed, offbudget, balance_current, sort_order, tombstone)
        """
        with self.open_budget() as conn:
            rows = conn.execute(
                "SELECT id, name, type, closed, offbudget, balance_current, sort_order "
                "FROM accounts WHERE tombstone = 0 ORDER BY sort_order"
            ).fetchall()

            return [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "type": row["type"] or ("offbudget" if row["offbudget"] else "onbudget"),
                    "closed": bool(row["closed"]),
                    "off_budget": bool(row["offbudget"]),
                    "balance_current": row["balance_current"] or 0,
                    "sort_order": row["sort_order"],
                }
                for row in rows
            ]

    def get_category_groups(self) -> List[Dict[str, Any]]:
        """
        Get all category groups from the downloaded budget file.

        Actual schema: category_groups(id, name, is_income, hidden, sort_order, tombstone)
        """
        with self.open_budget() as conn:
            rows = conn.execute(
                "SELECT id, name, is_income, hidden, sort_order "
                "FROM category_groups WHERE tombstone = 0 ORDER BY sort_order"
            ).fetchall()

            return [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "is_income": bool(row["is_income"]),
                    "hidden": bool(row["hidden"]),
                    "sort_order": row["sort_order"],
                }
                for row in rows
            ]

    def get_categories(self) -> List[Dict[str, Any]]:
        """
        Get all categories from the downloaded budget file.

        Actual schema: categories(id, name, cat_group, is_income, hidden, sort_order, tombstone)
        """
        with self.open_budget() as conn:
            rows = conn.execute(
                "SELECT id, name, cat_group, is_income, hidden, sort_order "
                "FROM categories WHERE tombstone = 0 ORDER BY sort_order"
            ).fetchall()

            return [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "group_id": row["cat_group"],
                    "is_income": bool(row["is_income"]),
                    "hidden": bool(row["hidden"]),
                    "sort_order": row["sort_order"],
                }
                for row in rows
            ]

    def get_payees(self) -> List[Dict[str, Any]]:
        """
        Get all payees from the downloaded budget file.

        Actual schema: payees(id, name, category, transfer_acct, tombstone)
        """
        with self.open_budget() as conn:
            rows = conn.execute(
                "SELECT id, name, category, transfer_acct "
                "FROM payees WHERE tombstone = 0"
            ).fetchall()

            return [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "category": row["category"],
                    "transfer_acct": row["transfer_acct"],
                }
                for row in rows
            ]

    def get_transactions(
        self,
        account_id: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        limit: int = 5000,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """
        Get transactions from the downloaded budget file.

        Actual schema: transactions(
            id, date, amount, description, notes, category, acct,
            cleared, reconciled, tombstone, transferred_id,
            starting_balance_flag, sort_order, financial_id
        )

        Amounts are stored in cents (integer). Negative = outflow.
        cleared is 0/1 integer, not a string.
        description holds the payee ID (joined to payees table).
        acct is the account ID (not 'account').
        """
        with self.open_budget() as conn:
            query = """
                SELECT
                    t.id, t.date, t.amount, t.description, t.notes,
                    t.category, t.acct, t.cleared, t.reconciled,
                    t.transferred_id, t.starting_balance_flag,
                    t.sort_order, t.financial_id,
                    p.name as payee_name
                FROM transactions t
                LEFT JOIN payees p ON t.description = p.id
                WHERE t.tombstone = 0
            """
            params: List[Any] = []

            if account_id:
                query += " AND t.acct = ?"
                params.append(account_id)
            if start_date:
                query += " AND t.date >= ?"
                params.append(start_date)
            if end_date:
                query += " AND t.date <= ?"
                params.append(end_date)

            query += " ORDER BY t.date DESC, t.sort_order DESC LIMIT ? OFFSET ?"
            params.extend([limit, offset])

            rows = conn.execute(query, params).fetchall()

            return [
                {
                    "id": row["id"],
                    "date": row["date"],
                    "amount": row["amount"],
                    "payee_id": row["description"],
                    "payee_name": row["payee_name"],
                    "notes": row["notes"],
                    "category_id": row["category"],
                    "account_id": row["acct"],
                    "cleared": "reconciled" if row["reconciled"] else ("cleared" if row["cleared"] else "uncleared"),
                    "pending": bool(row["starting_balance_flag"]),
                    "transfer_id": row["transferred_id"],
                }
                for row in rows
            ]

    def get_budgets(self) -> List[Dict[str, Any]]:
        """
        Get all budget months from the downloaded budget file.

        Actual uses 'zero_budgets' (not 'budgets'). Schema:
            zero_budgets(id, month INTEGER, category TEXT, amount INTEGER, carryover INTEGER)
        month is stored as YYYYMM integer (e.g. 202607).
        """
        with self.open_budget() as conn:
            # Actual may use zero_budgets or reflect_budgets depending on budget type
            budget_table = None
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()}
            for candidate in ["zero_budgets", "reflect_budgets"]:
                if candidate in tables:
                    budget_table = candidate
                    break
            if not budget_table:
                return []

            rows = conn.execute(
                f"SELECT DISTINCT month FROM {budget_table} ORDER BY month DESC"
            ).fetchall()

            return [
                {"month": row["month"]}
                for row in rows
            ]

    def get_budget_items(self, month: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        Get budget items (envelope amounts) from the downloaded budget file.

        Actual uses 'zero_budgets' as a flat table. Schema:
            zero_budgets(id, month INTEGER, category TEXT, amount INTEGER, carryover INTEGER, goal INTEGER, long_goal INTEGER)
        Each row = one category's budget for one month. month is YYYYMM integer.
        category is a category UUID. amount is budgeted cents.
        """
        with self.open_budget() as conn:
            # Detect correct table
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()}
            budget_table = None
            for candidate in ["zero_budgets", "reflect_budgets"]:
                if candidate in tables:
                    budget_table = candidate
                    break
            if not budget_table:
                return []

            if month:
                rows = conn.execute(
                    f"SELECT id, month, category, amount, carryover "
                    f"FROM {budget_table} WHERE month = ? ORDER BY category",
                    [month],
                ).fetchall()
            else:
                rows = conn.execute(
                    f"SELECT id, month, category, amount, carryover "
                    f"FROM {budget_table} ORDER BY month DESC, category"
                ).fetchall()

            return [
                {
                    "id": row["id"],
                    "month": row["month"],
                    "category_id": row["category"],
                    "amount": row["amount"],
                    "carryover": bool(row["carryover"]),
                }
                for row in rows
            ]

    def get_transaction_count(self) -> int:
        """Get total number of non-tombstoned transactions."""
        with self.open_budget() as conn:
            row = conn.execute(
                "SELECT COUNT(*) as cnt FROM transactions WHERE tombstone = 0"
            ).fetchone()
            return row["cnt"]

    def get_spent_by_category(self, month: int) -> List[Dict[str, Any]]:
        """
        Get spending totals by category for a given month.

        Args:
            month: YYYYMM integer (e.g. 202607)

        Returns category_id and total spent (in cents) for the month.
        Actual stores dates as YYYYMMDD integers, so we use integer division
        to match the month.
        """
        with self.open_budget() as conn:
            rows = conn.execute(
                """
                SELECT category, SUM(amount) as total
                FROM transactions
                WHERE tombstone = 0
                  AND category IS NOT NULL
                  AND starting_balance_flag = 0
                  AND CAST(date / 100 AS INTEGER) = ?
                GROUP BY category
                """,
                [month],
            ).fetchall()

            return [
                {"category_id": row["category"], "total": row["total"]}
                for row in rows
            ]

    def get_balance_by_account(self) -> List[Dict[str, Any]]:
        """
        Get current balance for each account.

        Uses the balance_current column from the accounts table (bank-synced value).
        Falls back to summing transactions if balance_current is NULL.
        """
        with self.open_budget() as conn:
            # First try the accounts table's balance_current column
            rows = conn.execute(
                "SELECT id, name, balance_current FROM accounts "
                "WHERE tombstone = 0 AND balance_current IS NOT NULL"
            ).fetchall()
            if rows:
                return [
                    {"account_id": r["id"], "name": r["name"], "balance": r["balance_current"]}
                    for r in rows
                ]

            # Fallback: sum transactions by account
            rows = conn.execute(
                """
                SELECT acct, SUM(amount) as balance
                FROM transactions
                WHERE tombstone = 0
                GROUP BY acct
                """
            ).fetchall()

            return [
                {"account_id": row["acct"], "balance": row["balance"]}
                for row in rows
            ]


    # ============ Write-Back Methods ============

    async def get_file_info(self) -> Dict[str, Any]:
        """
        Get file metadata from the server, including groupId and syncVersion.

        GET /sync/get-user-file-info with x-actual-file-id header.
        Returns {fileId, groupId, name, encryptMeta, usersWithAccess, deleted}.
        """
        await self.ensure_authenticated()
        budget_id = await self.get_budget_id()

        response = await self._request(
            "GET",
            "/sync/get-user-file-info",
            headers={"x-actual-file-id": budget_id},
        )

        if response.status_code == 200:
            data = response.json()
            if data.get("status") == "ok":
                return data.get("data", {})

        raise ActualAPIError(
            f"Failed to get file info: {response.text}",
            status_code=response.status_code,
        )

    def modify_budget(
        self,
        transaction_changes: List[Dict[str, Any]],
    ) -> None:
        """
        Apply changes to the downloaded budget SQLite file.

        Used alongside CRDT sync: this updates the local SQLite for immediate
        consistency, while sync_crdt_changes() sends the same changes as CRDT
        messages for multi-user safety.

        Each change dict should have:
            - transaction_id: the Actual transaction UUID
            - category_id: the Actual category UUID (or None to uncategorize)
            - payee_name: new payee name (optional)
            - notes: new notes (optional)
        """
        if not self._budget_path or not self._budget_path.exists():
            raise ActualAPIError(
                "Budget file not downloaded yet. Call download_budget() first."
            )

        conn = sqlite3.connect(str(self._budget_path))
        conn.row_factory = sqlite3.Row
        try:
            for change in transaction_changes:
                txn_id = change["transaction_id"]
                updates = []
                params = []

                # Category change
                if "category_id" in change:
                    updates.append("category = ?")
                    params.append(change["category_id"])

                # Payee name change → update description (payee FK)
                if "payee_name" in change:
                    payee_name = change["payee_name"]
                    payee_id = self._ensure_payee(conn, payee_name)
                    updates.append("description = ?")
                    params.append(payee_id)

                # Notes change
                if "notes" in change:
                    updates.append("notes = ?")
                    params.append(change["notes"])

                if updates:
                    params.append(txn_id)
                    conn.execute(
                        f"UPDATE transactions SET {', '.join(updates)} WHERE id = ?",
                        params,
                    )

            conn.commit()
        finally:
            conn.close()

    def _ensure_payee(
        self, conn: sqlite3.Connection, payee_name: str, crdt=None
    ) -> str:
        """
        Find or create a payee row and return its UUID.

        Looks up by exact name match first. If not found, creates a new payee
        with a generated UUID. When a CRDTSync instance is provided, also
        queues a CRDT message to create the payee on the server.
        """
        row = conn.execute(
            "SELECT id FROM payees WHERE name = ? AND tombstone = 0",
            [payee_name],
        ).fetchone()

        if row:
            return row["id"]

        # Create a new payee
        payee_id = str(uuid4())
        conn.execute(
            "INSERT INTO payees (id, name, tombstone, cat, transfer_acct) "
            "VALUES (?, ?, 0, NULL, NULL)",
            [payee_id, payee_name],
        )

        # Queue CRDT message if caller requested it
        if crdt is not None:
            crdt.create_payee(payee_id, payee_name)

        return payee_id

    async def sync_crdt_changes(
        self,
        transaction_changes: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        Send transaction changes to Actual as CRDT messages.

        Each change is sent as an individual CRDT message with an HLC timestamp.
        The server stores messages and relays them to other clients. Conflicts
        are resolved by last-writer-wins using HLC timestamps.

        Args:
            transaction_changes: List of change dicts with keys:
                - transaction_id: Actual transaction UUID
                - category_id: Actual category UUID (optional)
                - payee_name: New payee name (optional)
                - notes: New notes text (optional)

        Returns:
            List of decoded messages received from other clients.
        """
        from app.sync.crdt_sync import CRDTSync

        await self.ensure_authenticated()
        budget_id = await self.get_budget_id()
        file_info = await self.get_file_info()
        group_id = file_info.get("groupId")

        if not group_id:
            raise ActualAPIError(
                "No groupId found for budget file. Cannot perform CRDT sync."
            )

        client = await self._get_client()
        crdt = CRDTSync()

        for change in transaction_changes:
            txn_id = change["transaction_id"]

            if "category_id" in change:
                crdt.set_transaction_category(txn_id, change["category_id"])

            if "payee_name" in change:
                payee_id = self._crdt_resolve_payee(crdt, change["payee_name"])
                crdt.set_transaction_payee(txn_id, payee_id)

            if "notes" in change:
                crdt.set_transaction_notes(txn_id, change["notes"])

        if not crdt.has_pending():
            logger.info("No CRDT messages to send")
            return []

        num_pending = crdt.pending_count()
        received = await crdt.send(
            file_id=budget_id,
            group_id=group_id,
            token=self._session_cookie,
            http_client=client,
            base_url=self.base_url,
        )

        logger.info(
            f"CRDT sync complete: sent {num_pending} messages, "
            f"received {len(received)} from other clients"
        )
        return received

    def _crdt_resolve_payee(self, crdt, payee_name: str) -> str:
        """
        Resolve a payee name to its UUID for CRDT sync.

        Opens the budget SQLite, looks up or creates the payee, and queues
        a CRDT create_payee message if the payee is new.
        """
        if not self._budget_path or not self._budget_path.exists():
            payee_id = str(uuid4())
            crdt.create_payee(payee_id, payee_name)
            return payee_id

        conn = sqlite3.connect(str(self._budget_path))
        conn.row_factory = sqlite3.Row
        try:
            return self._ensure_payee(conn, payee_name, crdt=crdt)
        finally:
            conn.close()

    async def upload_budget(self) -> Dict[str, Any]:
        """
        Upload the modified budget SQLite file back to the server.

        POST /sync/upload-user-file with the SQLite content as binary body.
        Headers: x-actual-file-id, x-actual-format (sync version).

        Returns the server response including the new groupId.
        """
        if not self._budget_path or not self._budget_path.exists():
            raise ActualAPIError(
                "Budget file not found. Call download_budget() first."
            )

        await self.ensure_authenticated()
        budget_id = await self.get_budget_id()

        # Get current file info to determine the sync format version
        file_info = await self.get_file_info()
        group_id = file_info.get("groupId")
        file_name = file_info.get("name", "budget")

        # Read the modified SQLite file
        file_content = self._budget_path.read_bytes()

        logger.info(
            f"Uploading modified budget ({len(file_content)} bytes) "
            f"for file {budget_id}..."
        )

        headers = {
            "x-actual-file-id": budget_id,
            "x-actual-name": file_name,
            "Content-Type": "application/octet-stream",
        }
        if group_id:
            headers["x-actual-group-id"] = group_id

        response = await self._request(
            "POST",
            "/sync/upload-user-file",
            content=file_content,
            headers=headers,
        )

        if response.status_code == 200:
            data = response.json()
            if data.get("status") == "ok":
                logger.info(f"Budget uploaded successfully: {data}")
                return data

        raise ActualAPIError(
            f"Failed to upload budget: HTTP {response.status_code}: {response.text}",
            status_code=response.status_code,
        )


async def get_actual_client(user_id: int) -> ActualClient:
    """Factory function to create an Actual client."""
    return ActualClient(user_id)
