#!/usr/bin/env bash
# pack_results.sh — 远端结果打包：把归档写到 stdout，逐份核对配对产物齐全后才打包。
#
# 经 ssh 由本机执行（脚本正文走 stdin，远端不落地任何文件）:
#   ssh -i <DEPLOY_KEY_PATH> -p <REMOTE_PORT> <USER>@<REMOTE_HOST> \
#       'bash -s -- <out_root> <need> [--check | --allow-partial]' \
#       < skills/remote-compute/scripts/pack_results.sh > results.tar.zst.part
#
# <need> = 派单前定下的必需产物清单（SKILL.md §2.2），决定每份 summary 必须配齐哪些文件:
#   summary        只收 summary —— 只做 ipTM 汇总的精简包
#   struct         summary + 同样本编号的 cif —— 几何门 / MD 等结构下游
#   ipsae          summary + cif + 同样本编号的 full_data —— ipSAE / 清单 pae_required / 任何要 PAE 的下游
# 选项:
#   --check         只核对不打包（冒烟后 / 回传前跑，不传数据）
#   --allow-partial 明知不全仍打包（排错用；缺口由本地 accept_check.py 逐项列出）
# 退出码: 0 成功 / 2 用法错误 / 3 清单为空 / 4 配对产物不全 / 其它 = sha256sum·tar·zstd 失败
# 适配 mol1 / opendde 布局（<job>_summary_confidence_sample_<n>.json）；af3 等布局先按场景 results.* 改下方模式。
# PAE 的**内容**有效性（JSON 可解析 + 有效方阵）不在这里验——由本地 accept_check.py 与 cache 登记核验。
set -euo pipefail

ROOT="${1:?用法: bash -s -- <out_root> <summary|struct|ipsae> [--check | --allow-partial]}"
NEED="${2:?用法: bash -s -- <out_root> <summary|struct|ipsae> [--check | --allow-partial]}"
MODE="${3:-}"
case "$MODE" in ""|--check|--allow-partial) ;; *) echo "未知选项: $MODE（--check | --allow-partial）" >&2; exit 2 ;; esac
cd "$ROOT"
case "$NEED" in
  summary) PATTERNS=(-name '*summary_confidence_sample_*.json') ;;
  struct)  PATTERNS=(-name '*summary_confidence_sample_*.json' -o -name '*_sample_*.cif') ;;
  ipsae)   PATTERNS=(-name '*summary_confidence_sample_*.json' -o -name '*_sample_*.cif' -o -name '*_full_data_sample_*.json') ;;
  *) echo "未知的必需产物清单: $NEED（summary | struct | ipsae）" >&2; exit 2 ;;
esac

# 清单在输出根内生成、成员是相对路径：绝对路径清单会让归档带进宿主机的目录层级
build_list() { find . \( "${PATTERNS[@]}" \) ! -path './.ship/*' | sort; }

# 逐份 summary 核对配对产物：同样本编号的 cif / full_data 必须在同目录（不拿别的样本顶替）
check_pairs() {
  local n_bad=0 n_seen=0 s d sfx n miss
  while IFS= read -r s; do
    case "$s" in *_summary_confidence_sample_*.json) ;; *) continue ;; esac   # 只以 summary 为基准逐份核对
    n_seen=$((n_seen + 1))
    d=$(dirname "$s"); sfx=${s#*_summary_confidence_sample_}; n=${sfx%.json}
    miss=""
    if [ "$NEED" != summary ]; then
      compgen -G "$d/*_sample_$n.cif" >/dev/null || miss="$miss cif(_sample_$n)"
    fi
    if [ "$NEED" = ipsae ]; then
      compgen -G "$d/*full_data_sample_$n.json" >/dev/null || miss="$miss full_data(_sample_$n)"
    fi
    if [ -n "$miss" ]; then
      n_bad=$((n_bad + 1))
      [ "$n_bad" -le 20 ] && echo "  不全: $s 缺$miss" >&2
    fi
  done
  if [ "$n_seen" -eq 0 ]; then
    echo "清单里没有 summary: $ROOT 下没有 *summary_confidence_sample_*.json" >&2
    return 3
  fi
  if [ "$n_bad" -gt 0 ]; then
    echo "必需产物不全（$NEED）：$n_seen 份 summary 中 $n_bad 份缺配对文件。先按 SKILL.md §2.4 判完成；" \
         "确认不再产出后仍要打部分包，加 --allow-partial" >&2
    return 4
  fi
}

if [ "$MODE" = "--check" ]; then
  LIST=$(build_list) || true
  [ -n "$LIST" ] || { echo "清单为空: $ROOT 下没有匹配的结果文件" >&2; exit 3; }
  check_pairs <<< "$LIST"
  echo "配对齐全（$NEED）：$(printf '%s\n' "$LIST" | wc -l) 个文件已就位"
  exit 0
fi

mkdir -p .ship
build_list > .ship/filelist.txt
[ -s .ship/filelist.txt ] || { echo "清单为空: $ROOT 下没有匹配的结果文件" >&2; exit 3; }
if [ "$MODE" != "--allow-partial" ]; then
  check_pairs < .ship/filelist.txt
fi
# 逐项 SHA-256：清单里任一文件缺失 / 不可读 → sha256sum 非零 → 本脚本非零退出。
# 哈希先于打包计算：仍在写入的文件会让本地逐项核对失败（写入中的文件不算完成）
xargs -d '\n' -a .ship/filelist.txt sha256sum > .ship/filelist.sha256
tar -cf - --no-recursion -T .ship/filelist.txt ./.ship/filelist.txt ./.ship/filelist.sha256 | zstd -3 -T0 -q
