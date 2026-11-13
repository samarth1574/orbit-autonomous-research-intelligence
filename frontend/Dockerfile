# syntax=docker/dockerfile:1
# -----------------------------------------------------------------------------
# ORBIT web app image: static production build served by an unprivileged nginx
# with SPA fallback (every unknown path serves index.html).
#
#   docker build \
#     --build-arg VITE_API_BASE_URL=https://api.example.com \
#     --build-arg VITE_AUTH_MODE=clerk \
#     --build-arg VITE_CLERK_PUBLISHABLE_KEY=pk_live_... \
#     -t orbit-web ./frontend
#
# Every VITE_* value is compiled into public JavaScript: only publishable
# values belong here (never a Clerk secret key, API key or token). The API
# origin is also written into the Content-Security-Policy `connect-src`, so an
# image is built per API origin.
# -----------------------------------------------------------------------------

ARG NODE_IMAGE=node:26.12.1-alpine
ARG NGINX_IMAGE=nginxinc/nginx-unprivileged:1.30.6-alpine

FROM ${NODE_IMAGE} AS build
WORKDIR /app
# pnpm version pinned by package.json "packageManager" (Node 25+ no longer ships corepack).
RUN npm install --global --no-fund --no-audit pnpm@10.28.0
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile
COPY . .
ARG VITE_API_BASE_URL=http://localhost:8000
ARG VITE_AUTH_MODE=clerk
ARG VITE_CLERK_PUBLISHABLE_KEY=
ARG VITE_DEV_USERS=
ARG VITE_MAX_UPLOAD_MB=25
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} \
    VITE_AUTH_MODE=${VITE_AUTH_MODE} \
    VITE_CLERK_PUBLISHABLE_KEY=${VITE_CLERK_PUBLISHABLE_KEY} \
    VITE_DEV_USERS=${VITE_DEV_USERS} \
    VITE_MAX_UPLOAD_MB=${VITE_MAX_UPLOAD_MB}
RUN pnpm build

FROM ${NGINX_IMAGE} AS runtime
LABEL org.opencontainers.image.title="orbit-web" \
      org.opencontainers.image.description="ORBIT web app (static build)" \
      org.opencontainers.image.licenses="MIT"
COPY --chown=root:root nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build --chown=root:root /app/dist /usr/share/nginx/html
# nginx-unprivileged runs as uid 101 and listens on 8080.
USER 101
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=5 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
