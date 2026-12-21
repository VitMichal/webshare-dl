# Installing Webshare Downloads on an Orange Pi

This guide takes you from a working Orange Pi to the app running on your CasaOS dashboard. It takes about 15 minutes, most of it waiting for the first build.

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

## Step 5: Build the Docker image

```bash
sudo docker build -t webshare-dl:latest .
```

The first build takes about 2–10 minutes, depending on the Pi and your internet connection. It ends with a line like `naming to docker.io/library/webshare-dl:latest`.

---

## Step 6: Prepare the folders

The app runs as a normal user, not root. That user has to be able to write to your downloads folder.

1. **Find your user and group IDs:**
   ```bash
   id
   ```
   Look at the start of the output, e.g. `uid=1000(orangepi) gid=1000(orangepi)`. If both are `1000`, you're done with this part. If they're different, note them; you'll enter them in Step 7.

2. **Pick the downloads folder and give your user ownership of it.**

   *Default, on the SD card:*
   ```bash
   sudo mkdir -p /DATA/Downloads && sudo chown 1000:1000 /DATA/Downloads
   ```

   *On a USB disk:* find where it's mounted with `lsblk -f` or under **Storage** in CasaOS, e.g. `/media/devmon/sda1-usb-MyDisk`. Then create a folder on it:
   ```bash
   sudo mkdir -p /media/devmon/sda1-usb-MyDisk/Downloads && sudo chown 1000:1000 /media/devmon/sda1-usb-MyDisk/Downloads
   ```

   If your IDs from point 1 aren't `1000`, use yours in place of `1000:1000`.

   You don't need to create the config folder; the app creates it and sets its owner itself.

---

## Step 7: Install the app in CasaOS

1. **Copy the compose file.** Print it in the SSH session and copy everything it shows:
   ```bash
   cat ~/webshare-dl/docker-compose.yml
   ```
   Or open it on GitHub: https://github.com/VitMichal/webshare-dl/blob/main/docker-compose.yml

2. **Open CasaOS** in your browser at `http://<your Pi's IP>`.

3. **Start a custom install:** click **App Store**, then **Custom Install** at the top right. In the dialog that opens, click the **Import** icon at the top right, paste the compose file into the Docker Compose box, and click **Submit**.

4. **Review the form CasaOS fills in:**
   - **Volumes:** the `/downloads` row must point to the folder you prepared in Step 6. Change the host path if you chose a USB disk.
   - **Environment variables:** if your IDs weren't `1000`, set `PUID` and `PGID` to them. Change `TZ` if you're not in the Prague time zone.
   - **Port:** `8095`. Change the host side only if another app already uses 8095.

5. **Click Install.** A **Webshare Downloads** tile appears on the CasaOS dashboard.

> **If the install fails with an error about pulling the image** (some CasaOS versions try to download every image from the internet), install from SSH instead:
> ```bash
> cd ~/webshare-dl && sudo docker compose up -d
> ```
> Before running it, edit `docker-compose.yml` with `nano docker-compose.yml` if you need a different downloads path or different PUID/PGID. The app still appears in CasaOS, possibly listed as an imported or legacy app.

---

## Step 8: Check that it works

1. **Open the app:** click the tile, or go to `http://<your Pi's IP>:8095`.

2. **Check the container log:**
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

```bash
cd ~/webshare-dl && git pull
```

```bash
sudo docker build -t webshare-dl:latest .
```

Then recreate the container so it uses the new image. A plain restart keeps running the old image.

- **Installed through CasaOS:** CasaOS keeps its copy of the compose file in `/var/lib/casaos/apps/webshare-dl/`:
  ```bash
  cd /var/lib/casaos/apps/webshare-dl && sudo docker compose up -d --force-recreate
  ```
  If that folder doesn't exist, open the app's **Settings** in CasaOS (tile menu) and click **Save** without changing anything. CasaOS then recreates the container.
- **Installed with `docker compose`:**
  ```bash
  cd ~/webshare-dl && sudo docker compose up -d --force-recreate
  ```

Your queue, history and settings are kept, because they live in `/DATA/AppData/webshare-dl/config`.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Log says `WARNING: /downloads is not writable` | Redo Step 6 for the folder the `/downloads` volume points to, using your PUID/PGID. Then restart the app. |
| CasaOS can't pull the image | Use the `docker compose up -d` fallback at the end of Step 7. |
| Port 8095 is already in use | Change the host port in CasaOS (or in `docker-compose.yml`), e.g. to `8096`. |
| `permission denied` when running `docker ...` | Put `sudo` in front of the command. |
| Downloads keep showing "Waiting for free slot" | Webshare allows one free download per IP address. Another device on your network is probably downloading from Webshare; the app continues once it finishes. |
| Downloads are slow (~200–300 kB/s) | That's the Webshare free-tier limit, about 1 hour per GB. The app can't speed it up. |
| The app's tile has no icon | The icon loads from GitHub. Check that the Pi has internet access, then reload the dashboard. |

## Uninstalling

1. In CasaOS, open the tile's menu and choose **Uninstall**. If you used `docker compose`, run `cd ~/webshare-dl && sudo docker compose down` instead.
2. Optionally remove the app's data and files:
   ```bash
   sudo docker rmi webshare-dl:latest
   ```
   ```bash
   sudo rm -rf /DATA/AppData/webshare-dl ~/webshare-dl
   ```

Your downloaded files stay where they are.
