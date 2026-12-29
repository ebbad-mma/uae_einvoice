#!/usr/bin/env bash
# Start what the test suite needs for both development benches: the Redis cache and
# queue servers of uae-v15 and uae-v16. MariaDB runs as a system service.
# Safe to run repeatedly: servers that already answer are left alone.
# Run it with --stop before `bench start`: the bench starts its own Redis on the same
# ports and shuts down completely when they are taken. --stop drops queued jobs.
#
#   scripts/start-test-env.sh            start
#   scripts/start-test-env.sh --stop     stop
set -euo pipefail

BENCHES_DIR="${BENCHES_DIR:-$HOME/projects}"
BENCHES=(uae-v15 uae-v16)

port_of() { grep -E '^port ' "$1" | awk '{print $2}'; }

for bench in "${BENCHES[@]}"; do
	dir="$BENCHES_DIR/$bench"
	if [[ ! -d "$dir" ]]; then
		echo "skip $bench: $dir not found"
		continue
	fi
	for conf in redis_cache redis_queue; do
		file="$dir/config/$conf.conf"
		port=$(port_of "$file")
		if [[ "${1:-}" == "--stop" ]]; then
			redis-cli -p "$port" shutdown nosave >/dev/null 2>&1 && echo "$bench $conf ($port): stopped" || echo "$bench $conf ($port): not running"
		elif redis-cli -p "$port" ping >/dev/null 2>&1; then
			echo "$bench $conf ($port): already running"
		else
			(cd "$dir" && redis-server "config/$conf.conf" --daemonize yes >/dev/null)
			sleep 0.3
			redis-cli -p "$port" ping >/dev/null && echo "$bench $conf ($port): started"
		fi
	done
done

if [[ "${1:-}" != "--stop" ]] && ! mariadb-admin ping >/dev/null 2>&1 && ! mysqladmin ping >/dev/null 2>&1; then
	echo "warning: MariaDB does not answer; start it with: sudo systemctl start mariadb"
fi
