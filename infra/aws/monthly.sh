#!/bin/bash
# Run by hand once a month on the live site (about 5 minutes without it): checks that the newest
# backup can be restored, updates the operating system and restarts (ec2/update.sh), then waits for
# the site. Afterwards run Actions → Deploy → Run workflow: images on updated base images.
set -euo pipefail
cd "$(dirname "$0")/../.."
source infra/aws/common.sh
name_the_account
run_on_instance "monthly update" 1800 '["bash /opt/moviepilot/infra/aws/ec2/update.sh"]'
site=$(aws ssm get-parameter --name /moviepilot/SITE_ADDRESS --query Parameter.Value --output text)
echo "Restarting; checking the site from 2 minutes on"
sleep 120
for _ in $(seq 40); do
  if curl -fsS -o /dev/null --max-time 10 "https://$site/api/catalog/health" 2>/dev/null; then
    echo "The site is back. Now run the Deploy workflow, and look at the bill and the alarms."
    exit 0
  fi
  sleep 15
done
echo "The site did not come back within 12 minutes; see the README (a shell on the instance)" >&2
exit 1
