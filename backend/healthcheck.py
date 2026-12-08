import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

secret = Path(os.environ["FF_SECRET_FILE"]).read_text().strip()
host = os.environ["FF_HOST"]
if ":" in host:
    host = "[" + host + "]"
request = Request(
    "http://" + host + ":" + os.environ.get("FF_PORT", "8766") + "/api/v1/health",
    headers={"Authorization": "Bearer " + secret},
)
with urlopen(request, timeout=3) as response:
    if json.load(response).get("status") != "ok":
        raise SystemExit(1)
