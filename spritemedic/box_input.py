"""Read input from Box through the Fly Sprites connector.

The Box partner flow is two-way: an agent reads the owner's files from Box,
does the work, and uploads recommendations back. SpriteMedic already
archives incident bundles to Box (box_archive.py); this module is the
read side — list/search a Box folder, download a case (app + tests) from
it, repair it, and archive the result back.

Inside a Sprite the connector gateway injects the real Box OAuth token;
the app only sends a placeholder bearer header and never sees credentials.
Set SPRITEMEDIC_BOX_GATEWAY to the gateway base URL from the connector
detail page. Outside a Sprite (no gateway) every call reports
not-configured honestly instead of pretending.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

MAX_FILES = 50
MAX_FILE_BYTES = 512_000
CASE_SUFFIXES = {".py", ".js", ".md", ".txt", ".json"}


class BoxNotConfigured(RuntimeError):
    pass


def _gateway(gateway: str | None = None) -> str:
    gw = gateway or os.environ.get("SPRITEMEDIC_BOX_GATEWAY", "")
    if not gw:
        raise BoxNotConfigured(
            "no SPRITEMEDIC_BOX_GATEWAY; inside a Sprite the Box "
            "connector gateway injects the token")
    return gw.rstrip("/")


def _get(path: str, gateway: str | None = None, opener=None) -> bytes:
    req = urllib.request.Request(
        _gateway(gateway) + path, method="GET",
        headers={"Authorization": "Bearer placeholder"})
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=30) as resp:
        return resp.read()


def list_folder(folder_id: str = "0", gateway: str | None = None,
                opener=None) -> list[dict]:
    """List a Box folder's items (id, name, type, size, modified_at)."""
    q = urllib.parse.urlencode(
        {"fields": "id,name,type,size,modified_at", "limit": 1000})
    data = json.loads(_get(f"/folders/{folder_id}/items?{q}",
                           gateway, opener).decode())
    return data.get("entries", [])


def search_files(query: str, gateway: str | None = None,
                 opener=None) -> list[dict]:
    """Search Box content by name/text; returns matching entries."""
    q = urllib.parse.urlencode({"query": query, "type": "file",
                                "fields": "id,name,type,size,modified_at"})
    data = json.loads(_get(f"/search?{q}", gateway, opener).decode())
    return data.get("entries", [])


def download_file(file_id: str, gateway: str | None = None,
                  opener=None) -> bytes:
    """Download one Box file's content, size-capped."""
    data = _get(f"/files/{file_id}/content", gateway, opener)
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"Box file {file_id} exceeds "
                         f"{MAX_FILE_BYTES} bytes; refusing")
    return data


def fetch_case(folder_id: str, dest: Path, gateway: str | None = None,
               opener=None) -> list[str]:
    """Download a repair case (app + tests) from a Box folder into dest.

    Only flat case files (.py/.js/.md/.txt/.json) are taken; names are
    basename-sanitized so a hostile Box filename cannot escape dest.
    Returns the fetched filenames. Raises BoxNotConfigured without a
    gateway, ValueError when the folder holds no usable case files.
    """
    entries = list_folder(folder_id, gateway, opener)
    files = [e for e in entries if e.get("type") == "file"
             and Path(e.get("name", "")).suffix in CASE_SUFFIXES]
    if not files:
        raise ValueError(f"Box folder {folder_id} holds no case files "
                         f"({', '.join(sorted(CASE_SUFFIXES))})")
    if len(files) > MAX_FILES:
        raise ValueError(f"Box folder {folder_id} has {len(files)} case "
                         f"files; cap is {MAX_FILES}")
    dest.mkdir(parents=True, exist_ok=True)
    fetched = []
    for e in files:
        name = Path(e["name"]).name  # strip any path components
        if not name or name.startswith("."):
            continue
        (dest / name).write_bytes(download_file(e["id"], gateway, opener))
        fetched.append(name)
    if not fetched:
        raise ValueError(f"Box folder {folder_id}: no safe filenames")
    return fetched
