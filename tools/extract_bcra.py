# /// script
# requires-python = ">=3.12"
# dependencies = ["py7zr==1.1.5"]
# ///
"""Takes out of the files of the BCRA only what the connector reads, and checks everything against the table.

    uv run --script tools/extract_bcra.py <bcra-files.csv> <data>

It is not part of the package, which does not open compressed files: `py7zr` is LGPL-2.1, and only this program uses it.
"""

import csv
import hashlib
import sys
from pathlib import Path

import py7zr


def is_there(path: Path, sha256: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as content:
        found = hashlib.file_digest(content, "sha256").hexdigest()
    if found != sha256:
        sys.exit(f"{path} is not the file of the table: its SHA-256 is {found}")
    return True


def main(table: Path, data: Path) -> None:
    with table.open(encoding="utf-8", newline="") as text:
        files = list(csv.DictReader(text))
    for file in files:
        archive = data / "raw" / "bcra" / file["archive"]
        folder = data / "interim" / "bcra" / file["edition"]
        if not is_there(archive, file["archive_sha256"]):
            sys.exit(f"{archive} is missing: download it from {file['url']}")
        if not is_there(folder / file["member"], file["member_sha256"]):
            with py7zr.SevenZipFile(archive) as compressed:
                compressed.extract(folder, targets=[file["member"]])
            if not is_there(folder / file["member"], file["member_sha256"]):
                sys.exit(f"{archive} does not have {file['member']}")
        print("ok", file["edition"])


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: uv run --script tools/extract_bcra.py <bcra-files.csv> <data>")
    main(Path(sys.argv[1]), Path(sys.argv[2]))
