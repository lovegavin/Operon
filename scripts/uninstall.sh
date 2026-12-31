#!/bin/sh
set -eu
here="$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd -P)"
unset OPERONSI_ROOT OPERONSI_DATA OPERONSI_SECRETS
exec "$here/python/bin/python3" -I -B -X utf8 -m operonsi.root_removal "$@"
