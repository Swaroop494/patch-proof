#!/bin/sh
# Starts Postgres and Redis on loopback with all state in the /tmp tmpfs, then runs the given command.
set -e

cp -r /opt/pgdata /tmp/pgdata
chmod 700 /tmp/pgdata
/usr/lib/postgresql/17/bin/postgres -D /tmp/pgdata -k /tmp -c listen_addresses=127.0.0.1 \
  -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c max_wal_size=64MB \
  -c shared_buffers=64MB -c autovacuum=off -c jit=off > /tmp/postgres.log 2>&1 &
redis-server --bind 127.0.0.1 --save "" --appendonly no --dir /tmp > /tmp/redis.log 2>&1 &

tries=0
until pg_isready -q -h 127.0.0.1 && redis-cli -h 127.0.0.1 ping > /dev/null 2>&1; do
  tries=$((tries + 1))
  if [ "$tries" -gt 400 ]; then
    cat /tmp/postgres.log /tmp/redis.log >&2
    exit 70
  fi
  sleep 0.05
done

export DATABASE_URL=postgresql://shop@127.0.0.1:5432/shop REDIS_URL=redis://127.0.0.1:6379/0
exec "$@"
