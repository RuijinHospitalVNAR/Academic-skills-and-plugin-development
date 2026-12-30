"""seqio — FASTA / A3M 读写与一致性校验。"""
from __future__ import annotations

import csv

from typing import List, Tuple

AA = set("ACDEFGHIKLMNPQRSTVWY")


def read_fasta(path: str) -> List[Tuple[str, str]]:
    recs: List[Tuple[str, str]] = []
    hdr, buf = None, []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if hdr is not None:
                    recs.append((hdr, "".join(buf)))
                hdr, buf = line[1:], []
            else:
                buf.append(line)
    if hdr is not None:
        recs.append((hdr, "".join(buf)))
    if not recs:
        raise ValueError(f"FASTA 为空: {path}")
    return recs


def first_sequence(path: str) -> str:
    return read_fasta(path)[0][1]


def write_fasta(path: str, records: List[Tuple[str, str]]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        for hdr, seq in records:
            fh.write(f">{hdr}\n{seq}\n")


def a3m_query_from_text(text: str) -> Tuple[str, int]:
    """返回 (query 序列去 gap 后, 记录数)。A3M 的第一条记录即 query。"""
    seqs: List[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(">"):
            continue
        seqs.append(line)
    if not seqs:
        raise ValueError("A3M 无序列记录")
    n_records = sum(1 for line in text.splitlines() if line.startswith(">"))
    return seqs[0].replace("-", "").replace(".", "").upper(), n_records


def read_a3m_query(path: str) -> Tuple[str, int]:
    with open(path, encoding="utf-8") as fh:
        return a3m_query_from_text(fh.read())


def read_candidates_rows(path: str) -> List[Dict[str, str]]:
    """候选表 → 逐行字典：id / sequence 两列规范化命名，**其余列原样保留**（供清单 / PASS 子集回写）。

    FASTA 只有 id / sequence；CSV 的 id 列可叫 id / binder / name，序列列可叫 sequence / seq（与
    scheduling.read_candidates 同口径）。id 为空或重复直接报错；序列用 check_protein 规范化（大写、标准氨基酸）。
    """
    if path.lower().endswith((".fa", ".fasta", ".faa")):
        rows = [{"id": h.split()[0], "sequence": s} for h, s in read_fasta(path)]
    else:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            fields = set(reader.fieldnames or [])
            id_col = next((k for k in ("id", "binder", "name") if k in fields), None)
            seq_col = next((k for k in ("sequence", "seq") if k in fields), None)
            if not id_col or not seq_col:
                raise ValueError("候选 CSV 必须有 id（或 binder/name）与 sequence（或 seq）列")
            rows = []
            for r in reader:
                row = {k: (v if v is not None else "") for k, v in r.items()}
                row["id"], row["sequence"] = row.pop(id_col), row.pop(seq_col)
                rows.append(row)
    if not rows:
        raise ValueError("候选列表为空")
    out, ids = [], set()
    for row in rows:
        name = row["id"].strip()
        if not name or name in ids:
            raise ValueError(f"候选 id 为空或重复: {name!r}")
        ids.add(name)
        row["id"] = name
        row["sequence"] = check_protein(row["sequence"], name)
        out.append(row)
    return out


def check_protein(seq: str, name: str = "sequence") -> str:
    s = seq.strip().upper()
    bad = sorted(set(s) - AA)
    if bad:
        raise ValueError(f"{name}: 含非标准氨基酸字符 {bad}")
    if not s:
        raise ValueError(f"{name}: 空序列")
    return s


def query_only_a3m_text(seq: str) -> str:
    return f">query\n{seq}\n"


def write_query_only_a3m(path: str, seq: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(query_only_a3m_text(seq))
