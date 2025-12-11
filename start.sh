#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_PORT="${PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5174}"
BACK_PID=""
FRONT_PID=""

# 添加 uv 到 PATH（如果安装在 ~/.local/bin）
export PATH="$HOME/.local/bin:$PATH"

# 加载 nvm（如果已安装）
export NVM_DIR="$HOME/.nvm"
[ -s "$NVM_DIR/nvm.sh" ] && \. "$NVM_DIR/nvm.sh"

# 使用当前环境的虚拟环境（通过 uv，配置清华镜像源）
# 优先使用项目根目录的虚拟环境，如果没有则使用 backend 目录下的
PROJECT_VENV="$ROOT_DIR/../.venv"
BACKEND_VENV="$ROOT_DIR/backend/.venv"

if [ -d "$PROJECT_VENV" ]; then
  # 使用项目根目录的虚拟环境
  BACK_CMD=("$PROJECT_VENV/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port "$BACKEND_PORT" --reload)
  echo "Using project virtual environment: $PROJECT_VENV"
elif command -v uv >/dev/null 2>&1; then
  # 使用 uv（配置清华镜像源）
  export UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
  BACK_CMD=(uv run --python python3 uvicorn app.main:app --host 0.0.0.0 --port "$BACKEND_PORT" --reload)
  echo "Using uv with Tsinghua mirror"
elif [ -d "$BACKEND_VENV" ]; then
  # 使用 backend 目录下的虚拟环境
  BACK_CMD=("$BACKEND_VENV/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port "$BACKEND_PORT" --reload)
  echo "Using backend virtual environment: $BACKEND_VENV"
elif command -v python3 >/dev/null 2>&1; then
  BACK_CMD=(python3 -m uvicorn app.main:app --host 0.0.0.0 --port "$BACKEND_PORT" --reload)
  echo "Using system python3"
elif command -v python >/dev/null 2>&1; then
  BACK_CMD=(python -m uvicorn app.main:app --host 0.0.0.0 --port "$BACKEND_PORT" --reload)
  echo "Using system python"
else
  echo "No Python interpreter found (need uv or python3)." >&2
  exit 1
fi

cleanup() {
  set +e
  trap - SIGINT SIGTERM EXIT
  [[ -n "${BACK_PID:-}" ]] && kill "$BACK_PID" 2>/dev/null
  [[ -n "${FRONT_PID:-}" ]] && kill "$FRONT_PID" 2>/dev/null
  [[ -n "${BACK_PID:-}" ]] && wait "$BACK_PID" 2>/dev/null
  [[ -n "${FRONT_PID:-}" ]] && wait "$FRONT_PID" 2>/dev/null
}

trap cleanup SIGINT SIGTERM EXIT

echo "Starting backend on :$BACKEND_PORT using: ${BACK_CMD[*]}"
(
  cd "$ROOT_DIR/backend"
  export PYTHONPATH="$ROOT_DIR/backend:${PYTHONPATH:-}"
  "${BACK_CMD[@]}"
) &
BACK_PID=$!

# 检查 npm 是否可用（加载 nvm 后）
if command -v npm >/dev/null 2>&1; then
  echo "Starting frontend on :$FRONTEND_PORT using: npm run dev -- --host 0.0.0.0 --port $FRONTEND_PORT"
  (
    cd "$ROOT_DIR/frontend"
    # 确保使用 nvm 的 Node.js
    export NVM_DIR="$HOME/.nvm"
    [ -s "$NVM_DIR/nvm.sh" ] && \. "$NVM_DIR/nvm.sh"
    # 配置 npm 使用清华镜像源
    npm config set registry https://registry.npmmirror.com 2>/dev/null || true
    npm run dev -- --host 0.0.0.0 --port "$FRONTEND_PORT"
  ) &
  FRONT_PID=$!
else
  echo "⚠️  npm not found. Frontend will not start."
  echo "   To install Node.js with nvm:"
  echo "   export NVM_NODEJS_ORG_MIRROR=https://mirrors.tuna.tsinghua.edu.cn/nodejs-release"
  echo "   curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.39.0/install.sh | bash"
  echo "   source ~/.bashrc && nvm install 20"
  echo "   Backend is running at http://localhost:$BACKEND_PORT"
  FRONT_PID=""
fi

echo "Backend PID=$BACK_PID (http://localhost:$BACKEND_PORT)"
echo "Frontend PID=$FRONT_PID (http://localhost:$FRONTEND_PORT)"

echo "Waiting for services... (Ctrl+C to stop)"
EXIT_CODE=0
while true; do
  if ! kill -0 "$BACK_PID" 2>/dev/null; then
    wait "$BACK_PID"
    EXIT_CODE=$?
    echo "Backend exited (code=$EXIT_CODE). Shutting down frontend..."
    break
  fi
  if [ -n "${FRONT_PID:-}" ] && ! kill -0 "$FRONT_PID" 2>/dev/null; then
    wait "$FRONT_PID"
    EXIT_CODE=$?
    echo "Frontend exited (code=$EXIT_CODE). Shutting down backend..."
    break
  fi
  sleep 1
done

exit "$EXIT_CODE"
