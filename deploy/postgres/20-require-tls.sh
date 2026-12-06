#!/bin/sh
# First start only: network clients must use TLS. The image's catch-all rule
# "host all all all scram-sha-256" becomes "hostssl ...", so a plaintext TCP connection from
# another container matches no rule and is refused. Local socket/loopback rules are unchanged.
set -eu
sed -i -E 's/^host([[:space:]]+all[[:space:]]+all[[:space:]]+all[[:space:]])/hostssl\1/' "$PGDATA/pg_hba.conf"
grep -Eq '^hostssl[[:space:]]+all[[:space:]]+all[[:space:]]+all' "$PGDATA/pg_hba.conf"
