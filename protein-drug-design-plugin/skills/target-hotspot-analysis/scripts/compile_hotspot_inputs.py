#!/usr/bin/env python3
"""Compile rich target-research drafts into strict hotspots.py inputs.

This tool performs field mapping and validation only. It does not infer hotspots,
activity, affinity, significance, or design gates, and it never invents missing data.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any, Iterable

import hotspots as h

DRAFT_MUT = (
    "target", "position", "wt_aa", "mut_aa", "assay_type", "ligand",
    "wt_pEC50", "mut_pEC50", "surface_expr_pct_wt", "span_pct",
    "affinity_fold_change", "source_doi", "figure_or_table", "notes",
)
SOURCE_REGISTRY = (
    "source_id", "doi", "version", "fulltext_status", "retrieved_at",
    "figure_or_table", "notes",
)
NUMBERING_MAP = (
    "target", "uniprot_id", "species", "construct_id", "structure_id",
    "reference_site", "reference_aa", "author_chain", "author_residue_id",
    "observed_aa", "mapping_status", "evidence", "notes",
)
NUMBERING_STATUSES = ("verified", "substituted", "missing", "unresolved")
PROVENANCE = (
    "record_type", "record_id", "target", "uniprot_id", "species",
    "construct_id", "source_doi", "figure_or_table", "resolution",
    "position", "wt_aa", "mut_aa", "affinity_fold_change", "notes",
)
AA = set("ACDEFGHIKLMNPQRSTVWY")
POSITION = re.compile(r"[1-9]\d*")
VARIANT_PART = re.compile(r"^([ACDEFGHIKLMNPQRSTVWY])([1-9]\d*)([ACDEFGHIKLMNPQRSTVWY])$")
AUTHOR_RESIDUE = re.compile(r"-?\d+[A-Za-z]?")


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=h.unique_object)
    require(isinstance(value, dict), f"{path.name}: top level must be an object")
    return value


def required_text(row: dict[str, Any], key: str, context: str) -> str:
    value = row.get(key)
    require(isinstance(value, str) and value.strip() == value and bool(value),
            f"{context}: missing/invalid {key}")
    return value


def optional_text(row: dict[str, Any], key: str) -> str:
    value = row.get(key, "")
    require(isinstance(value, str), f"invalid {key}")
    return value


def aliased_text(row: dict[str, Any], names: Iterable[str], label: str, *,
                 default: str | None = None) -> str:
    present: list[tuple[str, str]] = []
    for name in names:
        if name in row:
            present.append((name, required_text(row, name, label)))
    if present:
        values = {val for _, val in present}
        require(len(values) == 1,
                f"{label}: conflicting alias fields {'/'.join(k for k, _ in present)}")
        return present[0][1]
    if default is not None:
        return default
    raise ValueError(f"{label}: missing {'/'.join(names)}")


def compile_panel(path: Path) -> tuple[dict[str, Any], list[dict[str, str]]]:
    raw = read_json(path)
    require(isinstance(raw.get("structures"), list) and raw["structures"],
            f"{path.name}: no structures")
    cfg: dict[str, Any] = {
        "sites": raw.get("sites"),
        "cutoffs_A": raw.get("cutoffs_A"),
        "structures": [],
    }
    for key in ("pairs", "overlays"):
        if key in raw:
            cfg[key] = raw[key]

    provenance: list[dict[str, str]] = []
    for index, item in enumerate(raw["structures"], 1):
        require(isinstance(item, dict), f"structure row {index}: not an object")
        sid = required_text(item, "id", f"structure row {index}")
        context = f"structure {sid}"
        out = {
            "id": sid,
            "target": aliased_text(item, ("target",), context,
                                   default=optional_text(raw, "target") or None),
            "ligand": aliased_text(item, ("ligand", "ligand_name"), context),
            "series": aliased_text(item, ("series", "ligand_family"), context),
            "action": aliased_text(item, ("action", "function_class"), context),
            "state": aliased_text(item, ("state",), context),
            "effector": aliased_text(item, ("effector", "transducer"), context),
            "source": aliased_text(item, ("source",), context),
        }
        if "entry" in item or "pdb_id" in item:
            out["entry"] = aliased_text(item, ("entry", "pdb_id"), context)
        for key in ("file", "chain", "partner"):
            if key in item:
                out[key] = item[key]
        out["map"] = item.get("map", {})
        cfg["structures"].append(out)
        provenance.append({
            "record_type": "structure",
            "record_id": sid,
            "target": out["target"],
            "uniprot_id": optional_text(item, "uniprot_id") or optional_text(raw, "uniprot_id"),
            "species": optional_text(item, "species") or optional_text(raw, "species"),
            "construct_id": optional_text(item, "construct_id") or optional_text(raw, "construct_id"),
            "source_doi": optional_text(item, "doi"),
            "figure_or_table": optional_text(item, "figure_or_table"),
            "resolution": optional_text(item, "resolution"),
            "position": "", "wt_aa": "", "mut_aa": "",
            "affinity_fold_change": "",
            "notes": optional_text(item, "notes"),
        })
    return cfg, provenance


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        fields = reader.fieldnames or []
        rows = []
        for line_number, row in enumerate(reader, 2):
            require(None not in row and None not in row.values(),
                    f"{path.name}:{line_number}: bad width")
            rows.append({key: (value if value is not None else "") for key, value in row.items()})
        require(rows, f"{path.name}: empty table")
        return fields, rows


def _validate_variant_parts(parts: list[tuple[str, str, str]], panel: dict[str, Any],
                            context: str) -> str:
    reference = {site[1:]: site[0] for site in panel["sites"]}
    seen_positions: set[str] = set()
    formatted: list[str] = []
    for position, wt, mut in parts:
        require(POSITION.fullmatch(position) and wt in AA and mut in AA and wt != mut,
                f"{context}: invalid position or amino acid")
        require(position not in seen_positions,
                f"{context}: duplicate position {position} in combination variant")
        seen_positions.add(position)
        require(position not in reference or reference[position] == wt,
                f"{context}: WT mismatch at {wt}{position}")
        formatted.append(f"{wt}{position}{mut}")
    return "/".join(formatted)


def variant_from_draft(row: dict[str, str], panel: dict[str, Any], line_number: int) -> str:
    positions = row["position"].split("/")
    wts = row["wt_aa"].upper().split("/")
    muts = row["mut_aa"].upper().split("/")
    require(len(positions) == len(wts) == len(muts) and positions,
            f"mutations.draft.tsv:{line_number}: inconsistent combination variant")
    return _validate_variant_parts(list(zip(positions, wts, muts)), panel,
                                   f"mutations.draft.tsv:{line_number}")


def validate_strict_variant(variant: str, panel: dict[str, Any], context: str) -> None:
    raw_parts = variant.split("/")
    parsed: list[tuple[str, str, str]] = []
    for part in raw_parts:
        match = VARIANT_PART.fullmatch(part)
        require(match is not None, f"{context}: invalid variant {variant}")
        parsed.append((match.group(2), match.group(1), match.group(3)))
    _validate_variant_parts(parsed, panel, context)


def compile_mutations(path: Path, panel: dict[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    fields, draft_rows = read_tsv(path)
    if fields == list(h.MUT):
        rows = draft_rows
        provenance = []
        for line_number, row in enumerate(rows, 2):
            validate_strict_variant(row["variant"], panel, f"{path.name}:{line_number}")
            source_doi, _, figure_or_table = row["source"].partition("#")
            provenance.append({
                "record_type": "mutation",
                "record_id": "|".join((row["source"], row["target"], row["assay"],
                                       row["ligand"], row["variant"])),
                "target": row["target"], "uniprot_id": "", "species": "", "construct_id": "",
                "source_doi": source_doi, "figure_or_table": figure_or_table,
                "resolution": "", "position": "", "wt_aa": "", "mut_aa": "",
                "affinity_fold_change": "", "notes": "",
            })
    elif fields == list(DRAFT_MUT):
        rows = []
        provenance = []
        for line_number, row in enumerate(draft_rows, 2):
            for key in ("target", "position", "wt_aa", "mut_aa", "assay_type", "ligand",
                        "wt_pEC50", "mut_pEC50", "source_doi", "figure_or_table"):
                required_text(row, key, f"mutations.draft.tsv:{line_number}")
            variant = variant_from_draft(row, panel, line_number)
            source = f"{row['source_doi']}#{row['figure_or_table']}"
            rows.append({
                "source": source,
                "target": row["target"],
                "assay": row["assay_type"],
                "ligand": row["ligand"],
                "variant": variant,
                "wt_pEC50": row["wt_pEC50"],
                "mut_pEC50": row["mut_pEC50"],
                "expression_pct": row["surface_expr_pct_wt"],
                "span_pct": row["span_pct"],
            })
            provenance.append({
                "record_type": "mutation",
                "record_id": "|".join((source, row["target"], row["assay_type"],
                                       row["ligand"], variant)),
                "target": row["target"], "uniprot_id": "", "species": "", "construct_id": "",
                "source_doi": row["source_doi"],
                "figure_or_table": row["figure_or_table"],
                "resolution": "", "position": row["position"],
                "wt_aa": row["wt_aa"], "mut_aa": row["mut_aa"],
                "affinity_fold_change": row["affinity_fold_change"],
                "notes": row["notes"],
            })
    else:
        raise ValueError(
            f"{path.name}: unrecognized header; expected strict hotspots.MUT or documented DRAFT_MUT"
        )

    # Reuse the authoritative runtime checks: duplicates, shared WT, numeric pEC50 and ND/NR/NA.
    checked = list(h.mutation_rows(rows))
    require({row["target"] for row in checked} <= {s["target"] for s in panel["structures"]},
            f"{path.name}: unmatched mutation target")
    return rows, provenance


def compile_numbering_map(path: Path, panel: dict[str, Any],
                          structure_provenance: list[dict[str, str]] | None = None,
                          *, allow_unresolved: bool = False) -> list[dict[str, str]]:
    """Validate an explicit reference-to-author numbering cross-check table."""
    fields, draft_rows = read_tsv(path)
    require(fields == list(NUMBERING_MAP), f"{path.name}: bad numbering map header")
    structures = {structure["id"]: structure for structure in panel["structures"]}
    require(len(structures) == len(panel["structures"]),
            f"{path.name}: duplicate structure id in panel")
    prov_by_id = {row["record_id"]: row for row in (structure_provenance or [])}
    sites = set(panel["sites"])
    expected = {(structure["id"], site) for structure in panel["structures"] for site in panel["sites"]}
    seen: set[tuple[str, str]] = set()
    identity_by_structure: dict[str, tuple[str, str, str]] = {}
    rows: list[dict[str, str]] = []

    for line_number, row in enumerate(draft_rows, 2):
        context = f"{path.name}:{line_number}"
        for key in NUMBERING_MAP:
            if key not in ("observed_aa", "notes"):
                required_text(row, key, context)
        optional_text(row, "observed_aa")
        optional_text(row, "notes")

        structure_id = row["structure_id"]
        reference_site = row["reference_site"]
        require(structure_id in structures, f"{context}: unknown structure_id {structure_id}")
        structure = structures[structure_id]
        require(h.SITE.fullmatch(reference_site) and reference_site in sites,
                f"{context}: unknown/invalid reference_site {reference_site}")
        require(row["reference_aa"] == reference_site[0],
                f"{context}: reference_aa mismatch at {reference_site}")
        require(row["target"] == structure["target"], f"{context}: target mismatch")

        # Cross-check structure identity fields within numbering_map and against panel draft metadata.
        ident = (row["uniprot_id"], row["species"], row["construct_id"])
        prev_ident = identity_by_structure.setdefault(structure_id, ident)
        require(prev_ident == ident,
                f"{context}: inconsistent uniprot_id/species/construct_id for {structure_id}")
        prov = prov_by_id.get(structure_id)
        if prov is not None:
            for field in ("uniprot_id", "species", "construct_id"):
                if prov.get(field):
                    require(row[field] == prov[field],
                            f"{context}: {field} mismatch with panel draft; expected {prov[field]}")

        require("chain" in structure, f"{context}: panel chain missing; cannot verify author_chain")
        require(row["author_chain"] == structure["chain"], f"{context}: author_chain mismatch")
        author_residue_id = row["author_residue_id"]
        require(AUTHOR_RESIDUE.fullmatch(author_residue_id),
                f"{context}: invalid author_residue_id")
        mapping = structure.get("map", {})
        require(isinstance(mapping, dict), f"{context}: invalid panel map")
        expected_author_id = mapping.get(reference_site, reference_site[1:])
        require(isinstance(expected_author_id, str) and expected_author_id == author_residue_id,
                f"{context}: author_residue_id mismatch with panel map; expected {expected_author_id}")

        status = row["mapping_status"]
        observed_aa = row["observed_aa"]
        require(status in NUMBERING_STATUSES, f"{context}: invalid mapping_status {status}")
        if status == "verified":
            require(observed_aa == row["reference_aa"],
                    f"{context}: verified mapping requires observed_aa == reference_aa")
        elif status == "substituted":
            require(observed_aa in AA and observed_aa != row["reference_aa"],
                    f"{context}: substituted mapping requires a different standard observed_aa")
        elif status == "missing":
            require(observed_aa == "",
                    f"{context}: missing mapping requires blank observed_aa")
        else:
            require(not observed_aa or observed_aa in AA,
                    f"{context}: invalid observed_aa")

        key = (structure_id, reference_site)
        require(key not in seen, f"{context}: duplicate structure/site mapping {structure_id}/{reference_site}")
        seen.add(key)
        rows.append({key: row[key] for key in NUMBERING_MAP})

    missing = sorted(expected - seen)
    if missing:
        examples = ", ".join(f"{structure_id}/{site}" for structure_id, site in missing[:5])
        require(False, f"{path.name}: incomplete numbering coverage: missing {len(missing)} "
                       f"structure/site rows; examples: {examples}")

    unresolved = [f"{r['structure_id']}/{r['reference_site']}" for r in rows if r["mapping_status"] == "unresolved"]
    if unresolved and not allow_unresolved:
        examples = ", ".join(unresolved[:5])
        require(False, f"{path.name}: {len(unresolved)} unresolved numbering row(s) ({examples}); "
                       f"resolve before compiling or pass --allow-unresolved-numbering explicitly")
    return rows


def compile_source_registry(path: Path, provenance: list[dict[str, str]]) -> list[dict[str, str]]:
    """Validate source_registry.tsv and cross-check every referenced non-empty DOI."""
    fields, registry = read_tsv(path)
    require(fields == list(SOURCE_REGISTRY), f"{path.name}: bad source registry header")
    ids: list[str] = []
    registered_dois: set[str] = set()
    for line_number, row in enumerate(registry, 2):
        context = f"{path.name}:{line_number}"
        ids.append(required_text(row, "source_id", context))
        registered_dois.add(required_text(row, "doi", context))
    require(len(ids) == len(set(ids)), f"{path.name}: duplicate source_id")

    referenced_dois = sorted({row["source_doi"] for row in provenance if row.get("source_doi")})
    unregistered = [doi for doi in referenced_dois if doi not in registered_dois]
    require(not unregistered,
            f"{path.name}: unregistered source DOI(s) referenced in draft inputs: {', '.join(unregistered[:5])}")
    return registry


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8", newline="\n")


def compile_inputs(panel_path: Path, out: Path, mutations_path: Path | None = None,
                   source_registry_path: Path | None = None,
                   numbering_map_path: Path | None = None,
                   *, allow_unresolved_numbering: bool = False) -> dict[str, Any]:
    require(not out.exists(), f"output exists: {out}")
    panel, structure_provenance = compile_panel(panel_path)
    mutation_rows: list[dict[str, str]] = []
    mutation_provenance: list[dict[str, str]] = []
    if mutations_path is not None:
        mutation_rows, mutation_provenance = compile_mutations(mutations_path, panel)
    provenance = structure_provenance + mutation_provenance
    registry_rows: list[dict[str, str]] = []
    if source_registry_path is not None:
        registry_rows = compile_source_registry(source_registry_path, provenance)
    numbering_rows: list[dict[str, str]] = []
    if numbering_map_path is not None:
        numbering_rows = compile_numbering_map(
            numbering_map_path, panel, structure_provenance,
            allow_unresolved=allow_unresolved_numbering,
        )

    # Validate with the real runtime parser before creating the final output directory.
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".compile-", dir=out.parent) as temporary:
        candidate = Path(temporary) / "panel.json"
        write_json(candidate, panel)
        h.config(candidate)

    out.mkdir(exist_ok=False)
    write_json(out / "panel.json", panel)
    if mutations_path is not None:
        h.write(out / "mutations.tsv", h.MUT, mutation_rows)
    if source_registry_path is not None:
        h.write(out / "source_registry.tsv", SOURCE_REGISTRY, registry_rows)
    if numbering_map_path is not None:
        h.write(out / "numbering_validation.tsv", NUMBERING_MAP, numbering_rows)
    h.write(out / "provenance_map.tsv", PROVENANCE, provenance)

    inputs = {"panel_draft": sha(panel_path)}
    if mutations_path is not None:
        inputs["mutations_draft"] = sha(mutations_path)
    if source_registry_path is not None:
        inputs["source_registry"] = sha(source_registry_path)
    if numbering_map_path is not None:
        inputs["numbering_map"] = sha(numbering_map_path)
    outputs = {path.name: sha(path) for path in sorted(out.glob("*")) if path.is_file()}
    has_unresolved = any(row["mapping_status"] == "unresolved" for row in numbering_rows)
    audit: dict[str, Any] = {
        "schema_version": 1,
        "policy": "field compilation only; no hotspot ranking or experimental inference",
        "inputs": inputs,
        "outputs": outputs,
        "counts": {
            "structures": len(panel["structures"]),
            "sites": len(panel["sites"]),
            "mutations": len(mutation_rows),
            "provenance_records": len(provenance),
        },
        "status": "compiled_with_unresolved" if has_unresolved else "compiled",
    }
    if source_registry_path is not None:
        audit["source_registry"] = {"rows": len(registry_rows)}
    if numbering_map_path is not None:
        audit["numbering"] = {
            "rows": len(numbering_rows),
            "status_counts": {
                status: sum(row["mapping_status"] == status for row in numbering_rows)
                for status in NUMBERING_STATUSES
            },
        }
    write_json(out / "compile_audit.json", audit)
    return audit


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel-draft", required=True, type=Path)
    parser.add_argument("--mutations-draft", type=Path)
    parser.add_argument("--source-registry", type=Path)
    parser.add_argument("--numbering-map", type=Path)
    parser.add_argument("--allow-unresolved-numbering", action="store_true",
                        help="allow compilation when numbering_map.tsv contains unresolved rows "
                             "(marks audit status as compiled_with_unresolved)")
    parser.add_argument("--out", required=True, type=Path, help="new output directory")
    args = parser.parse_args()
    try:
        audit = compile_inputs(args.panel_draft, args.out, args.mutations_draft,
                               args.source_registry, args.numbering_map,
                               allow_unresolved_numbering=args.allow_unresolved_numbering)
    except (ValueError, TypeError, OSError, KeyError, ImportError, RuntimeError,
            AttributeError, OverflowError, csv.Error, json.JSONDecodeError) as error:
        parser.error(str(error))
    counts = audit["counts"]
    print(f"compiled {counts['structures']} structures, {counts['sites']} sites, "
          f"{counts['mutations']} mutations -> {args.out}")


if __name__ == "__main__":
    main()
