#!/bin/sh
# Creates random secrets once and keeps them in a volume. Never overwrites an existing one.
set -eu
dir=${1:-/run/ticketing}
for name in django_secret_key payment_webhook_secret postgres_password; do
  [ -s "$dir/$name" ] && continue
  if [ "$name" = postgres_password ] && [ -n "${POSTGRES_PASSWORD_FROM_ENV:-}" ]; then
    printf %s "$POSTGRES_PASSWORD_FROM_ENV" > "$dir/$name"
  else
    head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$dir/$name"
  fi
  chmod 444 "$dir/$name"
done
