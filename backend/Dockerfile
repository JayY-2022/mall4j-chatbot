FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

# 配置清华镜像源（apt）- 使用http避免证书问题
RUN sed -i 's|http://archive.ubuntu.com|http://mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list.d/ubuntu.sources 2>/dev/null || \
    sed -i 's|http://archive.ubuntu.com|http://mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list && \
    sed -i 's|http://security.ubuntu.com|http://mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list.d/ubuntu.sources 2>/dev/null || \
    sed -i 's|http://security.ubuntu.com|http://mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list

# 系统依赖：Python 3、构建工具、curl
RUN apt-get update && \
    apt-get install -y python3 python3-venv python3-pip curl build-essential && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先复制依赖声明，便于利用缓存
COPY pyproject.toml uv.lock ./

# 建立虚拟环境在 /app/.venv（构建时已同步依赖）
RUN python3 -m venv /app/.venv && \
    /app/.venv/bin/pip install --no-cache-dir --upgrade pip uv -i https://pypi.tuna.tsinghua.edu.cn/simple && \
    UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple UV_HTTP_TIMEOUT=300 /app/.venv/bin/uv sync --python /app/.venv/bin/python

# 复制源代码
COPY . /app

ENV PATH="/app/.venv/bin:${PATH}"
ENV UV_PROJECT_ENVIRONMENT=/app/.venv

EXPOSE 8000

# 直接使用 uv run 启动，构建时已同步过依赖
CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
