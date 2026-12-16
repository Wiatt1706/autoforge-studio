#!/usr/bin/env bash
# 一键批量生成 Runfold 闲鱼 / 官网激活卡密
# 用法示例：
#   ./gen_keys.sh 10 pro 30 3 "闲鱼30天Pro月卡"
#   ./gen_keys.sh 20 pro 7 1 "闲鱼1元7天体验卡"
#   ./gen_keys.sh 5 ultra 365 10 "工作室年卡"
set -euo pipefail

COUNT="${1:-5}"
TIER="${2:-pro}"
DAYS="${3:-30}"
MAX_DEVICES="${4:-3}"
NOTE="${5:-闲鱼卡密}"
BATCH="${6:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${SCRIPT_DIR}/.env"
if [[ ! -f "${ENV_FILE}" ]]; then
  echo "未找到 ${ENV_FILE}，请先完成部署配置。" >&2
  exit 1
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

ADMIN_KEY="${RUNFOLD_ADMIN_SECRET:-}"
if [[ -z "${ADMIN_KEY}" ]]; then
  echo "错误：未在 .env 中配置独立的 RUNFOLD_ADMIN_SECRET，请先运行一键部署脚本生成。" >&2
  exit 1
fi
curl -sS -X POST "http://127.0.0.1:18800/api/admin/licenses/generate" \
  -H "Content-Type: application/json" \
  -H "X-Runfold-Admin-Key: ${ADMIN_KEY}" \
  -d "{\"count\":${COUNT},\"tier\":\"${TIER}\",\"days\":${DAYS},\"max_devices\":${MAX_DEVICES},\"note\":\"${NOTE}\",\"batch\":\"${BATCH}\"}" \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); print("\n".join(d.get("codes",[]))) if d.get("ok") else print("ERROR:", d)'
