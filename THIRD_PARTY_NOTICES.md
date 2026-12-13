# Third-Party Notices

This project incorporates or depends on the following open-source components:

## OpenGMK / gm8emulator
- **Upstream**: https://github.com/OpenGMK/gm8emulator (base commit `9e4282e6d19f4dd00961811840ddc3e11da6dd5a`)
- **Bundled Source**: `third_party/opengmk/`
- **License**: GNU General Public License v2.0 (see `LICENSE` and `third_party/opengmk/LICENCE.md`)
- **Summary of Modifications**:
  - Full-frame save-state serialization and cold-boot slot restoration (`iw_sl/sN.bin`)
  - Explicit Windows WASAPI audio output (`Float32` / `PCM16`) with headless silent-clock fallback
  - Built-in `.mid` synthesis (Windows `gm.dls`) and built-in/external `.wma` decoding (Windows Media Foundation)
  - External FMOD / SuperSound / tracker (`.mod`, `.s3m`) / multiplexed OGG audio emulation with cursor save/restore
  - Native GM8.2 standard extension compatibility (`gm82core`, `gm82net`, `gm82buf`, `gm82snd`, `gm82dx8`/`dx9` core queries, `gm82live`, `gm82joy`, `HighResTimer2`, `inst_meta.dll`)
  - GM8.1/GM8.2 trailing XOR boundary fix, Windows 16 MiB main-thread stack, isolated registry/AppData support, proportional window scaling, and practice HUD integration
- **Rust Crate Dependencies**: Locked in `third_party/opengmk/Cargo.lock` (including `ramen`, `udon`, `imgui`, `image`, `lewton`, `rmp3`, `flate2`, `serde`, `bincode`, `lzzzz`, `libffi`, etc.), each governed by its respective open-source license.

## PySide6 (Qt for Python)
- **Upstream**: https://wiki.qt.io/Qt_for_Python
- **License**: LGPL-3.0 / GPL-2.0 / GPL-3.0 (used dynamically as a Python runtime dependency)

## Pillow (PIL Fork)
- **Upstream**: https://python-pillow.org/
- **License**: MIT-CMU License

## PyInstaller (Build-time Only)
- **Upstream**: https://pyinstaller.org/
- **License**: GPL-2.0-or-later with Bootloader Exception (used only when packaging standalone Windows executables)
