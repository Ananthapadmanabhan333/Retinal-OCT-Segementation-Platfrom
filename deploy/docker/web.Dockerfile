# syntax=docker/dockerfile:1.7
# RLS web front end + TLS reverse proxy (ADR-0021): builds the React app from the pnpm lockfile
# and serves it with nginx, which also terminates TLS and forwards /api to the API service.
#
# Build (from the repository root):  docker build -f deploy/docker/web.Dockerfile -t rls-web:<version> .

ARG NODE_IMAGE=node:24.19.0-bookworm-slim
ARG NGINX_IMAGE=nginx:1.29-alpine

FROM ${NODE_IMAGE} AS build
ENV PNPM_HOME=/pnpm PATH=/pnpm:$PATH CI=1
RUN npm install -g pnpm@12.15.0
WORKDIR /web
COPY interfaces/web_app/package.json interfaces/web_app/pnpm-lock.yaml interfaces/web_app/pnpm-workspace.yaml ./
RUN --mount=type=cache,target=/pnpm/store pnpm install --frozen-lockfile
COPY interfaces/web_app/ ./
RUN pnpm exec tsc -b && pnpm exec vite build

FROM ${NGINX_IMAGE}
RUN rm -f /etc/nginx/conf.d/default.conf
COPY deploy/nginx/nginx.conf /etc/nginx/nginx.conf
COPY deploy/nginx/rls.conf /etc/nginx/conf.d/rls.conf
COPY deploy/nginx/proxy_params.inc /etc/nginx/conf.d/proxy_params.inc
COPY deploy/nginx/security_headers.inc /etc/nginx/conf.d/security_headers.inc
COPY --from=build /web/dist /usr/share/nginx/html
# nginx drops to the unprivileged 'nginx' user for workers; it listens on 8443 (no root port)
EXPOSE 8443
HEALTHCHECK --interval=30s --timeout=5s CMD wget -q --no-check-certificate -O /dev/null https://127.0.0.1:8443/healthz || exit 1
