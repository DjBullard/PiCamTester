#!/usr/bin/env python3
"""
RPi Camera Test Bench — live MJPEG stream with auto sensor detection.

Supported sensors: IMX290, IMX296, IMX462, IMX477
"""

import io
import os
import subprocess
import sys
import threading
from flask import Flask, Response, render_template_string
from picamera2 import Picamera2

app = Flask(__name__)

frame_lock = threading.Lock()
current_frame = None
camera_info = {}

# ── Sensor profiles ──────────────────────────────────────────────────────────
# Each profile maps a sensor model string (as reported by libcamera) to a
# human-friendly name, the ideal streaming resolution, and sensor details.
SENSOR_PROFILES = {
    "imx477": {
        "name": "RPi HQ Camera",
        "sensor": "IMX477",
        "native_res": (4056, 3040),
        "stream_res": (2028, 1520),
        "pixel_size": "1.55 µm",
        "type": "Rolling Shutter",
        "notes": "12-bit, C/CS-mount",
    },
    "imx290": {
        "name": "IMX290 Camera",
        "sensor": "IMX290",
        "native_res": (1920, 1080),
        "stream_res": (1920, 1080),
        "pixel_size": "2.9 µm",
        "type": "Rolling Shutter",
        "notes": "Starlight / low-light optimized",
    },
    "imx462": {
        "name": "IMX462 Camera",
        "sensor": "IMX462",
        "native_res": (1920, 1080),
        "stream_res": (1920, 1080),
        "pixel_size": "2.9 µm",
        "type": "Rolling Shutter",
        "notes": "Starlight II / improved low-light",
    },
    "imx296": {
        "name": "RPi Global Shutter Camera",
        "sensor": "IMX296",
        "native_res": (1456, 1088),
        "stream_res": (1456, 1088),
        "pixel_size": "3.45 µm",
        "type": "Global Shutter",
        "notes": "10-bit, C-mount, no rolling-shutter artifacts",
    },
}

# Known sensor overlays for CM4 / multi-port boards
KNOWN_OVERLAYS = {
    "imx477": "dtoverlay=imx477",
    "imx290": "dtoverlay=imx290",
    "imx462": "dtoverlay=imx462",
    "imx296": "dtoverlay=imx296",
}


# ── Pre-flight diagnostics ───────────────────────────────────────────────────

def read_boot_config():
    """Read /boot/firmware/config.txt (Bookworm+) or /boot/config.txt."""
    for path in ("/boot/firmware/config.txt", "/boot/config.txt"):
        if os.path.isfile(path):
            with open(path) as f:
                return path, f.read()
    return None, ""


def detect_pi_model():
    """Return the Pi model string from device-tree."""
    try:
        with open("/proc/device-tree/model") as f:
            return f.read().strip().rstrip("\x00")
    except FileNotFoundError:
        return "Unknown"


def is_cm4():
    """Check if we're running on a Compute Module 4."""
    model = detect_pi_model()
    return "compute module 4" in model.lower() or "cm4" in model.lower()


def check_cameras_available():
    """Ask libcamera how many cameras it can see. Returns the count."""
    try:
        cameras = Picamera2.global_camera_info()
        return cameras
    except Exception:
        return []


def check_ribbon_cable():
    """Check i2c for any camera-like device (best-effort)."""
    for bus in (0, 1, 10, 11, 22):
        path = f"/dev/i2c-{bus}"
        if os.path.exists(path):
            try:
                result = subprocess.run(
                    ["i2cdetect", "-y", str(bus)],
                    capture_output=True, text=True, timeout=5,
                )
                # Camera sensors typically show up at addresses like 0x1a, 0x10, 0x36
                if any(addr in result.stdout for addr in ("1a", "10", "36")):
                    return True, bus
            except (FileNotFoundError, subprocess.TimeoutExpired):
                pass
    return False, None


def print_diagnostics():
    """Run pre-flight checks and print actionable troubleshooting info."""
    RED = "\033[91m"
    YLW = "\033[93m"
    GRN = "\033[92m"
    CYN = "\033[96m"
    DIM = "\033[2m"
    RST = "\033[0m"
    BLD = "\033[1m"

    print()
    print(f"{RED}{'=' * 60}")
    print(f"  NO CAMERA DETECTED")
    print(f"{'=' * 60}{RST}")
    print()

    # ── Pi model ──
    model = detect_pi_model()
    cm4 = is_cm4()
    print(f"  {BLD}Board:{RST}  {model}")
    if cm4:
        print(f"          {YLW}Compute Module 4 detected — dual CSI ports{RST}")
    print()

    # ── Boot config ──
    config_path, config_text = read_boot_config()
    if config_path:
        has_auto = "camera_auto_detect=1" in config_text
        has_kms = "dtoverlay=vc4-kms-v3d" in config_text

        # Check for explicit sensor overlays
        explicit_overlays = []
        for sensor, overlay in KNOWN_OVERLAYS.items():
            if overlay in config_text:
                explicit_overlays.append(sensor)

        print(f"  {BLD}Boot config:{RST}  {config_path}")
        print(f"    camera_auto_detect=1 ... {'%s YES' % GRN if has_auto else '%s MISSING' % RED}{RST}")
        print(f"    dtoverlay=vc4-kms-v3d .. {'%s YES' % GRN if has_kms else '%s MISSING' % RED}{RST}")
        if explicit_overlays:
            print(f"    explicit overlays ...... {GRN}{', '.join(explicit_overlays)}{RST}")
        print()

        if not has_kms:
            print(f"  {RED}[FIX]{RST} Add this line to {config_path}:")
            print(f"        {CYN}dtoverlay=vc4-kms-v3d{RST}")
            print()
    else:
        print(f"  {RED}[!]{RST} Could not find boot config file")
        print()

    # ── Ribbon cable / i2c ──
    print(f"  {BLD}Checking i2c for sensor...{RST}")
    found_i2c, bus = check_ribbon_cable()
    if found_i2c:
        print(f"    {GRN}Sensor found on i2c bus {bus}{RST}")
        print(f"    {DIM}(hardware is connected, this is a software/config issue){RST}")
        print()
    else:
        print(f"    {YLW}No sensor detected on i2c{RST}")
        print()
        print(f"  {BLD}Check the physical connection:{RST}")
        print(f"    1. Power off the Pi before touching the ribbon cable")
        print(f"    2. The cable contacts face {BLD}opposite directions{RST} on each end:")
        print(f"       - Camera board: contacts face {CYN}away{RST} from the board")
        print(f"       - Pi connector: contacts face {CYN}toward{RST} the board (into the slot)")
        print(f"    3. Make sure the connector latch is fully pressed down")
        print(f"    4. Try a different ribbon cable if available")
        print()

    # ── CM4-specific advice ──
    if cm4:
        print(f"  {BLD}CM4 / Dual-CSI Troubleshooting:{RST}")
        print(f"    CM4 IO boards have two camera ports (CAM0 and CAM1).")
        print(f"    camera_auto_detect=1 doesn't always work on both ports.")
        print()
        print(f"    {BLD}Try adding an explicit overlay to {config_path}:{RST}")

        supported = list(SENSOR_PROFILES.keys())
        sensor_list = " / ".join(s.upper() for s in supported)
        print(f"    {DIM}(for {sensor_list}){RST}")
        print()

        for sensor, overlay in KNOWN_OVERLAYS.items():
            print(f"      {CYN}# {SENSOR_PROFILES[sensor]['name']}")
            print(f"      {overlay},cam1    {DIM}# CAM1 port (usually HDMI-side){RST}")
            print(f"      {DIM}# or: {overlay},cam0    # CAM0 port{RST}")
            print()

        print(f"    Then reboot: {CYN}sudo reboot{RST}")
        print()
    else:
        # Standard Pi
        if config_path and not has_auto:
            print(f"  {BLD}Try adding to {config_path}:{RST}")
            print(f"    {CYN}camera_auto_detect=1{RST}")
            print(f"    Then reboot: {CYN}sudo reboot{RST}")
            print()

    # ── General tips ──
    print(f"  {BLD}Other things to check:{RST}")
    print(f"    - Run {CYN}rpicam-hello --list-cameras{RST} after config changes + reboot")
    print(f"    - Make sure the lens cap is off (won't affect detection, but...)")
    print(f"    - If using a third-party sensor, you may need a custom dtoverlay")
    print(f"    - Check {CYN}dmesg | grep -i cam{RST} for kernel-level errors")
    print()
    print(f"{RED}{'=' * 60}{RST}")
    print()


def detect_camera():
    """Detect the connected camera and return (Picamera2 instance, profile)."""
    cameras = check_cameras_available()

    if not cameras:
        print_diagnostics()
        sys.exit(1)

    # If multiple cameras, let the user pick or default to the first
    cam_index = 0
    if len(cameras) > 1:
        print(f"  Multiple cameras detected:")
        for i, cam in enumerate(cameras):
            print(f"    [{i}] {cam.get('Model', 'unknown')} — {cam.get('Id', '?')}")
        print(f"  Using camera [0]. Set CAM_INDEX=1 env var to use the other.")
        print()
        cam_index = int(os.environ.get("CAM_INDEX", "0"))

    picam2 = Picamera2(cam_index)
    model = picam2.camera_properties.get("Model", "unknown").lower()
    native = picam2.camera_properties.get("PixelArraySize", (0, 0))
    pixel_um = picam2.camera_properties.get("UnitCellSize", (0, 0))
    modes = picam2.sensor_modes

    # Try to match a known profile
    profile = None
    for key, prof in SENSOR_PROFILES.items():
        if key in model:
            profile = prof.copy()
            break

    if profile is None:
        # Unknown sensor — build a best-effort profile from what libcamera tells us
        best_mode = max(modes, key=lambda m: m["size"][0] * m["size"][1])
        profile = {
            "name": f"Unknown ({model})",
            "sensor": model.upper(),
            "native_res": native,
            "stream_res": best_mode["size"],
            "pixel_size": f"{pixel_um[0]/1000:.2f} µm" if pixel_um[0] else "??",
            "type": "Unknown",
            "notes": "Auto-detected, not in sensor database",
        }

    # Pick the stream resolution — use the profile default, but if the sensor
    # doesn't support that exact size, pick the closest available mode.
    target = profile["stream_res"]
    available = [m["size"] for m in modes]
    if target not in available:
        target = min(available, key=lambda s: abs(s[0]*s[1] - target[0]*target[1]))
        profile["stream_res"] = target

    # Find the fps for the chosen resolution
    for m in modes:
        if m["size"] == profile["stream_res"]:
            profile["fps"] = m["fps"]
            break
    else:
        profile["fps"] = 30.0

    # Store all available modes for display
    profile["modes"] = modes
    profile["model_raw"] = model

    return picam2, profile


# ── HTML template ─────────────────────────────────────────────────────────────
HTML_PAGE = """
<!DOCTYPE html>
<html>
<head>
    <title>{{ info.name }} — Test Bench</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { background: #111; color: #eee; font-family: system-ui, sans-serif; }
        header {
            padding: 14px 20px;
            background: #1a1a1a;
            border-bottom: 1px solid #333;
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 8px;
        }
        header h1 { font-size: 1.2em; font-weight: 600; }
        .badge {
            display: inline-block;
            padding: 3px 10px;
            border-radius: 4px;
            font-size: 0.78em;
            font-weight: 600;
        }
        .badge-sensor  { background: #2a5d2a; color: #8f8; }
        .badge-res     { background: #2a3d6d; color: #8bf; }
        .badge-shutter { background: #6d4a2a; color: #fb8; }
        .stream-container {
            display: flex;
            justify-content: center;
            padding: 10px;
        }
        img {
            max-width: 100%;
            height: auto;
            border: 1px solid #333;
            border-radius: 4px;
        }
        .details {
            max-width: 960px;
            margin: 0 auto;
            padding: 16px 20px;
        }
        table { width: 100%; border-collapse: collapse; }
        th, td {
            text-align: left;
            padding: 6px 12px;
            border-bottom: 1px solid #222;
            font-size: 0.88em;
        }
        th { color: #999; width: 180px; }
        td { color: #ddd; }
        h2 { font-size: 1em; color: #999; margin-bottom: 8px; padding-top: 12px; }
        .modes { font-family: monospace; font-size: 0.82em; color: #aaa; }
        .modes span { display: inline-block; margin-right: 16px; }
        .active-mode { color: #8f8; font-weight: bold; }
    </style>
</head>
<body>
    <header>
        <h1>{{ info.name }}</h1>
        <div>
            <span class="badge badge-sensor">{{ info.sensor }}</span>
            <span class="badge badge-res">{{ info.stream_res[0] }}&times;{{ info.stream_res[1] }} @ {{ "%.1f"|format(info.fps) }}fps</span>
            <span class="badge badge-shutter">{{ info.type }}</span>
        </div>
    </header>

    <div class="stream-container">
        <img src="/stream" alt="Camera Stream" />
    </div>

    <div class="details">
        <h2>Sensor Info</h2>
        <table>
            <tr><th>Sensor Model</th><td>{{ info.sensor }}  ({{ info.model_raw }})</td></tr>
            <tr><th>Native Resolution</th><td>{{ info.native_res[0] }}&times;{{ info.native_res[1] }}</td></tr>
            <tr><th>Streaming At</th><td>{{ info.stream_res[0] }}&times;{{ info.stream_res[1] }} @ {{ "%.1f"|format(info.fps) }} fps</td></tr>
            <tr><th>Pixel Size</th><td>{{ info.pixel_size }}</td></tr>
            <tr><th>Shutter Type</th><td>{{ info.type }}</td></tr>
            <tr><th>Notes</th><td>{{ info.notes }}</td></tr>
        </table>

        <h2>Available Sensor Modes</h2>
        <div class="modes">
            {% for m in info.modes %}
            <span class="{{ 'active-mode' if m.size == info.stream_res else '' }}">
                {{ m.size[0] }}&times;{{ m.size[1] }} @ {{ "%.1f"|format(m.fps) }}fps ({{ m.bit_depth }}bit){{ " ✓" if m.size == info.stream_res else "" }}
            </span><br>
            {% endfor %}
        </div>
    </div>
</body>
</html>
"""


def camera_thread(picam2, profile):
    """Capture frames in a background thread."""
    global current_frame
    config = picam2.create_video_configuration(
        main={"size": profile["stream_res"], "format": "RGB888"},
    )
    picam2.configure(config)
    picam2.start()

    while True:
        buf = io.BytesIO()
        picam2.capture_file(buf, format="jpeg")
        with frame_lock:
            current_frame = buf.getvalue()


def generate_frames():
    """Yield MJPEG frames for the stream."""
    while True:
        with frame_lock:
            frame = current_frame
        if frame is None:
            continue
        yield (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
        )


@app.route("/")
def index():
    return render_template_string(HTML_PAGE, info=camera_info)


@app.route("/stream")
def stream():
    return Response(
        generate_frames(),
        mimetype="multipart/x-mixed-replace; boundary=frame",
    )


if __name__ == "__main__":
    print("Detecting camera...")
    picam2, profile = detect_camera()
    camera_info.update(profile)

    print(f"  Sensor : {profile['sensor']} ({profile['name']})")
    print(f"  Native : {profile['native_res'][0]}×{profile['native_res'][1]}")
    print(f"  Stream : {profile['stream_res'][0]}×{profile['stream_res'][1]} @ {profile['fps']:.1f} fps")
    print(f"  Type   : {profile['type']}")
    print()

    t = threading.Thread(target=camera_thread, args=(picam2, profile), daemon=True)
    t.start()
    print("Stream starting at http://0.0.0.0:8080")
    app.run(host="0.0.0.0", port=8080, threaded=True)
