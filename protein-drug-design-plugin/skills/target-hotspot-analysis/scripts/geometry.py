"""Read deposited coordinates, preserving author chain IDs and insertion codes."""
from pathlib import Path
import gemmi
import numpy as np

from hotspots import require, sha

# Standard heavy atoms, excluding an optional terminal OXT.
SIDE = dict(zip("ACDEFGHIKLMNPQRSTVWY", [
    "CB", "CB SG", "CB CG OD1 OD2", "CB CG CD OE1 OE2", "CB CG CD1 CD2 CE1 CE2 CZ",
    "", "CB CG ND1 CD2 CE1 NE2", "CB CG1 CG2 CD1", "CB CG CD CE NZ", "CB CG CD1 CD2",
    "CB CG SD CE", "CB CG OD1 ND2", "CB CG CD", "CB CG CD OE1 NE2", "CB CG CD NE CZ NH1 NH2",
    "CB OG", "CB OG1 CG2", "CB CG1 CG2", "CB CG CD1 CD2 NE1 CE2 CE3 CZ2 CZ3 CH2",
    "CB CG CD1 CD2 CE1 CE2 CZ OH"
]))


def atoms(res):
    aa = [a for a in res if not a.is_hydrogen() and a.occ > 0]
    # One conformer per residue, shared atoms retained. Do not combine A/B side chains.
    alt = {a.altloc for a in aa if a.has_altloc()}
    if alt:
        best = min(alt, key=lambda tag: (-np.mean([a.occ for a in aa if a.altloc == tag]), tag))
        aa = [a for a in aa if not a.has_altloc() or a.altloc == best]
    require(len({a.name for a in aa}) == len(aa), f"ambiguous atoms {res}")
    require(all(np.isfinite(a.pos.tolist()).all() for a in aa), "nonfinite position")
    return {a.name: np.array(a.pos.tolist()) for a in aa}


def chain(model, name):
    matches = [c for c in model if c.name == name]
    require(len(matches) == 1, f"missing/ambiguous chain {name}")
    return matches[0]


def read_case(case, folder):
    name = case["file"]
    require(Path(name).name == name, "use a filename relative to --coords")
    path = folder/name
    st = gemmi.read_structure(str(path))
    require(len(st) == 1, f"{name}: supply a single model")
    if case.get("entry"):
        require(st.name.upper() == case["entry"].upper(), f"entry mismatch: {name}")
    st.setup_entities()
    rec = chain(st[0], case["chain"])
    residues = list(rec.get_polymer())
    rr = {str(r.seqid): r for r in residues}
    require(rr and len(rr) == len(residues), f"{name}: empty or duplicate receptor numbering")
    sel = case["partner"]
    ch = chain(st[0], sel["chain"])
    if set(sel) == {"chain"}:
        require(ch.name != rec.name, "self overlap")
        lig = list(ch.get_polymer())
    else:
        require(set(sel) == {"chain", "name", "seqid"}, "incomplete ligand selector")
        lig = [r for r in ch if r.name == sel["name"] and str(r.seqid) == sel["seqid"]]
        require(len(lig) == 1 and not lig[0].is_water(), "ambiguous or absent ligand")
        require(ch.name != rec.name or sel["seqid"] not in rr, "overlap with receptor")
    heavy = [(f"{r.name}{r.seqid}.{n}", x) for r in lig for n, x in atoms(r).items()]
    require(heavy, f"{name}: empty partner")
    labels, positions = zip(*heavy)
    return rr, labels, np.array(positions), sha(path)


def site_data(rr, site, mapping):
    res = rr.get(mapping.get(site, site[1:]))
    if res is None:
        return "missing", "", {}
    aa = gemmi.find_tabulated_residue(res.name).one_letter_code
    if aa != site[0]:
        return "substituted", aa.strip() or res.name, {}
    xyz = atoms(res)
    if not set(("N CA C O "+SIDE[aa]).split()) <= xyz.keys():
        return "incomplete", aa, xyz
    return "ok", aa, xyz


def nearest(xyz, labels, positions):
    d = np.linalg.norm(np.stack(list(xyz.values()))[:, None, :] - positions[None, :, :], axis=2)
    i, j = np.unravel_index(d.argmin(), d.shape)
    return float(d[i, j]), list(xyz)[i], labels[j]


def fit(src, dst):
    require(src.shape == dst.shape and len(src) >= 3 and
            all(np.linalg.matrix_rank(a-a.mean(0)) >= 2 for a in (src, dst)), "degenerate fit")
    x, y = src-src.mean(0), dst-dst.mean(0)
    u, _, vt = np.linalg.svd(x.T @ y)
    rotation = u @ np.diag([1, 1, np.sign(np.linalg.det(u @ vt))]) @ vt
    return rotation, dst.mean(0)-src.mean(0)@rotation, np.sqrt(np.mean(np.sum((x@rotation-y)**2, axis=1)))


def measure(cfg, folder):
    rows, models, extras, files = [], {}, [], {}
    for case in cfg["structures"]:
        sid = case["id"]
        rr, labels, pos, digest = read_case(case, folder)
        require(digest not in files.values(), "duplicate coordinate content")
        files[sid] = digest
        mapping = case.get("map", {})
        sites = {}
        for site in cfg["sites"]:
            status, aa, xyz = site_data(rr, site, mapping)
            sites[site] = (status, xyz)
            d, at, partner = nearest(xyz, labels, pos) if status == "ok" else ("", "", "")
            rows.append(dict(id=sid, site=site, status=status, observed=aa,
                             distance_A=d, atom=at, partner=partner))
        require(any(status == "ok" for status, _ in sites.values()), f"{sid}: no usable sites")
        for a, b in cfg.get("pairs", []):
            valid = all("CA" in sites[k][1] for k in (a, b))
            dist = np.linalg.norm(sites[a][1]["CA"]-sites[b][1]["CA"]) if valid else ""
            extras.append(dict(mode="CA_pair", ligand_from=sid, receptor=sid, site=f"{a}/{b}",
                               distance_A=dist, receptor_atom="CA", ligand_atom="", fit_rmsd_A=""))
        models[sid] = (rr, labels, pos, sites)
    for check in cfg.get("overlays", []):
        source, target = check["from"], check["to"]
        rr, labels, pos, _ = models[source]
        tr, _, _, sites = models[target]
        pairs = check["fit"]
        require(all(len({pair[i] for pair in pairs}) == len(pairs) for i in (0, 1)),
                "repeated alignment position")
        def calpha(res):
            xyz = atoms(res)
            require("CA" in xyz, f"missing CA {res}")
            return xyz["CA"]
        x = np.array([calpha(rr[a]) for a, b in pairs])
        y = np.array([calpha(tr[b]) for a, b in pairs])
        rot, shift, rmsd = fit(x, y)
        for site in check["sites"]:
            status, xyz = sites[site]
            require(status == "ok", f"unavailable overlay site: {site}")
            d, at, partner = nearest(xyz, labels, pos@rot+shift)
            extras.append(dict(mode="rigid_overlay", ligand_from=source, receptor=target, site=site,
                               distance_A=d, receptor_atom=at, ligand_atom=partner, fit_rmsd_A=rmsd))
    return rows, extras, files
