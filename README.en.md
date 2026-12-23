# i wanna toolkit

<p align="center">
  <a href="README.md">简体中文</a> · <strong>English</strong> · <a href="README.ja.md">日本語</a>
</p>

<p align="center">
  <a href="https://github.com/applerzy/iwanna-toolkit/releases/latest">Download</a> ·
  <a href="COMPATIBILITY.md">Compatibility</a> ·
  <a href="UserGuide_EN.txt">User Guide</a> ·
  <a href="https://github.com/applerzy/iwanna-toolkit/issues">Issues</a>
</p>

A general-purpose practice tool for *I Wanna* fangames on Windows 10/11 (64-bit). No per-game setup needed, with live Simplified Chinese / English / Japanese UI switching.

Grab `i wanna toolkit.exe` (~30 MB, portable) or the `.zip` archive with guides from **[Releases](https://github.com/applerzy/iwanna-toolkit/releases/latest)**.

<p align="center">
  <img src="docs/media/ui_main.png" alt="i wanna toolkit main window" width="620" />
</p>

## Demo

> Captured in *I Wanna Be The LoveTrap* for practice tool demonstration.

| Pause (`P`), Save (`F7`), Reload (`F8`) & Re-roll RNG (`Shift+F8`) | Cold-Boot Direct Load After Restart |
| :---: | :---: |
| ![Pause and full save-state demo](docs/media/demo_pause_savestate.gif) | ![Cold-boot slot load demo](docs/media/demo_cold_boot.gif) |

## Features

- **Pause & Full Save-States**: Press `P` to freeze visuals, bullets, timers, and BGM together. Use `F7` to save, `F8` to reload with the same RNG, and `Shift+F8` to reload with re-rolled RNG. Keeps up to 50 screenshot slots, and you can cold-boot straight back into any saved slot after closing the game.
- **Practice Assists**: Live toggles for god mode, limited-hit shield, hit counter, infinite jump, hold-to-rapid-fire, mouse teleport, hidden spike / fake wall reveal, speed control, ±5s timeline seek, room warp, and splits. Also supports extra keybinds, 1px nudge (`A`/`D`), and 1-key JC / BH.
- **Room Viewer & Direct Warp**: Browse maps, objects, scripts, and timelines, start directly in any room, or export sprites and audio.
- **Built-in Game Library**: Browse Fangame Archive and Delicious Fruit, filter and read reviews, download with multi-threaded Range requests, extract automatically, and load right into practice.
- **Isolated Runs & Updates**: Patched copies and practice saves stay in separate directories so your original games and real saves are left alone. Includes built-in update checks via GitHub Releases.

## Compatibility

See [COMPATIBILITY.md](COMPATIBILITY.md) for batch test numbers and known limitations.

| Engine | Room Viewer / Export | Practice Assists | Full Save-State / Cold-Boot |
| --- | :---: | :---: | :---: |
| **GM8.0 / 8.1** | Yes | Yes | Yes (bundled OpenGMK) |
| **GM8.2 (Renex)** | Yes | Yes | Most (physics/custom shaders use original runner) |
| **GMS 1.4 / 2.0 (VM)** | Yes | Yes | Yes |
| **GMS 2.3+ (ACRV) / YYC** | Yes | No | No |
| **Other Engines** | Detected | No | No |

## Hotkeys

The table shows the defaults. In Settings, open Tool shortcuts and click a binding. Press a key with or without Shift. Backspace clears a binding and Esc cancels the edit. Save and launch the patched game again to apply.

| Hotkey | Action |
| --- | --- |
| `P` | Pause / Resume |
| `F7` | Save full state & screenshot |
| `F8` / `Shift + F8` | Load slot (same RNG / re-roll RNG) |
| `F1` / `Shift + F1` | Toggle God Mode / Cycle shield HP (3, 5, 10, 20, unlimited) |
| `F10` / `Shift + F10` | Reset hits & refill shield / Toggle hit counter |
| `Insert` / `End` | Infinite jump (prefers the native second jump) / auto-fire (customizable hold and toggle keys) |
| `Shift + F3` / `F3` | Toggle mouse teleport / reveal hidden traps |
| `F5` / `F6` | Slow down / Speed up (hold `Shift` for 1x) |
| `[` / `]` | Seek timeline -5s / +5s |
| `PgUp` / `PgDn` / `Home` | Previous / Next / Start room |
| `F9` / `F12` | Toggle status HUD / timer |

Full guide: [UserGuide_EN.txt](UserGuide_EN.txt) ([简体中文](使用说明.txt) / [日本語](UserGuide_JA.txt)).

## Notes Before Use

- For personal practice and study only. Do not submit footage using assists, speed changes, or save-states as legitimate clears or deathless runs.
- Respect fangame creators: do not redistribute or spoil maps, scripts, or assets viewed in the tool.
- Even though practice saves are isolated, backing up important saves is always a good idea.

## Build From Source

Requires Windows 64-bit and Python 3.12+. Building the bundled GM8 runner also requires Rust (`stable-x86_64-pc-windows-msvc`), Visual Studio C++ Build Tools (x64), and CMake.

```powershell
# 1. Install dependencies & build optional C accelerator
pip install -r requirements.txt setuptools
python setup.py build_ext --inplace

# 2. Run unit tests (sample-dependent tests skip automatically)
$env:QT_QPA_PLATFORM = "offscreen"
python -B -m unittest discover -s tests -v
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue

# 3. Build modified OpenGMK runner
cd third_party\opengmk
$env:CMAKE_GENERATOR = "NMake Makefiles"
cargo build --release --locked -p gm8emulator
Copy-Item target\release\gm8emulator.exe ..\..\iwtoolkit\gm8\runner\gm8emulator.exe -Force
cd ..\..

# 4. Run or package (packaging requires pyinstaller)
python -m iwtoolkit.qt_app.main
pyinstaller --noconfirm --clean "packaging\i wanna toolkit.spec"
```

## License

Licensed under **GPL-2.0** — see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

- Thanks to **OpenGMK / gm8emulator** (modified source is in `third_party/opengmk/`).
- Found a crash or bug? Open an [Issue](https://github.com/applerzy/iwanna-toolkit/issues) with the game name, version, room, and a screenshot of the error.
