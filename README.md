# RPi Camera Test Bench

Live MJPEG stream for testing and focusing Raspberry Pi CSI cameras. Auto-detects the connected sensor and picks optimal streaming settings.

## Supported Sensors

| Sensor | Camera Name | Native Resolution | Stream Resolution | Pixel Size | Shutter |
|--------|-------------|-------------------|-------------------|------------|---------|
| IMX477 | RPi HQ Camera | 4056×3040 | 2028×1520 @ 40fps | 1.55 µm | Rolling |
| IMX296 | RPi Global Shutter Camera | 1456×1088 | 1456×1088 | 3.45 µm | Global |
| IMX290 | Starlight Camera | 1920×1080 | 1920×1080 | 2.9 µm | Rolling |
| IMX462 | Starlight II Camera | 1920×1080 | 1920×1080 | 2.9 µm | Rolling |

Unknown sensors are handled automatically — the script builds a best-effort profile from whatever libcamera reports.

## Requirements

- Raspberry Pi (tested on Pi 4 Model B)
- Raspberry Pi OS (Bookworm or later)
- A CSI camera connected to the camera port
- Python 3
- System packages:
  - `python3-picamera2`
  - `python3-flask`

## Setup

### 1. Enable the camera

On a fresh Raspberry Pi OS (Bookworm+), the camera should be enabled by default. Verify your `/boot/firmware/config.txt` contains:

```
camera_auto_detect=1
dtoverlay=vc4-kms-v3d
```

If you changed either of these, reboot after editing.

### 2. Verify the camera is detected

```bash
rpicam-hello --list-cameras
```

You should see your sensor listed (e.g. `imx477` for the HQ camera). If nothing shows up, check your ribbon cable — the contacts face the opposite direction on each end.

### 3. Install dependencies

```bash
sudo apt-get update
sudo apt-get install -y python3-picamera2 python3-flask
```

> **Note:** Install these via `apt`, not `pip`. The `picamera2` package depends on system-level libcamera libraries that aren't available through PyPI.

### 4. Run the stream

```bash
python3 stream.py
```

Console output will show the detected sensor:

```
Detecting camera...
  Sensor : IMX477 (RPi HQ Camera)
  Native : 4056×3040
  Stream : 2028×1520 @ 40.0 fps
  Type   : Rolling Shutter

Stream starting at http://0.0.0.0:8080
```

### 5. Open in a browser

Navigate to `http://<your-pi-ip>:8080` from any device on the same network. Find your Pi's IP with:

```bash
hostname -I
```

## Usage Tips

- **Focus testing** — Open the stream on a laptop/phone and adjust the lens focus ring while watching the live feed.
- **Swap cameras** — Power off, swap the CSI camera, power back on, and re-run `stream.py`. It auto-detects the new sensor.
- **The web UI shows:**
  - Sensor model, resolution, and shutter type badges
  - Full sensor info table (pixel size, native resolution, notes)
  - All available sensor modes with the active mode highlighted

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `rpicam-hello --list-cameras` shows nothing | Check ribbon cable seating on both ends. Make sure `camera_auto_detect=1` is in boot config and reboot. |
| `ModuleNotFoundError: picamera2` | Install via apt: `sudo apt-get install python3-picamera2` |
| Stream is very slow / laggy | You may be on a lower-power Pi. The script automatically picks the best mode, but you can edit `stream_res` in the sensor profile to use a smaller resolution. |
| `Address already in use` on port 8080 | Another process is using port 8080. Kill it with `sudo lsof -ti:8080 \| xargs kill` or change the port in `stream.py`. |
