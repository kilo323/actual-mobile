"""
Protobuf codec for Actual Budget's CRDT sync protocol.

Implements encoding (SyncRequest) and decoding (SyncResponse) using the
binary protobuf wire format, matching the sync.proto schema:

    message EncryptedData { bytes iv=1; bytes authTag=2; bytes data=3; }
    message Message { string dataset=1; string row=2; string column=3; string value=4; }
    message MessageEnvelope { string timestamp=1; bool isEncrypted=2; bytes content=3; }
    message SyncRequest { repeated MessageEnvelope messages=1; string fileId=2;
                          string groupId=3; string keyId=5; string since=6; }
    message SyncResponse { repeated MessageEnvelope messages=1; string merkle=2; }

Uses manual protobuf wire-format encoding/decoding to avoid requiring protoc.
The wire format is simple: varint tags + length-delimited fields.
"""

from dataclasses import dataclass, field
from typing import List


# ---------------------------------------------------------------------------
# Wire format helpers
# ---------------------------------------------------------------------------

def _encode_varint(value: int) -> bytes:
    """Encode an integer as a protobuf base-128 varint."""
    if value < 0:
        raise ValueError(f'Cannot encode negative varint: {value}')
    result = bytearray()
    while value > 0x7F:
        result.append((value & 0x7F) | 0x80)
        value >>= 7
    result.append(value & 0x7F)
    return bytes(result)


def _encode_field(field_num: int, wire_type: int, data: bytes) -> bytes:
    """Encode a protobuf field tag + data."""
    tag = (field_num << 3) | wire_type
    return _encode_varint(tag) + data


def _encode_string(field_num: int, value: str) -> bytes:
    """Encode a string field (wire type 2 = length-delimited)."""
    encoded = value.encode('utf-8')
    return _encode_field(field_num, 2, _encode_varint(len(encoded)) + encoded)


def _encode_bytes(field_num: int, value: bytes) -> bytes:
    """Encode a bytes field (wire type 2 = length-delimited)."""
    return _encode_field(field_num, 2, _encode_varint(len(value)) + value)


def _encode_bool(field_num: int, value: bool) -> bytes:
    """Encode a bool field (wire type 0 = varint)."""
    return _encode_field(field_num, 0, _encode_varint(1 if value else 0))


def _encode_message_field(field_num: int, data: bytes) -> bytes:
    """Encode an embedded message field (wire type 2 = length-delimited)."""
    return _encode_field(field_num, 2, _encode_varint(len(data)) + data)


# ---------------------------------------------------------------------------
# Decoding helpers
# ---------------------------------------------------------------------------

def _decode_varint(data: bytes, offset: int) -> tuple:
    """Decode a varint from bytes starting at offset. Returns (value, new_offset)."""
    result = 0
    shift = 0
    while offset < len(data):
        byte = data[offset]
        result |= (byte & 0x7F) << shift
        offset += 1
        if (byte & 0x80) == 0:
            return result, offset
        shift += 7
    raise ValueError('Truncated varint')


def _decode_field(data: bytes, offset: int) -> tuple:
    """Decode a field tag. Returns ((field_num, wire_type), new_offset)."""
    tag, offset = _decode_varint(data, offset)
    field_num = tag >> 3
    wire_type = tag & 0x07
    return (field_num, wire_type), offset


def _skip_field(data: bytes, offset: int, wire_type: int) -> int:
    """Skip an unknown field value. Returns new offset."""
    if wire_type == 0:  # varint
        _, offset = _decode_varint(data, offset)
    elif wire_type == 1:  # 64-bit
        offset += 8
    elif wire_type == 2:  # length-delimited
        length, offset = _decode_varint(data, offset)
        offset += length
    elif wire_type == 5:  # 32-bit
        offset += 4
    else:
        raise ValueError(f'Unknown wire type: {wire_type}')
    return offset


# ---------------------------------------------------------------------------
# Message classes
# ---------------------------------------------------------------------------

@dataclass
class Message:
    """A single CRDT message: one cell change in one row."""
    dataset: str
    row: str
    column: str
    value: str  # Serialized: '0:' (null), 'N:123' (number), 'S:text' (string)

    def encode(self) -> bytes:
        """Serialize this Message to protobuf binary."""
        result = bytearray()
        result.extend(_encode_string(1, self.dataset))
        result.extend(_encode_string(2, self.row))
        result.extend(_encode_string(3, self.column))
        result.extend(_encode_string(4, self.value))
        return bytes(result)


@dataclass
class MessageEnvelope:
    """A message wrapped with timestamp and encryption metadata."""
    timestamp: str  # HLC timestamp string
    content: bytes  # Serialized Message protobuf
    is_encrypted: bool = False

    def encode(self) -> bytes:
        """Serialize this MessageEnvelope to protobuf binary."""
        result = bytearray()
        result.extend(_encode_string(1, self.timestamp))
        result.extend(_encode_field(2, 0, _encode_varint(1 if self.is_encrypted else 0)))
        result.extend(_encode_bytes(3, self.content))
        return bytes(result)


@dataclass
class SyncRequest:
    """A sync request sent to POST /sync."""
    messages: List[MessageEnvelope] = field(default_factory=list)
    file_id: str = ''
    group_id: str = ''
    key_id: str = ''
    since: str = ''

    def encode(self) -> bytes:
        """Serialize this SyncRequest to protobuf binary."""
        result = bytearray()
        for msg in self.messages:
            result.extend(_encode_message_field(1, msg.encode()))
        if self.file_id:
            result.extend(_encode_string(2, self.file_id))
        if self.group_id:
            result.extend(_encode_string(3, self.group_id))
        # Field 4 is reserved
        if self.key_id:
            result.extend(_encode_string(5, self.key_id))
        if self.since:
            result.extend(_encode_string(6, self.since))
        return bytes(result)


@dataclass
class SyncResponse:
    """A sync response received from POST /sync."""
    messages: List[MessageEnvelope] = field(default_factory=list)
    merkle: str = ''

    @staticmethod
    def decode(data: bytes) -> 'SyncResponse':
        """Deserialize a SyncResponse from protobuf binary."""
        messages = []
        merkle = ''
        offset = 0

        while offset < len(data):
            (field_num, wire_type), offset = _decode_field(data, offset)

            if field_num == 1 and wire_type == 2:  # messages (MessageEnvelope)
                length, offset = _decode_varint(data, offset)
                envelope_bytes = data[offset:offset + length]
                offset += length
                messages.append(_decode_envelope(envelope_bytes))

            elif field_num == 2 and wire_type == 2:  # merkle (string)
                length, offset = _decode_varint(data, offset)
                merkle = data[offset:offset + length].decode('utf-8')
                offset += length

            else:
                offset = _skip_field(data, offset, wire_type)

        return SyncResponse(messages=messages, merkle=merkle)


def _decode_envelope(data: bytes) -> MessageEnvelope:
    """Decode a MessageEnvelope from protobuf binary."""
    timestamp = ''
    is_encrypted = False
    content = b''
    offset = 0

    while offset < len(data):
        (field_num, wire_type), offset = _decode_field(data, offset)

        if field_num == 1 and wire_type == 2:  # timestamp (string)
            length, offset = _decode_varint(data, offset)
            timestamp = data[offset:offset + length].decode('utf-8')
            offset += length

        elif field_num == 2 and wire_type == 0:  # isEncrypted (bool/varint)
            value, offset = _decode_varint(data, offset)
            is_encrypted = bool(value)

        elif field_num == 3 and wire_type == 2:  # content (bytes)
            length, offset = _decode_varint(data, offset)
            content = data[offset:offset + length]
            offset += length

        else:
            offset = _skip_field(data, offset, wire_type)

    return MessageEnvelope(
        timestamp=timestamp,
        is_encrypted=is_encrypted,
        content=content,
    )


def decode_message(data: bytes) -> Message:
    """Decode a Message from protobuf binary (the content of an envelope)."""
    dataset = ''
    row = ''
    column = ''
    value = ''
    offset = 0

    while offset < len(data):
        (field_num, wire_type), offset = _decode_field(data, offset)

        if field_num == 1 and wire_type == 2:  # dataset
            length, offset = _decode_varint(data, offset)
            dataset = data[offset:offset + length].decode('utf-8')
            offset += length

        elif field_num == 2 and wire_type == 2:  # row
            length, offset = _decode_varint(data, offset)
            row = data[offset:offset + length].decode('utf-8')
            offset += length

        elif field_num == 3 and wire_type == 2:  # column
            length, offset = _decode_varint(data, offset)
            column = data[offset:offset + length].decode('utf-8')
            offset += length

        elif field_num == 4 and wire_type == 2:  # value
            length, offset = _decode_varint(data, offset)
            value = data[offset:offset + length].decode('utf-8')
            offset += length

        else:
            offset = _skip_field(data, offset, wire_type)

    return Message(dataset=dataset, row=row, column=column, value=value)


# ---------------------------------------------------------------------------
# Value serialization (matches Actual's serializeValue/deserializeValue)
# ---------------------------------------------------------------------------

def serialize_value(value) -> str:
    """
    Serialize a Python value to Actual's CRDT value format.

    - None → '0:'
    - int/float → 'N:<value>'
    - str → 'S:<value>'
    """
    if value is None:
        return '0:'
    elif isinstance(value, (int, float)):
        return f'N:{value}'
    elif isinstance(value, str):
        return f'S:{value}'
    raise TypeError(f'Cannot serialize value type: {type(value)}')


def deserialize_value(value: str):
    """
    Deserialize Actual's CRDT value format to a Python value.

    - '0:' → None
    - 'N:123' → 123 (float for decimals)
    - 'S:text' → 'text'
    """
    if not value:
        return None
    type_key = value[0]
    if type_key == '0':
        return None
    elif type_key == 'N':
        return float(value[2:])
    elif type_key == 'S':
        return value[2:]
    raise ValueError(f'Invalid value format: {value!r}')
