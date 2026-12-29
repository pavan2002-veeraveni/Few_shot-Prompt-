# syntax=docker/dockerfile:1.7

# ---------------------------------------------------------------------------
# Stage 1: Install Node dependencies cleanly (reproducible via package-lock.json)
# ---------------------------------------------------------------------------
FROM node:20-alpine AS deps

WORKDIR /app

COPY frontend/package.json frontend/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi

# ---------------------------------------------------------------------------
# Stage 2 (optional target): Development server with HMR
#   docker build --target dev -f frontend/Dockerfile .
# ---------------------------------------------------------------------------
FROM deps AS dev

COPY frontend/ ./
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]

# ---------------------------------------------------------------------------
# Stage 3: Build production static bundle (TypeScript check + Vite build)
# ---------------------------------------------------------------------------
FROM deps AS builder

COPY frontend/ ./
RUN npm run build

# ---------------------------------------------------------------------------
# Stage 4 (default): Non-root Nginx runtime serving static SPA + /api proxy
# ---------------------------------------------------------------------------
FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime

ENV BACKEND_URL=http://backend:8000 \
    NGINX_ENVSUBST_FILTER=BACKEND_URL

# Nginx unprivileged template substitution fills ${BACKEND_URL} at container startup
COPY frontend/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=builder /app/dist /usr/share/nginx/html

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["wget", "-qO-", "http://127.0.0.1:8080/nginx-health"]

CMD ["nginx", "-g", "daemon off;"]
