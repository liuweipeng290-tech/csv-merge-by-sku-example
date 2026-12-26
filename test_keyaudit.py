# SPDX-License-Identifier: MIT
"""Run: python3 -I test_keyaudit.py. No network access or external packages."""
import csv
import importlib.util
import io
import json
import random
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE / "keyaudit.py"
spec = importlib.util.spec_from_file_location("keyaudit", TOOL)
ka = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ka
spec.loader.exec_module(ka)


def check(text, **kwargs):
    return ka.audit([text], ["id"], **kwargs)


class AuditTest(unittest.TestCase):
    def test_repeated_and_unique(self):
        r = check("id,n\n01,1\n01,1\n1,1")
        self.assertEqual(r["rows"]["repeat"], 2)
        self.assertEqual(r["groups"]["single"], 1)
        self.assertEqual(r["extra_complete_rows"], 1)
        self.assertEqual(r["details"][0]["sources"], [["A", 2, 2], ["A", 3, 3]])

    def test_preserve_whitespace_case_and_zero(self):
        r = check("id,x\nA,a\na,a\n A,a\nA ,a\n01,a\n1,a\n0,a\n  ,a")
        self.assertEqual(r["distinct_complete_keys"], 7)
        self.assertEqual(r["groups"]["missing"], 1)

    def test_disagreement_keeps_both(self):
        r = check("id,unit,case\n09,4.70,1\n09,4.7,2")
        self.assertEqual(r["groups"]["conflict"], 1)
        self.assertEqual(r["details"][0]["conflicts"], ["unit", "case"])
        self.assertEqual(r["review_reasons"], ["conflicting_values"])

    def test_complementary(self):
        r = ka.audit(["id,x\n1,2", "y,id\n4,1"], ["id"])
        self.assertEqual(r["groups"]["complementary"], 1)
        self.assertEqual(r["review_reasons"], [])

    def test_paired_blank_cells(self):
        r = check("id,x,y\n1,,\n1,,\n2,,9\n2,5,")
        self.assertEqual(r["groups"]["repeat"], 1)
        self.assertEqual(r["groups"]["complementary"], 1)

    def test_columns_can_reorder(self):
        r = ka.audit(["id,name,qty\n1,Box,7", "qty,id,name\n7,1,Box"], ["id"])
        self.assertEqual(r["groups"]["repeat"], 1)

    def test_tuples_avoid_separator_collision(self):
        r = ka.audit(["a,b,x\nA|,B,X\nA,|B,Y\n,B,Y\nB,,Y"], ["a", "b"])
        self.assertEqual(r["distinct_complete_keys"], 2)
        self.assertEqual(r["rows"]["missing"], 2)
        self.assertEqual(len(r["details"]), 2)

    def test_nested_quotes_and_crlf(self):
        r = check('\ufeffid,desc\r\nx,"string,\r\n""two"""\r\nx,string\r\n')
        self.assertEqual(r["details"][0]["sources"], [["A", 2, 3], ["A", 4, 4]])
        self.assertEqual(r["rows"]["conflict"], 2)

    def test_tab_semicolon_pipe(self):
        for sep in "\t;|":
            text = f'id{sep}x\n11{sep}"a{sep}b"\n11{sep}c'
            self.assertEqual(check(text, delimiter=sep)["rows"]["conflict"], 2)

    def test_unicode(self):
        r = ka.audit(["品号,材料\n甲,棉\n甲,丝\n乙,棉"], ["品号"])
        self.assertEqual(r["details"][0]["conflicts"], ["材料"])

    def test_redaction(self):
        r = check("id,data\nPRIVATE-KEY,SECRET-9\nPRIVATE-KEY,=A1\n,other",
                  reference="id,data\nPRIVATE-KEY,SENSITIVE")
        s = json.dumps(r)
        for v in ("PRIVATE-KEY", "SECRET-9", "=A1", "SENSITIVE", "other"):
            self.assertNotIn(v, s)

    def test_show_keys_only(self):
        r = check("id,detail\n01,private\n01,secret\n,x", show_keys=True)
        self.assertEqual([d["key"] for d in r["details"]], [None, ["01"]])
        self.assertNotIn("private", json.dumps(r))

    def test_master_groups(self):
        r = check("id,q\n01,17\n02,4\n03,3\n04,", reference="id,q\n01,17\n02,5\n04,6\n05,7")
        self.assertEqual(r["master_groups"],
                         dict(equal=1, changed=1, new=1, incomplete=1, no_reference=0, missing=0))
        self.assertEqual(r["master_only_keys"], 1)
        self.assertEqual(r["details"][1]["changed"], ["q"])
        self.assertEqual(r["details"][2]["unknown"], ["q"])
        self.assertEqual(r["details"][2]["master_source"], ["master", 4, 4])

    def test_conflict_and_master_are_independent(self):
        r = check("id,q\n01,1\n01,2", reference="id,q\n01,1")
        self.assertIn("repeated_keys", r["warnings"])
        self.assertEqual((r["groups"]["conflict"], r["master_groups"]["changed"]), (1, 1))
        self.assertEqual(r["rows"]["conflict"], 2)

    def test_incompatible_master_schema(self):
        r = check("id,x\n1,1", reference="id,y\n1,2")
        self.assertEqual(r["details"][0]["unknown"], ["y", "x"])

    def test_blank_rows_and_malformed_csv(self):
        for text in ["", "\ufeff", "\n", "id,x\n1", "id\n1,2", 'id,data\n1,"unclosed',
                     "id,data\n1,q\x00", "id\n\n", "id\n" + "x" * (ka.MAX_FIELD_CHARS+1)]:
            with self.subTest(text=text[:25]), self.assertRaises(ka.InputError):
                check(text)

    def test_headers(self):
        for text in ["id,id\nx,x\n", "ID,x\n1,x", "id,\n1,0", "id, detail\n1,x", " id\n1"]:
            with self.subTest(text=text), self.assertRaises(ka.InputError):
                check(text)

    def test_bad_keys_and_limits(self):
        for keys in [[], ["id", "id"], ["x", "id"], ["a", "b", "c", "d", "e"], "id"]:
            with self.assertRaises(ka.InputError):
                ka.audit(["id\n1"], keys)
        for v in [True, -1, ka.MAX_RECORDS+1]:
            with self.assertRaises(ka.InputError):
                check("id\n1", max_details=v)
        for inputs in [[], ["id"]*3, "id\n1"]:
            with self.assertRaises(ka.InputError):
                ka.audit(inputs, ["id"])

    def test_bad_master_fails_closed(self):
        for master in ["id\nA\nA", "id,n\n,1", "id,n\n    ,1", "ID\n1"]:
            with self.assertRaises(ka.InputError):
                check("id\nb", reference=master)

    def test_header_only(self):
        r = check("id\n", reference="id")
        self.assertEqual(r["warnings"], ["header_only_source", "header_only_master"])
        self.assertEqual(r["master_only_keys"], 0)

    def test_bounded_details(self):
        text = "id,x\n" + "SKU,a\n"*18 + "second,x\nsecond,y\n"
        r = check(text, max_details=1)
        self.assertEqual(r["omitted_groups"], 1)
        self.assertEqual(len(r["details"][0]["sources"]), 12)
        self.assertEqual(r["details"][0]["more_sources"], 6)
        self.assertEqual(r["rows"]["conflict"], 2)
        self.assertEqual(check(text, max_details=0)["omitted_groups"], 2)

    def test_wide_conflict(self):
        n = 60
        text = "id," + ",".join("col"+str(i) for i in range(n))
        r = check(text + "\nx" + ",a"*n + "\nx" + ",b"*n)
        self.assertEqual(len(r["details"][0]["conflicts"]), ka.MAX_GROUP_COLUMNS)
        self.assertEqual(r["details"][0]["more_columns"], {"conflicts": n-ka.MAX_GROUP_COLUMNS})

    def test_random_accounting(self):
        rng = random.Random(731)
        for _ in range(125):
            out = io.StringIO(newline="")
            writer = csv.writer(out)
            writer.writerow(["id", "attr"])
            ids = []
            for i in range(rng.randint(1, 55)):
                key = rng.choice(["", "x", "xy", "001", "1", "a,b", "a\nb", 'a"b', "成"])
                writer.writerow([key, rng.choice(["a", "b", "", "quoted,text"])])
                ids.append(key)
            r = check(out.getvalue())
            complete = Counter(i for i in ids if i)
            self.assertEqual(sum(r["rows"].values()), len(ids))
            self.assertEqual(r["rows"]["missing"], ids.count(""))
            self.assertEqual(r["distinct_complete_keys"], len(complete))
            self.assertEqual(r["extra_complete_rows"], sum(n-1 for n in complete.values()))
            self.assertEqual(sum(r["groups"].values()), sum(r["master_groups"].values()))

    def test_cli_policy_and_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private-client-name.csv"

            def run(data, policy, expected):
                path.write_bytes(data)
                r = subprocess.run([sys.executable, "-I", str(TOOL), str(path), "-k", "id",
                                    "--fail-on", policy], capture_output=True, text=True, timeout=10)
                self.assertEqual(r.returncode, expected, r.stderr)
                self.assertEqual(data, path.read_bytes())
                self.assertNotIn("private-client", r.stdout + r.stderr)
                self.assertNotIn("CellValue", r.stdout + r.stderr)
                if expected == 2:
                    self.assertTrue(r.stderr)
                    self.assertFalse(r.stdout)
                else:
                    self.assertEqual(json.loads(r.stdout)["schema"], "keyaudit.v1")

            for policy, expected in [("any", 1), ("review", 0), ("never", 0), ("repeat", 1)]:
                run(b"id,v\n1,CellValue\n1,CellValue", policy, expected)
            run(b"id,v\n1,CellValue\n1,Other", "review", 1)
            run(b"id,v\n1,CellValue\n1,Other", "never", 0)
            run(b"id,v\n,CellValue", "repeat", 0)
            run(b"id,v\n2,CellValue", "any", 0)
            run(b"id\n\xff", "never", 2)
            run(b"id,v\n2,CellValue,other", "review", 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
