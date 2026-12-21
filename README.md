# PowerNap

Automatic power saving for Windows 11. PowerNap watches whether you are really using the PC
and moves it step by step to screen-off, sleep and hibernate when you are not. Hebrew,
right-to-left UI (a local HTML page shown in a small window plus a tray icon).

> **Safe by default.** It starts in *measure-only* mode: it changes nothing and only writes to
> its log what it *would* have done. Turn that off in the "מצבים" tab when you trust it.
> Everything that touches Windows settings saves the original value first; "בטל הכל" restores it.

## What counts as "in use"
Keyboard/mouse, CPU load, network traffic, programs from a catalog (with all their child
processes), your own scripts by path (most specific rule wins), Windows wake requests
(needs admin), and optional presence sources: [ActivityWatch](https://activitywatch.net) and
screen-time-track (read-only).

## Features
- Steps: screen off → sleep → hibernate (hibernate via Windows' own timer), manual buttons, pause for 1h / 3h.
- Profiles, a schedule, and a sentence-style rule builder (e.g. "if idle 30 min between 23:00 and 06:00 then hibernate").
- Report of estimated kWh and money saved.
- Optional extras, all off by default except the harmless ones: CPU power cap, refresh rate by app,
  efficiency mode, Wi-Fi off on cable, Bluetooth off when nothing is connected, USB/HDD sleep,
  discrete GPU off, lights off (via OpenRGB), "who wakes my PC", "who wastes power".
- Settings export/import, a "reset" next to every setting.

## Status / limits
- The discrete-GPU switch-off is **untested on real hardware** (written before the card was installed).
- Lights need [OpenRGB](https://openrgb.org); Logitech G HUB has no public control API.
- Some features need administrator rights (Wi-Fi, Bluetooth, GPU, `powercfg /requests`).
- Not code-signed, so antivirus or SmartScreen may warn: the app changes devices and sleep state.

## Run from source
```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py
```

## Build an installer
```
.venv\Scripts\pip install pyinstaller
build.bat
"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" installer\PowerNap.iss
```

## Layout
`powernap/engine.py` is the only part that decides and changes things; `powernap/server.py` serves
`web/index.html` and a small token-protected JSON API on localhost; `powernap/ui.py` is a thin window and tray.

License: MIT
