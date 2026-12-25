#!/bin/bash
# Once a month, through infra/aws/monthly.sh: proves that the newest backup can be restored, backs
# up, installs the operating system's updates and restarts. The restart also tests that the site
# comes back by itself. Stops at the first thing that fails, before anything has changed.
source "$(dirname "$0")/lib.sh"
bash "$APP_DIR/infra/aws/ec2/restore.sh" --check
bash "$APP_DIR/infra/aws/ec2/backup.sh" update >/dev/null
# Amazon Linux stays on the release of its image unless told otherwise.
dnf upgrade -y --releasever=latest
log "Updated; restarting in a minute"
shutdown -r +1
