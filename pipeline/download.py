"""Download and cache the official Buildings Department (BDBIAR) CSV dataset."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import requests

from pipeline.config import (
    BD_DOWNLOAD_URL,
    HTTP_TIMEOUT_S,
    HTTP_USER_AGENT,
    RAW_BD_DIR,
)

MANIFEST_FILE = RAW_BD_DIR / "download-manifest.json"
DEFAULT_CSV_NAME = "BDBIAR_gdb_BDBIAR_converted.csv"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _detect_encoding(sample: bytes) -> str:
    if sample.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    try:
        sample.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "big5"


def _is_html_error(data: bytes) -> bool:
    head = data[:512].lstrip().lower()
    return head.startswith(b"<!doctype html") or head.startswith(b"<html")


def _extract_csv_from_bytes(payload: bytes, target_dir: Path) -> tuple[Path, str, str]:
    """Validate payload as ZIP or CSV and extract CSV into target_dir."""
    if not payload or len(payload) < 100:
        raise ValueError(f"Downloaded payload is unexpectedly empty ({len(payload)} bytes).")
    if _is_html_error(payload):
        raise ValueError("Response appears to be an HTML error page rather than CSV/ZIP data.")

    if zipfile.is_zipfile(io.BytesIO(payload)):
        source_format = "zip"
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            csv_members = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not csv_members:
                raise ValueError(f"ZIP archive contains no CSV files: {zf.namelist()}")
            member = csv_members[0]
            csv_bytes = zf.read(member)
            csv_filename = Path(member).name
    else:
        source_format = "csv"
        csv_bytes = payload
        csv_filename = DEFAULT_CSV_NAME

    if _is_html_error(csv_bytes):
        raise ValueError("Extracted CSV payload appears to be an HTML error page.")

    target_dir.mkdir(parents=True, exist_ok=True)
    csv_path = target_dir / csv_filename
    csv_path.write_bytes(csv_bytes)
    encoding = _detect_encoding(csv_bytes[:4096])
    return csv_path, source_format, encoding


def download_bd_data(
    local_file: Path | None = None,
    force: bool = False,
    output_dir: Path = RAW_BD_DIR,
) -> Path:
    """Download BD dataset (or import local CSV/ZIP), caching with a manifest."""
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "download-manifest.json"

    if local_file is not None:
        local_path = Path(local_file).expanduser().resolve()
        if not local_path.is_file():
            raise FileNotFoundError(f"Local file not found: {local_path}")
        payload = local_path.read_bytes()
        csv_path, source_format, encoding = _extract_csv_from_bytes(payload, output_dir)
        manifest = {
            "source": "Buildings Department (local import)",
            "sourceUrl": str(local_path),
            "downloadedAt": datetime.now(timezone.utc).isoformat(),
            "format": source_format,
            "encoding": encoding,
            "archiveBytes": len(payload),
            "archiveSha256": _sha256_bytes(payload),
            "csvFile": csv_path.name,
            "csvBytes": csv_path.stat().st_size,
            "csvSha256": _sha256_bytes(csv_path.read_bytes()),
        }
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[download] Imported local BD data → {csv_path} ({manifest['csvBytes']:,} bytes, {encoding})")
        return csv_path

    # Check cache
    if not force and manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        cached_csv = output_dir / manifest.get("csvFile", "")
        if cached_csv.is_file() and cached_csv.stat().st_size > 0:
            print(f"[download] Using cached BD CSV → {cached_csv} (downloaded {manifest.get('downloadedAt')})")
            return cached_csv

    print(f"[download] Fetching Buildings Department dataset from {BD_DOWNLOAD_URL} ...")
    resp = requests.get(
        BD_DOWNLOAD_URL,
        headers={"User-Agent": HTTP_USER_AGENT},
        allow_redirects=True,
        timeout=HTTP_TIMEOUT_S,
    )
    resp.raise_for_status()
    payload = resp.content

    archive_path = output_dir / "Building_information_and_age_records_CSV.zip"
    if zipfile.is_zipfile(io.BytesIO(payload)):
        archive_path.write_bytes(payload)

    csv_path, source_format, encoding = _extract_csv_from_bytes(payload, output_dir)
    manifest = {
        "source": "Buildings Department (BDBIAR)",
        "sourceUrl": BD_DOWNLOAD_URL,
        "finalUrl": resp.url,
        "httpStatus": resp.status_code,
        "contentType": resp.headers.get("content-type"),
        "downloadedAt": datetime.now(timezone.utc).isoformat(),
        "format": source_format,
        "encoding": encoding,
        "archiveBytes": len(payload),
        "archiveSha256": _sha256_bytes(payload),
        "csvFile": csv_path.name,
        "csvBytes": csv_path.stat().st_size,
        "csvSha256": _sha256_bytes(csv_path.read_bytes()),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[download] Saved BD CSV → {csv_path} ({manifest['csvBytes']:,} bytes, {encoding})")
    return csv_path


def ensure_csv_copy(source: Path, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)
    return dest
