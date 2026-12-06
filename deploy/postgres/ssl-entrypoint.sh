#!/bin/sh
# PostgreSQL with TLS for the compose deployment (review finding deploy-H1, RLS-SEC-001 §4).
# The server key arrives as a Docker secret whose mode/owner the server would reject
# (PostgreSQL requires a key owned by the server user with mode 0600), so it is copied to a
# private file first. Then the image's normal entrypoint starts the server with TLS on.
set -eu
install -d -m 0700 -o postgres -g postgres /var/run/postgresql/tls
install -m 0600 -o postgres -g postgres /run/secrets/pg_server_key /var/run/postgresql/tls/server.key
install -m 0644 -o postgres -g postgres /run/secrets/pg_server_cert /var/run/postgresql/tls/server.crt
exec docker-entrypoint.sh postgres \
  -c ssl=on \
  -c ssl_cert_file=/var/run/postgresql/tls/server.crt \
  -c ssl_key_file=/var/run/postgresql/tls/server.key \
  -c ssl_min_protocol_version=TLSv1.2 \
  -c password_encryption=scram-sha-256
