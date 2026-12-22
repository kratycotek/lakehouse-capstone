#!/bin/sh
# Bootstraps Lakekeeper and creates the "bronze" warehouse. Safe to run again.
set -eu
API=http://lakekeeper:8181/management/v1

# The first call accepts the terms of use. Later calls are refused because it is already done.
if curl -sf "$API/info" | grep -q '"bootstrapped":false'; then
    curl -sSf -X POST "$API/bootstrap" -H 'Content-Type: application/json' \
        --data '{"accept-terms-of-use": true}'
fi

if curl -sSf "$API/warehouse" | grep -q '"name":"bronze"'; then
    echo "warehouse bronze already exists"
    exit 0
fi

# sts-enabled: Lakekeeper gives each client short-lived keys instead of the pipeline password.
curl -sSf -X POST "$API/warehouse" -H 'Content-Type: application/json' --data @- <<EOF
{
  "warehouse-name": "bronze",
  "storage-profile": {
    "type": "s3",
    "flavor": "s3-compat",
    "bucket": "bronze",
    "endpoint": "http://silo:9000",
    "sts-endpoint": "http://silo:9000",
    "region": "local-01",
    "path-style-access": true,
    "sts-enabled": true
  },
  "storage-credential": {
    "type": "s3",
    "credential-type": "access-key",
    "access-key-id": "pipeline",
    "secret-access-key": "$SILO_PIPELINE_PASSWORD"
  }
}
EOF
echo
echo "warehouse bronze created"
