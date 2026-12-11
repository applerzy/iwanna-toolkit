# OpenGMK 完整回档运行器

基于 OpenGMK `9e4282e6d19f4dd00961811840ddc3e11da6dd5a`。从干净的同版本源码应用本目录的 `practice.patch`，然后在 MSVC x64 开发命令行运行以下命令。

~~~powershell
git apply '<本目录>/practice.patch'
$env:CMAKE_GENERATOR = 'NMake Makefiles'
$env:CARGO_PROFILE_DEV_OPT_LEVEL = '2'
cargo +stable build --locked -p gm8emulator
~~~

构建需要 Rust stable、MSVC x64 和 CMake。本次使用 Rust 1.100.1。将 `target/debug/gm8emulator.exe` 复制到本目录。PyInstaller 发行包按根目录交接文档将运行器放进 `iwtoolkit/gm8/runner`。OpenGMK 的许可证见同目录 `LICENCE.md`。

完整槽位由 `iw_sl/sN.bin`、可编辑名称和房间元信息 `sN.txt`、预览 `sN.png` 组成。快照头包含版本和原游戏 SHA-256。桌面端通过原有的 `cmd.txt` 和 `state.txt` 协议联动。冷启动由运行器在首个房间事件之前恢复。原版运行器继续使用原有的输出和槽位目录。
