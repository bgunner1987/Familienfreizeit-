"""Single LAN listener; installation provides secret and concrete bind address."""

import ipaddress
import os
from pathlib import Path

from aiohttp import web
from .api import create_app


def main():
    address = os.environ.get("FF_HOST", "127.0.0.1")
    ip = ipaddress.ip_address(address)
    networks = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"] if ip.version == 4 else ["fc00::/7"]
    if not ip.is_loopback and not any(ip in ipaddress.ip_network(n) for n in networks):
        raise ValueError("Nur konkrete lokale LAN-Adresse zulässig")
    port = int(os.environ.get("FF_PORT", "8766"))
    if not 1024 <= port <= 65535:
        raise ValueError("Ungültiger Port")
    secret_file = Path(os.environ["FF_SECRET_FILE"])
    if secret_file.is_symlink() or secret_file.stat().st_size > 1000:
        raise ValueError("Unsichere Secretdatei")
    secret = secret_file.read_text().strip()
    app = create_app(
        Path(os.environ.get("FF_DATA_DIR", "/data")),
        secret,
        routing_dir=Path(os.environ.get("FF_ROUTING_DIR", "/routing")),
        scheduler=os.environ.get("FF_SCHEDULER", "1") == "1",
    )
    web.run_app(app, host=address, port=port, access_log=None, print=None)


if __name__ == "__main__":
    main()
