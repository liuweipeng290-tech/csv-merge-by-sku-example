# Merge two CSV files by SKU without losing a price conflict

Supplier A quotes **$8.40** for `0170`. Supplier B quotes **$8.10** for the same pack. Keeping the first row chooses a price based on file order. Dropping both duplicates also loses `0241`, where the two files fill in each other's blanks.

This small regression test exercises both situations. It also catches an existing SKU with a different price, a missing ID, a quoted comma, and a SKU used by two stores. All data is fictional.

[Supplier A](supplier-a.csv) · [Supplier B](supplier-b.csv) · [Existing catalog](master.csv) · [Expected new records](NEW.json) · [Audit by source line](AUDIT.csv)

## Check your own CSV files

[KeyAudit](KEYAUDIT.md) is a small MIT-licensed command-line tool for checking keys in one or two CSV files and an optional master. It supports composite keys, reports source lines and hides raw cell values by default. It runs locally with Python 3.9+ and no dependencies.

```sh
python3 -I keyaudit.py supplier-a.csv supplier-b.csv -k sku --master master.csv --fail-on never
python3 -I -B test_keyaudit.py
```

[Guide](KEYAUDIT.md) · [Source](keyaudit.py) · [Tests](test_keyaudit.py) · [License scope](LICENSE-KeyAudit.txt)

## Reproduce the result

Download and extract this repository. Run the following commands in the extracted directory with Python 3.9 or later. The [verifier](verify.py) uses the standard library and reads only the eight included data files. It makes no requests, changes no files, needs no key and cannot start a paid run.

```sh
python3 -I verify.py
python3 -I verify.py --choose a --show
python3 -I verify.py --choose b --show
```

The first command should print the following.

```text
Catalog: 13 inputs, 13 audit entries, 8 distinct nonblank SKUs
Automatic: 5 new, 1 unresolved, 2 protected, 1 blank-key row
Selected set: 5 rows. Replaying this set against itself: 0 new.
Two stores: SKU alone gives 1 new. Store + SKU gives 2 new.
PASS
```

With `--show`, stdout contains just a JSON array. The checks go to stderr. Choosing A appends the $8.40 row to that array, choosing B appends the $8.10 row. Both choices produce six rows. A mismatch exits with a nonzero status.

## Account for the 13 input rows

Count each CSV header as line 1. Four rows repeat a nonblank SKU and one row lacks a key. That leaves eight distinct keys. Five are ready, one needs a price decision and two already appear in the master.

| SKU | A line | B line | Master line | Decision |
| --- | ---: | ---: | ---: | --- |
| `0042` | 2 | — | 2 | Hold. The master says $4.70 and A says $4.50. |
| `0170` | 3 | 2 | — | Show both prices for review. |
| `0241` | 4 | 3 | — | Combine A's $2.90 price with B's case of 36. |
| `0901` | 5 | 4 | — | Keep one copy of the two identical records. |
| missing | 6 | — | — | Leave the record in the audit until someone identifies it. |
| `0110` | 7 | 6 | 3 | Already listed. |
| `1008` | 8 | — | — | Add the desk tray. |
| `0511` | — | 5 | — | Keep the comma inside the item name. |
| `0795` | — | 7 | — | Keep the leading zero. |

[REPORT.json](REPORT.json) records the decision and contributing rows for each group. The master-only ruler, `0811`, has no incoming row. The checker reconstructs the groups, compares the automatic output and traces all incoming records back to their original lines. It then uses that output as both source and master to check that a replay adds zero rows.

## When SKU alone fails

In the [second input](two-stores-input.json), store A has the two conflicting quotes above. Store B sells `0170` in a case of 24 at $7.95. Grouping by SKU alone holds all three rows. Grouping by `store,sku` isolates B's offer and still leaves A's price undecided.

The [expected two-store export](two-stores-expected.json) contains exactly `A,0241` and `B,0170`. Change a single price in [NEW.json](NEW.json) in a scratch copy and re-run the verifier to see it reject the result. Treat identifiers and decimal strings as text throughout.

## Try an interactive review

- [Compare the supplier quotes](https://merge-review.weipengliu.chatgpt.site/) and try the two decisions on the same fictional data.
- [Check keys in one or two CSVs locally](https://merge-review.weipengliu.chatgpt.site/csv-key-check/). This free tool finds conflicts in a browser without sending CSV rows to a server.
- [Merge Review on Apify](https://apify.com/weipeng_data/dataset-merge-review) is an optional hosted tool for CSV, JSON and Apify datasets. A completed packet costs USD 0.49, including successful examples and zero-new results. Check the current price and storage settings before running it.

The original verifier checks the fixed, single-line sample. KeyAudit also accepts quoted multiline fields. The hosted application is separate. Keep customer records and tokens out of public issues. The example and verifier were developed with AI assistance.
