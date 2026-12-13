# OpenGMK Full Save-State Runner

`i wanna toolkit` bundles a modified build of **OpenGMK / gm8emulator** (GPL-2.0, based on commit `9e4282e6d19f4dd00961811840ddc3e11da6dd5a`) to provide full-frame save-states, cold-boot slot loading, Windows WASAPI audio, built-in MIDI/WMA & tracker audio emulation, and GM8.2 extension support for GM8 games.

The complete modified Rust source code is included in `third_party/opengmk/` in this repository.

## Building From Source (Windows x64)

Prerequisites: Rust (`stable-x86_64-pc-windows-msvc`), Visual Studio C++ Build Tools (x64), and CMake.

```powershell
cd third_party\opengmk
$env:CMAKE_GENERATOR = 'NMake Makefiles'
cargo build --release --locked -p gm8emulator
Copy-Item target\release\gm8emulator.exe ..\..\iwtoolkit\gm8\runner\gm8emulator.exe -Force
```

## Notes

- Save-state slots are stored under `<output>/iw_sl/` as `sN.bin` (full state with header version & source SHA-256), `sN.txt` (slot metadata/label), and `sN.png` (preview thumbnail).
- The desktop GUI communicates with the runner via `iw_sl/cmd.txt` and `iw_sl/state.txt`.
- License: GNU General Public License v2.0 — see `LICENCE.md` in this directory and the root `LICENSE`.
