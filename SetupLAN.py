"""Provision a private server key and a distributable TLS game profile."""

import argparse
import ipaddress
import json
import shutil
import subprocess
from pathlib import Path

from NetworkConfig import ONLINE_FILE, SERVER_TLS_DIR


def setup_lan(host, port):
    address = ipaddress.IPv4Address(host)
    if address.is_unspecified or address.is_multicast or not 1 <= port <= 65535:
        raise ValueError("게임 서버의 IPv4 주소와 포트를 확인하세요.")
    openssl = shutil.which("openssl") or Path("C:/Program Files/Git/usr/bin/openssl.exe")
    if not Path(openssl).is_file():
        raise FileNotFoundError("OpenSSL 또는 Git for Windows를 설치하세요.")
    if ONLINE_FILE.exists() or SERVER_TLS_DIR.exists():
        raise FileExistsError(f"기존 {ONLINE_FILE} 및 {SERVER_TLS_DIR}을 안전하게 백업하고 옮기세요.")

    SERVER_TLS_DIR.mkdir(mode=0o700, parents=True)
    cert = SERVER_TLS_DIR / "server.pem"
    subprocess.run([
        str(openssl), "req", "-x509", "-newkey", "rsa:3072", "-nodes", "-days", "365",
        "-subj", "/CN=TheBattles", "-addext", f"subjectAltName=IP:{address}",
        "-addext", "basicConstraints=critical,CA:FALSE", "-addext", "extendedKeyUsage=serverAuth",
        "-keyout", str(SERVER_TLS_DIR / "server.key"), "-out", str(cert),
    ], check=True, stderr=subprocess.PIPE)
    with ONLINE_FILE.open("x", encoding="utf-8") as output:
        json.dump({"host": str(address), "port": port, "ca_pem": cert.read_text(encoding="ascii")},
                  output, indent=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="게임 서버용 LAN 인증서 및 공개 접속 설정 생성")
    parser.add_argument("host", help="클라이언트에서 접속할 서버의 LAN IPv4 주소")
    parser.add_argument("--port", type=int, default=5555)
    args = parser.parse_args()
    setup_lan(args.host, args.port)
    print("클라이언트에는 network.online.json만 신뢰할 수 있는 경로로 전달하세요.")
    print(f"{SERVER_TLS_DIR} 폴더와 admin.private.json은 서버 전용입니다.")
