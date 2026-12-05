#!/usr/bin/env bash
# 백엔드(FastAPI :8000)와 프론트(Vite :5173)를 한 터미널에서 동시에 실행한다.
# Ctrl+C 한 번으로 둘 다 종료된다. 이미 떠 있는 포트는 건너뛰고 그대로 재사용한다.
#
#   ./dev.sh            # 둘 다 실행
#   ./dev.sh --restart  # 8000/5173에 이미 떠 있는 서버를 종료하고 새로 실행
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_PORT=8000
FRONTEND_PORT=5173
RESTART=0
[[ "${1:-}" == "--restart" ]] && RESTART=1

pids=()

cleanup() {
  trap - INT TERM EXIT
  if ((${#pids[@]})); then
    echo
    echo "[dev] 종료 중..."
    for pid in "${pids[@]}"; do
      # 각 서버는 자기 프로세스 그룹의 리더로 띄웠으므로 그룹째 종료 (uvicorn/vite 자식 포함)
      kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
    done
    wait 2>/dev/null || true
  fi
}
# INT/TERM: 정리 후 즉시 종료 (트랩 핸들러는 끝나도 스크립트가 계속 진행되므로 exit 필요)
trap 'cleanup; exit 130' INT TERM
trap cleanup EXIT

port_pid() { lsof -ti "tcp:$1" -sTCP:LISTEN 2>/dev/null | head -1; }

# $1=이름 $2=포트 $3=색상코드 $4...=명령
start() {
  local name=$1 port=$2 color=$3
  shift 3
  local existing
  existing=$(port_pid "$port" || true)
  if [[ -n "$existing" ]]; then
    if ((RESTART)); then
      echo "[dev] :$port 의 기존 $name(pid $existing) 종료"
      kill "$existing" 2>/dev/null || true
      for _ in $(seq 1 20); do [[ -z "$(port_pid "$port" || true)" ]] && break; sleep 0.5; done
    else
      echo "[dev] $name 이미 :$port 에서 실행 중(pid $existing) — 그대로 사용 (새로 띄우려면 --restart)"
      return
    fi
  fi
  # set -m: 새 프로세스 그룹으로 실행해 cleanup에서 자식까지 한 번에 종료
  set -m
  ( "$@" 2>&1 | sed -u "s/^/$(printf '\033[%sm' "$color")[$name]$(printf '\033[0m') /" ) &
  pids+=($!)
  set +m
}

if [[ ! -x "$ROOT/backend/venv/bin/python3" ]]; then
  echo "[dev] backend/venv 가 없습니다 — README '설치' 절을 먼저 진행하세요." >&2
  exit 1
fi
if [[ ! -d "$ROOT/frontend/node_modules" ]]; then
  echo "[dev] frontend/node_modules 가 없어 npm install 실행"
  (cd "$ROOT/frontend" && npm install)
fi

# 백엔드는 반드시 arm64 네이티브로 (README 'Apple Silicon 주의' 참고)
start backend "$BACKEND_PORT" 36 \
  bash -c "cd '$ROOT/backend' && exec arch -arm64 venv/bin/python3 -m uvicorn app.main:app --host 127.0.0.1 --port $BACKEND_PORT"
start frontend "$FRONTEND_PORT" 35 \
  bash -c "cd '$ROOT/frontend' && exec npm run dev -- --port $FRONTEND_PORT --strictPort"

if ((${#pids[@]} == 0)); then
  echo "[dev] 새로 띄운 서버가 없습니다. http://127.0.0.1:$FRONTEND_PORT 를 여세요."
  trap - INT TERM EXIT
  exit 0
fi

echo "[dev] 앱: http://127.0.0.1:$FRONTEND_PORT  (백엔드는 모델 로딩에 수 초~수 분 걸림) — 종료: Ctrl+C"
# 둘 중 하나라도 죽으면 나머지도 정리하고 종료.
# (macOS 기본 bash 3.2에는 `wait -n`이 없어서 폴링)
while true; do
  for pid in "${pids[@]}"; do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "[dev] 서버 하나가 종료되어 나머지도 정리합니다."
      exit 1
    fi
  done
  sleep 1
done
