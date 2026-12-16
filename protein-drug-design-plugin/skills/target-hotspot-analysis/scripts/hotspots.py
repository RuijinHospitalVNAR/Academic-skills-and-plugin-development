#!/usr/bin/env python3
"""Reproducible, descriptive contact and pharmacology evidence. No ranking or gating."""
import argparse
import csv
import hashlib
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

META = ("id", "target", "ligand", "series", "action", "state", "effector", "source")
CONTACT = ("id", "site", "status", "observed", "distance_A", "atom", "partner")
MUT = ("source", "target", "assay", "ligand", "variant", "wt_pEC50",
       "mut_pEC50", "expression_pct", "span_pct")
SITE = re.compile(r"[ACDEFGHIKLMNPQRSTVWY][1-9]\d*")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique_object(pairs):
    obj = {}
    for key, val in pairs:
        require(key not in obj, "duplicate JSON key: " + key)
        obj[key] = val
    return obj


def config(path):
    cfg = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    sites, panel = cfg["sites"], cfg["structures"]
    require(isinstance(sites, list) and sites and all(SITE.fullmatch(s) for s in sites)
            and len({s[1:] for s in sites}) == len(sites), "invalid/duplicate canonical site")
    require(isinstance(panel, list) and panel, "no structures")
    seen, entries = set(), set()
    for item in panel:
        for field in META:
            val = item[field]
            require(isinstance(val, str) and val.strip() == val and val and val.isprintable(),
                    f"invalid {field}")
        sid = item["id"].casefold()
        require(sid not in seen, "duplicate structure: " + sid)
        seen.add(sid)
        if "entry" in item:
            entry = item["entry"].casefold()
            require(entry and entry not in entries, "duplicate entry: " + entry)
            entries.add(entry)
        require(item["source"] in ("experiment", "prediction"), "bad source")
        mapping = item.get("map", {})
        require(set(mapping) <= set(sites), "unknown site in map")
        positions = [mapping.get(s, s[1:]) for s in sites]
        require(all(isinstance(n, str) and re.fullmatch(r"-?\d+[A-Za-z]?", n) for n in positions)
                and len(set(positions)) == len(sites), "invalid/duplicate author numbering")
    cutoffs = cfg["cutoffs_A"]
    require(isinstance(cutoffs, list) and cutoffs and all(type(c) in (float, int)
            and math.isfinite(c) and c > 0 for c in cutoffs)
            and sorted(set(cutoffs)) == cutoffs, "cutoffs must increase and be positive")
    for pair in cfg.get("pairs", []):
        require(isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1] and
                set(pair) <= set(sites), "invalid CA pair")
    for check in cfg.get("overlays", []):
        require(check["from"] in {r["id"] for r in panel} and
                check["to"] in {r["id"] for r in panel} and
                check["from"] != check["to"] and check["sites"] and
                set(check["sites"]) <= set(sites), "bad overlay specification")
        require(len(check["fit"]) >= 3 and all(isinstance(pair, list) and len(pair) == 2
                and all(isinstance(n, str) for n in pair) for pair in check["fit"]), "bad fit map")
    return cfg


def read_tsv(path, fields):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        require(reader.fieldnames == list(fields), f"{path.name}: bad header, expected {fields}")
        for i, row in enumerate(reader, 2):
            require(None not in row and None not in row.values(), f"{path.name}:{i}: bad width")
            yield row


def write(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        out = csv.DictWriter(f, fieldnames=fields, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_ALL)
        out.writeheader()
        out.writerows(rows)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def num(value):
    x = float(value)
    require(math.isfinite(x), f"non-finite number: {value}")
    return x


def summarize(cfg, rows, *, pool=False):
    """A complete grid makes absent records distinguishable from explicit missingness."""
    panel = {s["id"]: s for s in cfg["structures"]}
    groups = defaultdict(list)
    used = set()
    for r in rows:
        sid, site, status = r["id"], r["site"], r["status"]
        require(sid in panel and site in cfg["sites"], f"unmapped {sid}/{site}")
        require((sid, site) not in used, f"duplicate {sid}/{site}")
        used.add((sid, site))
        require(status in {"ok", "missing", "incomplete", "substituted"}, "bad status")
        if status == "ok":
            require(num(r["distance_A"]) > 0 and r["observed"] == site[0]
                    and r["atom"] and r["partner"], f"invalid measurement {sid}/{site}")
        else:
            require(not r["distance_A"], "excluded rows must have blank distances")
        s = panel[sid]
        key = (site, s["target"], s["source"], s["action"], s["state"], s["effector"])
        if pool:
            key = (*key[:4], "pooled", "pooled")
        groups[key].append((s["series"], r))
    require(len(used) == len(panel)*len(cfg["sites"]), "incomplete grid; encode missing sites explicitly")
    for key, pairs in sorted(groups.items(), key=lambda x: (int(x[0][0][1:]), x[0])):
        vals = [(ser, num(r["distance_A"])) for ser, r in pairs if r["status"] == "ok"]
        ds = [d for _, d in vals]
        series = {s for s, _ in vals}
        for cut in cfg["cutoffs_A"]:
            hits = [s for s, d in vals if d <= cut]
            # A series is counted once if any measured member makes contact.
            yield dict(zip(SUMMARY, [*key, cut, len(hits), len(ds), len(pairs)-len(ds),
                                     len(set(hits)), len(series),
                                     *([min(ds), median(ds), max(ds)] if ds else [""]*3)]))


SUMMARY = ("site", "target", "source", "action", "state", "effector", "cutoff_A",
           "contacts", "measured", "excluded", "series_any", "series_measured",
           "min_A", "median_A", "max_A")


def mutation_rows(rows):
    seen, refs = set(), {}
    for r in rows:
        key = tuple(r[k] for k in MUT[:5])
        require(all(x.strip() for x in key) and key not in seen, f"duplicate/empty assay: {key}")
        seen.add(key)
        wt = num(r["wt_pEC50"])
        require(refs.setdefault(key[:-1], wt) == wt, "conflicting WT in same assay")
        value = r["mut_pEC50"]
        ratio = value if value in {"ND", "NR", "NA"} else f"{10**(wt-num(value)):.6g}"
        if value not in {"ND", "NR", "NA"}:
            require(num(ratio) > 0, "invalid EC50 ratio")
        yield dict(r, EC50_mut_over_wt=ratio)


def run(a):
    cfg = config(a.panel)
    inputs = {"panel": sha(a.panel)}
    extras = []
    if a.coords is not None:
        from geometry import measure, gemmi, np
        inputs["parser_versions"] = {"gemmi": gemmi.__version__, "numpy": np.__version__}
        rows, extras, files = measure(cfg, a.coords)
        inputs["coordinates"] = files
    else:
        rows = list(read_tsv(a.contacts, CONTACT))
        inputs["contacts"] = sha(a.contacts)
    summary = list(summarize(cfg, rows))
    muts = []
    if a.mutations:
        muts = list(mutation_rows(read_tsv(a.mutations, MUT)))
        require(muts, "empty mutation data")
        require({r["target"] for r in muts} <= {s["target"] for s in cfg["structures"]},
                "unmatched mutation target")
        inputs["mutations"] = sha(a.mutations)
    a.out.mkdir(exist_ok=False, parents=True)
    write(a.out/"contacts.tsv", CONTACT, rows)
    write(a.out/"summary.tsv", SUMMARY, summary)
    write(a.out/"pooled.tsv", SUMMARY, summarize(cfg, rows, pool=True))
    if muts:
        write(a.out/"effects.tsv", (*MUT, "EC50_mut_over_wt"), muts)
    if extras:
        write(a.out/"geometry.tsv", list(extras[0]), extras)
    audit = {"input_provenance": inputs, "n_structures": len(cfg["structures"]),
             "n_sites": len(cfg["sites"]), "excluded_rows": sum(r["status"] != "ok" for r in rows),
             "cutoffs_A": cfg["cutoffs_A"], "policy": "descriptive only; no activity labels",
             "files": {f.name: sha(f) for f in sorted(a.out.glob("*.tsv"))}}
    (a.out/"audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(f"{len(rows)} pairs, {len(summary)} strata x cutoffs, {len(muts)} mutation rows -> {a.out}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--panel", required=True, type=Path)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--contacts", type=Path, help="offline long TSV, including missing cells")
    g.add_argument("--coords", type=Path, help="PDB/mmCIF directory; requires gemmi and numpy")
    p.add_argument("--mutations", type=Path)
    p.add_argument("--out", type=Path, required=True, help="new output directory")
    try:
        run(p.parse_args())
    except (ValueError, TypeError, OSError, KeyError, ImportError, RuntimeError,
            AttributeError, OverflowError, csv.Error) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
