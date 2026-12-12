# backend/Dockerfile — API Express (Node 22).   docker build -t lst-backend backend
# Chạy:  docker run -p 3000:3000 -e LST_DB_URL=postgresql://USER:PASS@HOST:5432/DB lst-backend
# ⚠️ Chưa build thử được trong sandbox (Docker Hub bị chặn) — đã qua kiểm cú pháp.
FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev

FROM node:22-alpine
ENV NODE_ENV=production \
    PORT=3000
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY package.json server.js apiKit.js authRoutes.js forecastRoutes.js metaRoutes.js urbanRoutes.js openapi.yaml ./
USER node
EXPOSE 3000
# /api/health trả 200 khi kết nối được CSDL (xem openapi.yaml)
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD node -e "fetch('http://127.0.0.1:'+(process.env.PORT||3000)+'/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "server.js"]
