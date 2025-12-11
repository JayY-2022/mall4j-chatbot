#!/usr/bin/env bash
set -euo pipefail

BACKEND_PORT="${PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5174}"

# 查找占用端口的进程 PID
find_pids_by_port() {
  local port="$1"
  local pids=""
  
  # 尝试使用 ss 命令（更现代，通常可用）
  if command -v ss >/dev/null 2>&1; then
    pids=$(ss -tlnp 2>/dev/null | grep ":${port}" | grep -oP 'pid=\K[0-9]+' | sort -u | tr '\n' ' ' || true)
  # 尝试使用 netstat 命令
  elif command -v netstat >/dev/null 2>&1; then
    pids=$(netstat -tlnp 2>/dev/null | grep ":${port}" | grep -oP '[0-9]+/[^ ]+' | cut -d'/' -f1 | sort -u | tr '\n' ' ' || true)
  # 尝试使用 lsof 命令（如果可用）
  elif command -v lsof >/dev/null 2>&1; then
    pids=$(lsof -ti tcp:"${port}" 2>/dev/null | tr '\n' ' ' || true)
  fi
  
  # 如果以上方法都失败，通过进程名查找
  if [ -z "$pids" ] || [ "$pids" = " " ]; then
    if [ "$port" = "$BACKEND_PORT" ]; then
      # 查找 uvicorn 或 python app.main 进程
      pids=$(ps aux | grep -E "uvicorn|python.*app\.main" | grep -v grep | awk '{print $2}' | tr '\n' ' ' || true)
    elif [ "$port" = "$FRONTEND_PORT" ] || [ "$port" = "5173" ] || [ "$port" = "5175" ]; then
      # 查找 vite 或 node 进程
      pids=$(ps aux | grep -E "vite|node.*517" | grep -v grep | awk '{print $2}' | tr '\n' ' ' || true)
    fi
  fi
  
  echo "$pids" | tr ' ' '\n' | grep -v '^$' | sort -u | tr '\n' ' '
}

stop_port() {
  local port="$1"
  local label="$2"
  local pids

  pids=$(find_pids_by_port "$port")
  if [ -z "$pids" ] || [ "$pids" = " " ]; then
    echo "No ${label} process found on port ${port}."
    return
  fi

  echo "Stopping ${label} on port ${port} (PID(s): ${pids})"
  for pid in $pids; do
    kill "$pid" 2>/dev/null || true
  done
  
  sleep 1

  # 检查是否还有进程在运行
  local still
  still=$(find_pids_by_port "$port")
  if [ -n "$still" ] && [ "$still" != " " ]; then
    echo "${label} still running; forcing shutdown (PID(s): ${still})"
    for pid in $still; do
      kill -9 "$pid" 2>/dev/null || true
    done
    sleep 1
  fi
  
  # 最终确认
  still=$(find_pids_by_port "$port")
  if [ -z "$still" ] || [ "$still" = " " ]; then
    echo "${label} stopped successfully."
  else
    echo "Warning: ${label} may still be running (PID(s): ${still})"
  fi
}

stop_port "$BACKEND_PORT" "backend"
stop_port "$FRONTEND_PORT" "frontend"
