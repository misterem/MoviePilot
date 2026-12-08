#!/bin/bash
# Copies the recommender v2 model file from S3 (models/) to the data volume, which compose mounts
# into the recommender. Run by boot.sh and deploy.sh. Never fails: without the file (or without S3)
# the recommender works as v1 and the "collaborative" method is off.
# Prints "changed" when the file on disk is new, changed or removed.
source "$(dirname "$0")/lib.sh"

dir="$DATA_DIR/models"
file="$dir/collaborative.npz"
mkdir -p "$dir"
before=$(if [[ -f "$file" ]]; then cksum <"$file"; fi)
# --delete: a model removed from S3 is removed here too, so S3 decides.
if ! aws s3 sync --only-show-errors --delete --exact-timestamps "s3://$BUCKET/models/" "$dir/"; then
  log "Model copy from S3 failed; keeping the one on disk, if any"
fi
after=$(if [[ -f "$file" ]]; then cksum <"$file"; fi)
if [[ "$before" != "$after" ]]; then
  if [[ -n "$after" ]]; then log "New model file"; else log "Model file removed"; fi
  echo changed
fi
exit 0
