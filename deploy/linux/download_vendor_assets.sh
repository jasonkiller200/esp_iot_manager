#!/usr/bin/env bash
# 下載前端靜態依賴至 app/static/vendor/，確保公司內網瀏覽器零外網依賴即可完整運作
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VENDOR_DIR="${ROOT_DIR}/app/static/vendor"

mkdir -p \
  "${VENDOR_DIR}/bootstrap" \
  "${VENDOR_DIR}/bootstrap-icons/fonts" \
  "${VENDOR_DIR}/chart.js" \
  "${VENDOR_DIR}/socket.io" \
  "${VENDOR_DIR}/gridstack"

echo "[1/5] Downloading Bootstrap 5.1.3..."
curl -fsSL "https://cdn.jsdelivr.net/npm/bootstrap@5.1.3/dist/css/bootstrap.min.css" \
  -o "${VENDOR_DIR}/bootstrap/bootstrap.min.css"
curl -fsSL "https://cdn.jsdelivr.net/npm/bootstrap@5.1.3/dist/js/bootstrap.bundle.min.js" \
  -o "${VENDOR_DIR}/bootstrap/bootstrap.bundle.min.js"

echo "[2/4] Downloading Bootstrap Icons 1.8.0..."
curl -fsSL "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.8.0/font/bootstrap-icons.css" \
  -o "${VENDOR_DIR}/bootstrap-icons/bootstrap-icons.css"
curl -fsSL "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.8.0/font/fonts/bootstrap-icons.woff2" \
  -o "${VENDOR_DIR}/bootstrap-icons/fonts/bootstrap-icons.woff2"
curl -fsSL "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.8.0/font/fonts/bootstrap-icons.woff" \
  -o "${VENDOR_DIR}/bootstrap-icons/fonts/bootstrap-icons.woff"

echo "[3/4] Downloading Chart.js 3.9.1..."
curl -fsSL "https://cdn.jsdelivr.net/npm/chart.js@3.9.1/dist/chart.min.js" \
  -o "${VENDOR_DIR}/chart.js/chart.min.js"

echo "[4/5] Downloading Socket.IO Client 4.5.4..."
curl -fsSL "https://cdn.socket.io/4.5.4/socket.io.min.js" \
  -o "${VENDOR_DIR}/socket.io/socket.io.min.js"

echo "[5/5] Downloading GridStack 10.3.1..."
curl -fsSL "https://cdn.jsdelivr.net/npm/gridstack@10.3.1/dist/gridstack-all.js" \
  -o "${VENDOR_DIR}/gridstack/gridstack-all.js"
curl -fsSL "https://cdn.jsdelivr.net/npm/gridstack@10.3.1/dist/gridstack.min.css" \
  -o "${VENDOR_DIR}/gridstack/gridstack.min.css"
curl -fsSL "https://cdn.jsdelivr.net/npm/gridstack@10.3.1/dist/gridstack-extra.min.css" \
  -o "${VENDOR_DIR}/gridstack/gridstack-extra.min.css"

echo "Done! All frontend vendor assets saved under ${VENDOR_DIR}"
