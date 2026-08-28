#!/usr/bin/env python3
"""Extract the small Repology tables needed by this project from a SQL dump.

Usage:
  zstd -dc repology.sql.zst | python3 scripts/extract_repology.py out
"""

from __future__ import annotations

import json
import os
import re
import sys
import argparse
from datetime import datetime, timedelta, timezone


parser = argparse.ArgumentParser()
parser.add_argument("output")
parser.add_argument(
    "--since",
    help="inclusive event start as ISO-8601; defaults to 365 days before --until",
)
parser.add_argument(
    "--until",
    help="inclusive event cutoff as ISO-8601; defaults to now",
)
args = parser.parse_args()


def parse_cli_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


END = parse_cli_timestamp(args.until) or datetime.now(timezone.utc)
START = parse_cli_timestamp(args.since) or END - timedelta(days=365)
if START > END:
    raise SystemExit("--since must not be after --until")
OUT = args.output
os.makedirs(OUT, exist_ok=True)
TABLES = {
    "repositories",
    "metapackages",
    "repo_metapackages",
    "links",
    "packages",
    "repository_events",
    "repository_events_archive",
    "global_version_events",
}
EVENT_TABLES = {"repository_events", "repository_events_archive", "global_version_events"}
COPY_RE = re.compile(r"^COPY (?:repology\.)?([A-Za-z0-9_]+) \((.*)\) FROM stdin;$")
CUTOFF = END


def parse_timestamp(value: str) -> datetime | None:
    if value in {r"\N", ""}:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace(" ", "T", 1))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


files = {}
stats = {table: 0 for table in TABLES}
current = None
columns = None
timestamp_index = None

for raw in sys.stdin:
    line = raw.rstrip("\n")
    if current is None:
        match = COPY_RE.match(line)
        if not match or match.group(1) not in TABLES:
            continue
        current = match.group(1)
        columns = [column.strip().strip('"') for column in match.group(2).split(",")]
        timestamp_index = columns.index("ts") if "ts" in columns and current in EVENT_TABLES else None
        handle = open(os.path.join(OUT, current + ".tsv"), "w", encoding="utf-8")
        files[current] = handle
        handle.write("\t".join(columns) + "\n")
        continue

    if line == r"\.":
        files[current].flush()
        current = None
        columns = None
        timestamp_index = None
        continue

    if timestamp_index is not None:
        parts = line.split("\t")
        if len(parts) <= timestamp_index:
            continue
        timestamp = parse_timestamp(parts[timestamp_index])
        if timestamp is not None and (timestamp < START or timestamp > CUTOFF):
            continue
    files[current].write(line + "\n")
    stats[current] += 1

for handle in files.values():
    handle.close()

with open(os.path.join(OUT, "extracted_stats.json"), "w", encoding="utf-8") as handle:
    json.dump(
        {
            "start": START.isoformat(),
            "cutoff": CUTOFF.isoformat(),
            "rows": stats,
        },
        handle,
        indent=2,
    )
print(json.dumps(stats))
