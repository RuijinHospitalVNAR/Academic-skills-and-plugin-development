#!/usr/bin/env bash
# recv_check.sh — 本机收包：.part → 完整性测试 → 解包 → 逐项 SHA-256 核对 → 才确认回传完成。
#
# 用法: bash skills/remote-compute/scripts/recv_check.sh results.tar.zst.part <unpack_root>
# <unpack_root> 须是不存在的新目录（不与旧包混层；混层会让逐项验收把旧结果算成本批的）。
# 退出码: 0 回传确认（.part 转正为正式包）/ 2 用法或前提不满足 / 3 包截断或损坏 /
#         4 解包失败 / 5 不是 pack_results.sh 打的包、或逐项 SHA-256 不符（缺文件 / 字节不符）。
# 未确认时 .part 原样保留供排查——未转正的包不得当回传结果用。
# 确认只代表「包完整且与本机逐项一致」；内容是否齐全由 accept_check.py 按清单逐项验收。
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
( cd "$DEST" && sha256sum -c .ship/filelist.sha256 --quiet ) \
  || { echo "逐项 SHA-256 核对未通过（上方 FAILED 行：缺文件或字节不符），未确认: $PART" >&2; exit 5; }

# 核对全部通过才转正：改名即「回传确认」
N=$(wc -l < "$DEST/.ship/filelist.txt")
sha256sum "$PART" | sed "s|  .*|  $(basename "$FINAL")|" > "$FINAL.sha256"
mv "$PART" "$FINAL"
echo "回传确认: $FINAL（$N 个结果文件，解包于 $DEST；归档哈希见 $FINAL.sha256）"
echo "下一步: accept_check.py 按清单逐项验收，通过后再 cache 登记"
