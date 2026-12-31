#!/bin/sh
set -eu
here="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
export OPERONSI_ROOT="$here/workspace"
unset OPERONSI_DATA OPERONSI_SECRETS
exec "$here/python/bin/python3" -I -B -X utf8 -m operonsi.host_service "$@"
