"""Game connection settings shared by source and packaged executables."""

import json
import os
import ssl
import sys
from pathlib import Path


APP_DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
ONLINE_FILE = APP_DIR / "network.online.json"
# Keep generated keys outside the checkout, cloud-synced project and build output.
SERVER_TLS_DIR = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".local" / "share") / "Sans" / "ServerTLS"


def read_online_profile(path=ONLINE_FILE):
    """Only public connection data may be distributed with a client."""
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.keys() - {"host", "port", "ca_pem"}:
        raise ValueError("network.online.json에는 host, port, ca_pem만 허용됩니다.")
    host, port = data.get("host"), data.get("port")
    if not isinstance(host, str) or not host.strip() or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("network.online.json의 host와 port를 확인하세요.")
    if "ca_pem" in data:
        # Re-encode a single public certificate, never forward a combined cert/key file.
        pem = data["ca_pem"]
        if not isinstance(pem, str) or pem.count("-----BEGIN ") != 1:
            raise ValueError("ca_pem에는 공개 인증서 한 개만 넣으세요.")
        data["ca_pem"] = ssl.DER_cert_to_PEM_cert(ssl.PEM_cert_to_DER_cert(pem))
        ssl.create_default_context(cadata=data["ca_pem"])
    return data
