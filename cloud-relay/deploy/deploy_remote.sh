#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

if [[ ! -f .env ]]; then
  echo "错误：未找到 ~/runfold-relay/deploy/.env，请先完成首次配置。" >&2
  exit 1
fi

RELAY_SEC=$(grep -E '^AUTOFORGE_RELAY_SECRET=' .env | head -n1 | cut -d= -f2- | tr -d '\r ' || true)
ADMIN_SEC=$(grep -E '^RUNFOLD_ADMIN_SECRET=' .env | head -n1 | cut -d= -f2- | tr -d '\r ' || true)

if [[ -z "${ADMIN_SEC}" ]] || [[ "${ADMIN_SEC}" == "${RELAY_SEC}" ]]; then
  ADMIN_SEC=$(openssl rand -hex 24)
  sed -i '/^RUNFOLD_ADMIN_SECRET=/d' .env
  printf '\nRUNFOLD_ADMIN_SECRET=%s\n' "${ADMIN_SEC}" >> .env
  echo ">>> 已自动为你生成全新的独立后台管理员密钥（与客户端内置密钥完全隔离）！"
fi

sudo docker compose -f docker-compose.cn.yml up -d --build

echo ""
echo "=========================================================="
echo "  /admin 独立管理后台登录密钥 (RUNFOLD_ADMIN_SECRET):"
echo "  ${ADMIN_SEC}"
echo "  (请复制保存此密钥，打开 https://hk.runfold.top/admin 时输入)"
echo "=========================================================="

if [[ "${1:-}" == "--gen-keys" ]]; then
  sleep 2
  echo "--- 新生成的 5 张 30 天 Pro 测试卡密 ---"
  ./gen_keys.sh 5 pro 30 3 "首批测试月卡" "测试批次"
fi
