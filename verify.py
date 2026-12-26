"""Check two synthetic CSV merge fixtures with Python's standard library.

Reads only the named fixture files next to this script. No uploads or writes.
"""
import argparse
import csv
import io
import json
import sys
from contextlib import redirect_stdout
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
COLUMNS = ["sku", "item", "price_usd", "case_size"]
SOURCES = ("CSV 1", "CSV 2", "Master CSV")
GOLD = {
    "0042": "EXISTING_DIFF", "0170": "REVIEW", "0241": "MERGED",
    "0901": "MERGED", "": "MISSING_KEY", "0110": "EXISTING",
    "1008": "READY", "0511": "READY", "0795": "READY",
}


def check(ok, problem):
    if not ok:
        raise ValueError(problem)


def same(found, expected, label):
    # Comparing serialized objects also distinguishes numeric fields from booleans.
    if json.dumps(found, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("mismatch in " + label)


def read(name):
    return (BASE / name).read_text(encoding="utf-8-sig")


def table(text, columns):
    # Fixture records occupy one physical line, including when fields contain commas.
    reader = csv.DictReader(io.StringIO(text), strict=True)
    same(reader.fieldnames, columns, "CSV headers")
    result = []
    for row in reader:
        check(None not in row and None not in row.values(), "wrong CSV row length")
        result.append(row)
    return result


def split_groups(incoming, master, keys):
    """Small reference policy for this example, using exact strings only."""
    def key(row):
        return tuple(row[c] for c in keys)

    grouped = defaultdict(list)
    for row in incoming:
        # Retain each blank key as its own exception, never a merge candidate.
        k = key(row)
        if all(k):
            grouped[k].append(row)
    existing = {key(row): row for row in master}
    check(len(existing) == len(master) and all(all(k) for k in existing),
          "bad or duplicate master key")
    accepted, blocked, existing_keys = [], {}, set()
    for k, rows in grouped.items():
        if k in existing:
            existing_keys.add(k)
            continue
        values = {field: {r[field] for r in rows if r[field]} for field in rows[0]}
        conflicts = [c for c, choices in values.items() if len(choices) > 1]
        if conflicts:
            blocked[k] = conflicts
        else:
            accepted.append({c: next(iter(v), "") for c, v in values.items()})
    return accepted, blocked, existing_keys


def catalog(choice):
    a, b, master = (table(read(name), COLUMNS) for name in
                    ("supplier-a.csv", "supplier-b.csv", "master.csv"))
    same([len(a), len(b), len(master)], [7, 6, 3], "fixture lengths")
    incoming = a + b
    ready, conflicts, protected = split_groups(incoming, master, ["sku"])
    same(conflicts.get(("0170",)), ["price_usd"], "price conflict")
    check(len(conflicts) == 1, "unexpected conflicts")
    check(protected == {("0042",), ("0110",)}, "expected two protected keys")
    same([r["sku"] for r in ready], ["0241", "0901", "1008", "0511", "0795"],
         "automatic SKU order, including leading zeros")
    same(ready[0], dict(sku="0241", item="Brush pen", price_usd="2.90", case_size="36"),
         "complementary fields")
    check(ready[3]["item"] == "Sketchbook, large", "quoted comma")
    same([r["price_usd"] for r in incoming if r["sku"] == "0170"],
         ["8.40", "8.10"], "both quotes")
    same(json.loads(read("NEW.json")), ready, "NEW.json")

    report = json.loads(read("REPORT.json"))
    same(report["schema"], "merge-review.report.v1", "schema")
    same([report["keys"], report["columns"], report["foldCase"], report["demo"]],
         [["sku"], COLUMNS, False, True], "fixture settings")
    same(report["inputs"], [dict(name=s, role="master" if i == 2 else "incoming",
                                count=len(data))
                            for i, (s, data) in enumerate(zip(SOURCES, (a, b, master)))],
         "source labels and row counts")

    # Derive every expected report row and audit entry from the three source files.
    by_sku = defaultdict(list)
    for i, (source, rows) in enumerate(zip(SOURCES, (a, b, master))):
        for line, row in enumerate(rows, start=2):
            if i == 2 and (row["sku"],) not in protected:
                continue
            by_sku[row["sku"]].append(dict(line=line, values=row, source=source,
                                           role="master" if i == 2 else "incoming"))
    same(list(by_sku), list(GOLD), "group order")
    groups, audit = [], []
    by_id = {row["sku"]: row for row in ready}
    for index, (sku, status) in enumerate(GOLD.items(), start=1):
        group = "G%06d" % index
        lines = by_sku[sku]
        fields = [f for f in COLUMNS if len({r["values"][f] for r in lines
                                             if r["values"][f]}) > 1]
        same(fields, ["price_usd"] if sku in ("0170", "0042") else [],
             "conflicting columns in " + group)
        groups.append(dict(id=group, key=[sku], status=status, fields=fields,
                           result=by_id.get(sku), rows=lines))
        audit.extend(dict(group=group, status=status, source=r["source"],
                          line=str(r["line"]), fields=",".join(fields))
                     for r in lines if r["role"] == "incoming")
    same(report["groups"], groups, "REPORT.json groups and source references")
    same(table(read("AUDIT.csv"), ["group", "status", "source", "line", "fields"]),
         audit, "AUDIT.csv trace")
    counts = Counter(r["sku"] for r in incoming if r["sku"])
    summary = dict(mode="EXAMPLE", status="CHECK_REVIEW", incomingRows=len(incoming),
                   masterRows=len(master), masterMatchedRows=len(protected),
                   masterOnlyRows=len(master)-len(protected), readyRows=len(ready),
                   mergedGroups=sum(v == "MERGED" for v in GOLD.values()),
                   duplicates=sum(v-1 for v in counts.values()), reviewGroups=len(conflicts),
                   existingGroups=len(protected), existingDifferences=1,
                   missingKeyRows=sum(not r["sku"] for r in incoming))
    same(report["summary"], summary, "summary")
    check(len(audit) == len(incoming) == 13, "one audit entry for every incoming row")
    check(len(counts) == 8 and summary["duplicates"] == 4, "incoming key counts")

    rows = list(ready)
    if choice:
        source = a if choice == "a" else b
        rows.append(next(row for row in source if row["sku"] == "0170"))
        print("Illustrative choice %s: SKU 0170 at USD %s" %
              (choice.upper(), rows[-1]["price_usd"]))
    replay = split_groups(rows, rows, ["sku"])
    check(not replay[0] and not replay[1] and len(replay[2]) == len(rows),
          "repeating accepted rows against themselves should add zero")
    print("Catalog: 13 inputs, 13 audit entries, 8 distinct nonblank SKUs")
    print("Automatic: 5 new, 1 unresolved, 2 protected, 1 blank-key row")
    print("Selected set: %d rows. Replaying this set against itself: 0 new." % len(rows))
    return rows


def two_stores():
    data = json.loads(read("two-stores-input.json"))
    columns = ["store", "sku", "item", "price", "case_size"]
    keys = data["keyFields"].split(",")
    same(keys, ["store", "sku"], "store-specific key")
    rows = table(data["csvOne"], columns) + table(data["csvTwo"], columns)
    master = table(data["masterCsv"], ["store", "sku", "price"])
    check(len(rows) == 6 and len(master) == 1, "two-store example row counts")
    narrow, wrong, _ = split_groups(rows, master, ["sku"])
    good, review, protected = split_groups(rows, master, keys)
    same([r["sku"] for r in narrow], ["0241"], "overly broad grouping")
    same(wrong[("0170",)], ["store", "price", "case_size"], "store collision")
    same(review[("A", "0170")], ["price"], "Store A still needs a decision")
    check(len(review) == 1 and protected == {("A", "0042")}, "store-specific groups")
    same(good, json.loads(read("two-stores-expected.json")), "two-store export")
    same([(row["store"], row["sku"]) for row in good],
         [("A", "0241"), ("B", "0170")], "store-specific keys")
    check(not split_groups(good, good, keys)[0], "repeating two-store export")
    print("Two stores: SKU alone gives 1 new. Store + SKU gives 2 new.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--choose", choices=["a", "b"],
                        help="simulate accepting one supplier's quote for 0170")
    parser.add_argument("--show", action="store_true", help="emit just the selected JSON on stdout, with checks on stderr")
    args = parser.parse_args()
    try:
        with redirect_stdout(sys.stderr if args.show else sys.stdout):
            rows = catalog(args.choose)
            two_stores()
            print("PASS")
    except (ValueError, OSError, KeyError, TypeError, IndexError, csv.Error) as error:
        parser.exit(1, "FAIL: %s\n" % error)
    if args.show:
        print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
