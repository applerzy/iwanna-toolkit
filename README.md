# i wanna toolkit

<p align="center">
  <strong>简体中文</strong> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a>
</p>

一款**零单款特判**的 I Wanna 通用练习、完整即时存读档（MAME 风格回档）、房间查看与游戏下载工具（Windows 10 / 11 64 位，内置简中 / English / 日本語三语实时切换）。

> **下载成品**：前往右侧 **[Releases](https://github.com/applerzy/iwanna-toolkit/releases/latest)** 下载单文件 `i wanna toolkit.exe`（约 30 MB，免安装，开箱即用）。

---

## 核心特性

- **通用暂停与完整回档（GM8 / GM8.2 / GMS 1.4 & 2.0）**
  - `P` 全局暂停 / 继续：画面、弹幕、计时器与 BGM 同步定格。
  - `F7` / `F8` / `Shift+F8`：保存完整现场（阶段、弹幕、速度、计时与音频进度），支持原随机续跑或重抽后续随机，50 个槽位带截图管理并支持关游戏后冷启动直读。
- **全套跳刺 / 综合 / 耐久练习辅助**
  - 实时生效：无敌 / 限命护盾、受击计数、无限跳、按住连射、鼠标瞬移、隐藏刺/假墙透视、自由变速、时间轴 ±5 秒跳转、房间切换与速通分段计时。
  - 键位自定义：额外改键、单像素微移（A/D）、一键 JC / BH 与自定义暂停键。
- **房间查看与选房直进**
  - 可视化浏览地图、对象、脚本与时间轴，直接选房直进练习或导出资源。
- **内置「游戏下载库」**
  - 集成 **Fangame Archive** 与 **Delicious Fruit** 浏览、高级筛选、玩家评论、多线程 Range 分片高速下载、安全解压与一键载入练习。
- **隔离安全设计**
  - 所有补丁副本均生成于本地 `output/` 目录与独立隔离存档目录，绝不修改原版游戏与真实存档；内置 GitHub 自动检查更新。

---

## 使用前立场

- **仅限个人练习与研究**：请勿使用无敌、辅助、变速或回档录像冒充正式通关、无伤或首通成绩（练习模式下画面右下角自带水印标识）。
- **尊重原作者**：不鼓励强破加壳或反解析保护；查看到的地图、代码与素材严禁搬运抄袭、二次分发或恶意剧透。
- **备份习惯**：尽管工具默认隔离运行且不改动原版文件，重要存档仍建议定期备份。

---

## 常用快捷键

| 快捷键 | 功能 |
| --- | --- |
| `P` | 全局暂停 / 继续 |
| `F7` | 保存完整现场与截图 |
| `F8` / `Shift + F8` | 读取槽位（原随机 / 重抽后续随机） |
| `F1` / `Shift + F1` | 开关无敌（填命数则为限命护盾） |
| `F10` / `Shift + F10` | 清零受击并回满护盾 / 开关受击计数 |
| `Insert` / `End` | 开关无限跳 / 开关连射 |
| `Shift + F3` / `F3` | 开关鼠标瞬移 / 透视隐藏刺与假墙 |
| `F5` / `F6` | 减速 / 加速（按住 `Shift` 恢复 1×） |
| `[` / `]` | 时间轴前后跳 5 秒 |
| `PgUp` / `PgDn` / `Home` | 上一房 / 下一房 / 回到选房起点 |
| `F9` / `F12` | 开关状态 HUD / 计时器 |

更多说明见 [使用说明.txt](使用说明.txt)（[English](UserGuide_EN.txt) / [日本語](UserGuide_JA.txt)）。

---

## 从源码运行与构建

### 1. 环境准备
- Python 3.12+（Windows 64 位）
- Rust 工具链（`stable-x86_64-pc-windows-msvc`）+ Visual Studio C++ Build Tools + CMake（仅编译内置 OpenGMK 运行器时需要）

### 2. 安装 Python 依赖并编译可选加速扩展
```powershell
pip install -r requirements.txt
python setup.py build_ext --inplace
```

### 3. 编译修改版 OpenGMK 运行器（GM8 完整回档引擎）
```powershell
cd third_party\opengmk
cargo build --release -p gm8emulator
Copy-Item target\release\gm8emulator.exe ..\..\iwtoolkit\gm8\runner\gm8emulator.exe -Force
```

### 4. 运行与打包
```powershell
# 直接启动桌面界面
python -m iwtoolkit.qt_app.main

# 运行单元测试
$env:QT_QPA_PLATFORM = "offscreen"
python -B -m unittest discover -s tests -q

# 打包瘦身单文件 EXE（需先安装 pyinstaller）
pyinstaller --noconfirm --clean "packaging\i wanna toolkit.spec"
```

---

## 开源协议与致谢

本项目基于 **GNU General Public License v2.0 (GPL-2.0)** 开源，详见 [LICENSE](LICENSE) 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

- 特别致谢 **OpenGMK / gm8emulator** 开源项目（修改后的完整源码位于 `third_party/opengmk/`）。
- 反馈 Bug 或建议欢迎直接提交 [GitHub Issue](https://github.com/applerzy/iwanna-toolkit/issues)。
