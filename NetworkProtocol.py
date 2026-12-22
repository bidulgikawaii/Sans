"""TCP 스트림에서 길이 헤더로 메시지 경계를 보존합니다."""

import json
import math
import ssl
import struct


_HEADER = struct.Struct("!I")
_MAX_PACKET_SIZE = 16 * 1024 * 1024
ADMIN_VERSION = 2


def dumps(message):
    return json.dumps(message, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite network number")
    return number


def _restore_team_keys(obj):
    # JSON object keys are strings. Existing team lookups use integers.
    for field in ("team_counts", "flagdown_progress", "flagdown_round_wins"):
        if isinstance(obj.get(field), dict):
            obj[field] = {int(k): v for k, v in obj[field].items() if k in ("0", "1")}
    if "round" in obj and "winner_team" in obj and isinstance(obj.get("progress"), dict):
        obj["progress"] = {int(k): v for k, v in obj["progress"].items() if k in ("0", "1")}
    return obj


def loads(payload):
    try:
        result = json.loads(payload, parse_float=_finite, parse_constant=_finite,
                            object_hook=_restore_team_keys)
    except RecursionError:
        raise ValueError("network message too deep") from None
    if not isinstance(result, dict):
        raise ValueError("expected a network object")
    return result


def load_game_response(payload):
    """공통 경기 정보는 한 번만 해석하고 기존 플레이어별 조회 형식을 유지합니다."""
    message = loads(payload)
    if message.get("type") != "match_snapshot":
        return message
    players = message.get("players")
    shared = message.get("shared")
    if not isinstance(players, dict) or not isinstance(shared, dict):
        raise ValueError("invalid match snapshot")
    for player in players.values():
        if not isinstance(player, dict):
            raise ValueError("invalid player snapshot")
        player.update(shared)
    return players


class FramedSocket:
    """기존 send/recv 호출을 길이 프리픽스가 있는 메시지로 감쌉니다."""

    def __init__(self, connection):
        self.connection = connection
        self.secure = isinstance(connection, ssl.SSLSocket)

    def sendall(self, data):
        payload = bytes(data)
        if len(payload) > _MAX_PACKET_SIZE:
            raise ValueError("packet exceeds the maximum size")
        self.connection.sendall(_HEADER.pack(len(payload)) + payload)

    def send(self, data):
        self.sendall(data)
        return len(data)

    def recv(self, _size):
        header = self._receive_exactly(_HEADER.size, allow_clean_eof=True)
        if not header:
            return b""
        (payload_size,) = _HEADER.unpack(header)
        if payload_size > _MAX_PACKET_SIZE:
            raise ValueError("packet exceeds the maximum size")
        return self._receive_exactly(payload_size)

    def _receive_exactly(self, size, allow_clean_eof=False):
        if not size:
            return b""
        first = self.connection.recv(size)
        if len(first) == size:
            return first
        if not first:
            if allow_clean_eof:
                return b""
            raise ConnectionError("connection closed before packet was complete")
        chunks = bytearray(first)
        while len(chunks) < size:
            chunk = self.connection.recv(size - len(chunks))
            if not chunk:
                raise ConnectionError("connection closed before packet was complete")
            chunks.extend(chunk)
        return bytes(chunks)

    def close(self):
        self.connection.close()
