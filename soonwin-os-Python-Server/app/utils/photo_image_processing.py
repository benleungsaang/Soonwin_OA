"""Photo-management image variants, isolated from other upload pipelines."""

from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageOps


THUMBNAIL_MAX_SIDE = 400
NORMAL_MAX_SIDE = 1280
ORIGINAL_MAX_SIDE = 2560
WEBP_QUALITY = 80
JPEG_QUALITY = 90


def inspect_photo(path: str) -> dict:
    with Image.open(path) as source:
        image_format = (source.format or "").upper()
        frames = getattr(source, "n_frames", 1)
        has_alpha = (
            "A" in source.getbands()
            or "transparency" in source.info
        )
        image = ImageOps.exif_transpose(source)
        width, height = image.size
    if image_format not in {"JPEG", "PNG", "WEBP"}:
        raise ValueError(f"不支持的图片格式: {image_format or 'unknown'}")
    return {
        "format": image_format,
        "animated": frames > 1,
        "has_alpha": has_alpha,
        "width": width,
        "height": height,
        "max_side": max(width, height),
    }


def _bounded_size(image: Image.Image, max_side: int) -> tuple[int, int]:
    width, height = image.size
    side = max(width, height)
    if side <= max_side:
        return width, height
    scale = max_side / side
    return max(1, round(width * scale)), max(1, round(height * scale))


def _resize(image: Image.Image, max_side: int) -> Image.Image:
    size = _bounded_size(image, max_side)
    if image.size == size:
        return image.copy()
    return image.resize(size, Image.Resampling.LANCZOS)


def _unique_output(directory: Path, stem: str, suffix: str) -> Path:
    candidate = directory / f"{stem}{suffix}"
    if not candidate.exists():
        return candidate
    return directory / f"{stem}_{uuid.uuid4().hex[:10]}{suffix}"


def _write_and_validate(image: Image.Image, target: Path, fmt: str, **options) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".photo-processing-", suffix=".tmp", dir=target.parent)
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        image.save(temp_path, format=fmt, **options)
        with Image.open(temp_path) as check:
            check.verify()
        with Image.open(temp_path) as check:
            check.load()
            if check.format != fmt:
                raise ValueError(f"输出格式校验失败: {target.name}")
        # Do not overwrite files already present in the media tree.
        final_path = target
        if final_path.exists():
            final_path = _unique_output(target.parent, target.stem, target.suffix)
            if final_path.exists():
                raise FileExistsError(final_path)
        os.link(temp_path, final_path)
        return final_path
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def _webp_frame(frame: Image.Image) -> Image.Image:
    # WebP supports alpha; keep it instead of flattening RGBA/LA images to RGB.
    return frame.copy()


def _save_webp(source_path: str, target: Path, max_side: int) -> Path:
    with Image.open(source_path) as source:
        has_alpha = "A" in source.getbands() or "transparency" in source.info
        if getattr(source, "n_frames", 1) > 1:
            frames = []
            durations = []
            for index in range(source.n_frames):
                source.seek(index)
                frame = ImageOps.exif_transpose(source.copy())
                if has_alpha and frame.mode not in ("RGBA", "LA"):
                    frame = frame.convert("RGBA")
                frame = _resize(frame, max_side)
                frames.append(_webp_frame(frame))
                durations.append(source.info.get("duration", 100))
            options = {
                "save_all": True,
                "append_images": frames[1:],
                "duration": durations,
                "loop": source.info.get("loop", 0),
                "quality": WEBP_QUALITY,
                "method": 6,
            }
            return _write_and_validate(frames[0], target, "WEBP", **options)
        image = ImageOps.exif_transpose(source)
        if has_alpha and image.mode not in ("RGBA", "LA"):
            image = image.convert("RGBA")
        return _write_and_validate(
            _resize(image, max_side), target, "WEBP", quality=WEBP_QUALITY, method=6
        )


def _save_jpeg(source_path: str, target: Path, max_side: int, quality: int) -> Path:
    with Image.open(source_path) as source:
        if getattr(source, "n_frames", 1) > 1:
            raise ValueError("动态图片不能转换为静态 JPG")
        image = ImageOps.exif_transpose(source)
        image = _resize(image, max_side)
        if "A" in image.getbands() or "transparency" in image.info:
            raise ValueError("透明图片不能转换为 JPG")
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        return _write_and_validate(
            image, target, "JPEG", quality=quality, optimize=True, progressive=True
        )


def _save_png(source_path: str, target: Path, max_side: int) -> Path:
    with Image.open(source_path) as source:
        if getattr(source, "n_frames", 1) > 1:
            raise ValueError("动态图片不能转换为静态 PNG")
        image = ImageOps.exif_transpose(source)
        image = _resize(image, max_side)
        if image.mode not in ("RGBA", "LA"):
            image = image.convert("RGBA")
        return _write_and_validate(image, target, "PNG", optimize=True)


def generate_photo_variants(
    source_path: str,
    photos_root: str,
    variants: Iterable[str],
    jpeg_quality: int = JPEG_QUALITY,
) -> dict:
    """Generate and verify requested variants, cleaning partial outputs on failure.

    Returned paths are relative to ``photos_root``. ``created_files`` contains
    only new files so a caller can remove them if the following DB commit fails.
    """
    source = Path(source_path)
    root = Path(photos_root).resolve()
    source_resolved = source.resolve()
    try:
        source_resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("源图片必须位于照片目录中") from exc

    info = inspect_photo(str(source))
    requested = set(variants)
    unknown = requested - {"thumbnail", "normal", "original"}
    if unknown:
        raise ValueError(f"未知图片规格: {', '.join(sorted(unknown))}")

    created: list[Path] = []
    paths: dict[str, str] = {}
    stem = source.stem
    try:
        if "thumbnail" in requested:
            target = _unique_output(source.parent, f"{stem}_thumbnail", ".webp")
            created.append(_save_webp(str(source), target, THUMBNAIL_MAX_SIDE))
            paths["thumbnail"] = created[-1].relative_to(root).as_posix()

        if "normal" in requested:
            # Reuse a small WebP as its web display asset. Small JPEGs can share
            # one file between normal/original because re-encoding is needless.
            if info["max_side"] <= NORMAL_MAX_SIDE and info["format"] == "WEBP":
                paths["normal"] = source_resolved.relative_to(root).as_posix()
            elif info["max_side"] <= NORMAL_MAX_SIDE and info["format"] == "JPEG" and not info["animated"]:
                paths["normal"] = source_resolved.relative_to(root).as_posix()
            else:
                target = _unique_output(source.parent, f"{stem}_normal", ".webp")
                created.append(_save_webp(str(source), target, NORMAL_MAX_SIDE))
                paths["normal"] = created[-1].relative_to(root).as_posix()

        if "original" in requested:
            if info["animated"] and info["format"] == "WEBP" and info["max_side"] > ORIGINAL_MAX_SIDE:
                target = _unique_output(source.parent, f"{stem}_original", ".webp")
                created.append(_save_webp(str(source), target, ORIGINAL_MAX_SIDE))
                paths["original"] = created[-1].relative_to(root).as_posix()
            elif info["animated"]:
                # Keep the animated source; JPEG cannot preserve its motion.
                paths["original"] = source_resolved.relative_to(root).as_posix()
            elif info["has_alpha"]:
                if info["format"] == "PNG" and info["max_side"] <= ORIGINAL_MAX_SIDE:
                    paths["original"] = source_resolved.relative_to(root).as_posix()
                else:
                    target = _unique_output(source.parent, f"{stem}_original", ".png")
                    created.append(_save_png(str(source), target, ORIGINAL_MAX_SIDE))
                    paths["original"] = created[-1].relative_to(root).as_posix()
            elif info["format"] == "JPEG" and info["max_side"] <= NORMAL_MAX_SIDE:
                paths["original"] = source_resolved.relative_to(root).as_posix()
            else:
                target = _unique_output(source.parent, f"{stem}_original", ".jpg")
                created.append(_save_jpeg(str(source), target, ORIGINAL_MAX_SIDE, jpeg_quality))
                paths["original"] = created[-1].relative_to(root).as_posix()

        return {
            "paths": paths,
            "created_files": [str(path) for path in created],
            **info,
        }
    except Exception:
        cleanup_created_files(created)
        raise


def cleanup_created_files(files: Iterable[str | Path]) -> None:
    for path in files:
        try:
            Path(path).unlink()
        except FileNotFoundError:
            pass

