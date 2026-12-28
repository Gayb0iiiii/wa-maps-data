#!/usr/bin/env bash
# Hosted only. No bucket creation or settings changes. Each put is create-only.
set -euo pipefail
umask 077
[[ $WA_SEQUENCE =~ ^[1-9][0-9]{0,15}$ && $GITHUB_RUN_ID =~ ^[0-9]+$ ]]
[[ $WA_BUCKET =~ ^[a-z0-9][a-z0-9-]{2,61}$ && $WA_OWNER =~ ^[0-9]{12}$ ]]
file="$RUNNER_TEMP/$2.zip"
case "$2" in
  candidate) key="builds/$GITHUB_RUN_ID.zip" ;;
  pending) key="sequence/$WA_SEQUENCE/pending.zip" ;;
  receipt) key="sequence/$WA_SEQUENCE/receipt.json"; file="$RUNNER_TEMP/receipt.json" ;;
  prior) key="sequence/$((WA_SEQUENCE-1))/receipt.json"; file="$RUNNER_TEMP/prior.json" ;;
  *) exit 2 ;;
esac
# Only the store step exchanges GitHub OIDC for a scoped, temporary AWS role.
export AWS_WEB_IDENTITY_TOKEN_FILE="$RUNNER_TEMP/oidc-$$"
trap 'rm -f -- "$AWS_WEB_IDENTITY_TOKEN_FILE"' EXIT
python3 - <<'PY'
import json,os,requests
with requests.Session() as s:
    s.trust_env=False
    r=s.get(os.environ['ACTIONS_ID_TOKEN_REQUEST_URL'],params={'audience':'sts.amazonaws.com'},
            headers={'Authorization':'Bearer '+os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']},
            allow_redirects=False,timeout=15)
    if r.status_code!=200:
        raise SystemExit('OIDC request failed')
    with open(os.environ['AWS_WEB_IDENTITY_TOKEN_FILE'],'x') as f:
        f.write(r.json()['value'])
PY
export AWS_MAX_ATTEMPTS=1 AWS_EC2_METADATA_DISABLED=true
args=(--bucket "$WA_BUCKET" --key "$key" --expected-bucket-owner "$WA_OWNER")
case "$1" in
  put)
    test -s "$file"
    digest=$(openssl dgst -sha256 -binary "$file" | openssl base64 -A)
    version=$(aws s3api put-object "${args[@]}" --body "$file" --if-none-match '*' \
      --checksum-sha256 "$digest" --server-side-encryption AES256 --query VersionId --output text)
    [[ -n $version && $version != None && $version != null ]]
    ;;
  get)
    test ! -e "$file"
    size=$(aws s3api head-object "${args[@]}" --query ContentLength --output text)
    ((size > 0 && size <= 805306368))
    aws s3api get-object "${args[@]}" --checksum-mode ENABLED "$file" >/dev/null
    test "$(stat -c %s "$file")" = "$size"
    ;;
  *) exit 2 ;;
esac
