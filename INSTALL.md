# Installing Webshare Downloads on an Orange Pi

This guide takes you from a working Orange Pi to the app running on it in Docker, next to CasaOS. It takes about 15 minutes, most of it waiting for the first build.

**You need:**
- An Orange Pi running a Linux OS (Orange Pi OS, Armbian, Ubuntu or Debian), on your home network.
- Another computer on the same network, to connect over SSH and open the web UI.
- Somewhere for the downloads. An SD card works, but a USB disk or SSD is better: free-tier downloads write for hours, which wears out SD cards and fills them quickly.

---

## Step 1: Connect to the Pi over SSH

1. **Find the Pi's IP address.** Look in your router's list of connected devices, or check the address you already use to open CasaOS (e.g. `http://192.168.1.50`).

2. **Connect from your computer's terminal:**
   ```bash
   ssh orangepi@192.168.1.50
   ```
   Replace `orangepi` with your user and the IP with your Pi's. On Orange Pi OS the default login is `orangepi` / `orangepi`. On Armbian, use the user you created on first boot.

All the following commands run **on the Pi**, in this SSH session.

---

## Step 2: Check the system

```bash
uname -m
```

You should see `aarch64` (64-bit ARM) or `armv7l` (32-bit ARM). Both work.

---

## Step 3: Install CasaOS (skip if you already have it)

If you can already open CasaOS in a browser, go to Step 4. Otherwise:

```bash
curl -fsSL https://get.casaos.io | sudo bash
```

This also installs Docker. When it finishes, it prints the address to open, e.g. `http://192.168.1.50`. Open it and create your CasaOS account.

Check that Docker works:

```bash
sudo docker version
```

---

## Step 4: Download the app

```bash
sudo apt-get update && sudo apt-get install -y git
```

```bash
cd ~ && git clone https://github.com/VitMichal/webshare-dl.git && cd webshare-dl
```

---

## Step 5: Prepare the downloads folder

The app runs as a normal user, not root, so that user has to be able to write to your downloads folder.

1. **Find your user and group IDs:**
   ```bash
   id
   ```
   Look at the start of the output, e.g. `uid=1000(orangepi) gid=1000(orangepi)`.

2. **Choose where the downloads go:**
   - **Default, `/DATA/Downloads` on the SD card, and your IDs are `1000`:** nothing to do. The deploy script creates the folder with the right owner.
   - **Anything else** (a USB disk, or IDs other than `1000`): continue with point 3.

3. **Create the folder and give your user ownership.** For a USB disk, find where it's mounted with `lsblk -f` or under **Storage** in CasaOS, e.g. `/media/devmon/sda1-usb-MyDisk`. Use your IDs in place of `1000:1000`:
   ```bash
   sudo mkdir -p /media/devmon/sda1-usb-MyDisk/Downloads && sudo chown 1000:1000 /media/devmon/sda1-usb-MyDisk/Downloads
   ```

4. **Save your settings in `deploy.env`** so every later deploy uses them:
   ```bash
   nano ~/webshare-dl/deploy.env
   ```
   Add only the lines you need, then save with `Ctrl+O`, `Enter`, `Ctrl+X`:
   ```sh
   DOWNLOADS=/media/devmon/sda1-usb-MyDisk/Downloads
   PUID=1000
   PGID=1000
   ```
   You can also set `PORT` (default `8095`), `TZ` (default `Europe/Prague`) and `CONFIG` (default `/DATA/AppData/webshare-dl/config`). `git pull` never overwrites `deploy.env`.

You don't need to create the config folder; the app creates it and sets its owner itself.

---

## Step 6: Build and start the app

```bash
cd ~/webshare-dl && ./deploy.sh
```

**What the script does:**
1. Builds the Docker image. The first build takes about 2–10 minutes.
2. Creates the downloads folder if it doesn't exist yet.
3. Replaces any old `webshare-dl` container with a new one. It restarts automatically after a reboot.
4. Deletes the app's previous image, so old builds don't fill the SD card.
5. Prints the address to open and the first lines of the app's log.

It uses only plain `docker` commands, so it works even when your Docker has no `docker compose`.

> `sudo` may ask for your Pi password.

---

## Step 7: Check that it works

1. **Open the app** at `http://<your Pi's IP>:8095` and bookmark it. CasaOS may also list it among its apps, as a container it didn't install.

2. **Check the log.** The script already shows it; to see it again:
   ```bash
   sudo docker logs webshare-dl
   ```
   You should see `Uvicorn running on http://0.0.0.0:8095` and no `WARNING ... is not writable` line.

3. **Try a test download:**
   - Paste a Webshare link, type a folder such as `Test`, and click **Add to queue**.
   - The item should change to **Downloading** within a few seconds.
   - On the Pi, a `.part` file should appear in your downloads folder under `Test/`.

4. **Optional: add your Webshare account.** Under **Settings**, enter your free account's username and password. Without one, the app downloads anonymously.

---

## Updating to a newer version

On the Pi:

```bash
cd ~/webshare-dl && git pull --ff-only && ./deploy.sh
```

Or in one go from your computer, without opening an SSH session first. Replace the user and IP with yours:

```bash
ssh -t orangepi@192.168.1.50 'cd ~/webshare-dl && git pull --ff-only && ./deploy.sh'
```

Your queue, history and settings are kept, because they live in the config folder, which the container only mounts.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Log says `WARNING: /downloads is not writable` | Redo Step 5, point 3, for your downloads folder with your IDs. Then run `./deploy.sh` again. |
| `unknown shorthand flag: 'd' in -d` | You ran a `docker compose` command, but your Docker doesn't have compose. Use `./deploy.sh` instead. |
| `port is already allocated` | Another app uses 8095. Put e.g. `PORT=8096` in `deploy.env` and run `./deploy.sh` again. |
| `./deploy.sh: Permission denied` | Run `sh deploy.sh` instead, or `chmod +x deploy.sh` once. |
| `git pull` says your local changes would be overwritten | You edited a file in the repo folder. Run `git stash`, then pull again. Keep your own settings in `deploy.env`, which git ignores. |
| Downloads keep showing "Waiting for free slot" | Webshare allows one free download per IP address. Another device on your network is probably downloading from Webshare; the app continues once it finishes. |
| Downloads are slow (~200–300 kB/s) | That's the Webshare free-tier limit, about 1 hour per GB. The app can't speed it up. |

---

## Uninstalling

```bash
sudo docker rm -f webshare-dl
```

```bash
sudo docker rmi webshare-dl:latest
```

Optionally delete the app's data (queue, history, settings) and the repo folder:

```bash
sudo rm -rf /DATA/AppData/webshare-dl ~/webshare-dl
```

Your downloaded files stay where they are.

---

## Alternative: install through the CasaOS App Store

`deploy.sh` is the recommended way. If you'd rather have CasaOS manage the app, and your Docker has `docker compose`, you can install it with **App Store → Custom Install → Import** and paste in `docker-compose.yml` instead.

- **First build the image:** `cd ~/webshare-dl && sudo docker build -t webshare-dl:latest .`
- **After every update:** rebuild the image, then open the app's settings in CasaOS and click **Save** so it recreates the container.
- **Don't mix the two methods.** `deploy.sh` deletes and replaces the container, which breaks a CasaOS-installed app.
