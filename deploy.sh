#!/bin/sh
# Build and (re)start Webshare Downloads with plain `docker run`.
# Run it on the Pi from the repo folder:  ./deploy.sh
# It's the same command for the first install and every update.
#
# To change a setting, put it in a file named deploy.env next to this script
# (it's kept across updates), e.g.:
#   DOWNLOADS=/media/usb/Downloads
#   PUID=1001
#   PGID=1001
set -e

cd "$(dirname "$0")"
if [ -f ./deploy.env ]; then
    . ./deploy.env
fi

DOWNLOADS="${DOWNLOADS:-/DATA/Downloads}"
CONFIG="${CONFIG:-/DATA/AppData/webshare-dl/config}"
PORT="${PORT:-8095}"
PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
TZ="${TZ:-Europe/Prague}"
NAME=webshare-dl
IMAGE=webshare-dl:latest

OLD_IMAGE=$(sudo docker image inspect -f '{{.Id}}' "$IMAGE" 2>/dev/null || true)

echo "==> Building image"
sudo docker build -t "$IMAGE" .

if [ ! -d "$DOWNLOADS" ]; then
    echo "==> Creating $DOWNLOADS (owned by $PUID:$PGID)"
    sudo mkdir -p "$DOWNLOADS"
    sudo chown "$PUID:$PGID" "$DOWNLOADS"
fi

echo "==> Replacing container"
sudo docker rm -f "$NAME" >/dev/null 2>&1 || true
sudo docker run -d \
    --name "$NAME" \
    --restart unless-stopped \
    -p "$PORT:8095" \
    -e TZ="$TZ" \
    -e PUID="$PUID" \
    -e PGID="$PGID" \
    -v "$CONFIG:/config" \
    -v "$DOWNLOADS:/downloads" \
    "$IMAGE" >/dev/null

# Remove this app's previous image, now unused, so old builds don't fill the SD card.
NEW_IMAGE=$(sudo docker image inspect -f '{{.Id}}' "$IMAGE")
if [ -n "$OLD_IMAGE" ] && [ "$OLD_IMAGE" != "$NEW_IMAGE" ]; then
    sudo docker rmi "$OLD_IMAGE" >/dev/null 2>&1 || true
fi

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo "==> Done. Open http://${IP:-<pi-ip>}:$PORT"
sleep 3
sudo docker logs --tail 20 "$NAME"
