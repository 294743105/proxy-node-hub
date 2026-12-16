#!/bin/bash
# Home runner: run on a machine inside your own network (old phone, NAS, mini PC).
# Needs: python3 + PyYAML, curl, flock. Token file: ~/.proxy-home-token (chmod 600)
# Edit ACCT below to your Cloudflare account ID.
set -u
cd "$(dirname "$0")" || exit 1
exec 9>run.lock; flock -n 9 || exit 0
MAX_DELAY_MS=${MAX_DELAY_MS:-2000} timeout 900 python3 filter_nodes.py >> run.log 2>&1
python3 - <<'PY'
import json, sys
d = json.load(open('stats.json'))
# Only publish a real precision-tested result with at least 3 nodes;
# otherwise keep the previous subscription untouched.
sys.exit(0 if (not d.get('degraded') and d.get('final_kept', 0) >= 3) else 1)
PY
[ $? -ne 0 ] && { echo "$(date) skip upload" >> run.log; exit 0; }
TOKEN=$(cat ~/.proxy-home-token)
ACCT=${CF_ACCOUNT_ID:-REPLACE_WITH_YOUR_ACCOUNT_ID}
for pair in "clash.yaml clash-home.yaml" "stats.json stats-home.json" "sub.txt sub-home.txt"; do
  set -- $pair
  if [ "${STORAGE:-r2}" = "kv" ]; then
    # KV storage (no payment card needed): STORAGE=kv KV_NAMESPACE_ID=xxx
    curl -s -X PUT -H "Authorization: Bearer $TOKEN" \
      --data-binary @"$1" \
      "https://api.cloudflare.com/client/v4/accounts/$ACCT/storage/kv/namespaces/$KV_NAMESPACE_ID/values/$2" >> run.log
    echo >> run.log
    curl -s -X PUT -H "Authorization: Bearer $TOKEN" \
      --data-binary "$(date +%s%3N)" \
      "https://api.cloudflare.com/client/v4/accounts/$ACCT/storage/kv/namespaces/$KV_NAMESPACE_ID/values/$2-ts" >> run.log
    echo >> run.log
  else
    curl -s -X PUT -H "Authorization: Bearer $TOKEN" \
      --data-binary @"$1" \
      "https://api.cloudflare.com/client/v4/accounts/$ACCT/r2/buckets/proxy-nodes/objects/$2" >> run.log
    echo >> run.log
  fi
done
echo "$(date) uploaded" >> run.log
