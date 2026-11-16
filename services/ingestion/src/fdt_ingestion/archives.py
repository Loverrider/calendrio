"""Safe archive extraction (zip, tar, tar.gz)."""
from __future__ import annotations

import stat
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

MAX_UNCOMPRESSED_BYTES = 4 * 1024**3
MAX_MEMBERS = 20000


class ArchiveError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _check_name(name: str) -> str:
    n = name.replace("\\", "/")
    if n.startswith("/") or (len(n) > 1 and n[1] == ":") or "\x00" in n:
        raise ArchiveError("UNSAFE_ARCHIVE", f"absolute or invalid member path rejected: {name!r}")
    parts = PurePosixPath(n).parts
    if any(p == ".." for p in parts):
        raise ArchiveError("UNSAFE_ARCHIVE", f"path traversal rejected: {name!r}")
    return n


def _copy_limited(src, dst_path: Path, budget: list[int]) -> None:
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with open(dst_path, "wb") as out:
        while True:
            chunk = src.read(1 << 20)
            if not chunk:
                break
            budget[0] += len(chunk)
            if budget[0] > MAX_UNCOMPRESSED_BYTES:
                raise ArchiveError("ARCHIVE_TOO_LARGE", "total uncompressed size exceeds limit")
            out.write(chunk)


def extract_archive(path: Path, dest: Path) -> list[str]:
    """Extract into ``dest`` (created). All members are validated before anything is written.
    Returns relative member paths (files only). Raises ArchiveError on unsafe/oversized archives."""
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()
    budget = [0]
    members: list[tuple[str, object]] = []
    try:
        if zipfile.is_zipfile(path):
            zf = zipfile.ZipFile(path)
            infos = zf.infolist()
            if len(infos) > MAX_MEMBERS:
                raise ArchiveError("ARCHIVE_TOO_LARGE", f"{len(infos)} members exceeds {MAX_MEMBERS}")
            total = 0
            for info in infos:
                n = _check_name(info.filename)
                mode = (info.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    raise ArchiveError("UNSAFE_ARCHIVE", f"symlink member rejected: {info.filename!r}")
                if info.is_dir():
                    continue
                total += info.file_size
                if total > MAX_UNCOMPRESSED_BYTES:
                    raise ArchiveError("ARCHIVE_TOO_LARGE", "declared uncompressed size exceeds limit")
                members.append((n, info))
            for n, info in members:
                target = (dest / n).resolve()
                if dest_resolved not in target.parents:
                    raise ArchiveError("UNSAFE_ARCHIVE", f"member escapes destination: {n!r}")
                with zf.open(info) as src:
                    _copy_limited(src, target, budget)
            zf.close()
        elif tarfile.is_tarfile(path):
            tf = tarfile.open(path, "r:*")
            infos = tf.getmembers()
            if len(infos) > MAX_MEMBERS:
                raise ArchiveError("ARCHIVE_TOO_LARGE", f"{len(infos)} members exceeds {MAX_MEMBERS}")
            total = 0
            for info in infos:
                n = _check_name(info.name)
                if info.issym() or info.islnk():
                    raise ArchiveError("UNSAFE_ARCHIVE", f"link member rejected: {info.name!r}")
                if info.isdir():
                    continue
                if not info.isfile():
                    raise ArchiveError("UNSAFE_ARCHIVE", f"special member rejected: {info.name!r}")
                total += info.size
                if total > MAX_UNCOMPRESSED_BYTES:
                    raise ArchiveError("ARCHIVE_TOO_LARGE", "declared uncompressed size exceeds limit")
                members.append((n, info))
            for n, info in members:
                target = (dest / n).resolve()
                if dest_resolved not in target.parents:
                    raise ArchiveError("UNSAFE_ARCHIVE", f"member escapes destination: {n!r}")
                src = tf.extractfile(info)
                if src is None:
                    raise ArchiveError("UNSAFE_ARCHIVE", f"unreadable member {n!r}")
                with src:
                    _copy_limited(src, target, budget)
            tf.close()
        else:
            raise ArchiveError("PARSE_ERROR", "not a readable zip/tar archive")
    except ArchiveError:
        raise
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError, RuntimeError) as e:
        raise ArchiveError("PARSE_ERROR", f"archive could not be read: {type(e).__name__}: {e}") from e
    return [n for n, _ in members]
