#!/bin/sh
# Creates one bucket per layer and the pipeline user. Safe to run again.
set -eu

mc alias set lake http://silo:9000 "$SILO_ROOT_USER" "$SILO_ROOT_PASSWORD" >/dev/null

for bucket in bronze silver gold; do
    mc mb --ignore-existing "lake/$bucket"
done

mc admin user add lake pipeline "$SILO_PIPELINE_PASSWORD"

# The agent's time travel: read gold, and nothing else (decision 29).
cat > /tmp/read-gold.json <<'EOF'
{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": ["arn:aws:s3:::gold/*"]},
    {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:GetBucketLocation"], "Resource": ["arn:aws:s3:::gold"]}
  ]
}
EOF
mc admin policy create lake read-gold /tmp/read-gold.json
mc admin user add lake lake-reader "$LAKE_READER_STORAGE_PASSWORD"
case "$(mc admin user info lake lake-reader)" in
    *read-gold*) ;;
    *) mc admin policy attach lake read-gold --user lake-reader ;;
esac

# The pipeline writes all three buckets, so it gets the built-in "readwrite" policy.
case "$(mc admin user info lake pipeline)" in
    *readwrite*) echo "policy already attached" ;;
    *) mc admin policy attach lake readwrite --user pipeline ;;
esac
