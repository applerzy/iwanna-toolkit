# i wanna toolkit

<p align="center">
  <strong>简体中文</strong> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a>
</p>

<p align="center">
  <a href="https://github.com/applerzy/iwanna-toolkit/releases/latest">下载最新版</a> ·
  <a href="COMPATIBILITY.md">兼容性测试</a> ·
  <a href="使用说明.txt">详细说明</a> ·
  <a href="https://github.com/applerzy/iwanna-toolkit/issues">反馈问题</a>
</p>

一个给 I Wanna 游戏用的通用练习工具。换游戏不用单独配置，支持 Windows 10/11 64 位，界面可以在中文、English、日本語之间随时切换。

去 **[Releases](https://github.com/applerzy/iwanna-toolkit/releases/latest)** 下载 `i wanna toolkit.exe`（约 30 MB）就能直接用，不用安装；也可以下同版本的 `.zip` 压缩包（附三语说明）。

<p align="center">
  <img src="docs/media/ui_main.png" alt="i wanna toolkit 主界面" width="620" />
</p>

## 实机演示

> 演示画面使用 *I Wanna Be The LoveTrap*（仅用于展示练习与回档功能）。

| 暂停（`P`）、存档（`F7`）、原随机读档（`F8`）与重抽随机（`Shift+F8`） | 关游戏重开 · 冷启动直读槽位 #1 |
| :---: | :---: |
| ![暂停与完整回档](docs/media/demo_pause_savestate.gif) | ![冷启动直读](docs/media/demo_cold_boot.gif) |

## 能做什么

- **随时暂停和完整回档**：按 `P` 暂停，`F7` 存档，`F8` 按原随机读档，`Shift+F8` 读档并重抽后续随机。画面、弹幕、计时器和音乐会一起定格和还原，最多存 50 个带截图的档，关掉游戏重开也能直接读。
- **练习辅助**：无敌、限命护盾、受击计次、无限跳、按住连射、鼠标瞬移、透视隐藏刺和假墙、变速、时间轴快进快退 5 秒、上下切房、分段计时。也支持自己加改键、单像素微移（`A`/`D`）、一键 JC 和一键 BH。
- **看房间和选房直进**：直接看游戏的地图、对象、脚本和时间轴，挑任意一关直接进去练，也能导出里面的图片和音频。
- **内置游戏下载库**：在工具里直接逛 Fangame Archive 和 Delicious Fruit，按条件筛选、看评分和评论，多线程下载完自动解压直接开练。
- **不碰原版和真档**：补丁副本和练习存档都放在单独目录，不会改坏原来的游戏和存档。自带自动检查更新。

## 支持情况

具体批量测试数据见 [COMPATIBILITY.md](COMPATIBILITY.md)。

| 引擎 | 看房间 / 导出 | 练习辅助 | 完整回档 / 重开直读 |
| --- | :---: | :---: | :---: |
| **GM8.0 / 8.1** | 支持 | 支持 | 支持（内置改版 OpenGMK） |
| **GM8.2（Renex）** | 支持 | 支持 | 大部分支持（物理/自定义着色器自动切原版运行器） |
| **GMS 1.4 / 2.0（VM）** | 支持 | 支持 | 支持 |
| **GMS 2.3+（ACRV） / YYC** | 支持 | 暂不支持 | 暂不支持 |
| **其他引擎** | 载入时提示 | 不支持 | 不支持 |

## 常用快捷键

以下是默认键位。打开「键位与设置」里的「工具快捷键」，点键位后按新键。可单独设置 Shift 组合，按 Backspace 清除，Esc 取消。保存后重新「补丁启动」生效。

| 快捷键 | 说明 |
| --- | --- |
| `P` | 暂停 / 继续 |
| `F7` | 存档并截图 |
| `F8` / `Shift + F8` | 读档 / 读档并重抽后续随机 |
| `F1` / `Shift + F1` | 开关无敌 / 循环切换护盾命数（3、5、10、20、无限） |
| `F10` / `Shift + F10` | 清零受击并回满护盾 / 开关计次 |
| `Insert` / `End` | 无限跳（优先二段跳）/ 连射（按住键和开关键可自定义） |
| `Shift + F3` / `F3` | 开关鼠标瞬移 / 透视隐藏刺和假墙 |
| `F5` / `F6` | 减速 / 加速（按住 `Shift` 恢复原速） |
| `[` / `]` | 时间轴后退 / 前进 5 秒 |
| `PgUp` / `PgDn` / `Home` | 上一房 / 下一房 / 回到起点 |
| `F9` / `F12` | 开关状态栏 / 计时器 |

更详细的用法见 [使用说明.txt](使用说明.txt)（[English](UserGuide_EN.txt) / [日本語](UserGuide_JA.txt)）。

## 使用约定

- 只用于个人练习和研究，别拿开了辅助或回档的录像去冒充正式通关或无伤。
- 尊重原作者，别拿工具里看到的地图、脚本和素材去抄袭、二次分发或恶意剧透。
- 工具默认隔离运行，但重要存档平时还是建议自己留一份备份。

## 自己编译

需要 Windows 64 位、Python 3.12+；如果要自己编内置 GM8 运行器，还需要 Rust、VS C++ Build Tools 和 CMake。

```powershell
# 1. 安装依赖并编译加速扩展
pip install -r requirements.txt setuptools
python setup.py build_ext --inplace

# 2. 跑单元测试（没有本地游戏样本的用例会自动跳过）
$env:QT_QPA_PLATFORM = "offscreen"
python -B -m unittest discover -s tests -v
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue

# 3. 编译内置 GM8 运行器
cd third_party\opengmk
$env:CMAKE_GENERATOR = "NMake Makefiles"
cargo build --release --locked -p gm8emulator
Copy-Item target\release\gm8emulator.exe ..\..\iwtoolkit\gm8\runner\gm8emulator.exe -Force
cd ..\..

# 4. 启动或打包（打包需要先 pip install pyinstaller）
python -m iwtoolkit.qt_app.main
pyinstaller --noconfirm --clean "packaging\i wanna toolkit.spec"
```

## 开源协议与反馈

使用 **GPL-2.0** 协议开源，见 [LICENSE](LICENSE) 和 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

- 感谢 **OpenGMK / gm8emulator** 开源项目，修改后的源码在 `third_party/opengmk/`。
- 遇到崩溃、报错或建议欢迎提 [Issue](https://github.com/applerzy/iwanna-toolkit/issues)，附上游戏名、版本号和报错截图就行。
