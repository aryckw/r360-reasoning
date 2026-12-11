"""Vendor and verify the additive R360 source contract (R360-DF-WP-002, fabric-edges.md E4).

`r360.source.v1` is an additive package with its own version and lock entry, kept beside --
never inside -- the frozen tree that `contracts.lock` pins (ADR-0008, proto_tree_sha256
b4ec52b6...). It is vendored under `contracts/additive/` so `tools/contracts_vendor.py verify`
keeps hashing exactly the frozen five packages. Its canonical source is the-readiness-360
`docs/architecture/data-fabric/{proto,schemas}` with the version in `additive-contracts.lock` there.

    python tools/additive_vendor.py verify
    python tools/additive_vendor.py update --source ../the-readiness-360

Digests are over LF-normalized bytes, as `contracts_vendor.py` does, so a Windows checkout verifies.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDITIVE = ROOT / "contracts" / "additive"
LOCK = ROOT / "contracts-additive.lock"
# vendored path -> path in the source repository
FILES = {
    "r360/source/v1/source.proto": (
        "docs/architecture/data-fabric/proto/r360/source/v1/source.proto"
    ),
    "schemas/capture-record-v1.schema.json": (
        "docs/architecture/data-fabric/schemas/capture-record-v1.schema.json"
    ),
    "schemas/source-evidence-v1.schema.json": (
        "docs/architecture/data-fabric/schemas/source-evidence-v1.schema.json"
    ),
}
SOURCE_LOCK = "docs/architecture/data-fabric/proto/additive-contracts.lock"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def verify() -> int:
    if not LOCK.exists():
        print(f"additive contracts: FAIL {LOCK.name} is missing", file=sys.stderr)
        return 1
    lock = tomllib.loads(LOCK.read_text(encoding="utf-8"))
    problems = []
    for vendored in FILES:
        path = ADDITIVE / vendored
        expected = lock["files"].get(vendored)
        if not path.is_file():
            problems.append(f"{vendored} is missing")
        elif expected != digest(path):
            problems.append(f"{vendored} does not match contracts-additive.lock")
    extra = sorted(
        p.relative_to(ADDITIVE).as_posix()
        for p in ADDITIVE.rglob("*")
        if p.is_file() and p.relative_to(ADDITIVE).as_posix() not in FILES
    )
    problems += [f"{e} is vendored but not locked" for e in extra]
    if lock["files"].get("r360/source/v1/source.proto") != lock["source_proto_sha256"]:
        problems.append("source_proto_sha256 differs from the vendored proto's lock entry")
    for problem in problems:
        print(f"additive contracts: FAIL {problem}", file=sys.stderr)
    if problems:
        return 1
    print(
        f"additive contracts: r360.source.v1 {lock['source_version']} verified "
        f"({len(FILES)} files, source {lock['source_repo']}@{lock['source_revision'][:12]})"
    )
    return 0


def update(source: Path) -> int:
    source_lock = tomllib.loads((source / SOURCE_LOCK).read_text(encoding="utf-8"))
    package = source_lock["packages"]["r360.source.v1"]
    revision = subprocess.run(
        ["git", "-C", str(source), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    if (ADDITIVE).exists():
        shutil.rmtree(ADDITIVE)
    files = {}
    for vendored, origin in FILES.items():
        target = ADDITIVE / vendored
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((source / origin).read_bytes().replace(b"\r\n", b"\n"))
        files[vendored] = digest(target)
    if files["r360/source/v1/source.proto"] != package["sha256"]:
        print("additive contracts: FAIL source proto differs from its source lock", file=sys.stderr)
        return 1
    lines = [
        "# Additive R360 contract sources (R360-DF-WP-002). Written by tools/additive_vendor.py.",
        "# Do not hand-edit: the gate recomputes every digest.",
        "# The frozen tree stays in contracts.lock.",
        'source_repo = "the-readiness-360"',
        f'source_revision = "{revision}"',
        f'source_version = "{package["version"]}"',
        f'source_proto_sha256 = "{package["sha256"]}"',
        "",
        "[files]",
        *(f'"{k}" = "{v}"' for k, v in files.items()),
        "",
    ]
    LOCK.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"additive contracts: vendored r360.source.v1 {package['version']} from {revision[:12]}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("verify")
    up = sub.add_parser("update")
    up.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    return verify() if args.command == "verify" else update(args.source)


if __name__ == "__main__":
    raise SystemExit(main())
