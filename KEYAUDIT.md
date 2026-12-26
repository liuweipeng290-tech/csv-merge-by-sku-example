# KeyAudit · inspect the keys before joining two CSVs

A small, local Python 3.9+ utility for checking a catalog, order export or other delimited file. It reads one or two inputs and an optional reference table, compares **exact strings**, and prints a JSON audit. It never writes to the inputs, imports into a shop, uploads a file or uses an API. Only Python's standard library is needed.

Download [keyaudit.py](keyaudit.py) and [test_keyaudit.py](test_keyaudit.py) from this directory or use GitHub's Download ZIP. The code and this guide are available under the [MIT license](LICENSE-KeyAudit.txt). Check the license scope before reusing other files.

## A 30-second example

From a copy of the [full example repository](https://github.com/liuweipeng290-tech/csv-merge-by-sku-example), run the check on the three fictional exports.

```sh
python3 -I keyaudit.py supplier-a.csv supplier-b.csv -k sku --master master.csv --show-keys
```

The output is a JSON document. This fixture is deliberately messy, so the command exits with **1**. To save a report regardless of review flags, add `--fail-on never` and redirect stdout to a **new** file. Never redirect onto an input file.

| Signal | What to check |
| --- | --- |
| 13 input rows | Seven from A and six from B. The blank SKU is still counted. |
| 8 complete keys | Four more rows repeat a complete key. |
| 1 conflict | A line 3 and B line 2 give different prices for 0170. |
| 1 changed master match | For 0042, the incoming price differs from master line 2. |
| 1 complementary group | A line 4 supplies a price and B line 3 supplies a case size for 0241. |
| 1 master-only key | The previous table contains one product missing from both files. |

A conflict is a disagreement between nonempty values. An incoming conflict and a mismatch with the master are counted independently. A key marked `new` only means the master lacks it. Resolve conflicts first.

## Use your files

```sh
python3 -I keyaudit.py catalog.csv -k sku --fail-on repeat
python3 -I keyaudit.py north.csv south.csv -k store -k sku --master existing.csv
python3 -I keyaudit.py orders.tsv --delimiter tab -k order_id --max-details 5
```

Each key option is one exact header. To include commas in a header, quote the whole shell argument. Key fields form a tuple, so a delimiter inside an ID cannot join two unrelated records. Values are case-sensitive. `01`, `1` and ` 1` are distinct. If any key field is empty or entirely whitespace, that row stays separate. Blank non-key cells mean unknown. Nonempty cells are compared as written, including spaces and the number of decimal places.

The optional master must have unique, complete keys. A master with ambiguous keys makes the program exit 2. CSV headers may be reordered. Non-key columns that appear in only one source contribute to a complementary group. In master comparisons, missing information appears in `unknown`. The CLI checks key consistency and does not validate accounting totals or identify a correct price.

## Read the JSON

The `keyaudit.v1` report has two ways to count the input. `rows` counts CSV records by outcome. `groups` counts each complete key once and each missing-key record separately. A quoted field can span several lines. `sources` gives the input label, first physical line and last physical line, with the header starting at 1.

- `single` means exactly one incoming record has that complete key.
- `repeat` means each row in the group has the same header-to-value mapping.
- `complementary` means rows differ but every column has at most one distinct nonempty value.
- `conflict` means at least one column has two or more nonempty values that disagree.
- `missing` means that the key is incomplete.

`master_groups` uses a second classification. Each group is equal, changed, incomplete, new, missing its key or evaluated without a master. If both changed and unknown columns occur, the group counts as changed and both lists are available.

Details cover all missing keys, all repeated keys and every match with the master. New single rows are counted but omitted from the details. The default report includes 100 detailed groups at most, 12 source spans per group and 48 column names per list. Check `omitted_groups`, `more_sources` and `more_columns` when a list is truncated. Summary counts always cover the whole accepted input.

## Exit codes

| Option | Exit 1 when |
| --- | --- |
| `--fail-on review` (default) | Missing keys, conflicting nonempty values, or changed/incomplete master comparisons occur. |
| `--fail-on repeat` | At least one complete incoming key occurs more than once. Other flags are still in JSON. |
| `--fail-on any` | A review reason or warning appears, including existing keys, repeated keys or header-only files. |
| `--fail-on never` | No review condition changes the exit status. |

Exit 0 means the selected policy passed. Exit 2 means invalid arguments, unreadable files, invalid CSV structure or unsupported input. An invalid input does not produce a partial JSON report.

## Limits and privacy

- Use UTF-8, with or without a leading BOM. Delimiters are comma, tab, semicolon and pipe. All files in one check use the same delimiter. Quoted commas and quoted newlines work.
- Per file the limits are 8 MiB, 50,000 data records, 256 columns, 650,000 data cells and 120,000 characters per field. Use 1–4 key columns. The maximum `--max-details` is 1,000.
- Empty, padded, duplicate, very long and control-character headers are rejected. Blank physical records and rows of the wrong width are rejected.
- The default output includes header names, row numbers and counts. File paths and cell values are omitted. `--show-keys` prints complete key values. Even a redacted report can reveal business structure. Keep files, logs and reports private.
- This is a diagnostic utility. It does not produce merged files. Never paste production data into public issues.

## Reproduce tests and contribute

Run `python3 -I -B test_keyaudit.py`. The tests create temporary files for the CLI and use a fixed seed for 125 generated tables. They cover composite keys, Unicode, multiline input, malformed rows, contradictory supplier prices, missing master fields, status-code behavior and value suppression. The tests need no internet connection.

For a bug report, include your Python version, the chosen options, two or three invented rows, the expected classification and the actual result. For a change, include a focused regression test. Keep the default output free of row values. Breaking changes to the JSON format need a new schema version.

Version 1.0.0 is the first release of the general checker. Its open-source scope is defined in [LICENSE-KeyAudit.txt](LICENSE-KeyAudit.txt). The original [fixed example](https://github.com/liuweipeng290-tech/csv-merge-by-sku-example#reproduce-the-result) is a separate check on a specific catalog result. This project is maintained with AI assistance by [Weipeng Liu](https://github.com/liuweipeng290-tech).
