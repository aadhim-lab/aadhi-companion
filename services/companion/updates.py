"""App updates for Aadhi devices.

A release is a folder on the server (AADHI_UPDATES_DIR) with the signed app and a release.json:
{"file": "aadhi-device.apk", "version_code": 12, "version_name": "1.2.0"}
The device checks the size, the fingerprint and the signature before it installs anything.
"""
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import logging
import os
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from . import roles
from .store import connection

log = logging.getLogger(__name__)

@lru_cache(maxsize=2)
def _fingerprint(path, size, changed):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()

def release():
    folder = os.environ.get("AADHI_UPDATES_DIR")
    if not folder or not (Path(folder) / "release.json").is_file():
        return None
    try:
        about = json.loads((Path(folder) / "release.json").read_text(encoding="utf-8"))
        path = Path(folder) / about["file"]
        if path.name != about["file"] or path.suffix != ".apk" or type(about["version_code"]) is not int or about["version_code"] < 1:
            raise ValueError("release.json")
        stat = path.stat()
        return path, {"version_code": about["version_code"], "version_name": str(about["version_name"]), "size": stat.st_size, "sha256": _fingerprint(str(path), stat.st_size, stat.st_mtime_ns)}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.error("The app release is not usable: %s", type(exc).__name__)
        return None

def build(client):
    api = APIRouter()

    def device(who=Depends(client)):
        if who["kind"] != "device":
            raise HTTPException(403, "Only an Aadhi device can do this")
        return who

    def in_exam(who):
        with connection() as db:
            return bool(who["role_id"] and roles.open_attempt(db, who, "exam"))

    @api.get("/v1/devices/me/update")
    def check(version_code: int = Query(ge=0), who=Depends(device)):
        found = release()
        return {"update": found[1] if found and found[1]["version_code"] > version_code and not in_exam(who) else None}

    @api.get("/v1/devices/me/update/file")
    def file(who=Depends(device)):
        if in_exam(who):
            raise HTTPException(409, "Finish the exam first")
        found = release()
        if not found:
            raise HTTPException(404, "There is no update")
        return FileResponse(found[0], media_type="application/vnd.android.package-archive")

    return api
