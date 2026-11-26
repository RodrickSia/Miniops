#!/bin/bash
# Applies or destroys one machine. The platform sets TF_ACTION, the TF_STATE_* backend settings and the
# module's TF_VAR_* inputs (api/app/services/runctx.py); sensitive inputs arrive as secret env vars.
set -euo pipefail
: "${TF_ACTION:?}" "${TF_STATE_BUCKET:?}" "${TF_STATE_KEY:?}" "${TF_STATE_REGION:?}"

work=$(mktemp -d)
cp -R /runner/compute-node/. "$work/"
cd "$work"

echo "[minibricks] state: s3://$TF_STATE_BUCKET/$TF_STATE_KEY"
terraform init -input=false -no-color \
  -backend-config="bucket=$TF_STATE_BUCKET" \
  -backend-config="key=$TF_STATE_KEY" \
  -backend-config="region=$TF_STATE_REGION" \
  -backend-config="use_lockfile=true" \
  -backend-config="encrypt=true"

case "$TF_ACTION" in
  apply) terraform apply -input=false -no-color -auto-approve ;;
  destroy) terraform destroy -input=false -no-color -auto-approve ;;
  *) echo "[minibricks] unknown TF_ACTION: $TF_ACTION" >&2; exit 2 ;;
esac
