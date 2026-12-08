"""paths — <PLACEHOLDER> 解析与路径规范化。

场景配置里的绝对路径用占位符书写（开发/公开副本脱敏），运行时由核心解析：
  优先级  CLI --set NAME=VALUE  >  环境变量 PDD_NAME  >  报错（不静默猜路径）
同时展开 ~ 与相对路径（相对场景目录）。

占位符名必须**全大写且至少 2 个字符**（如 <WORKSPACE_ROOT>、<TOOLS_ROOT>），
这样文档里的 <X> / <s> 之类示意写法不会被误当成待解析占位符。
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, Iterable, List

PLACEHOLDER_RE = re.compile(r"<([A-Z][A-Z0-9_]+)>")
ENV_PREFIX = "PDD_"


class UnresolvedPlaceholder(Exception):
    pass


def find_placeholders(text: str) -> List[str]:
    return sorted(set(PLACEHOLDER_RE.findall(text)))


def resolve_text(text: str, overrides: Dict[str, str] | None = None, env: Dict[str, str] | None = None) -> str:
    overrides = overrides or {}
    env = os.environ if env is None else env
    missing: List[str] = []

    def sub(m: re.Match) -> str:
        name = m.group(1)
        if name in overrides:
            return overrides[name]
        if ENV_PREFIX + name in env:
            return env[ENV_PREFIX + name]
        missing.append(name)
        return m.group(0)

    out = PLACEHOLDER_RE.sub(sub, text)
    if missing:
        raise UnresolvedPlaceholder(
            "未解析的占位符: " + ", ".join(sorted(set(missing))) +
            f"（用 --set NAME=VALUE 或环境变量 {ENV_PREFIX}NAME 提供）")
    return out


def resolve_obj(obj: Any, overrides: Dict[str, str] | None = None, env: Dict[str, str] | None = None) -> Any:
    """递归解析所有字符串值中的占位符。"""
    if isinstance(obj, str):
        return resolve_text(obj, overrides, env)
    if isinstance(obj, list):
        return [resolve_obj(v, overrides, env) for v in obj]
    if isinstance(obj, dict):
        return {k: resolve_obj(v, overrides, env) for k, v in obj.items()}
    return obj


def abspath(p: str, base_dir: str) -> str:
    """~ 展开 + 相对 base_dir 归一。"""
    p = os.path.expanduser(p)
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(base_dir, p))


def collect_placeholders(obj: Any) -> List[str]:
    out: set = set()
    if isinstance(obj, str):
        out.update(find_placeholders(obj))
    elif isinstance(obj, list):
        for v in obj:
            out.update(collect_placeholders(v))
    elif isinstance(obj, dict):
        for v in obj.values():
            out.update(collect_placeholders(v))
    return sorted(out)


def fmt_missing(names: Iterable[str]) -> str:
    return ", ".join(f"<{n}> (--set {n}=... 或 {ENV_PREFIX}{n})" for n in names)
