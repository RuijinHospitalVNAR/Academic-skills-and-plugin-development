import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import hotspots as h

EX = ROOT/"examples"/"mc4r"


class TestPanel(unittest.TestCase):
    def setUp(self):
        self.cfg = h.config(EX/"panel.json")
        self.rows = list(h.read_tsv(EX/"contacts.tsv", h.CONTACT))

    def test_example_integrity(self):
        snapshot = json.loads((EX / "snapshot.json").read_text(encoding="utf-8"))
        for name in ("panel", "mutations", "contacts", "reported", "decisions"):
            self.assertEqual(h.sha(EX / (name + (".json" if name == "panel" else ".tsv"))), snapshot[name])
        with (EX / "decisions.tsv").open(encoding="utf-8") as f:
            reader = csv.DictReader(f, delimiter="\t")
            fields = (ROOT / "references/decision-template.tsv").read_text(encoding="utf-8").strip().split("\t")
            self.assertEqual(reader.fieldnames, fields)
            entries = list(reader)
        self.assertEqual(len(entries), 16)
        for row in entries:
            self.assertTrue(all(row.values()))
            self.assertIn(row["reference_site"], self.cfg["sites"])
        self.assertEqual({r["role"] for r in entries if r["reference_site"] == "Y268"}, {"定位", "亚型识别"})

    def test_mc4r_snapshot(self):
        results = list(h.summarize(self.cfg, self.rows, pool=True))
        index = {(a["site"], a["action"], a["cutoff_A"]): a for a in results}
        for site in "E100 I104 D126 H264 Y268 F284".split():
            for action, n in (("agonist", 10), ("antagonist", 3)):
                self.assertEqual(index[site, action, 4]["contacts"], n)
        for site, group, cut, hits in [("L133", "agonist", 4, 8), ("W258", "agonist", 5, 0),
                                       ("W258", "antagonist", 4, 0), ("W258", "antagonist", 4.5, 3),
                                       ("F261", "agonist", 4, 9)]:
            self.assertEqual(index[site, group, cut]["contacts"], hits)
        self.assertEqual(index["W258", "antagonist", 4.5]["series_any"], 1)
        self.assertEqual(index["N97", "antagonist", 4]["measured"], 0)
        self.assertEqual(index["N97", "antagonist", 4]["excluded"], 3)
        self.assertEqual(index["D122", "agonist", 4]["measured"], 9)

    def test_separate_effector_and_source(self):
        self.cfg["structures"][0]["source"] = "prediction"
        groups = list(h.summarize(self.cfg, self.rows))
        self.assertEqual(sorted(r["measured"] for r in groups if r["site"] == "L133"
                                and r["cutoff_A"] == 4), [1, 1, 3, 8])

    def test_bad_distance(self):
        for val in ("", "nan", "inf", "-1", "0"):
            self.rows[0]["distance_A"] = val
            with self.assertRaises(ValueError):
                list(h.summarize(self.cfg, self.rows))

    def test_duplicate_and_missing(self):
        for rows in [self.rows[1:], self.rows+self.rows[:1]]:
            with self.assertRaises(ValueError):
                list(h.summarize(self.cfg, rows))

    def test_no_wt_imputation(self):
        self.rows[0]["observed"] = "G"
        with self.assertRaises(ValueError):
            list(h.summarize(self.cfg, self.rows))

    def test_config_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"bad.json"
            for key, vals in (("cutoffs_A", [0, 1]), ("cutoffs_A", [4, 4]),
                              ("sites", ["A9", "D9"]), ("structures", self.cfg["structures"]*2)):
                p.write_text(json.dumps(dict(self.cfg, **{key: vals})))
                with self.assertRaises(ValueError):
                    h.config(p)
            p.write_text('{"sites":1,"sites":2}')
            with self.assertRaises(ValueError):
                h.config(p)

    def test_mutations(self):
        rows = list(h.mutation_rows(h.read_tsv(EX/"mutations.tsv", h.MUT)))
        self.assertEqual(len(rows), 144)
        vals = {r["ligand"]: r["EC50_mut_over_wt"] for r in rows if r["variant"] == "D126A"}
        self.assertEqual(vals["alpha-MSH"], "ND")
        self.assertAlmostEqual(float(vals["THIQ"]), 177.828, places=3)
        for bad in ("NaN", "inf", "arbitrary"):
            with self.assertRaises(ValueError):
                list(h.mutation_rows([dict(rows[0], mut_pEC50=bad)]))
        with self.assertRaises(ValueError):
            list(h.mutation_rows([rows[0], rows[0]]))

    def test_cli_and_existing_output(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)/"out"
            cmd = [sys.executable, str(ROOT/"scripts"/"hotspots.py"), "--panel", str(EX/"panel.json"),
                   "--contacts", str(EX/"contacts.tsv"), "--out", str(d)]
            subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual(json.loads((d/"audit.json").read_text())["excluded_rows"], 9)
            self.assertFalse((d/"geometry.tsv").exists())
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)


class TestCoordinates(unittest.TestCase):
    def setUp(self):
        try:
            import geometry
        except ModuleNotFoundError as e:
            if e.name not in {"gemmi", "numpy"}:
                raise
            self.skipTest("coordinate dependencies unavailable")
        self.g = geometry

    def test_fit(self):
        np = self.g.np
        src = np.array([[1., 0, 0], [0, 0, 1], [0, 1, 0], [0, -1, 1]])
        dst = src[:, [1, 2, 0]] + [1, 3, 7]
        rot, shift, rms = self.g.fit(src, dst)
        # SVD roundoff at a zero coordinate varies across NumPy/LAPACK builds.
        np.testing.assert_allclose(src @ rot + shift, dst, rtol=0, atol=1e-12)
        self.assertLess(rms, 1.e-10)
        with self.assertRaises(ValueError):
            self.g.fit(np.zeros((4, 3)), dst)

    def test_synthetic_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"tiny.pdb"
            lines = []
            for j, (name, x, res, chain, seq) in enumerate([
                ("N", 0, "ALA", "A", 7), ("CA", 1, "ALA", "A", 7),
                ("C", 2, "ALA", "A", 7), ("O", 3, "ALA", "A", 7),
                ("CB", 4, "ALA", "A", 7), ("C1", 8, "LIG", "A", 99),
                ("H1", 5, "LIG", "A", 99), ("O", 5, "HOH", "A", 100)
            ], 1):
                kind = "ATOM" if seq == 7 else "HETATM"
                lines.append(f"{kind:6}{j:5} {name:^4} {res} {chain}{seq:4}    {x:8.3f}{0:8.3f}{0:8.3f}"
                             f"{1:6.2f}{20:6.2f}          {name[0]:>2}\n")
            p.write_text("".join(lines)+"END\n")
            case = {"file":p.name, "chain":"A", "id":"case", "map":{"A1":"7"},
                    "partner":{"chain":"A", "name":"LIG", "seqid":"99"}}
            cfg = {"structures":[case], "sites":["A1", "G2"]}
            rows, _, _ = self.g.measure(cfg, p.parent)
            self.assertEqual(rows[0]["distance_A"], 4.)
            self.assertEqual(rows[1]["status"], "missing")
            case["partner"] = {"chain": "A"}
            with self.assertRaises(ValueError):
                self.g.measure(cfg, p.parent)


if __name__ == "__main__":
    unittest.main()
