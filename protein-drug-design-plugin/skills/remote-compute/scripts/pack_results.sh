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
# 退出码: 0 成功 / 2 用法错误 / 3 清单为空 / 4 配对产物不全 / 6 悬空软链（目标缺失或不是常规文件）/
#         7 作业名错配（目录作业名 ≠ summary 文件名） / 其它 = sha256sum·tar·zstd 失败
# 适配 mol1 / opendde 布局（<job>_summary_confidence_sample_<n>.json）；af3 等布局先按场景 results.* 改下方模式。
# 打包用 tar -h：清单里的软链按实体入包（目标必须是可读的常规文件，悬空软链明确报错）——
# 软链问题在源端解决，不拖到收包端才暴露。
# PAE 的**内容**有效性、结构可解析性、PAE 维度与结构 token 数的一致性不在这里验——由本地
# accept_check.py 实际解析核对（§2.6），全绿后才能清理远端原件。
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

# 软链核对（在配对核对之前）：软链必须有可解析的常规文件目标，否则收包端 SHA-256 必失败
check_symlinks() {
  local bad=0 n_link=0 s tgt
  while IFS= read -r s; do
    [ -L "$s" ] || continue
    tgt=$(readlink "$s" 2>/dev/null || echo "?")
    if [ -f "$s" ]; then
      n_link=$((n_link + 1))
      [ "$n_link" -le 20 ] && echo "  软链按实体入包: $s -> $tgt" >&2
    else
      bad=$((bad + 1))
      [ "$bad" -le 20 ] && echo "  悬空软链（目标缺失或不是常规文件）: $s -> $tgt" >&2
    fi
  done
  if [ "$bad" -gt 0 ]; then
    echo "清单含 $bad 个悬空软链：先在源端落实体（cp -L 到同名路径）或删掉软链再打包。" \
         "悬空软链随包只会让收包端 SHA-256 失败" >&2
    return 6
  fi
  if [ "$n_link" -gt 0 ]; then
    echo "清单含 $n_link 个软链，将按实体（tar -h）打包" >&2
  fi
}

# 逐份 summary 核对配对产物：同样本编号的 cif / full_data 必须在**同目录**且**文件名带本作业名前缀**
# （不拿别的样本、也不拿别的作业的文件顶替——与核心 scan_records / accept_check 的认领规则一致，v0.9.31）
check_pairs() {
  local n_bad=0 n_seen=0 n_mm=0 s d sd jd sfx n miss job dir_job
  while IFS= read -r s; do
    case "$s" in *_summary_confidence_sample_*.json) ;; *) continue ;; esac   # 只以 summary 为基准逐份核对
    n_seen=$((n_seen + 1))
    d=$(dirname "$s"); sfx=${s#*_summary_confidence_sample_}; n=${sfx%.json}
    job=${s##*/}; job=${job%_summary_confidence_sample_*}      # 作业名 = summary 文件名的前缀
    # 目录作业名（<job>/seed_<seed>/predictions/）必须与文件名一致（v0.9.32 P1）：
    # 修复前只从 summary 文件名取作业名、不与目录交叉验证——目录 J 里的一套 J_rerun_* 文件会被当成 J 的
    sd=$(dirname "$d"); jd=$(dirname "$sd"); dir_job=${jd##*/}
    if [ "$dir_job" != "$job" ]; then
      n_mm=$((n_mm + 1))
      [ "$n_mm" -le 20 ] && echo "  作业名错配: 目录作业名 '$dir_job' ≠ 文件名作业名 '$job'（$s）" >&2
      continue
    fi
    miss=""
    if [ "$NEED" != summary ]; then
      compgen -G "$d/${job}_sample_$n.cif" >/dev/null || miss="$miss ${job}_sample_$n.cif"
    fi
    if [ "$NEED" = ipsae ]; then
      compgen -G "$d/${job}_full_data_sample_$n.json" >/dev/null || miss="$miss ${job}_full_data_sample_$n.json"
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
  if [ "$n_mm" -gt 0 ]; then
    echo "作业名错配 $n_mm 份（目录与 summary 文件名不一致——重跑后缀 / 合并目录 / 拷错位置）：" \
         "先核对目录与文件名是否对应同一作业；错配文件不会入包" >&2
    return 7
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
  check_symlinks <<< "$LIST"
  check_pairs <<< "$LIST"
  echo "配对齐全（$NEED）：$(printf '%s\n' "$LIST" | wc -l) 个文件已就位"
  exit 0
fi

mkdir -p .ship
build_list > .ship/filelist.txt
[ -s .ship/filelist.txt ] || { echo "清单为空: $ROOT 下没有匹配的结果文件" >&2; exit 3; }
check_symlinks < .ship/filelist.txt
if [ "$MODE" != "--allow-partial" ]; then
  check_pairs < .ship/filelist.txt
fi
# 档位随归档保存（v0.9.32）：accept_check 读回 .ship/need.txt 自动采用 / 核对，不再依赖人工重复传参
printf '%s\n' "$NEED" > .ship/need.txt
# 逐项 SHA-256：清单里任一文件缺失 / 不可读 → sha256sum 非零 → 本脚本非零退出。
# 哈希先于打包计算：仍在写入的文件会让本地逐项核对失败（写入中的文件不算完成）
xargs -d '\n' -a .ship/filelist.txt sha256sum > .ship/filelist.sha256
# tar -h：软链按实体入包，收包端解出的就是常规文件（sha256sum 与 tar -h 同样跟随软链，两端一致）
tar -chf - --no-recursion -T .ship/filelist.txt ./.ship/filelist.txt ./.ship/filelist.sha256 ./.ship/need.txt | zstd -3 -T0 -q
