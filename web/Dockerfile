FROM node:26-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# The commit, shown on the Status page; release.sh passes it. Empty in a local build.
ARG VERSION=
RUN VITE_VERSION=$VERSION npm run build

FROM caddy:2-alpine
COPY Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
