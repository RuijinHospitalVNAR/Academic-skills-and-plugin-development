#!/usr/bin/env bash
# recv_check.sh — 本机收包：.part → 完整性测试 → 解包 → 三方核对 → 才确认回传完成。
#
# 用法: bash skills/remote-compute/scripts/recv_check.sh results.tar.zst.part <unpack_root>
# <unpack_root> 须是不存在的新目录（不与旧包混层；混层会让逐项验收把旧结果算成本批的）。
# 退出码: 0 回传确认（.part 转正为正式包）/ 2 用法或前提不满足 / 3 包截断或损坏 / 4 解包失败 /
#         5 逐项不符（含：SHA-256 不符、清单与哈希清单覆盖不一致、解包出现清单外文件、解包出现软链）。
# 三方核对（缺一不转正）:
#   ① filelist.txt ↔ filelist.sha256：清单里每个文件有且只有一条哈希记录，哈希记录不超出清单
#     ——「文件在清单里但没有哈希行」的包，sha256sum -c 是查不出来的（它只核对哈希清单里有的条目）
#   ② 解包产物 ↔ filelist.txt：解包后不得出现清单外的常规文件（防夹带）
#   ③ 解包产物不得含软链：打包端已用 tar -h 落实体；出现软链 = 不是本流程打的包，或包被动过
# 未确认时 .part 原样保留供排查——未转正的包不得当回传结果用。
# 确认只代表「包完整、逐项一致、覆盖完备」；内容是否可用（结构可解析、PAE 维度对）由
# accept_check.py 按清单逐项验收（§2.6），全绿后才能清理远端原件（§2.7）。
set -euo pipefail

PART="${1:?用法: recv_check.sh <包.part> <unpack_root>}"
DEST="${2:?用法: recv_check.sh <包.part> <unpack_root>}"
[ -f "$PART" ] || { echo "包不存在: $PART" >&2; exit 2; }
FINAL="${PART%.part}"
[ "$FINAL" != "$PART" ] || { echo "包名须以 .part 结尾（未确认的包不得当正式包用）: $PART" >&2; exit 2; }
[ ! -e "$FINAL" ] || { echo "正式包已存在，先移走再收: $FINAL" >&2; exit 2; }
[ ! -e "$DEST" ] || { echo "解包根已存在（不与旧包混层）: $DEST" >&2; exit 2; }

zstd -t "$PART" || { echo "完整性测试未通过（截断 / 损坏），未确认: $PART" >&2; exit 3; }
mkdir -p "$DEST"
zstd -dc "$PART" | tar -xf - -C "$DEST" || { echo "解包失败，未确认: $PART（$DEST 是半截解包，排查后删掉再重收）" >&2; exit 4; }
[ -f "$DEST/.ship/filelist.sha256" ] && [ -f "$DEST/.ship/filelist.txt" ] \
  || { echo "包内缺 .ship/filelist.txt 或 .ship/filelist.sha256——不是 pack_results.sh 打的包，无法逐项核对" >&2; exit 5; }
if [ -f "$DEST/.ship/need.txt" ]; then
  NEED=$(tr -d '[:space:]' < "$DEST/.ship/need.txt")
  case "$NEED" in summary|struct|ipsae) echo "打包档位: $NEED（accept_check 会自动采用）" ;;
                 *) echo "包内 .ship/need.txt 内容非法（$NEED）——应为 summary / struct / ipsae" >&2; exit 5 ;; esac
else
  echo "提示: 包内没有 .ship/need.txt（旧包）——验收时请显式传 --need <打包档位>" >&2
fi

if ! (
  cd "$DEST"
  # 逐项 SHA-256（只覆盖哈希清单里有的条目——覆盖核对在后面）
  sha256sum -c .ship/filelist.sha256 --quiet || {
    echo "逐项 SHA-256 核对未通过（上方 FAILED 行：缺文件或字节不符）" >&2
    exit 5
  }
  strip_hash() { sed -E 's/^[0-9a-fA-F]{64}  //'; }
  if grep -q '^\\' .ship/filelist.sha256; then
    echo "哈希清单含转义行（文件名含反斜杠 / 换行）——本流程不支持这种路径，先在源端重命名" >&2
    exit 5
  fi
  # ① 清单 ↔ 哈希清单：每个应收文件有且只有一条哈希记录，双向都不许多
  dup1=$(sort .ship/filelist.txt | uniq -d)
  [ -z "$dup1" ] || { echo "清单有重复条目:" >&2; echo "$dup1" | head -5 >&2; exit 5; }
  dup2=$(strip_hash < .ship/filelist.sha256 | LC_ALL=C sort | uniq -d)
  [ -z "$dup2" ] || { echo "哈希清单有重复条目:" >&2; echo "$dup2" | head -5 >&2; exit 5; }
  diff1=$(comm -3 <(LC_ALL=C sort .ship/filelist.txt) <(strip_hash < .ship/filelist.sha256 | LC_ALL=C sort))
  [ -z "$diff1" ] || {
    echo "清单与哈希清单覆盖不一致（< 只在清单 = 没有哈希记录的文件；> 只在哈希清单 = 多出的哈希记录）:" >&2
    echo "$diff1" | head -10 >&2
    exit 5
  }
  # ② 解包产物 ↔ 清单：不得出现清单外的常规文件（防夹带）
  extra=$(comm -13 <(LC_ALL=C sort .ship/filelist.txt) <(find . -type f ! -path './.ship/*' | LC_ALL=C sort))
  [ -z "$extra" ] || { echo "解包后出现清单外的文件（疑似夹带）:" >&2; echo "$extra" | head -10 >&2; exit 5; }
  # ③ 解包产物不得含软链（打包端 tar -h 已落实体）
  links=$(find . -type l ! -path './.ship/*' | head -5)
  [ -z "$links" ] || { echo "解包后存在软链（本流程打包时已按实体入包）:" >&2; echo "$links" >&2; exit 5; }
); then
  echo "未确认: $PART（.part 原样保留供排查）" >&2
  exit 5
fi

# 核对全部通过才转正：改名即「回传确认」
N=$(wc -l < "$DEST/.ship/filelist.txt")
sha256sum "$PART" | sed "s|  .*|  $(basename "$FINAL")|" > "$FINAL.sha256"
mv "$PART" "$FINAL"
echo "回传确认: $FINAL（$N 个结果文件，解包于 $DEST；归档哈希见 $FINAL.sha256）"
echo "下一步: accept_check.py --need <打包档位> 按清单逐项验收（含结构与 PAE 可用性），全绿后再 cache 登记 / 清理远端原件"
