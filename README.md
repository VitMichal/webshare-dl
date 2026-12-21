<img src="icon.png" width="96" align="right" alt="">

# Webshare Downloads

A small self-hosted queue manager for **free** Webshare.cz downloads. You paste links and choose a folder for each one. It downloads them one at a time, retrying automatically when something fails.

## Install on the Orange Pi (CasaOS)

📖 **Full step-by-step guide with troubleshooting: [INSTALL.md](INSTALL.md).** Short version, over SSH on the Pi:

```bash
git clone https://github.com/VitMichal/webshare-dl.git ~/webshare-dl
```

```bash
cd ~/webshare-dl && ./deploy.sh
```

Then open `http://PI-IP:8095`.

- **Defaults:** downloads go to `/DATA/Downloads` and the app runs as user `1000:1000`. To change either, put `DOWNLOADS=...`, `PUID=...` and `PGID=...` in a `deploy.env` file next to the script. If you use a different downloads folder, your user must own it (see [Step 5](INSTALL.md#step-5-prepare-the-downloads-folder)).
- **To update:** `cd ~/webshare-dl && git pull --ff-only && ./deploy.sh`
- **Plain Docker only:** `deploy.sh` doesn't need `docker compose`. If you'd rather install through the CasaOS App Store, see the [alternative](INSTALL.md#alternative-install-through-the-casaos-app-store).

## How it works

- **Adding links:** paste one or more links, one per line, and pick a folder inside the downloads root. A new folder is created automatically.
- **Link checks:** each link is checked right away for its name, size and whether it still exists. Password-protected files ask for a password.
- **Queue:**
  - Strictly one download at a time, in queue order. Reorder by dragging or with ↑/↓.
  - The app waits 45 s between items, because Webshare is slow to free the download slot.
  - **Pause queue** lets the current download finish, then stops starting new ones.
- **Failures:**
  - Temporary errors are retried after 30 s, 1 min, 2 min, 5 min, 10 min, then every 15 min, up to 10 attempts (change this in Settings). After that the item is marked Failed and the queue moves on. Press **Retry** to try again.
  - The free tier can't resume, so each retry starts from 0.
  - If Webshare says another download is already running from your IP, the item waits and re-checks every minute. That doesn't use up retries.
- **Files:**
  - Downloads are written as `name.part` and renamed when complete.
  - If a file with the same name already exists, the new one is saved as `name (1).ext`.
- **Restarts:** the queue survives restarts. An interrupted download starts again from the beginning.
- **Account:** optional, under Settings. Without one, downloads are anonymous. Free-tier speed is about 200–300 kB/s, roughly 1 hour per GB.

## Volumes

| Container path | Purpose |
|---|---|
| `/config` | SQLite database: queue, history, settings |
| `/downloads` | Downloads root. Per-link folders are created inside it. |

The container starts as root only to set the owner of `/config`, then runs the app as `PUID:PGID` (default `1000:1000`). Downloaded files are owned by that user.

It never changes ownership of `/downloads`. If that folder isn't writable, the container log shows a warning with the `chown` command to run.
