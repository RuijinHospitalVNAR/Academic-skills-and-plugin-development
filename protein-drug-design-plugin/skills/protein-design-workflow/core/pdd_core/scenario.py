"""scenario — 场景配置加载、路径解析与语义校验。

核心只认 schema（core/schema/scenario.schema.json）；本模块补 schema 表达不了的
跨字段语义检查（例如协议引用的引擎/体系必须存在、同型判定所需字段齐备）。
"""
from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import yaml

from . import paths as P
from . import schema as S
from . import seqio

SCENARIO_FILE = "scenario.yaml"


class ScenarioError(Exception):
    pass


@dataclass
class Scenario:
    path: str
    dir: str
    data: Dict[str, Any]
    placeholders: List[str] = field(default_factory=list)

    # ---------- 加载 ----------
    @classmethod
    def load(cls, path: str, overrides: Dict[str, str] | None = None,
             env: Dict[str, str] | None = None, strict: bool = True) -> "Scenario":
        path = os.path.abspath(os.path.expanduser(path))
        if os.path.isdir(path):
            path = os.path.join(path, SCENARIO_FILE)
        if not os.path.isfile(path):
            raise ScenarioError(f"找不到场景配置: {path}")
        with open(path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
        if not isinstance(raw, dict):
            raise ScenarioError(f"{path}: 顶层必须是映射")
        ph = P.collect_placeholders(raw)
        data = P.resolve_obj(copy.deepcopy(raw), overrides, env)
        scn = cls(path=path, dir=os.path.dirname(path), data=data, placeholders=ph)
        errs = scn.validate()
        if errs and strict:
            raise ScenarioError(f"{path} 校验未通过:\n  - " + "\n  - ".join(errs))
        scn._errors = errs  # type: ignore[attr-defined]
        return scn

    # ---------- 校验 ----------
    def validate(self) -> List[str]:
        # YAML 把裸写的 off / on 解析成布尔（v0.9.32 P2）：false 按 off 处理；true 无对应语义 → 明确报错。
        # 先于 schema 校验做归一，避免只报「enum 不匹配」这种看不出原因的错误。
        # 两级节点先确认是映射（v0.9.33 P3）：误写成字符串时 .get 会抛 AttributeError 堆栈，交给 schema 报错
        gates_node = self.data.get("gates")
        s1_node = gates_node.get("s1") if isinstance(gates_node, dict) else None
        if isinstance(gates_node, dict) and isinstance(s1_node, dict) and isinstance(s1_node.get("ipsae_veto"), bool):
            if s1_node["ipsae_veto"] is False:
                s1_node["ipsae_veto"] = "off"
            else:
                return ["gates.s1.ipsae_veto 写成了布尔 true——合法取值是 drop / review / off"
                        "（写 off 时建议加引号：ipsae_veto: \"off\"）"]
        errs = S.validate_scenario_dict(self.data)
        if errs:
            return errs
        d = self.data
        # id 必须与目录名一致，避免场景注册表歧义
        if os.path.basename(self.dir) != d["id"]:
            errs.append(f"id={d['id']!r} 与目录名 {os.path.basename(self.dir)!r} 不一致")
        # 靶点序列可解析
        try:
            seq = self.target_sequence()
            declared = d["target"]["construct"].get("length")
            if declared and declared != len(seq):
                errs.append(f"target.construct.length={declared} 与实际序列长度 {len(seq)} 不一致")
        except Exception as e:  # noqa: BLE001
            errs.append(f"靶点序列不可解析: {e}")
        # 体系链可解析 + 链 id 唯一
        for name, asm in self.assemblies().items():
            ids = [c["id"] for c in asm["chains"]]
            if len(set(ids)) != len(ids):
                errs.append(f"assemblies.{name}: 链 id 重复 {ids}")
            for c in asm["chains"]:
                if c["source"] in ("file", "inline"):
                    try:
                        self.chain_sequence(c, design_sequence=None, allow_missing_design=True)
                    except Exception as e:  # noqa: BLE001
                        errs.append(f"assemblies.{name} 链 {c['id']}: {e}")
                if c["source"] == "design" and c["role"] != "binder":
                    errs.append(f"assemblies.{name} 链 {c['id']}: source=design 只能用于 role=binder")
        # 协议引用的引擎/体系必须存在
        for pname, proto in self.protocols().items():
            for ekey in self._protocol_engines(proto):
                if ekey not in self.engines():
                    errs.append(f"protocols.{pname}: 引用未声明的引擎 {ekey!r}")
            akey = proto.get("assembly", "binary")
            if akey not in self.assemblies():
                errs.append(f"protocols.{pname}: 引用未声明的体系 {akey!r}")
        # 校准：背景层与对照
        cal = d["calibration"]
        if not any(c["role"] == "positive" for c in cal["controls"]):
            errs.append("calibration.controls: 无阳性对照（schema 允许，但 §7.6 要求注记缺位并走降级路径）——"
                        "若确无阳性对照，请在 docs.limitations 中写明")
        for c in cal["controls"]:
            asm_name = c.get("assembly") or self.protocol("s05").get("assembly", "binary")
            asm = self.assemblies().get(asm_name)
            needs_seq = asm is None or any(ch["source"] == "design" for ch in asm["chains"])
            if needs_seq:
                try:
                    seqio.check_protein(self.control_sequence(c), f"control {c['name']}")
                except Exception as e:  # noqa: BLE001
                    errs.append(str(e))
            if c.get("assembly") and c["assembly"] not in self.assemblies():
                errs.append(f"calibration.controls[{c['name']}]: 引用未声明的体系 {c['assembly']!r}")
            # 对照 seeds 按协议绑定：引用的协议必须存在，且显式 seed 不允许重复
            for pname in list(c.get("seed_list_protocols") or []) + list((c.get("seed_list_by_protocol") or {}).keys()):
                if pname not in self.protocols():
                    errs.append(f"calibration.controls[{c['name']}]: seed 绑定了未声明的协议 {pname!r}")
            for label, lst in [("seed_list", c.get("seed_list"))] + \
                    [(f"seed_list_by_protocol.{k}", v) for k, v in (c.get("seed_list_by_protocol") or {}).items()]:
                if lst and len(set(lst)) != len(lst):
                    errs.append(f"calibration.controls[{c['name']}].{label}: seeds 重复")
                if lst and c.get("n_seeds") is not None and len(lst) < int(c["n_seeds"]):
                    errs.append(f"calibration.controls[{c['name']}].{label}: 只有 {len(lst)} 个 seed，少于 n_seeds={c['n_seeds']}")
        pos_names = [c["name"] for c in cal["controls"] if c["role"] == "positive"]
        pc = cal.get("positive_control")
        if pc and pc not in pos_names:
            errs.append(f"calibration.positive_control={pc!r} 不是已声明的阳性对照（{pos_names}）")
        if cal["background"].get("dedup_by", "binder_sequence") == "binder_sequence":
            for s in cal["background"]["strata"]:
                if not s.get("inputs_glob"):
                    errs.append(f"calibration.background.strata[{s['name']}]: dedup_by=binder_sequence 需要 inputs_glob")
        # gates.source=s00 但没有背景 → 矛盾
        for gname in ("s05", "s1"):
            g = d.get("gates", {}).get(gname, {})
            if g.get("source") == "s00" and not cal["background"]["strata"]:
                errs.append(f"gates.{gname}.source=s00 但 calibration.background.strata 为空")
        # ipSAE 第二轴线（按引擎 × 体系 × 口径）：引用的引擎 / 体系必须已声明；弃置线须小于复核线；
        # 线的口径必须与 geometry.ipsae.variant 一致（口径不同的线数值不可比，validate 直接拒绝）
        g05 = d.get("gates", {}).get("s05") or {}
        eff_variant = ((d.get("geometry") or {}).get("ipsae") or {}).get("variant") or "max"
        engine_names = set(self.engines())
        for ekey, per_asm in (g05.get("ipsae") or {}).items():
            if ekey not in engine_names:
                errs.append(f"gates.s05.ipsae: 引用未声明的引擎 {ekey!r}")
            for aname, node in (per_asm or {}).items():
                if aname not in (d.get("assemblies") or {}):
                    errs.append(f"gates.s05.ipsae.{ekey}: 引用未声明的体系 {aname!r}")
                dv, rv = (node or {}).get("discard"), (node or {}).get("review")
                if dv is not None and rv is not None and not dv < rv:
                    errs.append(f"gates.s05.ipsae.{ekey}.{aname}: ipSAE 弃置线 {dv} 须小于复核线 {rv}")
                lv = (node or {}).get("variant") or "max"
                if (node or {}).get("discard") is not None and lv != eff_variant:
                    errs.append(f"gates.s05.ipsae.{ekey}.{aname}: 线的口径是 {lv}，但场景 "
                                f"geometry.ipsae.variant={eff_variant}——口径不一致的线不生效，请改写一致")
        dv, rv = g05.get("ipsae_discard"), g05.get("ipsae_review")
        if (dv is not None or rv is not None):
            if dv is not None and rv is not None and not dv < rv:
                errs.append(f"gates.s05: ipSAE 弃置线 {dv} 须小于复核线 {rv}")
            if eff_variant != "max":
                errs.append(f"gates.s05: 不分引擎 / 体系的 ipSAE 简写线按 max 口径标定，而场景 "
                            f"geometry.ipsae.variant={eff_variant}——请改写为 gates.s05.ipsae 嵌套形式并标明口径")
            # 简写线在多引擎 / 多体系场景会被**全部**组合读到同一条线（v0.9.31 P2）：PAE 分布跨引擎、
            # 跨体系不可比（OD 二元的线曾泄漏给 Mol-1 三元）——这样的场景必须逐组合写明归属
            n_eng, n_asm = len(engine_names), len(d.get("assemblies") or {})
            if n_eng > 1 or n_asm > 1:
                errs.append(f"gates.s05: 不分引擎 / 体系的 ipSAE 简写线在 {n_eng} 个引擎 × {n_asm} 个体系的场景里"
                            "会被全部组合读到同一条线——请改写为 gates.s05.ipsae.<engine>.<assembly> 明确归属")
        # S1 ipSAE 否决策略（v0.9.30）：非 off 时至少要有一个引擎 × 体系设了线，否则策略空转——
        # 典型成因：场景换了 geometry.ipsae.variant，全部线因口径不一致失效（上面已报）
        veto = (d.get("gates", {}).get("s1") or {}).get("ipsae_veto")
        if veto is not None and veto != "off":
            has_line = bool((dv is not None or rv is not None)) or any(
                (node or {}).get("discard") is not None or (node or {}).get("review") is not None
                for per_asm in (g05.get("ipsae") or {}).values() for node in (per_asm or {}).values())
            if not has_line:
                errs.append(f"gates.s1.ipsae_veto={veto!r} 但 gates.s05 没有任何 ipSAE 线——否决策略空转；"
                            "先定线（或把 ipsae_veto 设为 off）")
        # 调度策略只选择子集，不改变原协议的种子身份；近门 / 晋级只能是 ipTM 轴的门（ipSAE 不驱动补种子）
        from .calibration import SCHEDULING_GATE_KEYS
        for pname, cfg in (d.get("scheduling", {}).get("protocols", {}) or {}).items():
            if pname not in self.protocols():
                errs.append(f"scheduling.{pname}: 引用未声明的协议")
                continue
            if not cfg.get("enabled", True):
                continue
            try:
                protocol_pool = self.protocol_seeds(pname)
            except ScenarioError as e:
                errs.append(str(e))
                continue
            pool = cfg.get("seed_list") if cfg.get("seed_list") is not None else protocol_pool
            if pool is None:
                errs.append(f"scheduling.{pname}: seeds_mode=any 时必须提供显式 seed_list")
                continue
            if len(set(pool)) != len(pool):
                errs.append(f"scheduling.{pname}: seed_list 有重复")
            if protocol_pool is not None and set(pool) != set(protocol_pool):
                errs.append(f"scheduling.{pname}: seed_list 必须与原协议种子集合一致；新种子协议须另建并重新校准")
            total = len(pool)
            initial = cfg.get("initial_seeds", total)
            if not 1 <= initial <= total:
                errs.append(f"scheduling.{pname}: initial_seeds 超出可用种子数")
            for gate_key in ("near_gate", "promotion_gate"):
                if cfg.get(gate_key) is not None and cfg[gate_key] not in SCHEDULING_GATE_KEYS:
                    errs.append(f"scheduling.{pname}.{gate_key}: {cfg[gate_key]!r} 不是 ipTM 轴的门——调度（近门 / 晋级补种子）"
                                "只看 ipTM 轴，ipSAE 是打标侧的第二轴，不驱动补种子")
            if cfg.get("near_margin") is not None and cfg.get("near_gate") is None:
                errs.append(f"scheduling.{pname}: near_margin 需要 near_gate")
            if cfg.get("near_gate") is not None and cfg.get("near_margin") is not None:
                n = cfg.get("near_gate_seeds")
                if n is None or not initial <= n <= total:
                    errs.append(f"scheduling.{pname}: near_gate_seeds 须在 initial_seeds 与总种子数之间")
            pg, pn = cfg.get("promotion_gate"), cfg.get("promotion_seeds")
            if (pg is None) != (pn is None):
                errs.append(f"scheduling.{pname}: promotion_gate 与 promotion_seeds 必须同时设置")
            if pn is not None and not initial <= pn <= total:
                errs.append(f"scheduling.{pname}: promotion_seeds 须在 initial_seeds 与总种子数之间")
        # 几何参照结构
        ref = d.get("geometry", {}).get("reference") or {}
        if ref.get("structure") and not os.path.isfile(self.abspath(ref["structure"])):
            errs.append(f"geometry.reference.structure 不存在: {self.abspath(ref['structure'])}")
        # 骨架 QC 口径自洽
        qc = d["scaffold"].get("qc") or {}
        if qc.get("cys_pair_check"):
            has_rule = (qc.get("expected_cys_count") is not None
                        or qc.get("cys_pairs_required") is not None
                        or qc.get("free_cys_allowed") is False)
            if not has_rule:
                errs.append("scaffold.qc.cys_pair_check=true 需要至少一条判据："
                            "expected_cys_count / cys_pairs_required / free_cys_allowed=false")
            elif (qc.get("cys_pairs_required") is not None and qc.get("expected_cys_count") is not None
                  and 2 * int(qc["cys_pairs_required"]) > int(qc["expected_cys_count"])):
                errs.append("scaffold.qc: cys_pairs_required×2 不能超过 expected_cys_count")
        # 序列 liabilities 预扫口径自洽（v0.10.2）：reference=wt 必须给且只给一个 WT 来源；文件须存在
        liab = d.get("liabilities") or {}
        if liab.get("reference") == "wt":
            has_seq, has_fa = bool(liab.get("wt_sequence")), bool(liab.get("wt_fasta"))
            if has_seq == has_fa:
                errs.append("liabilities.reference=wt 需要 liabilities.wt_sequence 或 liabilities.wt_fasta 中的一个（不能都给或都不给）")
            if has_fa and not os.path.isfile(self.abspath(liab["wt_fasta"])):
                errs.append(f"liabilities.wt_fasta 不存在: {self.abspath(liab['wt_fasta'])}")
        if liab and liab.get("reference") != "wt" and (liab.get("wt_sequence") or liab.get("wt_fasta")):
            errs.append("liabilities.reference=none 时不应再给 wt_sequence / wt_fasta（相对 WT 口径只在 reference=wt 下生效）")
        rng = liab.get("pi_range") if isinstance(liab, dict) else None
        if rng and not (float(rng[0]) < float(rng[1])):
            errs.append("liabilities.pi_range 需满足 [min, max] 且 min < max")
        # 靶点 MSA 记录数与声明一致（防陈旧配置）
        msa = d["target"].get("msa") or {}
        if msa.get("path") and msa.get("kind") != "none" and msa.get("n_seqs") is not None:
            p = self.abspath(msa["path"])
            if not os.path.isfile(p):
                errs.append(f"target.msa.path 不存在: {p}")
            else:
                try:
                    _, n = seqio.read_a3m_query(p)
                    if n != int(msa["n_seqs"]):
                        errs.append(f"target.msa.n_seqs={msa['n_seqs']} 与文件实际记录数 {n} 不一致")
                except Exception as e:  # noqa: BLE001
                    errs.append(f"target.msa.path 不可解析: {e}")
        # 精修位置：plugin 定稿为 S0.5 之后、S1 之前
        refn = d.get("refinement") or {}
        if refn.get("enabled") and refn.get("position") == "end":
            errs.append("refinement.position=end 与 plugin 定稿（S0.5 之后、S1 之前）冲突；"
                        "放在全部筛选之后会失去验证基准与横向对比维度")
        # 自定义结果布局需要 path_regex
        for ekey, eng in self.engines().items():
            res = eng.get("results") or {}
            if res.get("layout") == "custom" and not res.get("path_regex"):
                errs.append(f"engines.{ekey}.results: layout=custom 必须给 path_regex")
        return errs

    # ---------- 访问器 ----------
    def get(self, *keys: str, default: Any = None) -> Any:
        node: Any = self.data
        for k in keys:
            if not isinstance(node, dict) or k not in node:
                return default
            node = node[k]
        return node

    def abspath(self, p: str) -> str:
        return P.abspath(p, self.dir)

    def engines(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        e = self.data["engines"]
        for k, v in e.items():
            if k == "extra":
                out.update(v or {})
            elif isinstance(v, dict):
                out[k] = v
        return out

    def engine(self, key: str) -> Dict[str, Any]:
        if key not in self.engines():
            raise ScenarioError(f"未声明的引擎 {key!r}（已声明: {sorted(self.engines())}）")
        return self.engines()[key]

    def assemblies(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        a = self.data["assemblies"]
        for k, v in a.items():
            if k == "extra":
                out.update(v or {})
            else:
                out[k] = v
        return out

    def assembly(self, name: str) -> Dict[str, Any]:
        asm = self.assemblies()
        if name not in asm:
            raise ScenarioError(f"未声明的体系 {name!r}（已声明: {sorted(asm)}）")
        return asm[name]

    def protocols(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        p = self.data["protocols"]
        for k, v in p.items():
            if k in ("seed_root", "extra"):
                continue
            out[k] = v
        out.update(p.get("extra") or {})
        return out

    def protocol(self, name: str) -> Dict[str, Any]:
        pr = self.protocols()
        if name not in pr:
            raise ScenarioError(f"未声明的协议 {name!r}（已声明: {sorted(pr)}）")
        return pr[name]

    @staticmethod
    def _protocol_engines(proto: Dict[str, Any]) -> List[str]:
        if proto.get("engines"):
            return list(proto["engines"])
        return [proto.get("engine", "primary")]

    def protocol_seeds(self, name: str) -> Optional[List[int]]:
        """contiguous → seed_root 起连续；explicit → seed_list；any → None（不按 seed 过滤）。"""
        proto = self.protocol(name)
        mode = proto.get("seeds_mode", "contiguous")
        if mode == "any":
            return None
        if mode == "explicit":
            lst = proto.get("seed_list")
            if not lst:
                raise ScenarioError(f"protocols.{name}: seeds_mode=explicit 需要 seed_list")
            return [int(s) for s in lst]
        root = self.data["protocols"]["seed_root"]
        return [root + i for i in range(int(proto["seeds"]))]

    def protocol_samples(self, name: str) -> int:
        return int(self.protocol(name).get("samples", 1))

    def control_seeds(self, control: Dict[str, Any], protocol: str) -> Dict[str, Any]:
        """对照在给定协议下应使用的 seeds（返回 {"seeds": [...]|None, "source": ...}）。

        查找顺序: control.seed_list_by_protocol[protocol] → control.seed_list（仅当 seed_list_protocols
        未声明或包含该协议）→ 协议自身 seeds（any 模式为 None，由调用方决定是否报错）。
        一个对照可同时服务多个协议（如 Mol-1 随机 seeds 与 AF3 连续 seeds），每个协议各取各的 seeds。
        """
        by_proto = control.get("seed_list_by_protocol") or {}
        if protocol in by_proto:
            return {"seeds": [int(s) for s in by_proto[protocol]], "source": "seed_list_by_protocol"}
        bound = control.get("seed_list_protocols")
        if control.get("seed_list") and (bound is None or protocol in bound):
            return {"seeds": [int(s) for s in control["seed_list"]], "source": "seed_list"}
        return {"seeds": self.protocol_seeds(protocol), "source": "protocol"}

    # ---------- 序列 ----------
    def target_sequence(self) -> str:
        c = self.data["target"]["construct"]
        if c.get("sequence"):
            return seqio.check_protein(c["sequence"], "target.construct.sequence")
        if c.get("sequence_file"):
            recs = seqio.read_fasta(self.abspath(c["sequence_file"]))
            if c.get("record_name"):
                hit = [s for h, s in recs if h.startswith(c["record_name"])]
                if not hit:
                    raise ScenarioError(f"target.construct: FASTA 中无 header 以 "
                                        f"{c['record_name']!r} 开头的记录")
                seq = hit[0]
            else:
                seq = recs[0][1]
            return seqio.check_protein(seq, f"target.construct.sequence_file({c['sequence_file']})")
        raise ScenarioError("target.construct 需要 sequence 或 sequence_file")

    def control_sequence(self, c: Dict[str, Any]) -> str:
        if c.get("sequence"):
            return seqio.check_protein(c["sequence"], f"control {c['name']}")
        if c.get("sequence_file"):
            recs = seqio.read_fasta(self.abspath(c["sequence_file"]))
            if c.get("record_name"):
                hit = [s for h, s in recs if h.startswith(c["record_name"])]
                if not hit:
                    raise ScenarioError(f"control {c['name']}: FASTA 中无 header 以 "
                                        f"{c['record_name']!r} 开头的记录")
                seq = hit[0]
            else:
                seq = recs[0][1]
            return seqio.check_protein(seq, f"control {c['name']} sequence_file")
        raise ScenarioError(f"control {c['name']} 需要 sequence 或 sequence_file")

    def chain_sequence(self, chain: Dict[str, Any], design_sequence: Optional[str],
                       allow_missing_design: bool = False) -> str:
        src = chain["source"]
        if src == "design":
            if design_sequence is None:
                if allow_missing_design:
                    return "X"  # 仅用于校验阶段占位
                raise ScenarioError(f"链 {chain['id']} 需要设计序列（source=design）")
            return seqio.check_protein(design_sequence, f"design ({chain['id']})")
        if src == "target":
            return self.target_sequence()
        if src == "inline":
            return seqio.check_protein(chain["sequence"], f"chain {chain['id']}")
        if src == "file":
            recs = seqio.read_fasta(self.abspath(chain["sequence_file"]))
            if chain.get("record_name"):
                hit = [s for h, s in recs if h.startswith(chain["record_name"])]
                if not hit:
                    raise ScenarioError(f"chain {chain['id']}: FASTA 中无 header 以 "
                                        f"{chain['record_name']!r} 开头的记录")
                seq = hit[0]
            else:
                idx = int(chain.get("record", 0))
                if idx >= len(recs):
                    raise ScenarioError(f"chain {chain['id']}: record={idx} 超出 FASTA 记录数 {len(recs)}")
                seq = recs[idx][1]
            return seqio.check_protein(seq, f"chain {chain['id']} sequence_file")
        raise ScenarioError(f"未知 chain.source: {src}")

    def target_msa(self) -> Optional[str]:
        m = self.data["target"].get("msa") or {}
        if not m.get("path") or m.get("kind") == "none":
            return None
        return self.abspath(m["path"])

    def numbering_map(self) -> Dict[int, int]:
        """construct → auth 残基号映射（可选）。"""
        c = self.data["target"]["construct"]
        f = c.get("numbering_map")
        if not f:
            return {}
        p = self.abspath(f)
        out: Dict[int, int] = {}
        if p.endswith(".json"):
            import json
            raw = json.load(open(p, encoding="utf-8"))
            for k, v in raw.items():
                out[int(k)] = int(v)
        else:
            for line in open(p, encoding="utf-8"):
                parts = line.split()
                if len(parts) >= 2 and parts[0].lstrip("-").isdigit() and parts[1].lstrip("-").isdigit():
                    out[int(parts[0])] = int(parts[1])
        return out
