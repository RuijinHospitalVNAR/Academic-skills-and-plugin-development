#!/usr/bin/env python3
"""Repository-wide multi-plugin linter (zero third-party dependencies).

Checks all active plugins:
  1. .trae-plugin/plugin.json is valid JSON with required fields.
  2. Every skill directory has SKILL.md with valid YAML frontmatter:
     - `name` matches directory name
     - `description` is non-empty and <= 1024 chars
  3. Relative markdown links inside SKILL.md resolve to existing files/dirs
     (ensuring no broken links after installation).
  4. All Python files across all plugins compile cleanly.
  5. protein-drug-design-plugin/workflow.yaml matches
     protein-design-workflow/references/workflow.yaml.
  6. No __pycache__ directories tracked or left inside plugin trees.
"""
from __future__ import annotations

import json
import py_compile
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGINS = [
    "protein-drug-design-plugin",
    "academic-writing-plugin",
    "skill-dev-plugin",
]


def parse_frontmatter(text: str) -> tuple[dict[str, str] | None, str | None]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
    if not m:
        return None, "missing YAML frontmatter block"
    fm: dict[str, str] = {}
    cur_key: str | None = None
    cur_val: list[str] = []
    for line in m.group(1).splitlines():
        km = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        if km and not line.startswith(" "):
            if cur_key is not None:
                fm[cur_key] = "\n".join(cur_val).strip().strip('"').strip("'")
            cur_key = km.group(1)
            cur_val = [km.group(2)]
        elif cur_key is not None:
            cur_val.append(line.strip())
    if cur_key is not None:
        fm[cur_key] = "\n".join(cur_val).strip().strip('"').strip("'")
    return fm, None


def main() -> int:
    errors: list[str] = []
    warnings: list[str] = []
    total_skills = 0
    total_py = 0
    seen_skill_names: dict[str, str] = {}

    for plugin in PLUGINS:
        pdir = REPO_ROOT / plugin
        if not pdir.is_dir():
            errors.append(f"[{plugin}] missing plugin directory")
            continue

        manifest = pdir / ".trae-plugin" / "plugin.json"
        if not manifest.is_file():
            errors.append(f"[{plugin}] missing .trae-plugin/plugin.json")
        else:
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
                for key in ("name", "version", "description", "skills"):
                    if not data.get(key):
                        errors.append(f"[{plugin}] plugin.json missing required key: {key}")
            except Exception as exc:
                errors.append(f"[{plugin}] invalid plugin.json: {exc}")

        skills_dir = pdir / "skills"
        if not skills_dir.is_dir():
            errors.append(f"[{plugin}] missing skills/ directory")
            continue

        for sdir in sorted(d for d in skills_dir.iterdir() if d.is_dir()):
            total_skills += 1
            if sdir.name in seen_skill_names:
                errors.append(
                    f"[{plugin}/{sdir.name}] duplicate skill name also in {seen_skill_names[sdir.name]}"
                )
            seen_skill_names[sdir.name] = plugin

            skill_md = sdir / "SKILL.md"
            if not skill_md.is_file():
                errors.append(f"[{plugin}/{sdir.name}] missing SKILL.md")
                continue

            text = skill_md.read_text(encoding="utf-8", errors="replace")
            fm, err = parse_frontmatter(text)
            if err or fm is None:
                errors.append(f"[{plugin}/{sdir.name}] {err}")
            else:
                if fm.get("name") != sdir.name:
                    errors.append(
                        f"[{plugin}/{sdir.name}] frontmatter name={fm.get('name')!r} != dir name"
                    )
                desc = fm.get("description", "")
                if not desc:
                    errors.append(f"[{plugin}/{sdir.name}] empty description")
                elif len(desc) > 1024:
                    errors.append(
                        f"[{plugin}/{sdir.name}] description too long ({len(desc)} > 1024 chars)"
                    )

            # Check markdown relative links [label](target)
            for target in re.findall(r"\]\(([^)]+)\)", text):
                t = target.strip().split("#")[0]
                if not t or t.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                if "<" in t or ">" in t or "*" in t:
                    continue
                resolved = (sdir / t).resolve()
                if not resolved.exists():
                    errors.append(f"[{plugin}/{sdir.name}] broken relative link in SKILL.md: {target}")

            # Warn on oversized SKILL.md (>500 lines)
            n_lines = text.count("\n") + 1
            if n_lines > 550:
                warnings.append(f"[{plugin}/{sdir.name}] SKILL.md is {n_lines} lines (consider moving details to references/)")

        # Check __pycache__
        for pc in pdir.rglob("__pycache__"):
            errors.append(f"[{plugin}] __pycache__ directory present: {pc.relative_to(REPO_ROOT)}")

        # Compile all python scripts in memory (no __pycache__ side effects)
        for py in sorted(pdir.rglob("*.py")):
            total_py += 1
            try:
                compile(py.read_text(encoding="utf-8", errors="replace"), str(py), "exec")
            except Exception as exc:
                errors.append(f"[{plugin}] syntax error in {py.relative_to(REPO_ROOT)}: {exc}")

    # Verify workflow.yaml sync inside protein-drug-design-plugin
    wf_root = REPO_ROOT / "protein-drug-design-plugin" / "workflow.yaml"
    wf_ref = (
        REPO_ROOT
        / "protein-drug-design-plugin"
        / "skills"
        / "protein-design-workflow"
        / "references"
        / "workflow.yaml"
    )
    if not wf_ref.is_file() or wf_root.read_text(encoding="utf-8") != wf_ref.read_text(encoding="utf-8"):
        errors.append("protein-drug-design-plugin/workflow.yaml out of sync with protein-design-workflow/references/workflow.yaml")

    print(f"plugin-lint: checked {len(PLUGINS)} plugins, {total_skills} skills, {total_py} Python files.")
    for w in warnings:
        print(f"  WARN: {w}")
    for e in errors:
        print(f"  FAIL: {e}")

    if errors:
        print(f"plugin-lint FAILED with {len(errors)} error(s).")
        return 1
    print("plugin-lint PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
