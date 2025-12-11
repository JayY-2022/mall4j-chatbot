FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

# 配置清华镜像源（apt）- 使用http避免证书问题
RUN sed -i 's|http://archive.ubuntu.com|http://mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list.d/ubuntu.sources 2>/dev/null || \
    sed -i 's|http://archive.ubuntu.com|http://mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list && \
    sed -i 's|http://security.ubuntu.com|http://mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list.d/ubuntu.sources 2>/dev/null || \
    sed -i 's|http://security.ubuntu.com|http://mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list

# 基础工具、Node.js、Nginx
RUN apt-get update && \
    apt-get install -y curl gnupg ca-certificates nginx && \
    curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && \
    apt-get update && \
    apt-get install -y nodejs build-essential && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先装依赖，利用缓存（使用清华镜像源）
COPY package*.json ./
RUN npm config set registry https://registry.npmmirror.com && \
    npm ci

# 复制源码并构建前端
COPY . /app
RUN npm run build

# 部署静态文件到 Nginx（构建时先构建一次，启动时会重新构建）
RUN rm -rf /var/www/html && mkdir -p /var/www/html && cp -r dist/* /var/www/html/
COPY nginx.conf /etc/nginx/conf.d/default.conf
RUN rm -f /etc/nginx/sites-enabled/default

EXPOSE 80

# 创建启动脚本：安装依赖、重新构建并启动 nginx
RUN echo '#!/bin/bash\n\
set -e\n\
cd /app\n\
echo "Installing dependencies..."\n\
npm config set registry https://registry.npmmirror.com\n\
npm ci\n\
echo "Building frontend..."\n\
npm run build\n\
echo "Copying build artifacts to /var/www/html..."\n\
rm -rf /var/www/html/*\n\
cp -r dist/* /var/www/html/\n\
echo "Starting nginx..."\n\
exec nginx -g "daemon off;"\n\
' > /start.sh && chmod +x /start.sh

CMD ["/start.sh"]
