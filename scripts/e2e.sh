#!/usr/bin/env bash
# The main-flow end-to-end test: starts the test stack (compose.e2e.yaml) on port 8081, loads the
# made-up movies, embeds them with the fake embedder, runs Playwright, then removes the stack.
# Also run by CI. Keep the stack afterwards with KEEP=1 (then: docker compose -p moviepilot-e2e down -v).
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

# Absolute paths: the cleanup below runs from wherever the script stopped.
compose() {
  docker compose -p moviepilot-e2e --env-file "$root/e2e/e2e.env" \
    -f "$root/compose.yaml" -f "$root/compose.e2e.yaml" "$@"
}

cleanup() {
  status=$?
  if [[ $status != 0 && -n "${CI:-}" ]]; then compose logs --no-color > "$root/e2e/compose.log" 2>&1 || true; fi
  if [[ "${KEEP:-}" != 1 ]]; then compose --profile jobs down -v --remove-orphans; fi
  exit "$status"
}
trap cleanup EXIT

compose --profile jobs down -v --remove-orphans
compose build users-ratings catalog recommender ai web
compose up -d --wait
compose run --rm fixture
compose run --rm embed

cd e2e
npm ci
npx tsc -p .
npx playwright install --with-deps chromium
npx playwright test --grep-invert @ai-down
# What the site does with the ai service down: the list still shows, without explanations.
compose stop ai
npx playwright test --grep @ai-down
