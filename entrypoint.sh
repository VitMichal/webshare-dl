#!/bin/sh
# Start as root only long enough to fix /config ownership, then run the app
# as PUID:PGID (default 1000:1000) so it never runs as root.
set -e

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"

if [ "$(id -u)" = "0" ] && [ "$PUID" != "0" ]; then
    mkdir -p "$CONFIG_DIR"
    # /config belongs to this app only, so it is safe to take it over.
    chown -R "$PUID:$PGID" "$CONFIG_DIR"
    # /downloads is your data: never chown it, just check it's writable.
    if ! setpriv --reuid="$PUID" --regid="$PGID" --clear-groups test -w "$DOWNLOAD_ROOT"; then
        echo "WARNING: $DOWNLOAD_ROOT is not writable by user $PUID:$PGID." >&2
        echo "         Downloads will fail. On the host run:  sudo chown $PUID:$PGID <your downloads folder>" >&2
    fi
    exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups "$@"
fi

exec "$@"
