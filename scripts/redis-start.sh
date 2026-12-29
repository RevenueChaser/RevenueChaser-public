#!/bin/sh
# The start command of the redis container (docker-compose.yml; #2843). A power cut can leave zeros at the end of the
# append file, and Redis then refuses to start (24 Dec 2026, 1,046 bytes). redis-check-aof cuts such an end off, back
# to before an unfinished transaction. Only up to MAX_CUT bytes: with more, Redis stops and a person looks.
# The cut bytes are kept in /data/aof-cut-<time>. The live lane's four charts are 0.2 MB each and can be written in one
# second (#1684), which is what a power cut can take; the limit is twice that and some.
MAX_CUT=2097152
DATA=${REDIS_DATA:-/data}
MANIFEST=$DATA/appendonlydir/appendonly.aof.manifest

if [ -f "$MANIFEST" ] && ! report=$(redis-check-aof "$MANIFEST" 2>&1); then
    line=$(echo "$report" | grep '^AOF analyzed:' | tail -n 1)
    file=$DATA/appendonlydir/$(echo "$line" | sed -n 's/.*filename=\([^,]*\),.*/\1/p')
    cut=$(echo "$line" | sed -n 's/.*diff=\([0-9]*\).*/\1/p')
    if [ -f "$file" ] && [ "${cut:-0}" -gt 0 ] && [ "$cut" -le "$MAX_CUT" ]; then
        echo "redis-start: $file is damaged in its last $cut bytes, repairing"
        kept=$DATA/aof-cut-$(date +%Y%m%dT%H%M%S)
        # It refuses a file that is not the last one; Docker starts this again and again, so no copy stays then.
        { tail -c "$cut" "$file" > "$kept" && echo y | redis-check-aof --fix "$MANIFEST"; } || rm -f "$kept"
    else
        echo "redis-start: the append file is damaged and was left alone: $line"
    fi
fi
exec docker-entrypoint.sh redis-server "$@"
