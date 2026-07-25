"""
Hybrid Logical Clock (HLC) timestamp implementation for Actual Budget sync.

Implements the HLC algorithm from:
    http://www.cse.buffalo.edu/tech-reports/2014-04.pdf

Timestamps are serialized as 46-character collatable strings:
    2015-04-24T22:23:42.123Z-1000-0123456789ABCDEF
    <ISO date>               -<hex counter>-<16-char node ID>
"""

import time
import random
import calendar
from dataclasses import dataclass, field

# Maximum counter value (4 hex digits)
MAX_COUNTER = 0xFFFF

# Maximum clock drift allowed (5 minutes in milliseconds)
MAX_DRIFT = 5 * 60 * 1000


def _make_node_id() -> str:
    """Generate a random 16-character hex node identifier."""
    return ''.join(random.choices('0123456789ABCDEF', k=16))


@dataclass
class HLCTimestamp:
    """
    A Hybrid Logical Clock timestamp.

    Combines wall-clock time, a logical counter, and a node identifier
    to produce globally-unique, monotonic timestamps.
    """
    millis: int
    counter: int
    node: str

    def to_string(self) -> str:
        """Serialize to the 46-character HLC string format."""
        # Convert millis to ISO date
        date_str = time.strftime(
            '%Y-%m-%dT%H:%M:%S', time.gmtime(self.millis / 1000)
        )
        ms = self.millis % 1000
        counter_hex = f'{self.counter:04X}'
        node_padded = f'{self.node:>016s}'
        return f'{date_str}.{ms:03d}Z-{counter_hex}-{node_padded}'

    def __str__(self) -> str:
        return self.to_string()


class HLCClock:
    """
    Maintains an HLC clock state for generating unique, monotonic timestamps.

    Thread-safe for single-threaded async usage (no concurrent calls).
    """

    def __init__(self, node_id: str = None):
        self.node = node_id or _make_node_id()
        self.millis = 0
        self.counter = 0

    def send(self) -> HLCTimestamp:
        """
        Generate a new timestamp for sending a message.

        Ensures monotonicity even if wall clock regresses.
        """
        phys = int(time.time() * 1000)

        l_old = self.millis
        c_old = self.counter

        # Ensure logical time never goes backward
        l_new = max(l_old, phys)
        c_new = c_old + 1 if l_old == l_new else 0

        # Check for counter overflow
        if c_new > MAX_COUNTER:
            raise OverflowError('HLC counter overflow')

        self.millis = l_new
        self.counter = c_new

        return HLCTimestamp(
            millis=self.millis,
            counter=self.counter,
            node=self.node,
        )

    @staticmethod
    def parse(timestamp_str: str) -> HLCTimestamp:
        """
        Parse an HLC timestamp string into an HLCTimestamp object.

        Format: 2015-04-24T22:23:42.123Z-1000-0123456789ABCDEF
        """
        parts = timestamp_str.split('-')
        if len(parts) != 5:
            raise ValueError(f'Invalid HLC timestamp format: {timestamp_str}')

        # Reconstruct ISO date (first 3 parts: YYYY, MM, DDTHH:MM:SS.sssZ)
        iso_parts = parts[:3]
        iso_str = '-'.join(iso_parts)

        # Parse ISO date to milliseconds
        # Format: 2015-04-24T22:23:42.123Z
        try:
            # Remove the Z and parse
            clean = iso_str.rstrip('Z')
            # Split into date and time
            date_part, time_part = clean.split('T')
            year, month, day = date_part.split('-')
            # Time part: HH:MM:SS.mmm
            time_clean, ms_str = time_part.split('.')
            hour, minute, second = time_clean.split(':')

            epoch_secs = calendar.timegm((
                int(year), int(month), int(day),
                int(hour), int(minute), int(second)
            ))
            millis = epoch_secs * 1000 + int(ms_str)
        except (ValueError, IndexError) as e:
            raise ValueError(f'Cannot parse HLC date part: {iso_str}') from e

        counter = int(parts[3], 16)
        node = parts[4]

        return HLCTimestamp(millis=millis, counter=counter, node=node)


def since_hours(hours: int = 24) -> str:
    """
    Generate an HLC timestamp string representing `hours` ago.

    Used as the 'since' parameter in SyncRequest to receive recent messages.
    """
    past_millis = int(time.time() * 1000) - (hours * 3600 * 1000)
    ts = HLCTimestamp(millis=past_millis, counter=0, node='0000000000000000')
    return ts.to_string()
