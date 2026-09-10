#!/usr/bin/env python3
"""Deploy after removable GRUB installation; never access firmware variables."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile


def esp_path(root, relative):
    """Use FAT's existing spelling, also making fixture runs case-insensitive."""
    path = root
    for part in Path(relative).parts:
        matches = [p for p in path.iterdir() if p.name.casefold() == part.casefold()] if path.is_dir() else []
        if len(matches) > 1:
            raise RuntimeError(f"ambiguous ESP path: {path / part}")
        path = matches[0] if matches else path / part
        if path.is_symlink():
            raise RuntimeError(f"symlink in ESP path: {path}")
    return path


def atomic_write(path, data):
    missing_parents = [parent for parent in path.parents if not parent.exists()]
    path.parent.mkdir(parents=True, exist_ok=True)
    # A first deployment's journal directory must survive with the journal.
    for parent in reversed(missing_parents):
        directory = os.open(parent.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


def check_efi(data, name):
    if len(data) < 64 or data[:2] != b"MZ":
        raise RuntimeError(f"not an EFI executable: {name}")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if (
        pe + 94 > len(data)
        or data[pe:pe + 4] != b"PE\0\0"
        or struct.unpack_from("<H", data, pe + 4)[0] != 0x8664
        or struct.unpack_from("<H", data, pe + 24)[0] != 0x20B
        or struct.unpack_from("<H", data, pe + 92)[0] != 10
    ):
        raise RuntimeError(f"not an x86_64 EFI application: {name}")


def deploy(esp, resources, refind_binary):
    if not esp.is_absolute() or not esp.is_dir() or esp.is_symlink():
        raise RuntimeError("ESP must be an existing absolute directory")
    fallback = esp_path(esp, "EFI/BOOT/BOOTX64.EFI")
    saved_grub = esp_path(esp, "EFI/zenos/grubx64.efi")
    installed_refind = esp_path(esp, "EFI/zenos/refind/refind_x64.efi")
    journal = esp_path(esp, "EFI/zenos/refind-deployment.json")
    state = {"owner": "zenos-boot", "version": 1, "loaders": [], "files": {}}
    if journal.exists():
        try:
            state = json.loads(journal.read_text(encoding="utf-8"))
            if not (
                state["owner"] == "zenos-boot" and state["version"] == 1
                and isinstance(state["files"], dict) and isinstance(state["loaders"], list)
            ):
                raise ValueError("unexpected deployment journal schema")
            for hashes in [state["loaders"], *state["files"].values()]:
                if not isinstance(hashes, list) or not all(
                    isinstance(digest, str) and len(digest) == 64
                    and all(c in "0123456789abcdef" for c in digest)
                    for digest in hashes
                ):
                    raise ValueError("invalid deployment digests")
        except (ValueError, KeyError, TypeError) as error:
            raise RuntimeError("invalid ZenOS deployment journal; refusing to write") from error
    elif installed_refind.parent.exists() and any(installed_refind.parent.iterdir()):
        raise RuntimeError("unowned ZenOS picker directory; refusing to write")
    grub_config = esp_path(esp, "grub/grub.cfg")
    if not grub_config.is_file() or not grub_config.stat().st_size:
        raise RuntimeError(f"GRUB generation configuration is missing: {grub_config}")

    refind = refind_binary.read_bytes()
    check_efi(refind, refind_binary)
    current = fallback.read_bytes()
    # GRUB can skip reinstalling its EFI executable on a normal rebuild.
    # The durable journal also recognizes a pending picker from an interrupted
    # upgrade, independently of which version this invocation wants to install.
    if hashlib.sha256(current).hexdigest() in state["loaders"]:
        if not saved_grub.is_file():
            raise RuntimeError("rEFInd is installed but the GRUB fallback is missing")
        grub = saved_grub.read_bytes()
    else:
        if current == refind:
            raise RuntimeError("unowned rEFInd fallback; refusing to write")
        grub = current
    check_efi(grub, saved_grub)
    if b"GRUB" not in grub or hashlib.sha256(grub).hexdigest() in state["loaders"]:
        raise RuntimeError("refusing to replace a fallback that is not GRUB")

    # Validate all source/target paths before any boot files are changed.
    files = []
    for source in sorted(resources.rglob("*")):
        if source.is_symlink():
            raise RuntimeError(f"symlink in rEFInd resources: {source}")
        if source.is_file():
            # rEFInd resolves configuration and theme paths beside its executable,
            # including when firmware launches the removable BOOTX64.EFI path.
            for directory in ("EFI/zenos/refind", "EFI/BOOT"):
                target = esp_path(esp, Path(directory) / source.relative_to(resources))
                files.append((target, source.read_bytes()))
    required = ["refind.conf", "zenos-entries.conf", "themes/zenos-picker/theme.conf"]
    if any(not (resources / name).is_file() for name in required):
        raise RuntimeError("incomplete rEFInd resources")
    variables = [esp_path(esp, f"{directory}/vars") for directory in ("EFI/zenos/refind", "EFI/BOOT")]
    for directory in variables:
        if directory.exists() and (not journal.exists() or not directory.is_dir()):
            raise RuntimeError(f"unowned or invalid variables directory: {directory}")

    replacements = [(saved_grub, grub), *files, (fallback, refind), (installed_refind, refind)]
    pending_files = dict(state["files"])
    completed_files = dict(state["files"])
    for target, data in replacements:
        key = target.relative_to(esp).as_posix().casefold()
        known = state["files"].get(key, [])
        # Only the removable GRUB executable is intentionally taken over without
        # a journal. All other existing targets must match our recorded bytes.
        if target != fallback and target.exists():
            if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() not in known:
                raise RuntimeError(f"unowned or modified deployment file: {target}")
        digest = hashlib.sha256(data).hexdigest()
        pending_files[key] = sorted(set([*known, digest]))
        completed_files[key] = [digest]

    digest = hashlib.sha256(refind).hexdigest()
    pending = {
        **state,
        "loaders": sorted(set([*state["loaders"], digest])),
        "files": pending_files,
    }
    # Persist ownership and both old/new hashes BEFORE any boot file changes.
    # A failure anywhere below remains recognizable during retry or rollback.
    atomic_write(journal, (json.dumps(pending, sort_keys=True) + "\n").encode())

    atomic_write(saved_grub, grub)
    for directory in variables:
        directory.mkdir(parents=True, exist_ok=True)
    for target, data in files:
        atomic_write(target, data)
    # Switch the firmware fallback last, after its loader and theme exist.
    atomic_write(fallback, refind)
    atomic_write(installed_refind, refind)
    completed = {**state, "loaders": [digest], "files": completed_files}
    atomic_write(journal, (json.dumps(completed, sort_keys=True) + "\n").encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--esp", type=Path, required=True)
    parser.add_argument("--resources", type=Path, required=True)
    parser.add_argument("--refind-binary", type=Path, required=True)
    args = parser.parse_args()
    deploy(args.esp, args.resources, args.refind_binary)


if __name__ == "__main__":
    main()
