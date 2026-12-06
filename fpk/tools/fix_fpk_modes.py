#!/usr/bin/env python3
"""Normalize Windows-built FPK permissions and keep manifest checksum in sync."""

import gzip
import hashlib
import io
import re
import sys
import tarfile

CHECKSUM_RE = re.compile(r"^(checksum\s*=\s*)([0-9a-fA-F]{32})(\s*)(\r?\n)?$")


def executable(name):
    return name.startswith("cmd/") or name.endswith(".sh")


def normalize_inner(raw):
    src = io.BytesIO(raw)
    dst = io.BytesIO()
    with tarfile.open(fileobj=src, mode="r:gz") as tin, gzip.GzipFile(
        filename="", fileobj=dst, mode="wb", mtime=0
    ) as gz, tarfile.open(fileobj=gz, mode="w") as tout:
        for info in tin:
            if info.isdir():
                info.mode = 0o755
            elif info.isfile():
                info.mode = 0o755 if executable(info.name) else 0o644
            data = tin.extractfile(info) if info.isfile() else None
            tout.addfile(info, data)
    return dst.getvalue()


def update_checksum(manifest, digest):
    lines = manifest.decode("utf-8").splitlines(keepends=True)
    for index, line in enumerate(lines):
        match = CHECKSUM_RE.match(line)
        if match:
            lines[index] = match.group(1) + digest + match.group(3) + (match.group(4) or "")
            return "".join(lines).encode("utf-8")
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    lines.append(f"checksum                   = {digest}\n")
    return "".join(lines).encode("utf-8")


def fix(src_path, dst_path):
    with tarfile.open(src_path, "r:gz") as tin:
        outer = []
        for info in tin.getmembers():
            data = tin.extractfile(info).read() if info.isfile() else None
            outer.append((info, data))
        new_app = normalize_inner(tin.extractfile("app.tgz").read())
        digest = hashlib.md5(new_app).hexdigest()
        new_manifest = update_checksum(tin.extractfile("manifest").read(), digest)

    with open(dst_path, "wb") as raw, gzip.GzipFile(
        filename="", fileobj=raw, mode="wb", mtime=0
    ) as gz, tarfile.open(fileobj=gz, mode="w") as tout:
        for info, data in outer:
            if info.isdir():
                info.mode = 0o755
            elif info.isfile():
                info.mode = 0o755 if executable(info.name) else 0o644
            if info.name == "app.tgz":
                info.size = len(new_app)
                tout.addfile(info, io.BytesIO(new_app))
            elif info.name == "manifest":
                info.size = len(new_manifest)
                tout.addfile(info, io.BytesIO(new_manifest))
            else:
                tout.addfile(info, io.BytesIO(data) if data is not None else None)
    print(f"app.tgz md5 = {digest}")
    print(f"normalized: {dst_path}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: fix_fpk_modes.py <input.fpk> <output.fpk>")
    fix(sys.argv[1], sys.argv[2])
