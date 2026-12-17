"""Server-only credential provisioning and connection authentication."""

import getpass
import hashlib
import hmac
import json
import os
import secrets
import ssl
import threading
import time
import warnings
from collections import deque
from pathlib import Path

SECRET_FILE = Path("admin.private.json")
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


def load_security(local_tls_dir=None):
    encoded = os.environ.get("SANS_ADMIN_HASH")
    if encoded is None and SECRET_FILE.exists():
        encoded = json.loads(SECRET_FILE.read_text(encoding="utf-8")).get("scrypt")
    cert, key = os.getenv("SANS_TLS_CERT"), os.getenv("SANS_TLS_KEY")
    if local_tls_dir is not None and not (cert or key):
        cert = local_tls_dir / "localhost.pem"
        key = local_tls_dir / "localhost.key"
    context = None
    if cert or key or encoded:
        if not (cert and key):
            raise ValueError("SANS_TLS_CERT와 SANS_TLS_KEY를 모두 설정하세요. 로컬 실행 방법은 README.md를 확인하세요.")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
    return context, AdminAuth(encoded)


class AdminAuth:
    def __init__(self, encoded=None):
        self.enabled = bool(encoded)
        if self.enabled:
            try:
                scheme, salt, digest = encoded.split("$")
                self.salt, self.digest = bytes.fromhex(salt), bytes.fromhex(digest)
                if scheme != "scrypt-v1" or len(self.salt) != 16 or len(self.digest) != 32:
                    raise ValueError
            except (ValueError, AttributeError):
                raise ValueError("잘못된 관리자 해시 설정입니다.") from None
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
            if hmac.compare_digest(derive(code, self.salt), self.digest):
                return "authenticated"
            return "failed"
        finally:
            HASH_WORKERS.release()


if __name__ == "__main__":
    warnings.simplefilter("error", getpass.GetPassWarning)
    first = getpass.getpass("새 관리자 코드: ")
    if first != getpass.getpass("다시 입력: "):
        raise SystemExit("입력값이 다릅니다.")
    value = encode_code(first)
    with SECRET_FILE.open("x", encoding="utf-8") as output:
        json.dump({"scrypt": value}, output)
    print("admin.private.json 저장 완료")
