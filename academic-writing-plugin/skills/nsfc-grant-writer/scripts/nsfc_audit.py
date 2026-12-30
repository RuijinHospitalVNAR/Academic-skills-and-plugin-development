#!/usr/bin/env python3
"""Zero-dependency NSFC 2026 proposal draft formal & style pre-submission auditor.

Supports Markdown (.md), plain text (.txt), and Word (.docx, via stdlib zipfile + XML).
Checks an NSFC draft (面上 / 青C default outline) across two tracks:
  Track A (Formal / Policy risks - verify against current year NSFC official guide):
    - Presence of the 4 fixed 2026 top-level headings:
      （一）立项依据 / （二）研究内容 / （三）研究基础 / （四）其他需要说明的情况
    - Chinese abstract length (<= 400 chars limit)
    - Estimated page count against the 30-page ceiling
    - Unresolved placeholders ([待核实], TODO, TBD, XXX)
  Track B (Writing / Style risks):
    - Overclaiming / red-flag phrases (首次, 首创, 国际领先, 填补空白, 必将取得重大突破, etc.)
    - Colloquial or vague phrases (搞清楚, 试着做一下, 开展一系列相关实验)
    - Exclamation marks in formal prose

Exit codes:
  0: No P0 issues found
  1: One or more P0 issues found (or CLI error)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

REQUIRED_2026_HEADINGS = [
    ("（一）立项依据", r"[（(]一[）)]\s*立项依据"),
    ("（二）研究内容", r"[（(]二[）)]\s*研究内容"),
    ("（三）研究基础", r"[（(]三[）)]\s*研究基础"),
    ("（四）其他需要说明的情况", r"[（(]四[）)]\s*其他需要说明的情况"),
]

OVERCLAIM_PATTERNS = [
    ("国际领先", r"国际领先"),
    ("填补空白", r"填补[^，。；\n]{0,6}空白"),
    ("首创/首次实现", r"(?:国际|国内)?首创|首次实现|首次揭示|首次发现"),
    ("目前研究很少", r"目前(?:国内外)?研究(?:还)?很[少稀]"),
    ("必将取得重大突破", r"必将取得重大突破"),
]

VAGUE_PATTERNS = [
    ("口语化表达", r"搞清楚|做一下看看|试着做一下"),
    ("空泛表述", r"开展一系列(?:相关)?实验|进行相关研究"),
]

PLACEHOLDER_PATTERN = re.compile(r"\[待核实\]|\bTODO\b|\bTBD\b|\bXXX\b|\[待补充\]")


def extract_abstract(text: str) -> str | None:
    """Extract Chinese abstract block if marked with a heading like '## 摘要' or '中文摘要：'."""
    m = re.search(
        r"(?:^|\n)(?:#{1,4}\s*(?:中文)?摘要|(?:中文)?摘要\s*[：:])\s*\n?(.*?)(?=\n#{1,4}\s|\n[（(]一[）)]|\n英文摘要|\Z)",
        text,
        re.S,
    )
    if not m:
        return None
    body = re.sub(r"\s+", "", m.group(1))
    return body or None


def count_cjk_and_words(text: str) -> int:
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin_words = len(re.findall(r"[A-Za-z0-9_]+", text))
    return cjk + latin_words


def audit_text(text: str, *, grant_type: str = "general") -> dict[str, Any]:
    """Audit NSFC proposal text and return structured findings."""
    findings: list[dict[str, Any]] = []
    lines = text.splitlines()

    # Track A1: 2026 fixed outline headings (for general / youth-c)
    missing_headings: list[str] = []
    if grant_type in ("general", "youth-c"):
        for label, pat in REQUIRED_2026_HEADINGS:
            if not re.search(pat, text):
                missing_headings.append(label)
        if missing_headings:
            findings.append({
                "track": "A_FORMAL",
                "severity": "P0",
                "code": "MISSING_OFFICIAL_HEADINGS",
                "message": f"缺少 2026 官方固定提纲标题：{', '.join(missing_headings)}（绝对不可删改官方一二级标题）",
            })

    # Track A2: Chinese abstract length
    abstract = extract_abstract(text)
    abstract_len = len(abstract) if abstract is not None else None
    if abstract_len is not None:
        if abstract_len > 400:
            findings.append({
                "track": "A_FORMAL",
                "severity": "P0",
                "code": "ABSTRACT_OVER_400",
                "message": f"中文摘要约 {abstract_len} 字符，超过 400 字硬上限（系统将截断）",
            })
        elif abstract_len < 150:
            findings.append({
                "track": "B_LOGIC_STYLE",
                "severity": "P1",
                "code": "ABSTRACT_TOO_SHORT",
                "message": f"中文摘要仅 {abstract_len} 字符，信息密度偏低（建议 350–400 字充分利用）",
            })

    # Track A3: Page estimate (approx 800 CJK/word units per page)
    total_units = count_cjk_and_words(text)
    est_pages = round(total_units / 800.0, 1)
    if est_pages > 30.0:
        findings.append({
            "track": "A_FORMAL",
            "severity": "P0",
            "code": "OVER_30_PAGES_ESTIMATE",
            "message": f"估算正文约 {est_pages} 页（{total_units} 字词），超过 2026“瘦身提质”30 页红线",
        })
    elif est_pages > 22.0:
        findings.append({
            "track": "B_LOGIC_STYLE",
            "severity": "P2",
            "code": "LONG_DRAFT_ADVISORY",
            "message": f"估算正文约 {est_pages} 页，建议压缩至 18–22 页以适配函评专家 20 分钟速读窗口",
        })

    # Track A4: Unresolved placeholders
    placeholder_hits: list[dict[str, Any]] = []
    for lineno, line in enumerate(lines, 1):
        for m in PLACEHOLDER_PATTERN.finditer(line):
            placeholder_hits.append({"line": lineno, "match": m.group(0), "snippet": line.strip()[:80]})
    if placeholder_hits:
        findings.append({
            "track": "A_FORMAL",
            "severity": "P0",
            "code": "UNRESOLVED_PLACEHOLDERS",
            "message": f"存在 {len(placeholder_hits)} 处未核实/待补占位符（提交前必须清零并验真文献）",
            "hits": placeholder_hits[:20],
        })

    # Track B1: Overclaiming & sensitive phrases
    for label, pat in OVERCLAIM_PATTERNS:
        hits = []
        for lineno, line in enumerate(lines, 1):
            if re.search(pat, line):
                hits.append({"line": lineno, "snippet": line.strip()[:80]})
        if hits:
            findings.append({
                "track": "B_LOGIC_STYLE",
                "severity": "P1",
                "code": "OVERCLAIM_PHRASE",
                "message": f"检测到敏感/夸大表述「{label}」（{len(hits)} 处），建议改为客观实证措辞",
                "hits": hits[:10],
            })

    # Track B2: Colloquial / vague phrases
    for label, pat in VAGUE_PATTERNS:
        hits = []
        for lineno, line in enumerate(lines, 1):
            if re.search(pat, line):
                hits.append({"line": lineno, "snippet": line.strip()[:80]})
        if hits:
            findings.append({
                "track": "B_LOGIC_STYLE",
                "severity": "P2",
                "code": "VAGUE_STYLE",
                "message": f"检测到{label}（{len(hits)} 处），建议替换为严谨动宾结构",
                "hits": hits[:10],
            })

    # Track B3: Exclamation marks
    excl_lines = [i for i, l in enumerate(lines, 1) if "！" in l or "!" in l]
    if excl_lines:
        findings.append({
            "track": "B_LOGIC_STYLE",
            "severity": "P2",
            "code": "EXCLAMATION_MARK",
            "message": f"正文中出现感叹号（第 {excl_lines[:10]} 行），基金申请书建议保持客观克制语气",
        })

    n_p0 = sum(1 for f in findings if f["severity"] == "P0")
    n_p1 = sum(1 for f in findings if f["severity"] == "P1")
    n_p2 = sum(1 for f in findings if f["severity"] == "P2")
    return {
        "grant_type": grant_type,
        "summary": {
            "total_units": total_units,
            "est_pages": est_pages,
            "abstract_chars": abstract_len,
            "p0": n_p0,
            "p1": n_p1,
            "p2": n_p2,
            "passed_p0": n_p0 == 0,
        },
        "findings": findings,
    }


def extract_docx_text(path: Path) -> str:
    """Extract paragraph text from a .docx archive using only Python stdlib."""
    w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                raise ValueError(f"非标准 .docx 文件（缺少 word/document.xml）: {path}")
            xml_bytes = zf.read("word/document.xml")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"无法解压 .docx 文件（可能损坏或为旧版 .doc）: {path}") from exc

    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for p in root.iter(f"{w_ns}p"):
        texts = [t.text for t in p.iter(f"{w_ns}t") if t.text]
        line = "".join(texts).strip()
        if line:
            paragraphs.append(line)
    return "\n".join(paragraphs)


def load_draft_text(path: Path) -> str:
    if path.suffix.lower() == ".docx":
        return extract_docx_text(path)
    return path.read_text(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="NSFC 2026 申请书初稿双轨形式与文风自查脚本（支持 .docx / .md / .txt）")
    ap.add_argument("draft", type=Path, help="申请书 .docx / .md / .txt 路径")
    ap.add_argument(
        "--grant-type",
        choices=["general", "youth-c", "talent", "major"],
        default="general",
        help="项目类型（general=面上, youth-c=青C, talent=青A/青B/海优, major=重大/重点）",
    )
    ap.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON 格式报告")
    args = ap.parse_args(argv)

    if not args.draft.is_file():
        print(f"[error] 文件不存在: {args.draft}", file=sys.stderr)
        return 1

    try:
        text = load_draft_text(args.draft)
    except ValueError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    result = audit_text(text, grant_type=args.grant_type)

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        s = result["summary"]
        print(f"NSFC 初稿自查报告 ({args.draft.name} | type={result['grant_type']})")
        print(f"  估算篇幅: ~{s['est_pages']} 页 ({s['total_units']} 字词) | 摘要字数: {s['abstract_chars'] or '未检测到独立摘要段'}")
        print(f"  问题汇总: P0={s['p0']}  P1={s['p1']}  P2={s['p2']}")
        for f in result["findings"]:
            print(f"  [{f['severity']}][{f['track']}] {f['code']}: {f['message']}")
            for h in f.get("hits", [])[:5]:
                print(f"      L{h['line']}: {h['snippet']}")

    return 0 if result["summary"]["passed_p0"] else 1


if __name__ == "__main__":
    sys.exit(main())
