"""
CRDT sync client for Actual Budget.

Sends individual cell-level change messages to the Actual server via the
binary sync protocol (POST /sync). Each message modifies exactly one column
in one row, tagged with an HLC timestamp for conflict resolution.

This is the CORRECT way to write data back to Actual:
  - Multiple clients can edit concurrently without data loss
  - Last-writer-wins by HLC timestamp resolves conflicts
  - No full-file replacement needed

The server stores messages in messages_binary and relays them to other
clients on their next sync. The SQLite file is a derived view that gets
updated when clients apply CRDT messages locally.
"""

import logging
from typing import List, Dict, Any, Optional

from app.sync.timestamp import HLCClock, since_hours
from app.sync.protobuf_codec import (
    Message, MessageEnvelope, SyncRequest, SyncResponse,
    serialize_value, decode_message,
)

logger = logging.getLogger(__name__)


class CRDTSync:
    """
    Creates and sends CRDT change messages to the Actual server.

    Usage:
        crdt = CRDTSync()
        crdt.set_category(transaction_id, category_id)
        crdt.set_payee(transaction_id, payee_id)
        await crdt.send(file_id, group_id, token, http_client, base_url)
    """

    def __init__(self, node_id: str = None):
        self.clock = HLCClock(node_id)
        self.pending_messages: List[Message] = []

    def set_cell(self, dataset: str, row: str, column: str, value) -> None:
        """
        Queue a CRDT message to set a single cell value.

        Args:
            dataset: Table name (e.g., 'transactions', 'payees')
            row: Row ID (UUID string)
            column: Column name (e.g., 'category', 'description', 'name')
            value: The value to set (None, number, or string)
        """
        msg = Message(
            dataset=dataset,
            row=row,
            column=column,
            value=serialize_value(value),
        )
        self.pending_messages.append(msg)
        logger.debug(f'CRDT queued: {dataset}.{column} = {value!r} for row {row[:8]}...')

    def set_transaction_category(self, txn_id: str, category_id: Optional[str]) -> None:
        """Set the category on a transaction."""
        self.set_cell('transactions', txn_id, 'category', category_id)

    def set_transaction_payee(self, txn_id: str, payee_id: str) -> None:
        """
        Set the payee on a transaction.

        In Actual's schema, transactions.description is a payee UUID (FK to payees table),
        NOT the payee name. Use create_payee() first to get a payee_id.
        """
        self.set_cell('transactions', txn_id, 'description', payee_id)

    def set_transaction_notes(self, txn_id: str, notes: Optional[str]) -> None:
        """Set notes on a transaction."""
        self.set_cell('transactions', txn_id, 'notes', notes)

    def create_payee(self, payee_id: str, payee_name: str) -> None:
        """Create a new payee row via CRDT message."""
        self.set_cell('payees', payee_id, 'name', payee_name)

    def has_pending(self) -> bool:
        """Check if there are pending messages to send."""
        return len(self.pending_messages) > 0

    def pending_count(self) -> int:
        """Return the number of pending messages."""
        return len(self.pending_messages)

    async def send(
        self,
        file_id: str,
        group_id: str,
        token: str,
        http_client,  # httpx.AsyncClient
        base_url: str,
        since_hours_ago: int = 24,
    ) -> List[Dict[str, Any]]:
        """
        Send all pending CRDT messages to the Actual server.

        Encodes messages as a SyncRequest protobuf, sends to POST /sync,
        and returns any new messages from other clients.

        Args:
            file_id: The budget file UUID
            group_id: The sync group ID for this file
            token: The x-actual-token auth token
            http_client: An httpx.AsyncClient instance
            base_url: The Actual server base URL
            since_hours_ago: How far back to request messages from (default 24h)

        Returns:
            List of decoded messages from other clients (dicts with dataset, row, column, value)

        Raises:
            Exception if the server returns an error
        """
        if not self.pending_messages:
            return []

        # Generate HLC timestamps and wrap messages in envelopes
        envelopes = []
        for msg in self.pending_messages:
            ts = self.clock.send()
            content = msg.encode()
            envelope = MessageEnvelope(
                timestamp=ts.to_string(),
                content=content,
                is_encrypted=False,
            )
            envelopes.append(envelope)

        # Build the SyncRequest
        since_ts = since_hours(since_hours_ago)
        request = SyncRequest(
            messages=envelopes,
            file_id=file_id,
            group_id=group_id,
            key_id='',  # No encryption
            since=since_ts,
        )

        request_bytes = request.encode()

        logger.info(
            f'Sending {len(envelopes)} CRDT messages to Actual server '
            f'(file={file_id[:8]}..., since={since_ts[:20]}...)'
        )

        # Send to POST /sync
        url = f'{base_url}/sync'
        response = await http_client.post(
            url,
            content=request_bytes,
            headers={
                'Content-Type': 'application/actual-sync',
                'x-actual-token': token,
            },
            timeout=30.0,
        )

        if response.status_code != 200:
            raise Exception(
                f'CRDT sync failed: HTTP {response.status_code}: {response.text}'
            )

        # Decode the response
        sync_response = SyncResponse.decode(response.content)

        logger.info(
            f'CRDT sync complete: sent {len(envelopes)} messages, '
            f'received {len(sync_response.messages)} from other clients'
        )

        # Clear pending messages after successful send
        self.pending_messages.clear()

        # Decode and return messages from other clients
        received = []
        for envelope in sync_response.messages:
            try:
                msg = decode_message(envelope.content)
                received.append({
                    'dataset': msg.dataset,
                    'row': msg.row,
                    'column': msg.column,
                    'value': msg.value,
                    'timestamp': envelope.timestamp,
                })
            except Exception as e:
                logger.warning(f'Failed to decode received CRDT message: {e}')

        return received
