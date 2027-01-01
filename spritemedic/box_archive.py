"""Archive incident reports to Box through the Fly Sprites connector.

Inside a Sprite, the connector gateway injects the real Box OAuth token;
the app only sends a placeholder bearer header and never sees credentials.
Set SPRITEMEDIC_BOX_GATEWAY to the gateway base URL from the connector
detail page, e.g. https://api.sprites.dev/v1/gateway/box/<connector-id>.
Outside a Sprite (no gateway configured) archiving is skipped honestly.
"""
from __future__ import annotations

import json
import os
import urllib.request
import uuid


def archive_report(markdown: str, name: str = "spritemedic-incident-report.md",
                   gateway: str | None = None) -> dict | None:
    gateway = gateway or os.environ.get("SPRITEMEDIC_BOX_GATEWAY", "")
    if not gateway:
        return None
    boundary = uuid.uuid4().hex
    attributes = json.dumps({"name": name, "parent": {"id": "0"}})
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; "
        f'name="attributes"\r\n\r\n{attributes}\r\n'
        f"--{boundary}\r\nContent-Disposition: form-data; "
        f'name="file"; filename="{name}"\r\n'
        f"Content-Type: text/markdown\r\n\r\n{markdown}\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    req = urllib.request.Request(
        gateway.rstrip("/") + "/upload/files/content", data=body,
        method="POST",
        headers={"Authorization": "Bearer placeholder",
                 "Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())
