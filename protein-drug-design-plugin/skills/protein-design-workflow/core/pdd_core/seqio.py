"""seqio — FASTA / A3M 读写与一致性校验。"""
from __future__ import annotations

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
