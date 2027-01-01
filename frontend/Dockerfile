# syntax=docker/dockerfile:1.7
# Next.js dashboard, built with `output: "standalone"` and served by the bundled Node server.

FROM node:24-alpine AS base
# package.json has no "packageManager" field, so the pnpm version is pinned here.
# Keep it on the same major version as the one that wrote pnpm-lock.yaml.
ARG PNPM_VERSION=12.21.0
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm install --global pnpm@${PNPM_VERSION} && pnpm config set store-dir /pnpm/store

FROM base AS deps
WORKDIR /app
COPY package.json pnpm-lock.yaml ./
RUN --mount=type=cache,id=pnpm,target=/pnpm/store pnpm install --frozen-lockfile

FROM base AS build
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# `public/` is optional in Next.js; make sure the COPY in the last stage has something to copy.
RUN mkdir -p public && pnpm build

FROM node:24-alpine AS runtime
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
WORKDIR /app
RUN addgroup --system --gid 10001 app && adduser --system --uid 10001 --ingroup app app
COPY --from=build --chown=app:app /app/.next/standalone ./
COPY --from=build --chown=app:app /app/.next/static ./.next/static
COPY --from=build --chown=app:app /app/public ./public
USER app
EXPOSE 3000
# API_BASE_URL is read by the server at run time (not baked in at build time).
CMD ["node", "server.js"]
