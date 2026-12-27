#!/bin/bash
# Every 5 minutes on the live instance: are the four services (each asks its database) well, are the
# Bedrock credentials being renewed, how full are the disks. Alarms in the stack send an email when
# it says "unhealthy" for 15 minutes, or nothing for about 25.
source "$(dirname "$0")/lib.sh"
healthy=1
for port in ${HEALTH_PORTS:-8001 8002 8003 8004}; do
  curl -fsS -o /dev/null --max-time 10 "http://127.0.0.1:$port/health" 2>/dev/null \
    || { log "Unhealthy: no good answer on port $port"; healthy=0; }
done
if [[ -n "${BEDROCK_ROLE_ARN:-}" ]] \
  && [[ -z "$(find "$BEDROCK_DIR/credentials.json" -mmin -45 2>/dev/null)" ]]; then
  log "Unhealthy: the Bedrock credentials are not being renewed"
  healthy=0
fi
metric Healthy "$healthy"
# The fuller of the root disk (images, logs) and the data volume.
metric DiskUsedPercent "$(df -P / "$DATA_DIR" | awk 'NR > 1 { sub("%", "", $5); if ($5 + 0 > m) m = $5 + 0 } END { print m }')"
