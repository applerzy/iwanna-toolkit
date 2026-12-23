# Compatibility

<p align="center">
  <strong>English</strong> · <a href="#中文说明">简体中文</a>
</p>

`i wanna toolkit` handles GameMaker engines generically without per-game configurations. The numbers below come from automated test runs across three local fangame collections (1,086 historical target records, including 74 static-only checks).

## Engine Support

| Engine / Runtime | Room Viewer & Export | Practice Assists | Full Save-State & Cold-Boot | Notes |
| --- | :---: | :---: | :---: | --- |
| **GameMaker 8.0 / 8.1** | Yes | Yes | Yes (OpenGMK) | Uses the bundled modified OpenGMK runner with WASAPI audio, built-in `.mid`/`.wma`, and external FMOD / SuperSound / `.mod` / `.s3m` / multiplexed OGG audio. |
| **GameMaker 8.2 (Renex)** | Yes | Yes | Most (OpenGMK) | Standard `gm82*` extensions and `inst_meta.dll` run in OpenGMK. Games using `ExtremePhysics.dll` or custom D3D9 pixel shaders fall back to the original runner (assists still work, without full-frame snapshots). |
| **GMS 1.4 / 2.0 (VM bytecode 14–17)** | Yes | Yes | Yes | Isolated `%LOCALAPPDATA%` saves, dynamic `ds_map`/`ds_list`/`ds_grid` tracking on reload, Win11 `SleepMargin=15` fix, and legacy `R6002` PE repair. |
| **GMS 2.3+ (`ACRV` / `SEQN`)** | Yes | No | No | Room viewing and asset export work; patching is not supported yet. |
| **GMS YYC** | Yes | No | No | Compiled natively without VM bytecode; room viewing and export only. |
| **GMS 1.2 / 1.3 (BC13)** | Limited | No | No | Not supported. |
| **GM7 / Godot / Unity / MMF2 / NW.js / Other** | Detected | No | No | Identified on load with a notice. |

## Batch Test Results

Each runtime test launched the game on an isolated desktop, warped to playable rooms, toggled assists, ran gameplay, and checked global pause (`P`), save/load (`F7`/`F8`), and reloading a saved slot after restarting the game (cold-boot).

Percentages below use the number of targets that reached each stage as the denominator, including games that stalled on custom title menus, launcher hubs, or hidden-desktop D3D quirks.

| Collection | Scope | Completed Flow | Normal Start | Pause (`P`) | Save / Load (`F7`/`F8`) | Cold-Boot Load |
| --- | --- | :---: | :---: | :---: | :---: | :---: |
| **Collection A** (704 entries / 707 targets) | Full sweep + re-tests (62 static-only: ACRV/YYC/non-GM) | 611 / 707 (94.7% of 645 patchable) | 93.0% (596/641) | 94.2% (571/606) | 83.0% (504/607) | 76.9% (467/607) |
| **Collection B** (230 entries / 222 unique) | Full sweep (12 static-only: MMF2/YYC/ACRV) | 218 / 218 patchable (100%) | 94.0% (205/218) | 96.3% (208/216) | 90.3% (196/217) | 81.1% (176/217) |
| **Collection C** (396 scanned / 338 unique) | 149 selected runtime targets (all unique GMS, Shift-JIS paths, large avoidance/DLL games) | 149 / 149 (100%) | 93.3% (139/149) | 93.8% (135/144) | 83.3% (120/144) | 87.5% (126/144) |
| **GM8.2 Subset** (26 OpenGMK-routed targets) | GM8.2 / Renex / `.mod` / `.s3m` / `inst_meta` check | 26 / 26 (100%) | 84.6% (22/26) | 84.0% (21/25) | 68.0% (17/25)* | 88.0% (22/25) |

*\*In the GM8.2 subset, 5 of 25 targets could not be automatically verified during in-session reload telemetry, while 22 of 25 passed cold-boot reload.*

### Engine Breakdown

- **Collection A (707 targets)**: GM8.0 (242), GMS 1.4/2.0 BC16 (215), GM8.1 (99), GMS 1.4 BC14–15 (52), GM8.2 (30), GMS 2.3+ ACRV (18), YYC (17), GMS 2.x BC17 (3), GMS 1.x BC13 (2), Godot (2), Unity (2), MMF2 (1), other (24).
- **Collection B (230 targets)**: GM8.0 (119), GMS 1.4/2.0 BC16 (42), GM8.1 (32), GMS 1.4 BC14–15 (23), YYC (5), MMF2 (5), GMS 2.3+ ACRV (2), GM8.2 (1), GMS 2.x BC17 (1).
- **Collection C Runtime Subset (149 targets)**: GM8.0 (84), GMS 1.4 BC14–15 (25), GM8.1 (21), GMS 1.4/2.0 BC16 (18), GM8.2 (1).

## Known Limitations

- **GMS 2.3+ (`ACRV`/`SEQN`) and YYC**: Room viewing and asset export only.
- **Native-only 32-bit DLLs**: Games using `ExtremePhysics.dll`, custom `gm82dx9` pixel shaders, or 32-bit font plugins (such as `FoxWriting.dll`) run on the original runner instead of OpenGMK, so practice assists work but full-frame snapshots are unavailable.
- **Less common audio DLLs**: FMOD, SuperSound, `gm82snd`, built-in MIDI/WMA, `.mod`/`.s3m`, and multiplexed OGG are supported in OpenGMK. Rare DLLs like `bass.dll`, `caster.dll`, or `sgaudio.dll` may have no sound under OpenGMK unless switched to the original runner.
- **Direct room warp & dynamic GMS resources**: Warping straight into a later room can miss globals normally initialized on the title screen. Rare dynamically created GMS surfaces/textures work on hot reload (`F8`) but may fail to reconstruct on cold-boot.
- **Packers / obfuscation**: Packed executables are skipped rather than unpacked.

---

## 中文说明

`i wanna toolkit` 按引擎通用处理，不做单款适配。上面的数据来自三个本地 I Wanna 游戏库的批量自动化实测（库内去重后共约 1,267 个目标，累计 1,086 条历史目标记录，其中 74 条仅做静态检查，1,008 条有启动记录，978 条完成测试流程。各批次使用了不同版本）。

- **GM8.0 / 8.1 / 8.2 与 GMS 1.4 / 2.0**：可打补丁的作品中，三库测试流程完成率在 94.7%–100%，全局暂停（`P`）通过率 93.8%–96.3%，`F7`/`F8` 存读档 83.0%–90.3%，关游戏重开冷启动读档 76.9%–87.5%。分母包含因自定义菜单、合集启动器或自动脚本无法判定而未计通过的作品。
- **GM8.2 / Renex**：26 款走 OpenGMK 的作品全部跑完，25 款可玩作品里有 22 款（88.0%）通过冷启动读档；用到 `ExtremePhysics.dll` 或自定义 D3D9 着色器的作品会自动切回原版运行器，保留练习辅助。
- **不支持或受限的情况**：GMS 2.3+（`ACRV`）和 YYC 目前只能看房间和导出资源；Godot / Unity / MMF2 / NW.js 等非 GameMaker 作品载入后会提示不支持；少数罕见外置音频 DLL（如 `bass.dll`、`caster.dll`、`sgaudio.dll`）在 OpenGMK 下如果无声，切回原版运行器即可。

如果某款游戏遇到崩溃或异常，欢迎到 [GitHub Issues](https://github.com/applerzy/iwanna-toolkit/issues) 反馈，附上游戏名、版本号、出错房间和报错截图。
