# i wanna toolkit

<p align="center">
  <a href="README.md">简体中文</a> · <strong>English</strong> · <a href="README.ja.md">日本語</a>
</p>

A **zero per-game hardcoding**, general-purpose practice, full save-state (MAME-style), room inspection, and game-library tool for *I Wanna* fangames (Windows 10 / 11 64-bit, live Simplified Chinese / English / Japanese UI switching).

> **Download**: Grab the portable single-file `i wanna toolkit.exe` (~30 MB, no installation required) from **[Releases](https://github.com/applerzy/iwanna-toolkit/releases/latest)**.

---

## Key Features

- **Universal Pause & Full Save-States (GM8 / GM8.2 / GMS 1.4 & 2.0)**
  - `P` Global pause / resume: freezes visuals, bullets, timers, and music together.
  - `F7` / `F8` / `Shift+F8`: save complete runtime state (phases, bullets, velocity, timers, and audio position), reload with original RNG or re-rolled RNG, manage 50 screenshot slots, and cold-boot directly into any saved slot.
- **Complete Practice Assist Suite**
  - Live toggles: God Mode / limited-hit shield, hit counter, infinite jump, hold-to-rapid-fire, mouse teleport, hidden spike / fake wall reveal, speed control, ±5s timeline seek, room switching, and speedrun splits.
  - Key customization: extra bindings, 1px nudge (`A`/`D`), 1-key JC / BH, and custom pause key.
- **Room Viewer & Direct Room Warp**
  - Browse room maps, objects, scripts, and timelines visually; warp straight into any room or export assets.
- **Built-in "Game Library"**
  - Browse **Fangame Archive** and **Delicious Fruit**, filter by rating/difficulty/year/tags, read community reviews, accelerate downloads with multi-threaded HTTP Range requests, safely extract archives, and load games in one click.
- **Safe Isolation by Design**
  - Runs patched copies in a local `output/` directory with isolated save/registry storage—never touches original executables or real saves. Includes built-in GitHub Release update checks.

---

## Stance Before Use

- **Personal practice & research only**: Do not pass off footage using god mode, assists, speed changes, or save-states as legitimate clears, deathless runs, or first clears (a practice watermark is shown in the bottom-right corner).
- **Respect creators**: Bypassing packers/protections is not encouraged. Do not copy, redistribute, or spoil maps, scripts, or assets viewed in the inspector.
- **Keep backups**: Although original files and real saves are isolated by design, backing up important saves is always good practice.

---

## Common Hotkeys

| Hotkey | Action |
| --- | --- |
| `P` | Global pause / resume |
| `F7` | Save full state & screenshot |
| `F8` / `Shift + F8` | Load slot (original RNG / re-roll RNG) |
| `F1` / `Shift + F1` | Toggle God Mode (enter HP for limited-hit shield) |
| `F10` / `Shift + F10` | Reset hits & refill shield / Toggle hit counter |
| `Insert` / `End` | Toggle Infinite Jump / Rapid Fire |
| `Shift + F3` / `F3` | Toggle Mouse Teleport / Reveal hidden traps |
| `F5` / `F6` | Slow down / Speed up (hold `Shift` for 1x) |
| `[` / `]` | Seek timeline -5s / +5s |
| `PgUp` / `PgDn` / `Home` | Previous / Next room / Return to start room |
| `F9` / `F12` | Toggle status HUD / Timer |

See [UserGuide_EN.txt](UserGuide_EN.txt) ([简体中文](使用说明.txt) / [日本語](UserGuide_JA.txt)) for full usage notes.

---

## Building From Source

### Prerequisites
- Python 3.12+ (Windows 64-bit)
- Rust (`stable-x86_64-pc-windows-msvc`) + Visual Studio C++ Build Tools + CMake (needed only to compile the bundled OpenGMK runner)

### Setup & Build
```powershell
# 1. Python dependencies & optional C accelerator
pip install -r requirements.txt
python setup.py build_ext --inplace

# 2. Build modified OpenGMK runner (GM8 full save-state engine)
cd third_party\opengmk
cargo build --release -p gm8emulator
Copy-Item target\release\gm8emulator.exe ..\..\iwtoolkit\gm8\runner\gm8emulator.exe -Force
cd ..\..

# 3. Launch GUI / Run unit tests
python -m iwtoolkit.qt_app.main

$env:QT_QPA_PLATFORM = "offscreen"
python -B -m unittest discover -s tests -q

# 4. Build lean single-file EXE (requires pyinstaller)
pyinstaller --noconfirm --clean "packaging\i wanna toolkit.spec"
```

---

## License & Acknowledgments

Released under the **GNU General Public License v2.0 (GPL-2.0)** — see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

- Special thanks to **OpenGMK / gm8emulator** (full modified source included in `third_party/opengmk/`).
- Bug reports and feature suggestions are welcome via [GitHub Issues](https://github.com/applerzy/iwanna-toolkit/issues).
