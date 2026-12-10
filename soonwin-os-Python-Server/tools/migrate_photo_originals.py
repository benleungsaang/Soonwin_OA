#!/usr/bin/env python3
"""Safely normalize historical photo original_path values.

Dry-run is the default. Apply creates a SQLite backup and a JSON path map.
Rollback restores only DB paths still equal to this migration's new values;
generated files are intentionally retained.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageOps


def safe_file(root: Path, relative: str | None) -> Path | None:
    if not relative:
        return None
    root = root.resolve()
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def inspect_image(path: Path) -> dict:
    with Image.open(path) as image:
        fmt = (image.format or "").upper()
        frames = getattr(image, "n_frames", 1)
        alpha = "A" in image.getbands() or "transparency" in image.info
        width, height = image.size
        image.verify()
    return {"format": fmt, "frames": frames, "alpha": alpha, "width": width, "height": height}


def encode_jpeg(source_path: Path) -> bytes:
    with Image.open(source_path) as source:
        if getattr(source, "n_frames", 1) > 1:
            raise ValueError("animated image; cannot flatten to JPG")
        image = ImageOps.exif_transpose(source)
        if "A" in image.getbands() or "transparency" in image.info:
            raise ValueError("transparent image; preserve PNG instead")
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=95, optimize=True, progressive=True)
        return out.getvalue()


def validate_jpeg(path: Path) -> None:
    with Image.open(path) as image:
        if image.format != "JPEG" or getattr(image, "n_frames", 1) != 1:
            raise ValueError("generated file is not a static JPEG")
        image.verify()
    with Image.open(path) as image:
        image.load()


def connect_db(db_path: Path, readonly: bool) -> sqlite3.Connection:
    if readonly:
        conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro&immutable=1", uri=True)
    else:
        conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def create_backup(db_path: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = backup_dir / f"{db_path.stem}-before-photo-originals-{stamp}-{uuid.uuid4().hex[:8]}.sqlite3"
    source = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    target = sqlite3.connect(backup_path)
    try:
        source.backup(target)
        result = target.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"database backup integrity check failed: {result}")
    except Exception:
        target.close()
        source.close()
        backup_path.unlink(missing_ok=True)
        raise
    target.close()
    source.close()
    return backup_path


def inspect_rows(conn: sqlite3.Connection, photos_root: Path) -> tuple[list[dict], list[dict], dict]:
    rows = conn.execute(
        "SELECT id, original_path, normal_path, thumbnail_path, is_deleted FROM photos ORDER BY id"
    ).fetchall()
    actions: list[dict] = []
    exceptions: list[dict] = []
    counts = {
        "rows": len(rows), "unchanged_valid": 0, "reuse_normal": 0,
        "convert_webp": 0, "preserve_transparency": 0, "animated": 0,
        "missing_or_invalid": 0, "deleted_rows": sum(1 for row in rows if row["is_deleted"]),
        "estimated_jpeg_bytes": 0,
    }
    for row in rows:
        photo_id = row["id"]
        original_value = row["original_path"]
        original_rel = row["original_path"] or ""
        original_file = safe_file(photos_root, original_rel)
        normal_file = safe_file(photos_root, row["normal_path"] or "")
        if original_file:
            try:
                meta = inspect_image(original_file)
            except Exception as exc:
                meta = None
                exceptions.append({"photo_id": photo_id, "reason": f"original decode error: {exc}"})
            if meta and meta["format"] in {"JPEG", "PNG"}:
                counts["unchanged_valid"] += 1
                continue
            if meta and meta["format"] == "WEBP":
                if meta["frames"] > 1:
                    counts["animated"] += 1
                    exceptions.append({"photo_id": photo_id, "reason": "animated WebP retained; JPG conversion skipped"})
                    continue
                if meta["alpha"]:
                    counts["preserve_transparency"] += 1
                    exceptions.append({"photo_id": photo_id, "reason": "transparent WebP requires PNG; JPG conversion skipped"})
                    continue
                try:
                    encoded = encode_jpeg(original_file)
                except Exception as exc:
                    exceptions.append({"photo_id": photo_id, "reason": f"WebP conversion failed: {exc}"})
                    continue
                counts["convert_webp"] += 1
                counts["estimated_jpeg_bytes"] += len(encoded)
                actions.append({
                    "photo_id": photo_id, "old_path": original_value,
                    "source_path": original_rel, "action": "derive_jpeg_from_webp",
                    "estimated_bytes": len(encoded), "is_deleted": bool(row["is_deleted"]),
                })
                continue

        # Original is empty or points to a missing/invalid path. Reuse an
        # office-compatible normal image when it is verified to decode.
        if normal_file:
            try:
                normal_meta = inspect_image(normal_file)
            except Exception as exc:
                normal_meta = None
                exceptions.append({"photo_id": photo_id, "reason": f"normal decode error: {exc}"})
            if normal_meta and normal_meta["format"] in {"JPEG", "PNG"}:
                counts["reuse_normal"] += 1
                actions.append({
                    "photo_id": photo_id, "old_path": original_value,
                    "new_path": row["normal_path"], "action": "reuse_verified_normal",
                    "is_deleted": bool(row["is_deleted"]),
                })
                continue
            if normal_meta and normal_meta["format"] == "WEBP":
                if normal_meta["frames"] > 1 or normal_meta["alpha"]:
                    reason = "animated WebP retained" if normal_meta["frames"] > 1 else "transparent WebP needs PNG"
                    exceptions.append({"photo_id": photo_id, "reason": reason})
                    continue
                try:
                    encoded = encode_jpeg(normal_file)
                except Exception as exc:
                    exceptions.append({"photo_id": photo_id, "reason": f"normal WebP conversion failed: {exc}"})
                    continue
                counts["convert_webp"] += 1
                counts["estimated_jpeg_bytes"] += len(encoded)
                actions.append({
                    "photo_id": photo_id, "old_path": original_value,
                    "source_path": row["normal_path"], "action": "derive_jpeg_from_webp",
                    "estimated_bytes": len(encoded), "is_deleted": bool(row["is_deleted"]),
                })
                continue

        counts["missing_or_invalid"] += 1
        if not any(item["photo_id"] == photo_id for item in exceptions):
            exceptions.append({"photo_id": photo_id, "reason": "no valid existing office image found"})
    return actions, exceptions, counts


def unique_migration_target(root: Path, photo_id: int, source: Path) -> tuple[Path, str]:
    directory = root / "photo-original-migration"
    directory.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:20]
    target = directory / f"photo-{photo_id}-{digest}.jpg"
    return target, target.relative_to(root).as_posix()


def write_new_jpeg(root: Path, photo_id: int, source: Path, encoded: bytes) -> tuple[Path, str, bool]:
    target, relative = unique_migration_target(root, photo_id, source)
    if target.exists():
        validate_jpeg(target)
        return target, relative, False
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)
    except FileExistsError:
        validate_jpeg(target)
        return target, relative, False
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(encoded)
        validate_jpeg(target)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target, relative, True


def write_manifest(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def update_manifest(path: Path, payload: dict) -> None:
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def rollback(db_path: Path, manifest_path: Path, backup_dir: Path) -> int:
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    if payload.get("mode") != "apply":
        raise ValueError("rollback requires an apply manifest")
    backup = create_backup(db_path, backup_dir)
    conn = connect_db(db_path, readonly=False)
    restored = 0
    conflicts = 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        for item in payload.get("mappings", []):
            current = conn.execute("SELECT original_path FROM photos WHERE id=?", (item["photo_id"],)).fetchone()
            if not current or current["original_path"] != item["new_path"]:
                conflicts += 1
                continue
            conn.execute("UPDATE photos SET original_path=? WHERE id=?", (item["old_path"], item["photo_id"]))
            restored += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    print(f"rollback backup: {backup}")
    print(f"restored mappings: {restored}; conflicts/skipped: {conflicts}")
    print("derived image files were retained")
    return 0 if conflicts == 0 else 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path, help="SQLite OA database path")
    parser.add_argument("--photos-root", required=True, type=Path, help="Photos directory mapped by stored relative paths")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="read and report only (default)")
    mode.add_argument("--apply", action="store_true", help="write verified paths and generate derived JPGs")
    mode.add_argument("--rollback", type=Path, help="rollback DB path mappings using an apply manifest")
    parser.add_argument("--backup-dir", type=Path, help="backup directory (default: <db parent>/photo-migration-backups)")
    parser.add_argument("--manifest", type=Path, help="apply manifest path (created uniquely if omitted)")
    args = parser.parse_args()

    db_path = args.db.resolve()
    photos_root = args.photos_root.resolve()
    backup_dir = args.backup_dir.resolve() if args.backup_dir else db_path.parent / "photo-migration-backups"
    if not db_path.is_file() or not photos_root.is_dir():
        parser.error("--db must exist and --photos-root must be a directory")
    if (args.apply or args.rollback) and not args.backup_dir:
        parser.error("--apply/--rollback require an explicit persistent --backup-dir")
    if args.apply and not args.manifest:
        parser.error("--apply requires an explicit persistent --manifest path")
    if args.rollback:
        return rollback(db_path, args.rollback.resolve(), backup_dir)

    conn = connect_db(db_path, readonly=not args.apply)
    created_files: list[Path] = []
    mappings: list[dict] = []
    errors: list[dict] = []
    try:
        actions, exceptions, counts = inspect_rows(conn, photos_root)
        errors.extend(exceptions)
        if not args.apply:
            print(json.dumps({"mode": "dry-run", "counts": counts, "actions": len(actions), "exceptions": errors}, ensure_ascii=False, indent=2))
            return 0 if not errors else 2

        backup_path = create_backup(db_path, backup_dir)
        for action in actions:
            new_path = action.get("new_path")
            if action["action"] == "derive_jpeg_from_webp":
                source = safe_file(photos_root, action["source_path"])
                if not source:
                    errors.append({"photo_id": action["photo_id"], "reason": "source disappeared before apply"})
                    continue
                try:
                    encoded = encode_jpeg(source)
                    target, new_path, was_created = write_new_jpeg(photos_root, action["photo_id"], source, encoded)
                    if was_created:
                        created_files.append(target)
                except Exception as exc:
                    errors.append({"photo_id": action["photo_id"], "reason": f"conversion/write failed: {exc}"})
                    continue
            mappings.append({
                "photo_id": action["photo_id"],
                "old_path": action["old_path"],
                "new_path": new_path,
                "action": action["action"],
                "source_path": action.get("source_path"),
            })

        manifest_path = args.manifest.resolve()
        payload = {
            "mode": "apply", "status": "prepared", "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "database": str(db_path), "photos_root": str(photos_root),
            "backup_path": str(backup_path), "mappings": mappings,
            "exceptions": errors,
            "note": "WebP-derived JPGs are converted derivatives, not recovered original uploads.",
        }
        try:
            write_manifest(manifest_path, payload)
        except Exception:
            for path in created_files:
                path.unlink(missing_ok=True)
            raise
        try:
            conn.execute("BEGIN IMMEDIATE")
            for item in mappings:
                current = conn.execute("SELECT original_path FROM photos WHERE id=?", (item["photo_id"],)).fetchone()
                if not current or current["original_path"] != item["old_path"]:
                    errors.append({"photo_id": item["photo_id"], "reason": "record changed after dry-run"})
                    raise RuntimeError("database changed while migration was being prepared")
                conn.execute("UPDATE photos SET original_path=? WHERE id=?", (item["new_path"], item["photo_id"]))
            conn.commit()
        except Exception:
            conn.rollback()
            for path in created_files:
                path.unlink(missing_ok=True)
            raise

        payload["status"] = "applied"
        payload["exceptions"] = errors
        try:
            update_manifest(manifest_path, payload)
        except OSError as exc:
            print(f"WARNING: DB migration committed but manifest finalization failed: {exc}", file=sys.stderr)
        print(json.dumps({"mode": "apply", "backup": str(backup_path), "manifest": str(manifest_path), "updated": len(mappings), "new_files": len(created_files), "exceptions": errors}, ensure_ascii=False, indent=2))
        return 0 if not errors else 2
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
