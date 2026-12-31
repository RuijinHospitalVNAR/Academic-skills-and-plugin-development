import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hotspots as h
import compile_hotspot_inputs as c

EX = ROOT / "examples" / "mc4r"


class CompileDraftTests(unittest.TestCase):
    def setUp(self):
        self.panel = {
            "target": "TARGET_HUMAN",
            "uniprot_id": "P00001",
            "species": "human",
            "construct_id": "construct-1",
            "sites": ["A11", "G22"],
            "cutoffs_A": [4, 4.5],
            "structures": [{
                "id": "caseA", "pdb_id": "CASE", "file": "caseA.cif",
                "ligand_name": "ligand-A", "ligand_family": "series-A",
                "function_class": "agonist", "state": "active", "transducer": "Gs",
                "source": "experiment", "chain": "R", "partner": {"chain": "L"},
                "map": {"A11": "34A", "G22": "45"}, "resolution": "2.0",
                "doi": "10.0000/example", "figure_or_table": "Fig. 1",
                "notes": "synthetic contract fixture",
            }],
        }
        self.mutation = {
            "target": "TARGET_HUMAN", "position": "11", "wt_aa": "A", "mut_aa": "G",
            "assay_type": "cAMP", "ligand": "ligand-A", "wt_pEC50": "8.0",
            "mut_pEC50": "7.0", "surface_expr_pct_wt": "98±8", "span_pct": "",
            "affinity_fold_change": "1.2", "source_doi": "10.0000/example",
            "figure_or_table": "Table 1", "notes": "synthetic contract fixture",
        }
        identity = {
            "target": "TARGET_HUMAN", "uniprot_id": "P00001", "species": "human",
            "construct_id": "construct-1", "structure_id": "caseA", "author_chain": "R",
            "mapping_status": "verified", "evidence": "synthetic map fixture",
            "notes": "synthetic contract fixture; not biological validation",
        }
        self.numbering = [
            dict(identity, reference_site="A11", reference_aa="A",
                 author_residue_id="34A", observed_aa="A"),
            dict(identity, reference_site="G22", reference_aa="G",
                 author_residue_id="45", observed_aa="G"),
        ]

    def write_panel(self, root, value=None):
        path = root / "structure_panel.draft.json"
        path.write_text(json.dumps(value or self.panel, ensure_ascii=False), encoding="utf-8")
        return path

    def write_mutations(self, root, rows=None, fields=None):
        path = root / "mutations.draft.tsv"
        fields = fields or list(c.DRAFT_MUT)
        rows = rows or [self.mutation]
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, delimiter="\t", lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        return path

    def write_numbering_map(self, root, rows=None):
        path = root / "numbering_map.tsv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=c.NUMBERING_MAP,
                                    delimiter="\t", lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows if rows is not None else self.numbering)
        return path

    def test_rich_draft_compilation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            panel = self.write_panel(root)
            mutations = self.write_mutations(root)
            audit = c.compile_inputs(panel, root / "compiled", mutations)
            cfg = h.config(root / "compiled" / "panel.json")
            structure = cfg["structures"][0]
            self.assertEqual(structure["entry"], "CASE")
            self.assertEqual(structure["target"], "TARGET_HUMAN")
            self.assertEqual(structure["ligand"], "ligand-A")
            self.assertEqual(structure["series"], "series-A")
            self.assertEqual(structure["action"], "agonist")
            self.assertEqual(structure["effector"], "Gs")
            rows = list(h.read_tsv(root / "compiled" / "mutations.tsv", h.MUT))
            self.assertEqual(rows[0]["variant"], "A11G")
            self.assertEqual(rows[0]["source"], "10.0000/example#Table 1")
            self.assertEqual(rows[0]["span_pct"], "")
            checked = list(h.mutation_rows(rows))
            self.assertEqual(float(checked[0]["EC50_mut_over_wt"]), 10.0)
            with (root / "compiled" / "provenance_map.tsv").open(encoding="utf-8") as handle:
                provenance = list(csv.DictReader(handle, delimiter="\t"))
            self.assertEqual(len(provenance), 2)
            self.assertEqual(provenance[0]["uniprot_id"], "P00001")
            self.assertEqual(provenance[1]["affinity_fold_change"], "1.2")
            self.assertEqual(audit["counts"]["mutations"], 1)

    def test_combination_variant(self):
        row = dict(self.mutation, position="11/22", wt_aa="A/G", mut_aa="G/A")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            c.compile_inputs(self.write_panel(root), root / "out", self.write_mutations(root, [row]))
            rows = list(h.read_tsv(root / "out" / "mutations.tsv", h.MUT))
            self.assertEqual(rows[0]["variant"], "A11G/G22A")

    def test_missing_expression_is_not_imputed(self):
        row = dict(self.mutation, surface_expr_pct_wt="")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            c.compile_inputs(self.write_panel(root), root / "out", self.write_mutations(root, [row]))
            rows = list(h.read_tsv(root / "out" / "mutations.tsv", h.MUT))
            self.assertEqual(rows[0]["expression_pct"], "")

    def test_wt_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            row = dict(self.mutation, wt_aa="C")
            with self.assertRaisesRegex(ValueError, "WT mismatch"):
                c.compile_inputs(self.write_panel(root), root / "out", self.write_mutations(root, [row]))

    def test_missing_source_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            row = dict(self.mutation, source_doi="")
            with self.assertRaisesRegex(ValueError, "source_doi"):
                c.compile_inputs(self.write_panel(root), root / "out", self.write_mutations(root, [row]))

    def test_unrecognized_extra_column_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            row = dict(self.mutation, emax_pct_wt="110")
            fields = list(c.DRAFT_MUT) + ["emax_pct_wt"]
            with self.assertRaisesRegex(ValueError, "unrecognized header"):
                c.compile_inputs(self.write_panel(root), root / "out",
                                 self.write_mutations(root, [row], fields))

    def test_numbering_map_compilation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            numbering = self.write_numbering_map(root)
            audit = c.compile_inputs(self.write_panel(root), root / "out",
                                     numbering_map_path=numbering)
            with (root / "out" / "numbering_validation.tsv").open(encoding="utf-8") as handle:
                reader = csv.DictReader(handle, delimiter="\t")
                rows = list(reader)
            self.assertEqual(reader.fieldnames, list(c.NUMBERING_MAP))
            self.assertEqual([row["author_residue_id"] for row in rows], ["34A", "45"])
            self.assertIn("numbering_map", audit["inputs"])
            self.assertIn("numbering_validation.tsv", audit["outputs"])
            self.assertEqual(audit["numbering"], {
                "rows": 2,
                "status_counts": {"verified": 2, "substituted": 0, "missing": 0, "unresolved": 0},
            })
            self.assertEqual(set(audit["counts"]),
                             {"structures", "sites", "mutations", "provenance_records"})

    def test_numbering_author_residue_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            row = dict(self.numbering[0], author_residue_id="34")
            with self.assertRaisesRegex(ValueError, "author_residue_id mismatch"):
                c.compile_inputs(self.write_panel(root), root / "out",
                                 numbering_map_path=self.write_numbering_map(
                                     root, [row, self.numbering[1]]))
            self.assertFalse((root / "out").exists())

    def test_numbering_chain_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            row = dict(self.numbering[0], author_chain="L")
            with self.assertRaisesRegex(ValueError, "author_chain mismatch"):
                c.compile_inputs(self.write_panel(root), root / "out",
                                 numbering_map_path=self.write_numbering_map(
                                     root, [row, self.numbering[1]]))

    def test_numbering_incomplete_coverage_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(ValueError, "incomplete numbering coverage: missing 1"):
                c.compile_inputs(self.write_panel(root), root / "out",
                                 numbering_map_path=self.write_numbering_map(root, self.numbering[:1]))

    def test_numbering_substitution_and_disguised_replacement(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            row = dict(self.numbering[0], observed_aa="V", mapping_status="substituted")
            audit = c.compile_inputs(self.write_panel(root), root / "out",
                                     numbering_map_path=self.write_numbering_map(
                                         root, [row, self.numbering[1]]))
            self.assertEqual(audit["numbering"]["status_counts"]["substituted"], 1)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            row = dict(self.numbering[0], observed_aa="V", mapping_status="verified")
            with self.assertRaisesRegex(ValueError, "verified mapping requires"):
                c.compile_inputs(self.write_panel(root), root / "out",
                                 numbering_map_path=self.write_numbering_map(
                                     root, [row, self.numbering[1]]))

    def test_numbering_invalid_status_and_duplicate_rejected(self):
        cases = []
        invalid = dict(self.numbering[0], mapping_status="guess")
        cases.append(("invalid mapping_status", [invalid, self.numbering[1]]))
        cases.append(("duplicate structure/site", self.numbering + [dict(self.numbering[0])]))
        for message, rows in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                with self.assertRaisesRegex(ValueError, message):
                    c.compile_inputs(self.write_panel(root), root / "out",
                                     numbering_map_path=self.write_numbering_map(root, rows))

    def test_source_registry_and_existing_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            registry = root / "source_registry.tsv"
            with registry.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=c.SOURCE_REGISTRY,
                                        delimiter="\t", lineterminator="\n")
                writer.writeheader()
                writer.writerow({"source_id": "S1", "doi": "10.0000/example"})
            out = root / "out"
            audit = c.compile_inputs(self.write_panel(root), out, source_registry_path=registry)
            self.assertIn("source_registry", audit["inputs"])
            self.assertIn("source_registry.tsv", audit["outputs"])
            self.assertTrue((out / "source_registry.tsv").is_file())
            self.assertEqual(audit["source_registry"], {"rows": 1})
            with self.assertRaisesRegex(ValueError, "output exists"):
                c.compile_inputs(root / "structure_panel.draft.json", out)

    def test_conflicting_aliases_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bad_panel = json.loads(json.dumps(self.panel))
            bad_panel["structures"][0]["ligand"] = "ligand-OTHER"
            with self.assertRaisesRegex(ValueError, "conflicting alias"):
                c.compile_inputs(self.write_panel(root, bad_panel), root / "out")

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ok_panel = json.loads(json.dumps(self.panel))
            ok_panel["structures"][0]["ligand"] = "ligand-A"
            c.compile_inputs(self.write_panel(root, ok_panel), root / "out")
            cfg = h.config(root / "out" / "panel.json")
            self.assertEqual(cfg["structures"][0]["ligand"], "ligand-A")

    def test_duplicate_position_in_combination_variant_rejected(self):
        row = dict(self.mutation, position="11/11", wt_aa="A/A", mut_aa="G/V")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(ValueError, "duplicate position"):
                c.compile_inputs(self.write_panel(root), root / "out",
                                 self.write_mutations(root, [row]))

    def test_strict_mutations_validated_against_panel(self):
        strict_base = {
            "target": "TARGET_HUMAN", "variant": "A11G", "assay": "cAMP",
            "ligand": "ligand-A", "wt_pEC50": "8.0", "mut_pEC50": "7.0",
            "expression_pct": "98", "span_pct": "", "source": "10.0000/example#Table 1",
        }
        cases = [
            ("WT mismatch", dict(strict_base, variant="C11G")),
            ("duplicate position", dict(strict_base, variant="A11G/A11V")),
            ("invalid variant", dict(strict_base, variant="not_a_variant")),
        ]
        for message, row in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                mut_path = self.write_mutations(root, [row], fields=list(h.MUT))
                with self.assertRaisesRegex(ValueError, message):
                    c.compile_inputs(self.write_panel(root), root / "out", mut_path)

    def test_numbering_identity_cross_check_rejected(self):
        for field, bad_value in (("uniprot_id", "P99999"),
                                 ("species", "mouse"),
                                 ("construct_id", "construct-other")):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                rows = [dict(row, **{field: bad_value}) for row in self.numbering]
                with self.assertRaisesRegex(ValueError, f"{field} mismatch with panel draft"):
                    c.compile_inputs(self.write_panel(root), root / "out",
                                     numbering_map_path=self.write_numbering_map(root, rows))

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            panel_no_meta = json.loads(json.dumps(self.panel))
            for key in ("uniprot_id", "species", "construct_id"):
                panel_no_meta.pop(key, None)
            rows = [self.numbering[0], dict(self.numbering[1], construct_id="construct-2")]
            with self.assertRaisesRegex(ValueError, "inconsistent uniprot_id/species/construct_id"):
                c.compile_inputs(self.write_panel(root, panel_no_meta), root / "out",
                                 numbering_map_path=self.write_numbering_map(root, rows))

    def test_numbering_missing_requires_blank_observed_aa(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bad = dict(self.numbering[0], mapping_status="missing", observed_aa="A")
            with self.assertRaisesRegex(ValueError, "missing mapping requires blank observed_aa"):
                c.compile_inputs(self.write_panel(root), root / "out",
                                 numbering_map_path=self.write_numbering_map(
                                     root, [bad, self.numbering[1]]))

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ok = dict(self.numbering[0], mapping_status="missing", observed_aa="")
            audit = c.compile_inputs(self.write_panel(root), root / "out",
                                     numbering_map_path=self.write_numbering_map(
                                         root, [ok, self.numbering[1]]))
            self.assertEqual(audit["numbering"]["status_counts"]["missing"], 1)

    def test_numbering_unresolved_blocked_by_default_and_opt_in(self):
        unresolved_row = dict(self.numbering[0], mapping_status="unresolved", observed_aa="")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            panel = self.write_panel(root)
            numbering = self.write_numbering_map(root, [unresolved_row, self.numbering[1]])
            with self.assertRaisesRegex(ValueError, "unresolved numbering row"):
                c.compile_inputs(panel, root / "out", numbering_map_path=numbering)
            self.assertFalse((root / "out").exists())

            audit = c.compile_inputs(panel, root / "out_allowed",
                                     numbering_map_path=numbering,
                                     allow_unresolved_numbering=True)
            self.assertEqual(audit["status"], "compiled_with_unresolved")
            self.assertEqual(audit["numbering"]["status_counts"]["unresolved"], 1)

            base_cmd = [sys.executable, str(ROOT / "scripts" / "compile_hotspot_inputs.py"),
                        "--panel-draft", str(panel), "--numbering-map", str(numbering)]
            self.assertEqual(
                subprocess.run(base_cmd + ["--out", str(root / "cli_blocked")],
                               capture_output=True).returncode, 2)
            subprocess.run(base_cmd + ["--allow-unresolved-numbering",
                                       "--out", str(root / "cli_ok")],
                           check=True, capture_output=True)
            cli_audit = json.loads((root / "cli_ok" / "compile_audit.json").read_text())
            self.assertEqual(cli_audit["status"], "compiled_with_unresolved")

    def test_source_registry_doi_validation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            registry = root / "source_registry.tsv"
            with registry.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=c.SOURCE_REGISTRY,
                                        delimiter="\t", lineterminator="\n")
                writer.writeheader()
                writer.writerow({"source_id": "S1", "doi": ""})
            with self.assertRaisesRegex(ValueError, "missing/invalid doi"):
                c.compile_inputs(self.write_panel(root), root / "out",
                                 source_registry_path=registry)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            registry = root / "source_registry.tsv"
            with registry.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=c.SOURCE_REGISTRY,
                                        delimiter="\t", lineterminator="\n")
                writer.writeheader()
                writer.writerow({"source_id": "S1", "doi": "10.0000/other"})
            with self.assertRaisesRegex(ValueError, "unregistered source DOI"):
                c.compile_inputs(self.write_panel(root), root / "out",
                                 self.write_mutations(root), source_registry_path=registry)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            panel = self.write_panel(root)
            mutations = self.write_mutations(root)
            numbering = self.write_numbering_map(root)
            command = [sys.executable, str(ROOT / "scripts" / "compile_hotspot_inputs.py"),
                       "--panel-draft", str(panel), "--mutations-draft", str(mutations),
                       "--numbering-map", str(numbering), "--out", str(root / "out")]
            subprocess.run(command, check=True, capture_output=True)
            self.assertTrue((root / "out" / "compile_audit.json").is_file())
            self.assertTrue((root / "out" / "numbering_validation.tsv").is_file())
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 2)


class MC4RCompatibilityTests(unittest.TestCase):
    def test_mc4r_runtime_inputs_compile_without_changing_results(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "compiled"
            audit = c.compile_inputs(EX / "panel.json", out, EX / "mutations.tsv")
            original_panel = h.config(EX / "panel.json")
            compiled_panel = h.config(out / "panel.json")
            contacts = list(h.read_tsv(EX / "contacts.tsv", h.CONTACT))
            self.assertEqual(list(h.summarize(original_panel, contacts)),
                             list(h.summarize(compiled_panel, contacts)))
            original_mutations = list(h.mutation_rows(h.read_tsv(EX / "mutations.tsv", h.MUT)))
            compiled_mutations = list(h.mutation_rows(h.read_tsv(out / "mutations.tsv", h.MUT)))
            self.assertEqual(original_mutations, compiled_mutations)
            self.assertEqual(audit["counts"], {
                "structures": 13, "sites": 39, "mutations": 144,
                "provenance_records": 157,
            })
            self.assertNotIn("numbering", audit)
            self.assertFalse((out / "numbering_validation.tsv").exists())


if __name__ == "__main__":
    unittest.main()
