"""게임 클라이언트의 서버 연결과 오프라인 대체 상태를 관리합니다."""

import os
import ssl
import NetworkProtocol as protocol
import random
import socket
import uuid
from dataclasses import dataclass, field

from Config import (
    GAME_MODE_NORMAL,
    LOCAL_TLS_DIR,
    MAX_PLAYERS,
    NETWORK_BUFFER_SIZE,
    ONLINE_PROFILE,
    SERVER_IP,
    SERVER_IP_FALLBACK,
    SERVER_PORT,
    SERVER_SEED,
)
from NetworkProtocol import FramedSocket


class OfflineClient:
    """서버 연결 없이도 로컬 연습 모드를 시작할 수 있게 합니다."""

    def __init__(self):
        self.initialized = False
        self.player_id = str(uuid.uuid4())

    def send(self, _data):
        del _data
        return None

    def sendall(self, _data):
        del _data
        return None

    def recv(self, _size):
        if _size <= 0:
            return b""
        if not self.initialized:
            self.initialized = True
            return protocol.dumps({"init_id": self.player_id, "seed": SERVER_SEED})
        return protocol.dumps({})

    def close(self):
        return None


@dataclass
class NetworkState:
    """연결 객체와 서버에서 받은 플레이어·로비 정보를 보관합니다."""

    client: object
    init_data: dict = field(default_factory=dict)
    player_id: str = ""
    lobby_status: dict = field(default_factory=lambda: {
        "count": 0,
        "max_players": MAX_PLAYERS,
        "mode": GAME_MODE_NORMAL,
        "started": False,
        "confirmed": False,
    })
    last_lobby_request_at: int = 0


def _connection_settings():
    profile = ONLINE_PROFILE or {}
    host = os.getenv("SANS_HOST") or profile.get("host")
    port = int(os.getenv("SANS_PORT", profile.get("port", SERVER_PORT)))
    cafile = os.getenv("SANS_TLS_CA")
    context = None
    if cafile:
        context = ssl.create_default_context(cafile=cafile)
    elif profile:
        context = ssl.create_default_context(cadata=profile.get("ca_pem"))
    elif os.getenv("SANS_TLS") == "1":
        context = ssl.create_default_context()
    elif LOCAL_TLS_DIR is not None:
        if host and host not in ("127.0.0.1", "localhost"):
            context = ssl.create_default_context()
        else:
            context = ssl.create_default_context(cafile=LOCAL_TLS_DIR / "localhost.pem")
    # An explicitly chosen endpoint or TLS verification failure must never
    # silently connect the player to another server on their own computer.
    hosts = (host or SERVER_IP,) if host or context else dict.fromkeys((SERVER_IP, SERVER_IP_FALLBACK))
    return hosts, port, context


def connect_to_server(allow_offline=True):
    """설정된 주소 순서대로 연결하고, 실패하면 오프라인 클라이언트를 반환합니다."""
    last_error = None
    try:
        hosts, port, context = _connection_settings()
    except (OSError, ValueError) as exc:
        if not allow_offline:
            raise
        print(f"게임 서버 TLS/포트 설정을 확인하세요: {exc}")
        return OfflineClient()
    for host in hosts:
        client_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client_socket.settimeout(2.0)
        try:
            client_socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            client_socket.connect((host, port))
            if context:
                client_socket = context.wrap_socket(client_socket, server_hostname=host)
            client_socket.settimeout(10.0)
            return FramedSocket(client_socket)
        except (OSError, socket.timeout) as exc:
            last_error = exc
            client_socket.close()
    if not allow_offline:
        raise last_error or ConnectionError("서버에 연결할 수 없습니다.")
    print(f"서버 연결 실패, 로컬 모드로 실행합니다: {last_error}")
    return OfflineClient()


network = NetworkState(connect_to_server())
try:
    network.init_data = protocol.loads(network.client.recv(1024))
    if not network.init_data.get("init_id"):
        raise ValueError
except (OSError, ValueError):
    network.client.close()
    print("서버 연결 또는 버전을 확인하세요. 로컬 모드로 실행합니다.")
    network.client = OfflineClient()
    network.init_data = protocol.loads(network.client.recv(1024))
network.player_id = network.init_data["init_id"]
print(f"내 아이디: {network.player_id} 입니다.")


def generate_random_player_name():
    """여러 단어 목록을 조합해 입력 화면에 넣을 기본 닉네임을 만듭니다."""
    moods = ("용감한", "느긋한", "반짝이는", "고요한", "날렵한", "엉뚱한", "든든한", "신비한")
    creatures = ("여우", "고래", "토끼", "늑대", "수달", "매", "고양이", "거북이")
    titles = ("별", "번개", "구름", "달빛", "숲", "파도", "불꽃", "바람")
    return f"{random.choice(moods)}{random.choice(titles)}{random.choice(creatures)}{random.randint(10, 99)}"


def default_player_name(player_id=None):
    """닉네임을 입력하지 않았을 때 사용할 기본 이름입니다."""
    selected_player_id = network.player_id if player_id is None else player_id
    return f"유저_{selected_player_id}"


def reconnect_to_server():
    """서버가 재시작되어도 새 연결과 플레이어 ID를 다시 확보합니다."""
    try:
        network.client.close()
    except OSError:
        pass

    client = None
    try:
        client = connect_to_server(allow_offline=False)
        init_data = protocol.loads(client.recv(NETWORK_BUFFER_SIZE))
        if not isinstance(init_data, dict) or not init_data.get("init_id"):
            raise ValueError("서버 초기 응답에 플레이어 ID가 없습니다.")
        network.client = client
        network.init_data = init_data
        network.player_id = init_data["init_id"]
        network.lobby_status = {
            "count": 0,
            "max_players": MAX_PLAYERS,
            "mode": GAME_MODE_NORMAL,
            "started": False,
            "confirmed": False,
        }
        network.last_lobby_request_at = 0
        return True
    except (OSError, EOFError, KeyError, TypeError, ValueError) as error:
        if client is not None:
            client.close()
        print(f"[서버 재연결 실패] {type(error).__name__}: {error}")
        return False
