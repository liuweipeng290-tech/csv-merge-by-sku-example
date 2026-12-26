#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline CSV key audit. Identifies ambiguous joins without outputting key values by default."""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

VERSION = "1.0.0"
MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 50_000
MAX_COLUMNS = 256
MAX_CELLS = 650_000
MAX_RECORDS = 1_000
MAX_FIELD_CHARS = 120_000
MAX_GROUP_COLUMNS = 48
STATUS = ("single", "repeat", "complementary", "conflict", "missing")
REFERENCE = ("equal", "changed", "incomplete", "new", "no_reference", "missing")
Key = Tuple[str, ...]


class InputError(ValueError):
    """Input cannot be checked unambiguously."""


@dataclass(frozen=True)
class Row:
    source: str
    start: int
    end: int
    fields: Dict[str, str]

    def ref(self):
        return [self.source, self.start, self.end]


def validate_columns(columns: Sequence[str], kind: str) -> None:
    if not columns or len(columns) > MAX_COLUMNS:
        raise InputError(f"{kind} must contain 1 to {MAX_COLUMNS} fields")
    if any(not isinstance(c, str) or not c.strip() or c != c.strip() or
           re.search(r'[\x00-\x1f\x7f]', c) or len(c) > 256 for c in columns):
        raise InputError(f"{kind} contains an empty, padded, long or control-character field")
    if len(set(columns)) != len(columns):
        raise InputError(f"{kind} has duplicate fields")


def read_table(text: str, source: str, keys: Sequence[str], delimiter=",") -> List[Row]:
    """Read a rectangular table. Line references are physical, inclusive, one-based."""
    if not isinstance(text, str):
        raise InputError(f"{source} must be CSV text")
    if delimiter not in (",", ";", "\t", "|"):
        raise InputError("unsupported delimiter")
    if not text or "\x00" in text:
        raise InputError(f"{source} is empty or contains null characters")
    if len(text) > MAX_BYTES or len(text.encode("utf-8")) > MAX_BYTES:
        raise InputError(f"{source} exceeds the byte limit")
    reader = csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""),
                        delimiter=delimiter, strict=True)
    try:
        header = next(reader, [])
        validate_columns(header, f"{source} header")
        for index, key in enumerate(keys, 1):
            if key not in header:
                raise InputError(f"{source} lacks key column #{index}")
        rows: List[Row] = []
        while True:
            start = reader.line_num + 1
            fields = next(reader, None)
            if fields is None:
                break
            if not fields:
                raise InputError(f"{source} has an empty record on line {start}")
            if len(fields) != len(header):
                raise InputError(f"{source} has a ragged record starting on line {start}")
            if any(len(v) > MAX_FIELD_CHARS for v in fields):
                raise InputError(f"{source} exceeds the field length limit on line {start}")
            if len(rows) >= MAX_ROWS or (len(rows) + 1) * len(fields) > MAX_CELLS:
                raise InputError(f"{source} exceeds the row or cell limit")
            rows.append(Row(source, start, reader.line_num, dict(zip(header, fields))))
        return rows
    except csv.Error as error:
        raise InputError(f"{source} has unusable CSV near line {reader.line_num}") from error


def row_key(row: Row, keys: Sequence[str]) -> Optional[Key]:
    parts = tuple(row.fields[key] for key in keys)
    return parts if all(v.strip() for v in parts) else None


def inspect_group(group: List[Row], keys: Sequence[str], ref: Optional[Row]):
    seen: Dict[str, set] = {}
    for row in group:
        for col, value in row.fields.items():
            if col not in keys and value != "":
                seen.setdefault(col, set()).add(value)
    conflicts = [field for field, values in seen.items() if len(values) > 1]
    if conflicts:
        state = "conflict"
    elif len(group) == 1:
        state = "single"
    elif all(r.fields == group[0].fields for r in group):
        state = "repeat"
    else:
        state = "complementary"
    changed: List[str] = []
    uncertain: List[str] = []
    if ref:
        # Missing fields are unknown, never evidence that two records agree.
        order = dict.fromkeys(col for row in [ref] + group for col in row.fields if col not in keys)
        for c in order:
            before = ref.fields.get(c, "")
            values = seen.get(c, set())
            if not before or not values:
                uncertain.append(c)
            elif any(value != before for value in values):
                changed.append(c)
    return state, conflicts, changed, uncertain


def audit(tables: Sequence[str], keys: Sequence[str], *, reference=None,
          delimiter=",", show_keys=False, max_details=100) -> Dict[str, Any]:
    """Classify every input row once. Emit no cell contents unless show_keys is true."""
    if isinstance(keys, (str, bytes)) or not 1 <= len(keys) <= 4:
        raise InputError("provide 1 to 4 key columns")
    validate_columns(keys, "key list")
    if isinstance(tables, (str, bytes)) or not 1 <= len(tables) <= 2:
        raise InputError("provide one or two CSV texts")
    if type(max_details) is not int or not 0 <= max_details <= MAX_RECORDS:
        raise InputError(f"max_details must be 0 to {MAX_RECORDS}")
    master: Dict[Key, Row] = {}
    if reference is not None:
        for row in read_table(reference, "master", keys, delimiter):
            key = row_key(row, keys)
            if key is None or key in master:
                raise InputError(f"master has an empty or duplicate key on line {row.start}")
            master[key] = row
    group_rows: Dict[Key, List[Row]] = {}
    missing: List[Row] = []
    lengths = []
    for tag, tab in zip(("A", "B"), tables):
        rows = read_table(tab, tag, keys, delimiter)
        lengths.append(len(rows))
        for row in rows:
            key = row_key(row, keys)
            if key is None:
                missing.append(row)
            else:
                group_rows.setdefault(key, []).append(row)
    row_counts = dict.fromkeys(STATUS, 0)
    group_counts = dict.fromkeys(STATUS, 0)
    master_counts = dict.fromkeys(REFERENCE, 0)
    reasons = []
    warnings = []
    details = []
    overlap = 0
    exceptional = 0

    def add(state, relation, members, conflicts, changed, uncertain, ref, key):
        nonlocal exceptional
        row_counts[state] += len(members)
        group_counts[state] += 1
        master_counts[relation] += 1
        if state == "single" and relation in ("new", "no_reference"):
            return
        exceptional += 1
        if len(details) >= max_details:
            return
        item = dict(state=state, master=relation, rows=len(members),
                    sources=[r.ref() for r in members[:12]],
                    more_sources=max(0, len(members)-12), conflicts=conflicts,
                    changed=changed, unknown=uncertain)
        # Verbose diagnostics are bounded even for many narrow rows with very long headers.
        limits = {}
        for label in ("conflicts", "changed", "unknown"):
            if len(item[label]) > MAX_GROUP_COLUMNS:
                limits[label] = len(item[label]) - MAX_GROUP_COLUMNS
                item[label] = item[label][:MAX_GROUP_COLUMNS]
        if limits:
            item["more_columns"] = limits
        if ref:
            item["master_source"] = ref.ref()
        if show_keys:
            item["key"] = list(key) if key else None
        details.append(item)

    # Surface missing keys before the group summary so they cannot be lost in a long list.
    for row in missing:
        add("missing", "missing", [row], [], [], [], None, None)
    for key, members in group_rows.items():
        ref = master.get(key)
        if ref:
            overlap += 1
        state, conflicts, changed, uncertain = inspect_group(members, keys, ref)
        if ref:
            relation = "changed" if changed else "incomplete" if uncertain else "equal"
        else:
            relation = "no_reference" if reference is None else "new"
        add(state, relation, members, conflicts, changed, uncertain, ref, key)
    if missing:
        reasons.append("missing_key")
    if group_counts["conflict"]:
        reasons.append("conflicting_values")
    if master_counts["changed"]:
        reasons.append("different_from_master")
    if master_counts["incomplete"]:
        reasons.append("incomplete_master_comparison")
    if any(not n for n in lengths):
        warnings.append("header_only_source")
    if reference is not None and not master:
        warnings.append("header_only_master")
    if group_counts["repeat"] or group_counts["complementary"] or group_counts["conflict"]:
        warnings.append("repeated_keys")
    if overlap:
        warnings.append("existing_keys")
    total = sum(lengths)
    groups = sum(group_counts.values())
    if sum(row_counts.values()) != total or sum(master_counts.values()) != groups:
        raise RuntimeError("internal accounting failed")
    return dict(schema="keyaudit.v1", key_fields=list(keys), source_rows=lengths,
                incoming_rows=total, distinct_complete_keys=len(group_rows),
                extra_complete_rows=total-len(missing)-len(group_rows),
                groups=group_counts, rows=row_counts, master_groups=master_counts,
                master_rows=len(master) if reference is not None else None,
                master_only_keys=len(master)-overlap if reference is not None else None,
                review_reasons=reasons, warnings=warnings,
                details=details, omitted_groups=exceptional-len(details))


def read_local(s):
    if not Path(s).is_file():
        raise InputError("a supplied path is not a regular file")
    with open(s, "rb") as stream:
        data = stream.read(MAX_BYTES+1)
    if len(data) > MAX_BYTES:
        raise InputError("a supplied file exceeds the size limit")
    return data.decode("utf-8")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("csv", nargs="+", help="one or two UTF-8 CSV files")
    cli.add_argument("-k", "--key", action="append", required=True,
                     help="exact key header, repeat up to four times")
    cli.add_argument("-m", "--master", help="optional master CSV with unique nonblank keys")
    cli.add_argument("--delimiter", choices=["comma", "tab", "semicolon", "pipe"], default="comma")
    cli.add_argument("--show-keys", action="store_true", help="include key values in diagnostic JSON")
    cli.add_argument("--max-details", default=100, type=int, help="max exceptional groups shown")
    cli.add_argument("--fail-on", choices=["review", "repeat", "any", "never"], default="review",
                     help="exit 1 for review flags, repeated keys, either plus warnings, or neither")
    cli.add_argument("--version", action="version", version=VERSION)
    opts = cli.parse_args(argv)
    if not 1 <= len(opts.csv) <= 2:
        cli.error("expected one or two files")
    sep = {"comma": ",", "semicolon": ";", "tab": "\t", "pipe": "|"}[opts.delimiter]
    try:
        result = audit([read_local(p) for p in opts.csv], opts.key,
                       reference=read_local(opts.master) if opts.master else None,
                       delimiter=sep, show_keys=opts.show_keys, max_details=opts.max_details)
    except (InputError, OSError, UnicodeError) as error:
        reason = str(error) if isinstance(error, InputError) else "file is unreadable or is not UTF-8"
        print("keyaudit: " + reason, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=True))
    review = bool(result["review_reasons"])
    repeats = result["extra_complete_rows"] > 0
    policy = {"review": review, "repeat": repeats,
              "any": review or bool(result["warnings"]), "never": False}
    return int(policy[opts.fail_on])


if __name__ == "__main__":
    sys.exit(main())
