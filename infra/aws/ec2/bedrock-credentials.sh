#!/bin/bash
# Credentials for Bedrock, for the ai service and the embed job: those of the moviepilot-bedrock
# role, which may only call our two models. The containers cannot reach the instance's own role
# (metadata hop limit 1), because it can read every secret.
# Writes two files, mounted into those containers:
# - credentials.json in $BEDROCK_DIR (a RAM disk), at /aws. The credentials last an hour (the most
#   when one role assumes another); a timer renews them every 20 minutes.
# - config on the data disk, at /etc/aws: tells the AWS SDKs to run the credential_process below,
#   and again before the credentials expire. Not secret. On the disk because Docker starts the
#   containers after a reboot before this runs, and an SDK that finds no config never looks again.
# Without BEDROCK_ROLE_ARN (the lab) it does nothing: the Bedrock API key from SSM is used.
source "$(dirname "$0")/lib.sh"
[[ -n "${BEDROCK_ROLE_ARN:-}" ]] || exit 0

umask 022
mkdir -p "$BEDROCK_DIR"
# The files are readable by the containers' user, so the folder above them is for root only. Docker
# may have made both already, if it started the containers first.
chmod 700 "$(dirname "$BEDROCK_DIR")"
chmod 755 "$BEDROCK_DIR"

# Each file is replaced at once, so a container never reads half of one.
config="$DATA_DIR/bedrock/config"
mkdir -p "$(dirname "$config")"
cat >"$config.new" <<EOF
[default]
region = $AWS_REGION
credential_process = cat /aws/credentials.json
EOF
mv "$config.new" "$config"

aws sts assume-role --role-arn "$BEDROCK_ROLE_ARN" --role-session-name moviepilot \
  --duration-seconds 3600 --query Credentials --output json \
  | python3 -c 'import json, sys
c = json.load(sys.stdin)
print(json.dumps({"Version": 1} | {k: c[k] for k in
    ("AccessKeyId", "SecretAccessKey", "SessionToken", "Expiration")}))' \
    >"$BEDROCK_DIR/credentials.json.new"
mv "$BEDROCK_DIR/credentials.json.new" "$BEDROCK_DIR/credentials.json"
