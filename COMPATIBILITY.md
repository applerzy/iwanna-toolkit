# Compatibility Report

<p align="center">
  <strong>English</strong> · <a href="#中文说明">简体中文</a>
</p>

`i wanna toolkit` is designed with **zero per-game hardcoding**. All engine detection, practice assists, save-states, audio emulation, and window scaling are implemented generically across GameMaker engines.

This report summarizes actual automated isolated-desktop test results collected across **three local fangame libraries** (~1,267 estimated distinct targets after within-library deduplication; **1,086 real-process targets executed**). No copyrighted game binaries, private paths, or fabricated numbers are included.

---

## 1. Engine Support Matrix

| Engine / Runtime | Room Viewer & Export | Practice Assists | Full Save-State & Cold-Boot | Notes |
| --- | :---: | :---: | :---: | --- |
| **GameMaker 8.0 / 8.1** | Full | Full | Full (OpenGMK) | Bundled modified OpenGMK runner with WASAPI audio, built-in `.mid`/`.wma`, external FMOD/SuperSound/`.mod`/`.s3m`/multiplexed OGG. |
| **GameMaker 8.2 (Renex)** | Full | Full | Most (OpenGMK) | Standard `gm82*` extensions + `inst_meta.dll` handled natively in OpenGMK. Games using `ExtremePhysics.dll` or custom D3D9 pixel shaders automatically route to the native runner (assists preserved, full-frame snapshot unavailable). |
| **GMS 1.4 / 2.0 (VM bytecode 14–17)** | Full | Full | Full (`IWGMVM5`) | Isolated `%LOCALAPPDATA%` saves (read-only first-run seed copy), dynamic `ds_map`/`ds_list`/`ds_grid` tracking & rebuild, Win11 `SleepMargin=15` stutter fix, legacy `R6002` PE repair. |
| **GMS 2.3+ (`ACRV` / `SEQN`)** | Full | Not yet | Not yet | Inspect rooms, maps, and export assets safely; patching & struct snapshots are planned for future architecture work. |
| **GMS YYC (Native Compiled)** | Full | No | No | Contains no VM bytecode; static room viewing and asset export only. |
| **Early GMS 1.2 / 1.3 (BC13)** | Limited | No | No | Unsupported by design. |
| **Non-GameMaker (Godot / Unity / MMF2 / NW.js / Custom)** | Detection only | No | No | Automatically identified with a clear message on load. |

---

## 2. Batch Testing Summary (Real Automated Runs)

All runtime runs were executed in isolated Windows desktops using an automated player-perspective test harness (launching the game, warping to playable rooms, testing practice toggles, running gameplay, then verifying `P` global pause, `F7`/`F8` save-state, and cross-process cold-boot slot load).

> **How to read the numbers**:
> - Percentages use the number of targets that reached and recorded each stage as the denominator (strictly including `blocked` and automated `unverified` outcomes—not cherry-picked).
> - Some games fail automated `F7`/`F8` or `cold_slot10` telemetry due to non-standard title/menu loops, launcher hubs, or hidden-desktop D3D quirks rather than crashes during manual play.

### Overview by Test Library

| Dataset | Scope | Completed Automated Flow | Normal Start | Global Pause (`P`) | Save / Load (`F7`/`F8`) | Cold-Boot Load |
| --- | --- | :---: | :---: | :---: | :---: | :---: |
| **Library A** (Difficulty-sorted, 704 entries / 707 targets) | Full runtime sweep + fix re-verifications (62 static-only: ACRV/YYC/non-GM) | **611 / 707** (86.4%; 94.7% of 645 non-static) | **93.0%** (596/641) | **94.2%** (571/606) | **83.0%** (504/607) | **76.9%** (467/607) |
| **Library B** (Mixed / Needle / Avoidance, 230 entries / 222 dedup) | Full runtime sweep (12 static-only: MMF2/YYC/ACRV) | **218 / 218** patchable (100%) | **94.0%** (205/218) | **96.3%** (208/216) | **90.3%** (196/217) | **81.1%** (176/217) |
| **Library C** (Classic & Long-Form Archive, 396 scanned / 338 dedup) | 149 high-priority runtime targets (all distinct GMS, Shift-JIS paths, major avoidance/DLL titles) | **149 / 149** (100%) | **93.3%** (139/149) | **93.8%** (135/144) | **83.3%** (120/144) | **87.5%** (126/144) |
| **GM8.2 Focused Subset** (26 OpenGMK-routed GM8.2 titles) | Dedicated GM8.2 / Renex / `.mod` / `.s3m` / `inst_meta` verification | **26 / 26** (100%) | **84.6%** (22/26) | **84.0%** (21/25) | **68.0%** (17/25)* | **88.0%** (22/25) |

*\*In the GM8.2 focused subset, 5 of 25 targets were marked `unverified` by the automated harness during in-session reload telemetry while 22/25 passed full cross-process cold-boot restoration.*

### Engine Distribution Across Tested Datasets

- **Library A (707 targets)**: GM8.0 (`242`), GMS 1.4/2.0 BC16 (`215`), GM8.1 (`99`), GMS 1.4 BC14–15 (`52`), GM8.2 (`30`), GMS 2.3+ ACRV (`18`), YYC (`17`), GMS 2.x BC17 (`3`), GMS 1.x BC13 (`2`), Godot (`2`), Unity (`2`), MMF2 (`1`), other/unrecognized (`24`).
- **Library B (230 targets)**: GM8.0 (`119`), GMS 1.4/2.0 BC16 (`42`), GM8.1 (`32`), GMS 1.4 BC14–15 (`23`), YYC (`5`), MMF2 (`5`), GMS 2.3+ ACRV (`2`), GM8.2 (`1`), GMS 2.x BC17 (`1`).
- **Library C High-Priority Runtime (149 targets)**: GM8.0 (`84`), GMS 1.4 BC14–15 (`25`), GM8.1 (`21`), GMS 1.4/2.0 BC16 (`18`), GM8.2 (`1`). *(Static inventory of all 396 targets: 383 patchable, 13 static-only.)*

---

## 3. Known Limitations & Boundaries

- **GMS 2.3+ (`ACRV`/`SEQN`/`gml_Script_*`) & YYC**: Currently limited to static room viewing and asset export.
- **Native-only 32-bit DLLs**: Titles relying on `ExtremePhysics.dll`, custom `gm82dx9` pixel shaders, or 32-bit native font renderers (e.g., `FoxWriting.dll`) are automatically routed to the native runner, where practice assists work but OpenGMK full-frame snapshots are unavailable.
- **Uncommon external audio DLLs**: Standard FMOD, SuperSound, `gm82snd`, built-in MIDI/WMA, `.mod`/`.s3m`, and multiplexed OGG are supported in OpenGMK; rarer audio DLLs (e.g., `bass.dll`, `caster.dll`, `sgaudio.dll`) may play silently under OpenGMK unless switched to the native runner.
- **Direct room warp & untracked GMS resources**: Jumping directly into a late room can occasionally miss global variables initialized only on the title screen; rare dynamically generated GMS surfaces/textures work on hot reload (`F8`) but may not reconstruct cleanly on cold boot.
- **Packers / Anti-decompilation**: Packed or protected executables are detected and left untouched—bypassing protections is intentionally not supported.

---

## 中文说明

`i wanna toolkit` 坚持**零单款特判**原则，所有引擎识别、练习辅助、帧级回档、音频模拟与窗口适配均以通用方式实现。上表基于三个本地 I Wanna 游戏库（库内去重后约 **1,267 个独立目标**，实际运行隔离桌面自动化实测 **1,086 个目标**）的真实历史日志汇总，不含虚构数据，也不公开游戏本体或私人路径。

### 关键结论速览
- **主力支持（GM8.0 / 8.1 / 8.2 与 GMS 1.4 / 2.0 VM）**：三库中可补丁样本自动实测完成率达 **94.7%–100%**，全局暂停（`P`）通过率 **93.8%–96.3%**，`F7`/`F8` 回档通过率 **83.0%–90.3%**，跨进程冷启动直读通过率 **76.9%–87.5%**（严格口径，含自动化遥测未校验项与菜单/启动器阻断项）。
- **GM8.2 / Renex 专项**：26 款由 OpenGMK 原生接管的 GM8.2 作品全部跑完流程，25 款可玩作品中 **22/25（88.0%）** 通过冷启动直读；依赖 `ExtremePhysics.dll` 或自定义 D3D9 着色器的作品会自动稳妥分流至原版运行器并保留练习辅助。
- **已知边界**：GMS 2.3+（`ACRV`/`SEQN`）与 YYC 作品目前仅支持查看房间与资源导出；Godot / Unity / MMF2 / NW.js 等非 GameMaker 作品载入时会直接提示不支持；少数罕见外置音频 DLL（如 `bass.dll`/`caster.dll`/`sgaudio.dll`）可在 OpenGMK 无声时切回原版运行器游玩。

如遇到特定作品兼容问题，欢迎在 [GitHub Issues](https://github.com/applerzy/iwanna-toolkit/issues) 反馈（附上游戏名称、版本号、出错房间与报错截图）。
