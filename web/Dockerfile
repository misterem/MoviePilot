FROM node:26-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# The commit, shown on the Status page; release.sh passes it. Empty in a local build.
ARG VERSION=
RUN VITE_VERSION=$VERSION npm run build

# Just the built files, for S3 behind CloudFront: release.sh exports them with --target dist.
FROM scratch AS dist
COPY --from=build /app/dist /

# Caddy: locally, and in production until the switch to CloudFront.
FROM caddy:2-alpine
COPY Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
