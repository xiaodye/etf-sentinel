# Stage 1: Build TanStack Start (SPA mode) + React 19 + HeroUI v3 + Tailwind v4 frontend
FROM node:22-alpine AS web-builder
WORKDIR /web
RUN npm install -g pnpm@11
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY . ./
RUN pnpm run build

# Stage 2: Nginx serving static SPA assets and reverse-proxying /api/* to FastAPI
FROM nginx:1.27-alpine

ENV TZ=Asia/Shanghai

RUN apk add --no-cache tzdata

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=web-builder /web/dist/client /usr/share/nginx/html

EXPOSE 80
