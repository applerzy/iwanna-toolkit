# i wanna toolkit

<p align="center">
  <a href="README.md">简体中文</a> · <strong>English</strong> · <a href="README.ja.md">日本語</a>
</p>

<p align="center">
  <a href="https://github.com/applerzy/iwanna-toolkit/releases/latest">Download Latest</a> ·
  <a href="COMPATIBILITY.md">Compatibility Report</a> ·
  <a href="UserGuide_EN.txt">User Guide</a> ·
  <a href="https://github.com/applerzy/iwanna-toolkit/issues">Report Issue</a>
</p>

A **zero per-game hardcoding**, general-purpose practice, MAME-style full save-state, room viewer, and game-library tool for *I Wanna* fangames (Windows 10 / 11 64-bit, live Simplified Chinese / English / Japanese UI switching).

> **Portable Download**: Grab the standalone `i wanna toolkit.exe` (~30 MB, no installation required) or the `.zip` bundle with trilingual guides from **[Releases](https://github.com/applerzy/iwanna-toolkit/releases/latest)**.

---

## Key Features

- **Full-Frame Save-States & Cross-Process Cold-Boot Loading**
  - `P` freezes and resumes visuals, bullets, timers, and background music together.
  - `F7` saves full runtime state; `F8` reloads with original RNG; `Shift+F8` reloads and re-rolls subsequent RNG.
  - Manage up to **50 screenshot-backed slots**, and cold-boot directly into any saved slot even after closing and restarting the game.
- **Complete Practice Assist Suite**
  - Live toggles: God Mode / limited-hit shield, hit counter, infinite jump, hold-to-rapid-fire, mouse teleport, hidden spike & fake wall reveal, speed control, ±5s timeline seek, room switching, and speedrun splits.
  - Key customization: extra bindings, 1px nudge (`A`/`D`), 1-key JC / BH, and custom pause key.
- **Room Viewer & Direct Room Warp**
  - Browse room maps, objects, scripts, and timelines visually; warp directly into any room to practice or export sprites and audio.
- **Built-in Game Library**
  - Switch between **Fangame Archive** and **Delicious Fruit**, filter by rating/difficulty/year/tags, read community reviews, accelerate downloads with multi-threaded HTTP Range requests, safely extract archives, and load into practice in one click.
- **Safe Isolation & Update Checks**
  - Runs patched copies and practice saves in isolated directories without modifying original executables or real saves. Includes built-in GitHub Releases update checking.

---

## Compatibility Overview

Verified across 1,086 real-process automated runs from three fangame libraries—see **[COMPATIBILITY.md](COMPATIBILITY.md)** for detailed metrics and boundaries:

| Engine / Runtime | Room Viewer & Export | Practice Assists | Full Save-State / Cold-Boot |
| --- | :---: | :---: | :---: |
| **GM8.0 / GM8.1** | Supported | Supported | Supported (bundled modified OpenGMK) |
| **GM8.2 (Renex)** | Supported | Supported | Most supported (physics/custom shaders auto-route to native runner) |
| **GMS 1.4 / 2.0 (VM)** | Supported | Supported | Supported (with dynamic DS tracking & Win11 stutter fix) |
| **GMS 2.3+ (ACRV) / YYC** | Supported | Not yet | Not yet |
| **Non-GameMaker Engines** | Auto-detected | Unsupported | Unsupported |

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

## Stance Before Use

- **Personal practice & research only**: Do not pass off footage using god mode, assists, speed changes, or save-states as legitimate clears, deathless runs, or first clears (a practice watermark is displayed in the bottom-right corner).
- **Respect creators**: Bypassing packers or anti-decompilation protections is not encouraged. Do not copy, redistribute, or spoil maps, scripts, or assets viewed in the inspector.
- **Keep backups**: Although original files and real saves are isolated by design, keeping regular backups of important saves is always recommended.

---

## Building & Testing From Source

### Prerequisites
- Windows 10 / 11 64-bit, Python 3.12+
- Only if compiling the bundled OpenGMK runner: Rust (`stable-x86_64-pc-windows-msvc`), Visual Studio C++ Build Tools (x64), and CMake

### Setup, Test & Build

```powershell
# 1. Install dependencies & build optional C accelerator
pip install -r requirements.txt setuptools
python setup.py build_ext --inplace

# 2. Run public unit tests (tests requiring local game samples skip automatically)
$env:QT_QPA_PLATFORM = "offscreen"
python -B -m unittest discover -s tests -v
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue

# 3. Build modified OpenGMK runner (for GM8 full save-states)
cd third_party\opengmk
$env:CMAKE_GENERATOR = "NMake Makefiles"
cargo build --release --locked -p gm8emulator
Copy-Item target\release\gm8emulator.exe ..\..\iwtoolkit\gm8\runner\gm8emulator.exe -Force
cd ..\..

# 4. Launch GUI or package lean single-file EXE (requires pyinstaller)
python -m iwtoolkit.qt_app.main
pyinstaller --noconfirm --clean "packaging\i wanna toolkit.spec"
```

---

## License & Acknowledgments

Released under the **GNU General Public License v2.0 (GPL-2.0)** — see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

- Special thanks to **OpenGMK / gm8emulator** (full modified Rust source included in `third_party/opengmk/`).
- Bug reports and compatibility feedback are welcome via [GitHub Issues](https://github.com/applerzy/iwanna-toolkit/issues) (please include the game title, version, room name, and error screenshot).
