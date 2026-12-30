"""湿实验基因合成打包（wetlab-pkg）— 候选蛋白 → 宿主密码子优化核酸 + 位点避让 + QC + 清单。

为什么进核心（2026-12-28，一次 binder 战役 P7 打包复盘）：
  打包脚本与位点避让脚本都是项目内一次性产物，下个战役再写一遍。收编为通用命令后，差异只剩参数：
  宿主密码子表（默认 E. coli K12，逐残基最频密码子）、要避让的限制酶清单、核心子集列。两条实测教训直接固化：
    ① 位点避让的接受条件是「该位点消失 ∧ 不引入新酶 ∧ 总命中数严格减少」，逐个位点迭代到不动点；
       单密码子同义替换找不到解时（修一处会在相邻密码子处造出新位点）自动升级为**双密码子联合搜索**；
    ② 识别位点按**双链**检测（正向序列与反向互补都算），简并位点（如 CYCGRG）按 IUPAC 展开——只做
       `dna.find(site)` 会漏掉反向取向与非回文酶（Type IIS 尤甚），残余位点因此被低估。
  QC 恒在：反译 == 原蛋白、读框内无终止密码子、不额外添加起始 ATG / 终止 / 标签、GC% 与极端窗口报告、
  每条同义改动数与残余位点逐条写进 MANIFEST。输出目录必须尚不存在（不覆盖已下单的包）。

依赖：标准库即可完成优化 / QC / 双链位点检测；装了 Biopython 时酶名解析走 `Bio.Restriction`（官方来源），
反译与 `Bio.Seq.translate` 对拍由核心自检覆盖。核心不含场景 token；场景 id 只写进清单做溯源。
"""
from __future__ import annotations

import csv
import json
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .seqio import check_protein, read_candidates_rows

# E. coli K12 密码子使用频率（每 1000；Kazusa CodonUsage / Nakamura 2000 标准值）
ECOLI_CODON_FREQ: Dict[str, Dict[str, float]] = {
    "A": {"GCT": 21.2, "GCC": 25.5, "GCA": 20.3, "GCG": 5.6}, "R": {"CGT": 21.0, "CGC": 20.8, "CGA": 3.7, "CGG": 6.4, "AGA": 2.9, "AGG": 2.0},
    "N": {"AAT": 25.6, "AAC": 23.9}, "D": {"GAT": 32.1, "GAC": 20.3}, "C": {"TGT": 6.8, "TGC": 6.2}, "Q": {"CAA": 14.7, "CAG": 29.0},
    "E": {"GAA": 43.6, "GAG": 19.4}, "G": {"GGT": 28.0, "GGC": 22.2, "GGA": 10.8, "GGG": 8.4}, "H": {"CAT": 13.2, "CAC": 9.8},
    "I": {"ATT": 30.1, "ATC": 19.7, "ATA": 3.4}, "L": {"CTG": 51.0, "CTT": 11.0, "CTC": 9.9, "TTA": 12.4, "CTA": 3.9, "TTG": 11.2},
    "K": {"AAA": 36.0, "AAG": 12.4}, "M": {"ATG": 27.0}, "F": {"TTT": 22.8, "TTC": 15.4}, "P": {"CCG": 21.6, "CCA": 8.7, "CCT": 7.1, "CCC": 5.3},
    "S": {"TCT": 16.3, "AGC": 15.6, "TCC": 14.6, "TCG": 8.7, "AGT": 7.3, "TCA": 7.0}, "T": {"ACC": 23.6, "ACT": 12.4, "ACG": 10.8, "ACA": 6.5},
    "W": {"TGG": 13.0}, "Y": {"TAT": 19.8, "TAC": 15.0}, "V": {"GTG": 24.6, "GTT": 18.8, "GTC": 14.2, "GTA": 9.5},
}
# Homo sapiens 密码子使用频率（每 1000；Kazusa CodonUsage 标准值，适用于 HEK293/CHO 等哺乳动物表达系统）
HUMAN_CODON_FREQ: Dict[str, Dict[str, float]] = {
    "A": {"GCC": 27.7, "GCT": 18.4, "GCA": 15.8, "GCG": 7.4}, "R": {"AGA": 12.2, "AGG": 12.0, "CGG": 11.4, "CGC": 10.4, "CGA": 6.2, "CGT": 4.5},
    "N": {"AAC": 19.1, "AAT": 17.0}, "D": {"GAC": 25.1, "GAT": 21.8}, "C": {"TGC": 12.6, "TGT": 10.6}, "Q": {"CAG": 34.2, "CAA": 12.3},
    "E": {"GAG": 39.6, "GAA": 29.0}, "G": {"GGC": 22.2, "GGA": 16.5, "GGG": 16.5, "GGT": 10.8}, "H": {"CAC": 15.1, "CAT": 10.9},
    "I": {"ATC": 20.8, "ATT": 16.0, "ATA": 7.5}, "L": {"CTG": 39.6, "CTC": 19.6, "CTT": 13.2, "TTG": 12.9, "CTA": 7.2, "TTA": 7.7},
    "K": {"AAG": 31.9, "AAA": 24.4}, "M": {"ATG": 22.0}, "F": {"TTC": 20.3, "TTT": 17.6}, "P": {"CCC": 19.8, "CCT": 17.5, "CCA": 16.9, "CCG": 6.9},
    "S": {"AGC": 19.5, "TCC": 17.7, "TCT": 15.2, "AGT": 12.1, "TCA": 12.2, "TCG": 4.4}, "T": {"ACC": 18.9, "ACA": 15.1, "ACT": 13.1, "ACG": 6.1},
    "W": {"TGG": 13.2}, "Y": {"TAC": 15.3, "TAT": 12.2}, "V": {"GTG": 28.1, "GTC": 14.5, "GTT": 11.0, "GTA": 7.1},
}
HOST_TABLES: Dict[str, Dict[str, Dict[str, float]]] = {
    "ecoli": ECOLI_CODON_FREQ,
    "human": HUMAN_CODON_FREQ,
}
STOPS = ("TAA", "TAG", "TGA")


def find_homopolymers(dna: str, min_run: int = 6) -> List[Tuple[int, str]]:
    """检测连续 ≥min_run bp 的同碱基重复（如 AAAAAA / GGGGGG），返回 [(1-based 位置, 序列)]。"""
    return [(m.start() + 1, m.group(0)) for m in re.finditer(r"([ACGT])\1{" + str(min_run - 1) + r",}", dna.upper())]
# 常见克隆位点（识别序列经 Bio.Restriction 核对；简并位按 IUPAC 写）
COMMON_SITES: Dict[str, str] = {
    "EcoRI": "GAATTC", "BamHI": "GGATCC", "NcoI": "CCATGG", "XhoI": "CTCGAG", "NdeI": "CATATG", "HindIII": "AAGCTT",
    "NotI": "GCGGCCGC", "SacI": "GAGCTC", "SalI": "GTCGAC", "XbaI": "TCTAGA", "BglII": "AGATCT", "SpeI": "ACTAGT",
    "MluI": "ACGCGT", "AgeI": "ACCGGT", "KpnI": "GGTACC", "PstI": "CTGCAG", "SmaI": "CCCGGG", "SphI": "GCATGC",
    "NheI": "GCTAGC", "AflII": "CTTAAG", "BsaI": "GGTCTC", "BsmBI": "CGTCTC", "BbsI": "GAAGAC", "BtgZI": "GCGATG",
    "SapI": "GCTCTTC", "AvaI": "CYCGRG", "PvuII": "CAGCTG", "ScaI": "AGTACT", "StuI": "AGGCCT", "NruI": "TCGCGA",
}
_IUPAC = {"A": "A", "C": "C", "G": "G", "T": "T", "R": "AG", "Y": "CT", "W": "AT", "K": "GT", "M": "AC",
          "S": "GC", "B": "CGT", "D": "AGT", "H": "ACT", "V": "ACG", "N": "ACGT"}
_COMP = {"A": "T", "C": "G", "G": "C", "T": "A", "R": "Y", "Y": "R", "W": "W", "K": "M", "M": "K",
         "S": "S", "B": "V", "D": "H", "H": "D", "V": "B", "N": "N"}
Hit = Tuple[str, int, str]   # (酶名, 1-based 位置, 链 + / - / =)：回文位点在同一位置两条链都命中只记一次（=）


def revcomp(seq: str) -> str:
    return "".join(_COMP[c] for c in reversed(seq)) if all(c in _COMP for c in seq) else ""


def _pattern(site: str) -> "re.Pattern[str]":
    return re.compile("".join(f"[{_IUPAC[c]}]" if len(_IUPAC[c]) > 1 else _IUPAC[c] for c in site))


def resolve_sites(names: Optional[Iterable[str]]) -> Dict[str, str]:
    """酶名 → 识别序列：Biopython 可用时走 `Bio.Restriction`（官方），否则用内置常见位点表；未知酶名报错。"""
    wanted = [n.strip() for n in (names or COMMON_SITES.keys()) if n and n.strip()]
    out: Dict[str, str] = {}
    try:
        from Bio import Restriction  # type: ignore
    except Exception:  # noqa: BLE001
        Restriction = None  # type: ignore
    for n in wanted:
        site = None
        if Restriction is not None and hasattr(Restriction, n):
            site = str(getattr(Restriction, n).site)
        elif n in COMMON_SITES:
            site = COMMON_SITES[n]
        if not site:
            raise ValueError(f"未知限制酶 {n!r}（内置表只有 {len(COMMON_SITES)} 种常见酶；装 Biopython 可解析全部标准酶）")
        if any(c not in _IUPAC for c in site):
            raise ValueError(f"{n} 的识别序列 {site!r} 含无法解析的字符")
        out[n] = site.upper()
    return out


def site_hits(dna: str, sites: Dict[str, str]) -> List[Hit]:
    """双链检测：正向与反向互补取向都算一个位点；同一 (酶, 位置) 两链同时命中（回文）只记一次并标 "="。

    只做 `dna.find(site)` 会漏掉反向取向与非回文酶（Type IIS 尤甚）的位点；简并位点按 IUPAC 展开。
    """
    found: Dict[Tuple[str, int], set] = {}
    for name, site in sites.items():
        for strand, pat in (("+", site), ("-", revcomp(site))):
            if not pat:
                continue
            for m in _pattern(pat).finditer(dna):
                found.setdefault((name, m.start() + 1), set()).add(strand)
    hits: List[Hit] = [(name, pos, "=" if len(strands) == 2 else next(iter(strands)))
                       for (name, pos), strands in found.items()]
    return sorted(hits, key=lambda h: (h[1], h[0], h[2]))


def load_codon_table(path: str) -> Dict[str, Dict[str, float]]:
    """自定义「首选密码子表」：两列 CSV / TSV（残基, 密码子），未列出的残基沿用默认最频密码子。

    用途：复现历史包（例如此前按另一张表下单的基因），或按宿主 / 表达系统的既定表合成。首选密码子的频率记为 1.0，
    其余同义密码子按原频率缩放（< 0.5）保留——位点避让仍能按频率损失从低到高枚举备选。
    """
    pref: Dict[str, str] = {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        delim = "\t" if "\t" in sample.splitlines()[0] else ","
        reader = csv.DictReader(fh, delimiter=delim)
        cols = {c.lower().strip(): c for c in (reader.fieldnames or [])}
        aa_col = cols.get("amino_acid") or cols.get("residue") or cols.get("aa")
        cod_col = cols.get("codon")
        if not aa_col or not cod_col:
            raise ValueError("密码子表须有 amino_acid（或 residue / aa）与 codon 两列")
        for r in reader:
            aa, codon = (r[aa_col] or "").strip().upper(), (r[cod_col] or "").strip().upper()
            if not aa and not codon:
                continue
            if aa not in ECOLI_CODON_FREQ or codon not in ECOLI_CODON_FREQ[aa] or aa in pref:
                raise ValueError(f"密码子表行无效或重复: {aa} {codon}（须是标准氨基酸及其同义密码子，每残基一行）")
            pref[aa] = codon
    if not pref:
        raise ValueError("密码子表为空")
    table: Dict[str, Dict[str, float]] = {}
    for aa, codons in ECOLI_CODON_FREQ.items():
        if aa in pref:
            table[aa] = {c: (1.0 if c == pref[aa] else min(0.5, f / 1000.0)) for c, f in codons.items()}
        else:
            table[aa] = dict(codons)
    return table


def most_frequent_codons(table: Dict[str, Dict[str, float]]) -> Dict[str, str]:
    return {aa: max(codons, key=lambda c: (codons[c], -ord(c[0]), c)) for aa, codons in table.items()}


def codon_optimize(protein: str, table: Dict[str, Dict[str, float]] = ECOLI_CODON_FREQ) -> str:
    """逐残基最频密码子（确定性）。"""
    best = most_frequent_codons(table)
    try:
        return "".join(best[a] for a in protein)
    except KeyError as e:
        raise ValueError(f"密码子表没有氨基酸 {e}") from None


def translate(dna: str, table: Dict[str, Dict[str, float]] = ECOLI_CODON_FREQ) -> str:
    """标准遗传密码反译（纯标准库；自检与 Bio.Seq.translate 对拍）。"""
    code = {c: aa for aa, codons in table.items() for c in codons}
    code.update({s: "*" for s in STOPS})
    if len(dna) % 3:
        raise ValueError(f"核酸长度 {len(dna)} 不是 3 的倍数")
    return "".join(code.get(dna[i:i + 3], "X") for i in range(0, len(dna), 3))


def gc_fraction(dna: str) -> float:
    return (dna.count("G") + dna.count("C")) / len(dna) if dna else 0.0


def gc_windows(dna: str, size: int = 20, hi: float = 0.70, lo: float = 0.30) -> Tuple[List[int], List[int]]:
    hot = [i + 1 for i in range(len(dna) - size + 1) if gc_fraction(dna[i:i + size]) > hi]
    cold = [i + 1 for i in range(len(dna) - size + 1) if gc_fraction(dna[i:i + size]) < lo]
    return hot, cold


def _freq_loss(table: Dict[str, Dict[str, float]], aa: str, cur: str, alt: str) -> float:
    return table.get(aa, {}).get(cur, 0.0) - table.get(aa, {}).get(alt, 0.0)


def sitefree(protein: str, dna: str, sites: Dict[str, str], *,
             table: Dict[str, Dict[str, float]] = ECOLI_CODON_FREQ, max_rounds: int = 40
             ) -> Tuple[str, List[Tuple[int, str, str, str]], List[Hit]]:
    """同义替换消除限制位点，迭代到不动点。

    每轮取最早一个未处理位点：先在覆盖该位点的密码子上枚举单密码子同义替换（按频率降序、取频率损失最小），
    无解则升级为双密码子联合搜索（位点覆盖密码子 ±1 邻域两两组合）。接受条件 = 该位点消失 ∧ 不引入新酶名 ∧
    总命中数严格减少。两者都无解 → 记残余、处理下一个位点（不死循环）。返回 (新核酸, 改动列表, 残余命中)。
    """
    codons = [dna[i:i + 3] for i in range(0, len(dna), 3)]
    if len(codons) != len(protein):
        raise ValueError("核酸密码子数与蛋白长度不一致")
    changes: List[Tuple[int, str, str, str]] = []
    skipped: set = set()

    def hits(cs: Sequence[str]) -> List[Hit]:
        return site_hits("".join(cs), sites)

    def span(h: Hit) -> Tuple[int, int]:
        site = sites[h[0]]
        p0 = (h[1] - 1) // 3
        p1 = (h[1] - 1 + len(site) - 1) // 3
        return p0, p1

    def synonyms(pi: int) -> List[str]:
        aa = protein[pi]
        cur = codons[pi]
        return [c for c, _ in sorted(table[aa].items(), key=lambda kv: (-kv[1], kv[0])) if c != cur]

    def acceptable(trial: List[str], before: List[Hit], target: Hit) -> bool:
        after = hits(trial)
        names_before = {h[0] for h in before}
        if any(h[0] == target[0] and h[1] == target[1] and h[2] == target[2] for h in after):
            return False
        if {h[0] for h in after} - names_before:
            return False
        return len(after) < len(before)

    for _ in range(max_rounds):
        cur_hits = hits(codons)
        pending = [h for h in cur_hits if (h[0], h[1], h[2]) not in skipped]
        if not pending:
            break
        target = pending[0]
        p0, p1 = span(target)
        best: Optional[Tuple[float, List[Tuple[int, str, str]]]] = None
        # 单密码子
        for pi in range(p0, p1 + 1):
            for alt in synonyms(pi):
                trial = list(codons)
                trial[pi] = alt
                if acceptable(trial, cur_hits, target):
                    loss = _freq_loss(table, protein[pi], codons[pi], alt)
                    cand = (loss, [(pi, codons[pi], alt)])
                    if best is None or cand[0] < best[0]:
                        best = cand
        # 双密码子联合（覆盖密码子 ±1 邻域）
        if best is None:
            lo, hi = max(0, p0 - 1), min(len(codons) - 1, p1 + 1)
            for i in range(lo, hi + 1):
                for j in range(i + 1, hi + 1):
                    for ai in synonyms(i):
                        for aj in synonyms(j):
                            trial = list(codons)
                            trial[i], trial[j] = ai, aj
                            if acceptable(trial, cur_hits, target):
                                loss = (_freq_loss(table, protein[i], codons[i], ai)
                                        + _freq_loss(table, protein[j], codons[j], aj))
                                cand = (loss, [(i, codons[i], ai), (j, codons[j], aj)])
                                if best is None or cand[0] < best[0]:
                                    best = cand
        if best is None:
            skipped.add((target[0], target[1], target[2]))
            continue
        for pi, cur, alt in best[1]:
            codons[pi] = alt
            changes.append((pi + 1, protein[pi], cur, alt))
    new_dna = "".join(codons)
    return new_dna, changes, site_hits(new_dna, sites)   # 残余 = 不动点后仍命中的位点（含无解跳过的）


def build_package(candidates: List[Dict[str, str]], out_dir: str, *, scenario_id: Optional[str] = None,
                  sitefree_on: bool = False, sites: Optional[Dict[str, str]] = None,
                  core_column: Optional[str] = None, core_value: str = "1",
                  table: Dict[str, Dict[str, float]] = ECOLI_CODON_FREQ,
                  host: str = "ecoli") -> Dict[str, Any]:
    """写包：protein/ dna/ 合并 FASTA + MANIFEST.csv/.md + wetlab_pkg.json。out_dir 必须尚不存在。"""
    if os.path.exists(out_dir):
        raise ValueError(f"输出目录已存在: {out_dir}——基因合成包不覆盖旧包（避免下单版本混淆），请换新目录")
    os.makedirs(out_dir)
    for sub in ("protein", "dna"):
        os.makedirs(os.path.join(out_dir, sub))
    sites = resolve_sites(None) if (sitefree_on and sites is None) else (sites or {})
    manifest: List[Dict[str, Any]] = []
    for cand in candidates:
        cid = cand["id"]
        protein = check_protein(cand["sequence"], cid)
        dna = codon_optimize(protein, table)
        back = translate(dna, table)
        if back != protein:
            raise ValueError(f"{cid}: 反译与原蛋白不一致（{back} ≠ {protein}）")
        stops = [i // 3 + 1 for i in range(0, len(dna), 3) if dna[i:i + 3] in STOPS]
        gc, hot, cold = gc_fraction(dna), *gc_windows(dna)
        homos = find_homopolymers(dna)
        row: Dict[str, Any] = {"id": cid, "length_aa": len(protein), "nt": len(dna),
                               "gc_pct": round(gc * 100, 1), "gc_hot_windows": len(hot), "gc_cold_windows": len(cold),
                               "homopolymers": ";".join(f"{p}:{s}" for p, s in homos) or "-",
                               "internal_stops": len(stops), "starts_with_atg": int(dna.startswith("ATG")),
                               "protein_seq": protein, "dna_ecoli": dna, "back_translation_ok": 1}
        if sitefree_on:
            sf_dna, changes, residual = sitefree(protein, dna, sites, table=table)
            if translate(sf_dna, table) != protein:
                raise ValueError(f"{cid}: 位点避让后反译与原蛋白不一致")
            sgc = gc_fraction(sf_dna)
            sf_homos = find_homopolymers(sf_dna)
            row.update({"sitefree_dna": sf_dna, "sitefree_gc": round(sgc * 100, 1),
                        "sitefree_homopolymers": ";".join(f"{p}:{s}" for p, s in sf_homos) or "-",
                        "sitefree_n_changes": len(changes),
                        "sitefree_changes": ";".join(f"{p}:{a}{c}>{n}" for p, a, c, n in changes) or "-",
                        "sitefree_residual": ",".join(f"{n}@{p}{s}" for n, p, s in residual) or "-",
                        "sitefree_back_translation_ok": 1})
        for k, v in cand.items():
            if k not in ("id", "sequence"):
                row.setdefault(k, v)
        is_core = bool(core_column) and str(cand.get(core_column, "")).strip() == core_value
        row["core"] = int(is_core)
        manifest.append(row)
        with open(os.path.join(out_dir, "protein", f"{cid}.fasta"), "w", encoding="utf-8") as fh:
            fh.write(f">{cid} | {len(protein)} aa | back-translation verified\n{protein}\n")
        host_label = "Homo sapiens (HEK293/CHO)" if host == "human" else "E.coli K12"
        with open(os.path.join(out_dir, "dna", f"{cid}_ecoli.fasta"), "w", encoding="utf-8") as fh:
            fh.write(f">{cid} | {host_label} codon-optimized | {len(dna)} nt | no start/stop/tag | GC={row['gc_pct']}%\n{dna}\n")
        if sitefree_on:
            with open(os.path.join(out_dir, "dna", f"{cid}_ecoli_sitefree.fasta"), "w", encoding="utf-8") as fh:
                fh.write(f">{cid} | {host_label} | common cloning sites removed | {len(row['sitefree_dna'])} nt | "
                         f"GC={row['sitefree_gc']}% | residual={row['sitefree_residual']}\n{row['sitefree_dna']}\n")

    def merged(name: str, key: str, core_only: bool) -> Optional[str]:
        rows = [m for m in manifest if (m["core"] if core_only else True)]
        if core_only and not rows:
            return None
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as fh:
            for m in rows:
                fh.write(f">{m['id']} | {len(m[key])} {'aa' if key == 'protein_seq' else 'nt'}"
                         f"{' | CORE' if core_only else ''}\n{m[key]}\n")
        return name

    files = [merged("ALL_protein.fasta", "protein_seq", False), merged("ALL_dna_ecoli.fasta", "dna_ecoli", False)]
    if sitefree_on:
        files.append(merged("ALL_dna_ecoli_sitefree.fasta", "sitefree_dna", False))
    if core_column:
        files += [merged("CORE_protein.fasta", "protein_seq", True), merged("CORE_dna_ecoli.fasta", "dna_ecoli", True)]
        if sitefree_on:
            files.append(merged("CORE_dna_ecoli_sitefree.fasta", "sitefree_dna", True))
    fields: List[str] = []
    for m in manifest:
        for k in m:
            if k not in fields:
                fields.append(k)
    with open(os.path.join(out_dir, "MANIFEST.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(manifest)
    n_core = sum(m["core"] for m in manifest)
    md = [f"# 基因合成打包清单 — {scenario_id or '-'}", "",
          f"- 候选 {len(manifest)} 条（核心 {n_core}）；宿主 = {host}；蛋白 = 天然序列（无标签 / 无信号肽），核酸 = 逐残基最频密码子优化",
          "- QC 恒在：反译 == 原蛋白、读框内无终止密码子、不添加起始 ATG / 终止 / 标签、GC% 与极端窗口（>70% / <30%，20 nt）、连续同碱基（≥6 bp）预警",
          (f"- 位点避让：{len(sites)} 种常见克隆位点（双链检测）；残余位点如实列出，下单前请按实际质粒框架复核"
           if sitefree_on else "- 未做位点避让（--sitefree 开启）"), "",
          "| 候选 | 核心 | aa | nt | GC% | 极端窗口(高/低) | 同碱基≥6bp | 内部终止 | 起始 ATG | " + ("避让改动 | 残余位点 | " if sitefree_on else "")
          + "反译 |", "|---|---|---:|---:|---:|---|---|---:|---:|" + ("---:|---|" if sitefree_on else "") + "---|"]
    for m in manifest:
        md.append(f"| {m['id']} | {'★' if m['core'] else ''} | {m['length_aa']} | {m['nt']} | {m['gc_pct']} | "
                  f"{m['gc_hot_windows']}/{m['gc_cold_windows']} | {m['homopolymers']} | {m['internal_stops']} | {m['starts_with_atg']} | "
                  + (f"{m['sitefree_n_changes']} | {m['sitefree_residual']} | " if sitefree_on else "")
                  + f"{'OK' if m['back_translation_ok'] else 'FAIL'} |")
    with open(os.path.join(out_dir, "MANIFEST.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")
    info = {"scenario": scenario_id, "host": host, "n": len(manifest), "n_core": n_core, "sitefree": sitefree_on,
            "sites": sorted(sites) if sitefree_on else [], "files": [f for f in files if f] + ["MANIFEST.csv", "MANIFEST.md"],
            "n_internal_stops": sum(m["internal_stops"] for m in manifest),
            "n_homopolymer_warn": sum(1 for m in manifest if m["homopolymers"] != "-"),
            "n_back_translation_ok": sum(m["back_translation_ok"] for m in manifest),
            "n_sitefree_residual": sum(1 for m in manifest if sitefree_on and m["sitefree_residual"] != "-"),
            "codon_table": "Homo sapiens (most frequent per residue)" if host == "human" else "E. coli K12 (most frequent per residue)"}
    with open(os.path.join(out_dir, "wetlab_pkg.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return info
