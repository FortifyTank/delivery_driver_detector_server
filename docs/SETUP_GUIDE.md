# Setup Guide: Desktop + Raspberry Pi

A step-by-step setup for the Delivery Driver Detector, starting from **"the Pi is turned on"**.
You control the Pi **from the desktop** over SSH, so you don't need a monitor or keyboard on the Pi.

Every step says where to type the command:

- 🖥️ **Desktop CMD**: a Command Prompt on the Windows desktop
- 🍓 **Pi (SSH)**: a Command Prompt window that is connected to the Pi with `ssh` (the prompt looks like `fortifytank@raspberrypi:~ $`)

> Replace the IP addresses below if yours are different.
> Desktop: `192.168.254.103` · Pi: `192.168.254.118` · Pi user: `fortifytank`

---

## Part 0: Before you start

- The Pi and the desktop must be on the **same Wi-Fi / router**.
- Plug the **USB mic into the Pi before turning it on**.
- Wait about 1 minute after powering on the Pi so it can finish booting.

---

## Part 1: Desktop setup (one time only)

### 1.1 Open a Command Prompt in the project folder

1. Open File Explorer and go to `C:\Users\playo\Desktop\delivery_driver_detector_server`.
2. Click the address bar, type `cmd`, and press **Enter**.

A black window opens already inside the project folder. This is your 🖥️ **Desktop CMD**.

### 1.2 Install the Python packages

🖥️ **Desktop CMD**
```
py -m pip install -r requirements.txt
```
Expected: it ends with `Successfully installed ...` or `Requirement already satisfied`.

### 1.3 Find the desktop's IP address

🖥️ **Desktop CMD**
```
ipconfig
```
Look for the **Wireless LAN adapter Wi-Fi** (or **Ethernet**) section, line **IPv4 Address**, for example `192.168.254.103`.
If it's not `192.168.254.103`, write it down. You'll put it in `detector.py` in Part 3.

### 1.4 Allow the server through Windows Firewall

🖥️ **Desktop CMD**
```
py server.py
```
- If a **Windows Security Alert** pops up, tick **Private networks** (and **Public** if your Wi-Fi is set to Public), then click **Allow access**.
- Expected: `Dashboard: http://localhost:5000`
- Open **http://localhost:5000** in your browser. The dashboard should load.
- Press **Ctrl+C** to stop the server for now.

> Clicked Cancel by mistake? Start menu → *Allow an app through Windows Firewall* → **Change settings** → tick **Private** and **Public** for `python.exe`.

---

## Part 2: Control the Pi from the desktop (SSH)

### 2.1 Find the Pi's IP address

Try connecting with the last known address first (step 2.2). If that fails:
- Open your router's admin page and look for a device named `raspberrypi`, **or**
- Temporarily connect a monitor and keyboard to the Pi and run `hostname -I`.

### 2.2 Connect to the Pi for the first time

🖥️ **Desktop CMD**
```
ssh fortifytank@192.168.254.118
```
- The first time, it asks `Are you sure you want to continue connecting (yes/no)?`. Type `yes` and press **Enter**.
- Type the Pi password. **Nothing appears while you type; that's normal.** Then press **Enter**.
- Expected: the prompt changes to `fortifytank@raspberrypi:~ $`. You are now typing **on the Pi**.
- To leave the Pi and go back to the desktop, type `exit`.

> `Connection refused`? SSH is off on the Pi. On the Pi itself (monitor and keyboard), run `sudo systemctl enable --now ssh` once.

### 2.3 (Recommended) Log in without typing the password every time

This creates a key on the desktop and gives it to the Pi. Do it once.

🖥️ **Desktop CMD** (type `exit` first if you are still on the Pi)
```
ssh-keygen -t ed25519
```
Press **Enter** 3 times to accept the defaults with no passphrase. If it asks `Overwrite (y/n)?`, type `n`: you already have a key.

Then copy the key to the Pi (one long line; it asks for the Pi password **one last time**):
```
type %USERPROFILE%\.ssh\id_ed25519.pub | ssh fortifytank@192.168.254.118 "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```
Test it. It should log in **without asking for the password**:
```
ssh fortifytank@192.168.254.118
```

### 2.4 (Recommended) Give the Pi a short name: `raspi`

This lets you type `ssh raspi` instead of the full address.

🖥️ **Desktop CMD**
```
notepad %USERPROFILE%\.ssh\config
```
If Notepad asks to create the file, click **Yes**. Paste this, then save and close:
```
Host raspi
    HostName 192.168.254.118
    User fortifytank
```
> In Notepad's **Save as type**, choose **All Files** so it doesn't save as `config.txt`.

Test it:
```
ssh raspi
```
If the Pi's IP changes later, you only need to update `HostName` in this file.

The rest of this guide uses `raspi`. If you skipped 2.4, use `fortifytank@192.168.254.118` wherever you see `raspi`.

---

## Part 3: Raspberry Pi setup (one time only)

### 3.1 Install the packages on the Pi

🍓 **Pi (SSH)**: run `ssh raspi` first
```
sudo apt update
sudo apt install -y python3-numpy python3-requests alsa-utils
mkdir -p ~/delivery_driver_detector
```

### 3.2 Check the mic's card number

🍓 **Pi (SSH)**
```
arecord -l
```
Expected: a line like `card 2: ... Maono ...`. The number after `card` is your mic's card number.
- If it's **card 2**, nothing to change.
- If it's another number (for example `card 1`), change `MIC = "plughw:2,0"` to `MIC = "plughw:1,0"` in `pi\detector.py` **and** `pi\record_samples.py` on the desktop.

Quick mic test (records 3 s, then plays nothing; it just checks that recording works):
```
arecord -D plughw:2,0 -f S16_LE -r 16000 -c 1 -d 3 test.wav && ls -l test.wav && rm test.wav
```
Expected: a `test.wav` of about 96,000 bytes. An error means the card number is wrong.

Type `exit` to go back to the desktop.

### 3.3 Set the desktop IP in `detector.py`

On the desktop, open `pi\detector.py` in Notepad or VS Code and check this line near the top:
```python
DESKTOP_IP = "192.168.254.103"
```
Change it to the IPv4 address from step 1.3 if it's different. Save.

### 3.4 ⚠️ Check the cooldown fix before copying files

The `detector.py` on the desktop is an **older version without the cooldown fix**. The Pi may have the newer one, and copying all files would overwrite it. Check first:

🖥️ **Desktop CMD**
```
ssh raspi "grep -c BLOCKED_COOLDOWN ~/delivery_driver_detector/detector.py"
```
- Shows **1 or more**: the Pi has the **fixed** version. Copy it back to the desktop so both match:
  ```
  scp raspi:~/delivery_driver_detector/detector.py pi\detector.py
  ```
  Then do step 3.3 again on that file.
- Shows **0** or `No such file`: neither has the fix. Ask Claude to restore it before the demo.

### 3.5 Copy the Pi files from the desktop to the Pi

🖥️ **Desktop CMD** (in the project folder)
```
scp pi\* raspi:~/delivery_driver_detector/
ssh raspi "chmod +x ~/delivery_driver_detector/model.eim && ls -l ~/delivery_driver_detector"
```
Expected: the list shows `detector.py`, `ei_runner.py`, `record_samples.py` and `model.eim`.

> `pi\model.eim` is not in Git. If it's missing on a new computer, download it from Google Drive or re-export it from Edge Impulse (README → *Update the Pi model*).

### 3.6 Test that the Pi can reach the desktop server

1. 🖥️ **Desktop CMD**: start the server: `py server.py` (leave this window open).
2. Open a **second** Command Prompt and run:
   ```
   ssh raspi "curl -s -o /dev/null -w %{http_code} http://192.168.254.103:5000/"
   ```
   Expected: `200`. Anything else means a firewall or wrong-IP problem (see Part 6).

Setup is done. 🎉

---

## Part 4: Daily start (every time you use or demo it)

You need **two** Command Prompt windows on the desktop.

**Window 1: server** 🖥️
```
cd /d C:\Users\playo\Desktop\delivery_driver_detector_server
py server.py
```
Open **http://localhost:5000**. Leave the window open.

**Window 2: Pi detector, started from the desktop** 🖥️
```
ssh -t raspi "cd ~/delivery_driver_detector && python3 detector.py"
```
(`-t` lets **Ctrl+C** stop the detector.)

Expected output in Window 2:
```
Model loaded. Labels: [...]. Expects 32000 samples.
Listening... press Ctrl+C to stop
noise    0.97   (45 ms)
```
Say **"Tao po!"** → `DETECTED taopo ...` → `-> server: NOTIFIED ...`, plus a Windows popup and a new row on the dashboard.

---

## Part 5: Shutting down

1. **Window 2**: press **Ctrl+C** to stop the detector.
2. Turn off the Pi safely, from the desktop:
   ```
   ssh -t raspi "sudo shutdown now"
   ```
   Type the Pi password if asked. `-t` is needed so `sudo` can ask for it.
   `Connection ... closed by remote host` is normal: the Pi is turning off.
   Wait until the Pi's **green light stops blinking** (about 20 s) before unplugging the power.
3. **Window 1**: press **Ctrl+C** to stop the server. Everything is already saved.

> Never pull the Pi's power while it's on. That can corrupt the SD card.

---

## Part 6: Handy commands from the desktop

| What | 🖥️ Desktop CMD |
|---|---|
| Open a shell on the Pi | `ssh raspi` |
| Run one command on the Pi | `ssh raspi "hostname -I"` |
| Copy one file to the Pi | `scp pi\detector.py raspi:~/delivery_driver_detector/` |
| Copy recorded clips from the Pi to the desktop | `scp -r raspi:~/delivery_driver_detector/data .` |
| Record training clips | `ssh -t raspi "cd ~/delivery_driver_detector && python3 record_samples.py taopo"` |
| Check power problems | `ssh raspi "vcgencmd get_throttled"` (`throttled=0x0` = OK) |
| Restart the Pi | `ssh -t raspi "sudo reboot"` |
| Shut down the Pi | `ssh -t raspi "sudo shutdown now"` |

After you edit `pi\detector.py` on the desktop, copy it to the Pi again and restart the detector.

---

## Part 7: Troubleshooting

| Problem | Fix |
|---|---|
| `ssh: connect ... timed out` | The Pi's IP changed or it's still booting. Wait 1 min, then find the new IP (step 2.1) and update `HostName` in `%USERPROFILE%\.ssh\config`. |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | The Pi was re-flashed. Run `ssh-keygen -R 192.168.254.118`, then connect again. |
| `Permission denied (publickey,password)` | Wrong password or username. The user is `fortifytank`. |
| Still asks for a password after step 2.3 | Repeat the `type ... | ssh ...` command in 2.3 exactly. |
| Pi says `send failed` | The desktop IP changed (`ipconfig` → update `DESKTOP_IP` → copy `detector.py` again), the server isn't running, or the firewall is blocking it (step 1.4). |
| `Mic stopped - check the card number` | `arecord -l` → fix `MIC` (step 3.2). Plug the mic in **before** booting. |
| `Permission denied` when starting the model | `ssh raspi "chmod +x ~/delivery_driver_detector/model.eim"` |
| `ModuleNotFoundError: numpy` / `requests` on the Pi | Repeat step 3.1. |
| `pip` or `python` not recognized on the desktop | Use `py -m pip ...` and `py ...`. |
| Low-voltage warning (`0x50005`) | The power supply is too weak. Use the official Pi supply, keep sessions short, and always shut down properly. |

---

## Part 8: Cloud loop (update the Pi model through Edge Impulse)

The Pi model can learn from the clips you label on the dashboard.
`cloud_sync.py` uploads new labeled clips to Edge Impulse, retrains the Pi model in the cloud,
tests it, builds a new `model.eim`, and copies it to the Pi if it isn't worse.
`detector.py` reloads the new model by itself, so you don't need to restart it.

```
Pi (Edge) ──clips──► Desktop (Edge server) ──labeled clips──► Edge Impulse (Cloud)
    ▲                                                          retrain + test + build
    └─────────── new model.eim (over SSH) ◄─── Desktop ◄──────────── model.eim
```

### 8.1 One-time setup

1. 🖥️ **Desktop CMD**: install the extra package:
   ```
   py -m pip install requests
   ```
2. Create `ei_config.json` in the project folder (it is in `.gitignore`, so it is never committed):
   ```json
   {
     "project_id": 1178952,
     "api_key": "ei_your_key"
   }
   ```
   Get the key from Edge Impulse Studio → **Dashboard → Keys** (role **Admin**).
3. Copy the updated `detector.py` to the Pi once (this version can reload a new model):
   ```
   scp pi\detector.py raspi:~/delivery_driver_detector/
   ```
4. Make sure `ssh raspi` logs in **without a password** (Part 2.3 and 2.4). The sync can't type a password.

### 8.2 Using it

1. Label clips on the dashboard as usual.
2. When **"N new clips waiting"** reaches about **100 to 150**, click **Update Pi model (cloud)** in the **Pi model** section.
3. Watch the log. A run takes about 5 to 15 minutes:
   `UPLOAD → RETRAIN → TEST → BUILD → DEPLOY`
4. The new version appears in the table with its accuracy. **ON PI** marks the one running on the Pi.
   Within about 30 s, the Pi window prints `New model.eim found - reloaded it`.

Leave the Pi and `detector.py` running during the update.

- If the new model scores more than 2 points lower, it is **saved but not deployed**.
- To go back to any version, click **Deploy to Pi** next to it.

You can also run it from the Command Prompt:

| Command | What it does |
|---|---|
| `py cloud_sync.py` | Full loop |
| `py cloud_sync.py --upload-only` | Only send new clips to Edge Impulse |
| `py cloud_sync.py --no-deploy` | Train and download, but don't touch the Pi |
| `py cloud_sync.py --force` | Deploy even if accuracy went down |
| `py cloud_sync.py --deploy v1` | Put an older version back on the Pi |

### 8.3 How it decides what to upload

- 3-second detection clips are cut to their **loudest 2 seconds**, because the Pi model uses 2-second windows.
- Edge Impulse splits new clips into training and testing by itself.
- `data/` clips from before the first Edge Impulse model were uploaded by hand, so they are skipped.
- If you change a clip's label on the dashboard, the old sample is deleted in Edge Impulse and re-uploaded with the new label.
- Each version is kept in `pi_models/vN/model.eim` (not in Git). Their accuracy is in `pi_models/registry.json` (in Git).

Test accuracy is measured on Edge Impulse's test set, which grows each time. That's why a small drop (up to 2 points) is still allowed.

### 8.4 Troubleshooting

| Problem | Fix |
|---|---|
| `Cloud loop not ready: No module named 'requests'` | `py -m pip install requests`, then restart the server |
| `ei_config.json is missing` | Create it (8.1 step 2) in the project folder, not in `docs` |
| `API key is wrong (401)` | Check the key in `ei_config.json`, or make a new one |
| `scp failed` / `ssh failed` | The Pi is off, or `ssh raspi` still asks for a password (Part 2.3) |
| `build failed` | The log lists the project's Linux targets. Tell Claude what it printed |
| Pi never prints `reloaded it` | The Pi still has the old `detector.py`. Repeat 8.1 step 3 and restart it |
