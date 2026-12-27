# shellcheck shell=bash
# Shared by the scripts run by hand and by release.sh. Sourced, not run.
export AWS_REGION=${AWS_REGION:-us-east-1}
export AWS_PAGER=""
STACK=${STACK:-moviepilot}

# One output of the stack; empty if the stack or the output does not exist.
output() {
  local value
  value=$(aws cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text 2>/dev/null) || value=""
  [[ "$value" == None ]] || printf '%s' "$value"
}

# There are two accounts, and the CLI's default profile may be either one. So: name the profile, see
# which site it is, and say "live" before the live one (or an account without a stack yet) changes.
# CONFIRM=live answers beforehand. GitHub Actions signs in with its role, for one account only.
name_the_account() {
  [[ "${GITHUB_ACTIONS:-}" != true ]] || return 0
  if [[ -z "${AWS_PROFILE:-}" ]]; then
    echo "Name the account: AWS_PROFILE=moviepilot-live (or moviepilot-lab) $0" >&2
    return 1
  fi
  local account environment answer
  account=$(aws sts get-caller-identity --query Account --output text) || return 1
  environment=$(output Environment)
  # The course's stack as it was before the move: the way back, so it must stay as it is.
  if [[ -z "$environment" && -n "$(output BucketName)" ]]; then
    echo "The $STACK stack in account $account does not say live or lab. Stopped." >&2
    return 1
  fi
  echo "Profile $AWS_PROFILE, account $account: ${environment:-no $STACK stack that says live or lab}" >&2
  [[ "$environment" != lab ]] || return 0
  answer=${CONFIRM:-}
  if [[ -z "$answer" ]]; then
    read -rp 'This changes that account. Type "live" to go on: ' answer || true
  fi
  [[ "$answer" == live ]] || { echo "Stopped; nothing was changed." >&2; return 1; }
}

# Runs commands on the instance as root through SSM and waits: run_on_instance <comment> <seconds>
# <commands as a JSON list>. Prints their output; fails if they fail.
run_on_instance() {
  local instance id status
  instance=$(output InstanceId)
  id=$(aws ssm send-command --instance-ids "$instance" --document-name AWS-RunShellScript \
    --comment "$1" --timeout-seconds 60 \
    --parameters "{\"executionTimeout\":[\"$2\"],\"commands\":$3}" \
    --query Command.CommandId --output text) || return 1
  echo "$1: running on $instance (command $id)"
  for _ in $(seq $(($2 / 5 + 12))); do
    sleep 5
    status=$(aws ssm get-command-invocation --command-id "$id" --instance-id "$instance" \
      --query Status --output text 2>/dev/null || echo Pending)
    case "$status" in
      Pending | InProgress | Delayed) continue ;;
      *) break ;;
    esac
  done
  aws ssm get-command-invocation --command-id "$id" --instance-id "$instance" \
    --query '[StandardOutputContent, StandardErrorContent]' --output text
  [[ "$status" == Success ]] || { echo "$1 ended with status $status" >&2; return 1; }
}
