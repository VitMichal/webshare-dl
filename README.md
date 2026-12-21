<img src="icon.png" width="96" align="right" alt="">

# Webshare Downloads

A small self-hosted queue manager for **free** Webshare.cz downloads. You paste links and choose a folder for each one. It downloads them one at a time, retrying automatically when something fails.

## Install on the Orange Pi (CasaOS)

📖 **Full step-by-step guide with troubleshooting: [INSTALL.md](INSTALL.md).** Short version:

1. **Copy this folder to the Pi**, for example with:
   `scp -r webshare-dl user@PI-IP:~/`

2. **Build the image** over SSH on the Pi. This takes a few minutes the first time:
   ```bash
   cd ~/webshare-dl
   docker build -t webshare-dl:latest .
   ```

3. **Give your user the downloads folder.** The app runs as a normal user (UID/GID 1000 by default), not root, so that user must be able to write to the downloads folder. Run `id` on the Pi to see your IDs. If they aren't 1000, change `PUID`/`PGID` in the compose file.
   ```bash
   sudo mkdir -p /DATA/Downloads && sudo chown 1000:1000 /DATA/Downloads
   ```
   You don't need to do this for the config folder; the app takes care of it.

4. **Install it in CasaOS:**
   - Open App Store → **Custom Install** (the ⊕ icon at the top right) → **Import**, and paste the contents of `docker-compose.yml`.
   - Check the **Volumes**: `/DATA/Downloads` is where your files end up. Change it if you like.
   - Click **Install**. The app then appears on the CasaOS dashboard.

   *Fallback:* if Custom Install tries to pull the image and fails, run `docker compose up -d` in the folder instead. CasaOS still lists the container.

5. **Open it** at `http://PI-IP:8095`.

**To update:** see [Updating](INSTALL.md#updating-to-a-newer-version). A plain restart is not enough after rebuilding.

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
