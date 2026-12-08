"""plugins — 场景特定业务逻辑的挂载点。

场景可在 scenarios/<id>/metrics.py 里定义自己的指标（骨架特定 QC、靶点家族特定构象读数等），
核心通过本模块动态加载，**核心代码不需要为新场景改动**。

约定（二选一）:
  def register(registry: dict) -> None:   # 往 registry 里塞 {指标名: fn(ctx) -> 值}
  METRICS = {"指标名": fn}                 # 或直接给模块级字典
ctx 由 geometry.evaluate_structure 构造，含 scenario/model/binder/target/row/contact_cutoff 等。
"""
from __future__ import annotations

import importlib.util
import os
from typing import Any, Dict

from .scenario import Scenario


def load_metrics(scn: Scenario) -> Dict[str, Any]:
    rel = scn.get("plugins", "metrics_module")
    if not rel:
        return {}
    path = scn.abspath(rel)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"场景 metrics_module 不存在: {path}")
    spec = importlib.util.spec_from_file_location(f"pdd_scenario_{scn.data['id']}_metrics", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载 {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    registry: Dict[str, Any] = {}
    if hasattr(mod, "register"):
        mod.register(registry)
    if hasattr(mod, "METRICS"):
        registry.update(getattr(mod, "METRICS"))
    if not registry:
        raise ValueError(f"{path}: 既无 register() 也无 METRICS")
    for name, fn in registry.items():
        if not callable(fn):
            raise TypeError(f"{path}: 指标 {name} 不是可调用对象")
    return registry
