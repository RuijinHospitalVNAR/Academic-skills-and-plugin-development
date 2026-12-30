#!/usr/bin/env bash
# ============================================================================
# Academic-skills-and-plugin-development · 多插件统一安装器 (install.sh)
#
# 用法:
#   bash install.sh <agent> [plugins...] [--symlink]
#
# 参数:
#   <agent>     trae | claude | codex | antigravity | cursor | windsurf | opencode | openclaw | generic | list
#   [plugins]   protein-drug-design | academic-writing | skill-dev | all (默认: all)
#   --symlink   使用软链接安装（推荐开发者本地同步仓库修改）
#
# 示例:
#   bash install.sh claude protein-drug-design
#   bash install.sh trae protein-drug-design academic-writing
#   bash install.sh antigravity all --symlink
#   bash install.sh list
# ============================================================================
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ALL_PLUGINS=("protein-drug-design" "academic-writing" "skill-dev")

usage() {
  cat <<'EOF'
多插件统一安装器 — Academic-skills-and-plugin-development

用法:
  bash install.sh <agent> [plugins...] [--symlink]

支持 Agent 目标:
  trae         Trae / Trae CN        -> ~/.trae-cn/skills (或 ~/.trae/skills)
  claude       Claude Code           -> ~/.claude/skills
  codex        OpenAI Codex CLI      -> ~/.codex/skills (或 $CODEX_HOME/skills)
  antigravity  Google Antigravity    -> ~/.gemini/antigravity/skills
  cursor       Cursor                -> ~/.agents/skills (+ Rules 提示)
  windsurf     Windsurf              -> ~/.agents/skills (+ Rules 提示)
  opencode     OpenCode              -> ~/.config/opencode/skills
  openclaw     OpenClaw / 桌面 Agent -> ~/.agents/skills
  generic      通用 agents-skills    -> ~/.agents/skills
  list         显示本帮助与插件清单

可选插件 (可多选，默认 all):
  protein-drug-design   蛋白药物设计与靶点发现 (19 项技能)
  academic-writing      学术论文组织、撰写、审稿、回复与国自然基金 (18 项技能)
  skill-dev             Agent Skills & MCP 开发、评测与治理 (4 项技能)
  all                   安装上述全部 3 个插件 (41 项技能)

选项:
  --symlink             使用软链接代替拷贝（适合本地开发与 git pull 实时更新）

姐妹仓库（科研绘图 / PPT / 动画）:
  https://github.com/RuijinHospitalVNAR/Scientific-Figure-Skills
EOF
}

if [ $# -lt 1 ] || [ "${1:-}" = "list" ] || [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  usage
  exit 0
fi

AGENT="$1"
shift

USE_SYMLINK=0
SELECTED=()
for arg in "$@"; do
  case "$arg" in
    --symlink) USE_SYMLINK=1 ;;
    all) SELECTED=("${ALL_PLUGINS[@]}") ;;
    protein-drug-design|protein-drug-design-plugin) SELECTED+=("protein-drug-design") ;;
    academic-writing|academic-writing-plugin) SELECTED+=("academic-writing") ;;
    skill-dev|skill-dev-plugin) SELECTED+=("skill-dev") ;;
    *)
      echo "[error] 未知参数或插件名: $arg" >&2
      usage
      exit 2
      ;;
  esac
done

if [ ${#SELECTED[@]} -eq 0 ]; then
  SELECTED=("${ALL_PLUGINS[@]}")
fi

# Resolve destination directory
TOOL_NAME=""
DEST=""
case "$AGENT" in
  trae)
    if [ -d "$HOME/.trae-cn" ]; then DEST="$HOME/.trae-cn/skills"; TOOL_NAME="Trae CN"
    elif [ -d "$HOME/.trae" ]; then DEST="$HOME/.trae/skills"; TOOL_NAME="Trae"
    else DEST="$HOME/.trae-cn/skills"; TOOL_NAME="Trae CN"; fi
    ;;
  claude)      DEST="$HOME/.claude/skills"; TOOL_NAME="Claude Code" ;;
  codex)       DEST="${CODEX_HOME:-$HOME/.codex}/skills"; TOOL_NAME="Codex CLI" ;;
  antigravity) DEST="$HOME/.gemini/antigravity/skills"; TOOL_NAME="Google Antigravity" ;;
  cursor)      DEST="$HOME/.agents/skills"; TOOL_NAME="Cursor (via agents-skills)" ;;
  windsurf)    DEST="$HOME/.agents/skills"; TOOL_NAME="Windsurf (via agents-skills)" ;;
  opencode)    DEST="$HOME/.config/opencode/skills"; TOOL_NAME="OpenCode" ;;
  openclaw|generic) DEST="$HOME/.agents/skills"; TOOL_NAME="OpenClaw/generic (agents-skills)" ;;
  *)
    echo "[error] 不支持的 Agent 目标: $AGENT" >&2
    usage
    exit 2
    ;;
esac

mkdir -p "$DEST"

TOTAL=0
for p in "${SELECTED[@]}"; do
  SRC="$REPO_DIR/${p}-plugin/skills"
  if [ ! -d "$SRC" ]; then
    echo "[warn] 跳过缺失目录: $SRC" >&2
    continue
  fi
  COUNT=0
  for d in "$SRC"/*/; do
    [ -f "$d/SKILL.md" ] || continue
    name="$(basename "$d")"
    target="$DEST/$name"
    rm -rf "$target"
    if [ "$USE_SYMLINK" -eq 1 ]; then
      ln -s "${d%/}" "$target"
    else
      cp -r "${d%/}" "$target"
    fi
    COUNT=$((COUNT + 1))
    TOTAL=$((TOTAL + 1))
  done
  mode_label=$([ "$USE_SYMLINK" -eq 1 ] && echo "symlink" || echo "copy")
  echo "[$TOOL_NAME] 插件 ${p}-plugin: 已安装 $COUNT 个技能 ($mode_label) -> $DEST"
done

echo ""
echo "[$TOOL_NAME] 合计安装 $TOTAL 个技能 -> $DEST"
echo "[$TOOL_NAME] 重启或开启新会话后生效。"

if [ "$AGENT" = "cursor" ]; then
  cat <<'EOF'

[Cursor 追加提示] 若未安装 agents-skills 社区扩展，请在项目 .cursorrules 或 Settings > Rules 中加入：
  "任务匹配时先读 ~/.agents/skills/<skill-name>/SKILL.md 再执行（可用技能见该目录）"
EOF
elif [ "$AGENT" = "windsurf" ]; then
  echo ""
  echo "[Windsurf 追加提示] 请在 Cascade > Rules 中加入：\"任务匹配时先读 ~/.agents/skills/<skill-name>/SKILL.md 再执行（可用技能见该目录）\""
fi
