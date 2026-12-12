# frontend/Dockerfile — build Vite rồi phục vụ bằng nginx.   docker build -t lst-frontend --build-arg VITE_API_URL=http://localhost:3000 frontend
# VITE_API_URL được "đóng cứng" vào bản build (Vite thay lúc build, không đọc lúc chạy) — URL này là địa chỉ backend MÀ TRÌNH DUYỆT
# của người xem truy cập được (không phải tên service trong docker network).
# ⚠️ Chưa build thử được trong sandbox (Docker Hub bị chặn) — đã qua kiểm cú pháp.
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ARG VITE_API_URL=http://localhost:3000
ENV VITE_API_URL=$VITE_API_URL
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s --retries=3 CMD wget -qO /dev/null http://127.0.0.1/ || exit 1
