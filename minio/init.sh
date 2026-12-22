#!/bin/sh
# Creates one bucket per layer and the pipeline user. Safe to run again.
set -eu

mc alias set lake http://silo:9000 "$SILO_ROOT_USER" "$SILO_ROOT_PASSWORD" >/dev/null

for bucket in bronze silver gold; do
    mc mb --ignore-existing "lake/$bucket"
done

mc admin user add lake pipeline "$SILO_PIPELINE_PASSWORD"

# TODO: "readwrite" is a built-in policy covering every bucket.
# Replace it with our own policy before the agent gets its read-only user.
case "$(mc admin user info lake pipeline)" in
    *readwrite*) echo "policy already attached" ;;
    *) mc admin policy attach lake readwrite --user pipeline ;;
esac
