#!/usr/bin/env python3
"""Small shareable report, without the service key, home or birthday details."""

import json
from pathlib import Path
import urllib.request

root = Path(__file__).resolve().parents[1]
env = dict(line.split("=", 1) for line in (root / "deploy/.env").read_text().splitlines() if "=" in line)
secret = (root / "secrets/service_secret").read_text().strip()
url = f"http://{env['FF_BIND_IP']}:{int(env['FF_PORT'])}/api/v1"


def get(path):
    request = urllib.request.Request(url + path, headers={"Authorization": "Bearer " + secret})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read(2_000_001))


try:
    health, status, week = get("/health"), get("/status"), get("/current-week")
    print("FAMILIENFREIZEIT BEDIENPAKET", health["version"])
    print("Backend erreichbar; Vorschläge:", len(week["items"]), "von", week.get("candidate_count", 0), "Kandidaten")
    print("Startpunkt:", "lokale HA-Heimzone" if status["home"] == "configured" else "öffentliche Bleckede-Näherung")
    print("KI:", status["ai"])
    print(
        "Jobs:",
        json.dumps(
            [
                {"kind": j["kind"], "state": j["state"], "step": j["step"], "error": j["error"]}
                for j in status["jobs"][:3]
            ],
            ensure_ascii=False,
        ),
    )
    print("Hinweis:", week.get("diagnostics", {}).get("message", ""))
    print("Keine Heimkoordinaten, Geburtsdaten oder Secrets in diesem Bericht.")
except Exception as exc:
    print(
        "Prüfung fehlgeschlagen:",
        type(exc).__name__,
        "· keinen Erfolg behauptet; eigene Containerprotokolle vor Ort prüfen",
    )
    raise SystemExit(2)
