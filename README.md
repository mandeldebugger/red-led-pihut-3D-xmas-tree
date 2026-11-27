# red-led-pihut-3D-xmas-tree

A consolidated Python animation controller for the original Pi Hut 3D Christmas tree (24 red LEDs and one white star), not the RGB model. Developed on a Raspberry Pi Zero 2 W running Raspberry Pi OS Bookworm. DMA-timed pigpio PWM avoids the visible flicker observed with software PWM.

## Animation Demo

A demonstration of the Christmas tree's animated red LED
lighting effects, running on a Raspberry Pi Zero 2 W.

![Christmas tree animation](./xmas-tree-demo-compact.gif)

## Setup

On a compatible Raspberry Pi running Raspberry Pi OS with pigpio packages available:

```sh
sudo apt update
sudo apt install pigpio python3-pigpio
sudo systemctl edit pigpiod
```

Add this service override to restrict connections to the local machine and use 5 microsecond sampling:

```ini
[Service]
ExecStart=
ExecStart=/usr/bin/pigpiod -l -n 127.0.0.1 -s 5 -f
```

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now pigpiod
sudo systemctl restart pigpiod
git clone https://github.com/mandeldebugger/red-led-pihut-3D-xmas-tree.git
cd red-led-pihut-3D-xmas-tree
python3 xmas_v4.py --test
python3 xmas_v4.py --mode auto
```

Stop any existing tree controller before running this program. Ctrl+C stops a manually launched animation. The default PWM frequency is 800 Hz with 250 duty steps at the daemon's 5 microsecond sampling interval. The software self-test requires no GPIO access. The Pi 5 is not a supported target for the original pigpio library.

## Effects

| Mode | Description |
| --- | --- |
| auto | Automatic sequence with smooth transitions |
| twinkle | Independent red LED shimmer |
| meteor | Shooting stars and fading embers |
| snow | Coherent snowfall |
| cascade | Waterfall alias |
| flakes | Independent snowflakes |
| waterfall | Descending waves |
| double | Two descending waves |
| twirl | Rotating arms |
| orbit | Rotating descending ribbon |
| collision | Opposing waves |
| bloom | Radial branch illumination |
| ignition | White star leads a red cascade |
| windup | Rotation that accelerates and decelerates |

Select a mode with `python3 xmas_v4.py --mode MODE`. Adjustable constants are documented in plain English at the top of the script, including `PWM_HZ`, `FPS`, `MASTER_BRIGHTNESS`, `STAR_MIN`, `STAR_MAX`, `STAR_PERIOD`, `AUTO_FADE_IN` and `AUTO_FADE_OUT`. Timing is in real seconds.

## LED layout

The GPIO order in the script was checked against all 24 printed red LED numbers; the white star uses GPIO 2. The supplied `xmas-layout.json` contains the manual arm/height calibration also used as the built-in fallback. Heights are fractions measured from top (0) to bottom (1); arms are numbered 0–3. Branch bloom uses approximate radial coordinates estimated from photographs. To recalibrate, stop the running controller and run `python3 xmas_v4.py --calibrate` interactively.

## Start on boot

For example, create `/etc/systemd/system/xmas.service` with the following contents. Replace `user` and the paths with your actual login and installation directory.

```ini
[Unit]
Description=Christmas Tree V4.1 Animation
Requires=pigpiod.service
After=pigpiod.service

[Service]
Type=simple
User=user
WorkingDirectory=/home/user/red-led-pihut-3D-xmas-tree
ExecStart=/usr/bin/python3 /home/user/red-led-pihut-3D-xmas-tree/xmas_v4.py --mode auto
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now xmas
journalctl -u xmas -n 20 --no-pager
```

Stop `xmas.service` before manual tests or calibration, then restart it afterwards. If flicker occurs, check the daemon configuration and startup log for the actual PWM frequency and duty range, confirm no other process controls the pins, and check power with `vcgencmd get_throttled`.

## Attribution and licensing

Inspired by and developed from Dave Steele's [pihut-xmas-asyncio](https://github.com/davesteele/pihut-xmas-asyncio). This distribution includes the original project's GNU GPL version 2 licence text and extensive new animation and driver code. No affiliation with The Pi Hut is implied.
