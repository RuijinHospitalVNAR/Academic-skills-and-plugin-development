#!/usr/bin/env python3
"""Offline unit tests for nsfc_audit.py."""
from __future__ import annotations

import importlib.util
import pathlib
import unittest

SCRIPT_PATH = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "nsfc_audit.py"
SPEC = importlib.util.spec_from_file_location("nsfc_audit", SCRIPT_PATH)
assert SPEC and SPEC.loader
nsfc_audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(nsfc_audit)


VALID_DRAFT = """# 题目
基于变构热点调控的GPCR功能性单域抗体理性设计机制研究

## 摘要
针对经典G蛋白偶联受体配体选择性不足及信号偏向机制不明的关键科学问题，申请人前期通过多构象结构面板与配对突变分析，初步定位了决定受体激活态稳定的关键微开关残基。据此提出通过调控胞外变构热点而非直接竞争正构口袋实现亚型选择性激活的假说。本项目拟结合深度学习结构预测、分子动力学自由能计算与定向亲和力成熟技术，系统阐明：（1）胞外变构热点网络对跨膜螺旋重排的远程调控规律；（2）高选择性单域抗体的结合构象与效能耦合机制；（3）先导分子在细胞及动物模型中的功能验证。本研究将揭示抗体介导的GPCR变构激活新机制，为靶向难成药膜蛋白的精准生物药设计提供理论依据。

（一）立项依据
1.1 科学意义与研究现状
受体变构调控是现代结构药理学的重要前沿方向。

（二）研究内容
本项目围绕关键科学问题开展三项递进式研究。

（三）研究基础
研究基础与可行性分析：申请人已完成前期计算筛选与预实验验证。

（四）其他需要说明的情况
无。
"""


class TestNsfcAudit(unittest.TestCase):
    def test_valid_draft_passes_p0(self) -> None:
        res = nsfc_audit.audit_text(VALID_DRAFT, grant_type="youth-c")
        self.assertTrue(res["summary"]["passed_p0"])
        self.assertEqual(res["summary"]["p0"], 0)
        self.assertLessEqual(res["summary"]["abstract_chars"], 400)

    def test_missing_headings_triggers_p0(self) -> None:
        res = nsfc_audit.audit_text("（一）立项依据\n测试正文", grant_type="general")
        codes = {f["code"] for f in res["findings"]}
        self.assertIn("MISSING_OFFICIAL_HEADINGS", codes)
        self.assertFalse(res["summary"]["passed_p0"])

    def test_abstract_over_400_triggers_p0(self) -> None:
        long_abs = "## 摘要\n" + ("科研机制研究" * 80) + "\n（一）立项依据\n（二）研究内容\n（三）研究基础\n（四）其他需要说明的情况\n"
        res = nsfc_audit.audit_text(long_abs)
        codes = {f["code"] for f in res["findings"]}
        self.assertIn("ABSTRACT_OVER_400", codes)
        self.assertFalse(res["summary"]["passed_p0"])

    def test_placeholders_and_overclaims_detected(self) -> None:
        bad = VALID_DRAFT + "\n本项目在国际领先水平上首次发现并填补空白[待核实]，必将取得重大突破！\n"
        res = nsfc_audit.audit_text(bad)
        codes = {f["code"] for f in res["findings"]}
        self.assertIn("UNRESOLVED_PLACEHOLDERS", codes)
        self.assertIn("OVERCLAIM_PHRASE", codes)
        self.assertIn("EXCLAMATION_MARK", codes)
        self.assertFalse(res["summary"]["passed_p0"])

    def test_example_file_passes_p0(self) -> None:
        ex = pathlib.Path(__file__).resolve().parent.parent / "examples" / "biomed-vhh-example.md"
        if ex.is_file():
            res = nsfc_audit.audit_text(ex.read_text(encoding="utf-8"), grant_type="youth-c")
            self.assertTrue(res["summary"]["passed_p0"], msg=str(res["findings"]))

    def test_docx_direct_audit(self) -> None:
        import tempfile
        import zipfile
        from xml.sax.saxutils import escape

        paras = "".join(
            f"<w:p><w:r><w:t>{escape(line)}</w:t></w:r></w:p>"
            for line in VALID_DRAFT.splitlines()
            if line.strip()
        )
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{paras}</w:body></w:document>"
        )
        with tempfile.TemporaryDirectory() as td:
            docx_path = pathlib.Path(td) / "draft.docx"
            with zipfile.ZipFile(docx_path, "w") as zf:
                zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
            text = nsfc_audit.load_draft_text(docx_path)
            res = nsfc_audit.audit_text(text, grant_type="youth-c")
            self.assertTrue(res["summary"]["passed_p0"], msg=str(res["findings"]))
            self.assertEqual(nsfc_audit.main([str(docx_path), "--grant-type", "youth-c", "--json"]), 0)

            bad_docx = pathlib.Path(td) / "corrupt.docx"
            bad_docx.write_bytes(b"not a zip file")
            with self.assertRaises(ValueError):
                nsfc_audit.load_draft_text(bad_docx)


if __name__ == "__main__":
    unittest.main()
