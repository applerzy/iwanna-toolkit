# i wanna toolkit

<p align="center">
  <strong>简体中文</strong> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a>
</p>

<p align="center">
  <a href="https://github.com/applerzy/iwanna-toolkit/releases/latest">下载最新版</a> ·
  <a href="COMPATIBILITY.md">兼容性报告</a> ·
  <a href="使用说明.txt">完整使用说明</a> ·
  <a href="https://github.com/applerzy/iwanna-toolkit/issues">反馈问题</a>
</p>

一款**零单款特判**的 I Wanna 通用练习、MAME 风格完整回档、房间查看与游戏下载工具（Windows 10 / 11 64 位，界面支持中文 / English / 日本語实时切换）。

> **即下即用**：前往 **[Releases](https://github.com/applerzy/iwanna-toolkit/releases/latest)** 下载单文件版 `i wanna toolkit.exe`（约 30 MB，免安装；首次使用也可下载同版本的 `.zip` 压缩包，内含三语使用说明）。

---

## 核心特性

- **完整帧级回档 & 跨进程冷启动读档**
  - 按 `P` 全局暂停 / 继续，画面、弹幕、计时器与背景音乐同步定格。
  - 按 `F7` 保存完整现场，`F8` 按原随机序列续跑，`Shift+F8` 重抽后续随机。
  - 最多管理 **50 个带实机截图的存档槽**；关掉游戏重开后也能直接「冷启动直读」回到同一弹幕帧与音乐进度。
- **全套实战练习辅助**
  - 游玩中实时开关：无敌 / 限命护盾、受击计次、无限跳、按住连射、鼠标瞬移、透视隐藏刺与假墙、变速、时间轴快进/快退 5 秒、上下切房、分段计时。
  - 支持额外改键、单像素微移（`A`/`D`）、一键 JC / BH 及自定义暂停键。
- **房间查看与选房直进**
  - 可视化浏览地图、对象、脚本与时间轴；支持任意房间直接开练，并可导出图片与音频资源。
- **内置「游戏下载库」**
  - 在工具内切换浏览 **Fangame Archive** 与 **Delicious Fruit**，支持评分/难度/年份/标签筛选、社区评论查看、多线程分片加速下载、自动安全解压与一键载入开练。
- **安全隔离 & 自动检查更新**
  - 所有补丁副本与练习存档均隔离在独立目录中，绝不修改原版游戏与真实存档；内置 GitHub Releases 更新检查。

---

## 兼容性概览

基于三个本地游戏库超千款作品（1,086 款隔离桌面自动化实测）的验证摘要，完整数据见 **[兼容性报告 (COMPATIBILITY.md)](COMPATIBILITY.md)**：

| 引擎类型 | 查看房间与导出 | 练习辅助 | 完整回档 / 冷启动直读 |
| --- | :---: | :---: | :---: |
| **GM8.0 / GM8.1** | 支持 | 支持 | 支持（内置改版 OpenGMK） |
| **GM8.2（Renex）** | 支持 | 支持 | 大部分支持（物理/自定义着色器自动切原版运行器） |
| **GMS 1.4 / 2.0（VM）** | 支持 | 支持 | 支持（含动态数据结构追踪与 Win11 掉帧修复） |
| **GMS 2.3+（ACRV） / YYC** | 支持 | 暂不支持 | 暂不支持 |
| **非 GameMaker 引擎** | 自动识别提示 | 不支持 | 不支持 |

---

## 常用快捷键

| 快捷键 | 功能 |
| --- | --- |
| `P` | 全局暂停 / 继续 |
| `F7` | 保存完整现场与截图 |
| `F8` / `Shift + F8` | 读取存档（原随机续跑 / 重抽后续随机） |
| `F1` / `Shift + F1` | 开关无敌（输入血量可切换限命护盾） |
| `F10` / `Shift + F10` | 清零受击并回满护盾 / 开关计次显示 |
| `Insert` / `End` | 开关无限跳 / 开关连射 |
| `Shift + F3` / `F3` | 开关鼠标瞬移 / 透视隐藏刺和假墙 |
| `F5` / `F6` | 减速 / 加速（按住 `Shift` 恢复 1× 原速） |
| `[` / `]` | 时间轴后退 / 前进 5 秒 |
| `PgUp` / `PgDn` / `Home` | 上一房 / 下一房 / 回到起始房 |
| `F9` / `F12` | 开关状态浮窗 / 计时器 |

更多细节与常见问题见 [使用说明.txt](使用说明.txt)（[English](UserGuide_EN.txt) / [日本語](UserGuide_JA.txt)）。

---

## 使用约定

- **仅限个人练习与研究**：请勿将开启无敌、辅助、变速或回档的录像冒充正式通关、无伤或首通记录（练习模式右下角会显示标识）。
- **尊重原作者**：不鼓励绕过加壳或反拆保护；请勿将查看器中的地图、脚本或素材用于抄袭、二次分发或恶意剧透。
- **做好备份**：尽管工具默认隔离运行，仍建议为重要存档保留日常备份。

---

## 从源码构建与测试

### 环境要求
- Windows 10 / 11 64 位，Python 3.12+
- 如需自行编译内置 OpenGMK 运行器：Rust（`stable-x86_64-pc-windows-msvc`）、Visual Studio C++ Build Tools（x64）与 CMake

### 步骤

```powershell
# 1. 安装依赖并编译可选 C 加速扩展
pip install -r requirements.txt setuptools
python setup.py build_ext --inplace

# 2. 运行公开单元测试（未放置本地游戏样本时会自动跳过样本相关用例）
$env:QT_QPA_PLATFORM = "offscreen"
python -B -m unittest discover -s tests -v
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue

# 3. 编译内置改版 OpenGMK 运行器（用于 GM8 完整回档）
cd third_party\opengmk
$env:CMAKE_GENERATOR = "NMake Makefiles"
cargo build --release --locked -p gm8emulator
Copy-Item target\release\gm8emulator.exe ..\..\iwtoolkit\gm8\runner\gm8emulator.exe -Force
cd ..\..

# 4. 启动界面或打包精简单文件 EXE（需先 pip install pyinstaller）
python -m iwtoolkit.qt_app.main
pyinstaller --noconfirm --clean "packaging\i wanna toolkit.spec"
```

---

## 开源协议与致谢

本项目以 **GNU General Public License v2.0 (GPL-2.0)** 协议开源，详见 [LICENSE](LICENSE) 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

- 特别感谢 **OpenGMK / gm8emulator** 开源项目，修改后的完整 Rust 源码位于 `third_party/opengmk/`。
- 遇到崩溃、兼容性问题或改进建议，欢迎提交 [GitHub Issue](https://github.com/applerzy/iwanna-toolkit/issues)（请附上游戏全名、版本号、出错房间与报错截图）。
