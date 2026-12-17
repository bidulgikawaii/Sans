"""Server-only credential provisioning and connection authentication."""

import argparse
import getpass
import hashlib
import hmac
import json
import os
import secrets
import ssl
import tempfile
import threading
import time
import warnings
from collections import deque
from NetworkConfig import APP_DIR, SERVER_TLS_DIR

SECRET_FILE = APP_DIR / "admin.private.json"
ATTEMPT_WINDOW = 60
MAX_ATTEMPTS = 5
HASH_WORKERS = threading.BoundedSemaphore(2)


def derive(code, salt):
    return hashlib.scrypt(
        code.encode("utf-8"), salt=salt, n=2**17, r=8, p=1,
        dklen=32, maxmem=192 * 1024 * 1024,
    )


def encode_code(code):
    if not code.strip() or len(code) > 128:
        raise ValueError("인증 코드는 공백만 입력할 수 없으며 최대 128자입니다.")
    salt = secrets.token_bytes(16)
    return f"scrypt-v1${salt.hex()}${derive(code, salt).hex()}"


def load_security(local_tls_dir=None, *, online=False):
    # An environment-based deployment must not inherit another server's file secrets.
    if "SANS_ADMIN_HASH" in os.environ:
        encoded = os.environ["SANS_ADMIN_HASH"]
        super_encoded = os.getenv("SANS_SUPER_ADMIN_HASH")
    else:
        config = json.loads(SECRET_FILE.read_text(encoding="utf-8-sig")) if SECRET_FILE.exists() else {}
        encoded = config.get("scrypt")
        super_encoded = os.getenv("SANS_SUPER_ADMIN_HASH", config.get("super_scrypt"))
    auth = AdminAuth(encoded, super_encoded)
    cert, key = os.getenv("SANS_TLS_CERT"), os.getenv("SANS_TLS_KEY")
    if online and not (cert or key):
        cert = SERVER_TLS_DIR / "server.pem"
        key = SERVER_TLS_DIR / "server.key"
    elif local_tls_dir is not None and not (cert or key):
        cert = local_tls_dir / "localhost.pem"
        key = local_tls_dir / "localhost.key"
    context = None
    if cert or key or auth.enabled:
        if not (cert and key):
            raise ValueError("SANS_TLS_CERT와 SANS_TLS_KEY를 모두 설정하세요. 로컬 실행 방법은 README.md를 확인하세요.")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
    return context, auth


def parse_hash(encoded):
    if not encoded:
        return None
    try:
        scheme, salt, digest = encoded.split("$")
        salt, digest = bytes.fromhex(salt), bytes.fromhex(digest)
        if scheme == "scrypt-v1" and len(salt) == 16 and len(digest) == 32:
            return salt, digest
    except (ValueError, AttributeError):
        pass
    raise ValueError("잘못된 관리자 해시 설정입니다.")


def matches(code, credential):
    return credential is not None and hmac.compare_digest(derive(code, credential[0]), credential[1])


class AdminAuth:
    def __init__(self, encoded=None, super_encoded=None):
        self.normal = parse_hash(encoded)
        self.superuser = parse_hash(super_encoded)
        if self.normal and self.normal == self.superuser:
            raise ValueError("관리자와 최상위 관리자 코드는 달라야 합니다.")
        self.enabled = bool(self.normal or self.superuser)
        self.attempts = {}
        self.lock = threading.Lock()
        self.next_sweep = 0

    def verify(self, ip, code, secure):
        if not self.enabled or not secure:
            return "disabled"
        with self.lock:
            now = time.monotonic()
            cutoff = now - ATTEMPT_WINDOW
            if now >= self.next_sweep:
                self.attempts = {
                    addr: entries for addr, entries in self.attempts.items()
                    if entries and entries[-1] > cutoff
                }
                self.next_sweep = now + ATTEMPT_WINDOW
            attempts = self.attempts.setdefault(ip, deque())
            while attempts and attempts[0] <= cutoff:
                attempts.popleft()
            if len(attempts) >= MAX_ATTEMPTS:
                return "limited"
            # Reserve before hashing so parallel sockets share the same limit.
            attempts.append(now)
        if not isinstance(code, str) or not 1 <= len(code) <= 128:
            return "failed"
        if not HASH_WORKERS.acquire(blocking=False):
            return "busy"
        try:
            normal = matches(code, self.normal)
            elevated = matches(code, self.superuser)
            # Even independent salts may encode the same code. Fail closed.
            if normal and elevated:
                return "conflict"
            if elevated:
                return "super_authenticated"
            if normal:
                return "authenticated"
            return "failed"
        except UnicodeEncodeError:
            return "failed"
        finally:
            HASH_WORKERS.release()


def set_super_code(code):
    if not SECRET_FILE.is_file():
        raise ValueError("먼저 python AdminAuth.py로 일반 관리자 코드를 설정하세요.")
    config = json.loads(SECRET_FILE.read_text(encoding="utf-8-sig"))
    normal = parse_hash(config.get("scrypt"))
    if not normal or matches(code, normal):
        raise ValueError("유효한 일반 관리자 해시와 서로 다른 코드가 필요합니다.")
    config["super_scrypt"] = encode_code(code)
    with tempfile.NamedTemporaryFile(mode="w", dir=SECRET_FILE.parent, prefix="admin.private.",
                                     suffix=".tmp", delete=False, encoding="utf-8") as output:
        json.dump(config, output)
    os.replace(output.name, SECRET_FILE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--super", action="store_true", help="최상위 코드만 추가 또는 교체")
    args = parser.parse_args()
    warnings.simplefilter("error", getpass.GetPassWarning)
    first = getpass.getpass("새 최상위 관리자 코드: " if args.super else "새 관리자 코드: ")
    if first != getpass.getpass("다시 입력: "):
        raise SystemExit("입력값이 다릅니다.")
    if args.super:
        set_super_code(first)
    else:
        value = encode_code(first)
        with SECRET_FILE.open("x", encoding="utf-8") as output:
            json.dump({"scrypt": value}, output)
    print(f"{SECRET_FILE} 저장 완료")
