# i wanna toolkit

<p align="center">
  <strong>简体中文</strong> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a>
</p>

一个给 I Wanna 游戏用的通用练习工具。支持 Windows 10/11 64 位，界面可以在中文、English、日本語之间随时切换。

直接去右侧 **[Releases](https://github.com/applerzy/iwanna-toolkit/releases/latest)** 下载 `i wanna toolkit.exe` 就能用，不用安装。

## 能做什么

- **随时暂停和回档**：按 `P` 暂停，`F7` 存档，`F8` 读档，`Shift+F8` 读档并重抽随机。画面、弹幕、计时器和音乐会一起定格和还原，最多存 50 个带截图的档，关掉游戏重开也能直接读。
- **练习辅助**：无敌、限命护盾、受击计次、无限跳、按住连射、鼠标瞬移、透视隐藏刺和假墙、变速、时间轴快进快退 5 秒、上下切房、分段计时。也可以自己加改键、单像素微移、一键 JC 和一键 BH。
- **看房间和选房直进**：直接看游戏的地图、对象和脚本，挑任意一关直接进去练，也能导出里面的图片和音频。
- **内置游戏下载库**：在工具里直接逛 Fangame Archive 和 Delicious Fruit，看评分和评论，下完自动解压直接开练。
- **不碰原版和真档**：补丁副本和练习存档都放在单独目录，不会改坏原来的游戏和存档。自带自动检查更新。

## 支持范围

- 大部分 GM8（8.0 / 8.1 / 8.2）和 GMS 1.4 / 2.0 作品都能正常回档和练习。
- GMS 2.3+ 和 YYC 作品目前只能看房间和导出资源，游玩请直接开原版。
- 其他引擎作品载入时会直接提示不支持。

## 使用约定

- 只用于个人练习和研究，别拿开了辅助或回档的录像去冒充正式通关或无伤。
- 尊重原作者，别拿工具里看到的地图、脚本和素材去抄袭、二次分发或恶意剧透。
- 工具默认隔离运行，但重要存档平时还是建议自己留一份备份。

## 常用快捷键

| 快捷键 | 说明 |
| --- | --- |
| `P` | 暂停 / 继续 |
| `F7` | 存档并截图 |
| `F8` | 读档 |
| `Shift + F8` | 读档并重抽后续随机 |
| `F1` | 开关无敌或限命护盾 |
| `F10` / `Shift + F10` | 清零受击并回满护盾 / 开关计次 |
| `Insert` / `End` | 开关无限跳 / 开关连射 |
| `Shift + F3` / `F3` | 开关鼠标瞬移 / 透视隐藏刺和假墙 |
| `F5` / `F6` | 减速 / 加速，按住 `Shift` 恢复原速 |
| `[` / `]` | 时间轴后退 / 前进 5 秒 |
| `PgUp` / `PgDn` / `Home` | 上一房 / 下一房 / 回到起点 |
| `F9` / `F12` | 开关状态栏 / 计时器 |

更详细的说明在 [使用说明.txt](使用说明.txt)（[English](UserGuide_EN.txt) / [日本語](UserGuide_JA.txt)）。

## 自己编译

需要 Windows 64 位、Python 3.12+；如果要自己编内置 GM8 运行器，还需要 Rust、VS C++ Build Tools 和 CMake。

```powershell
# 1. 安装依赖并编译加速扩展
pip install -r requirements.txt
python setup.py build_ext --inplace

# 2. 编译内置 GM8 运行器
cd third_party\opengmk
cargo build --release -p gm8emulator
Copy-Item target\release\gm8emulator.exe ..\..\iwtoolkit\gm8\runner\gm8emulator.exe -Force
cd ..\..

# 3. 启动或打包
python -m iwtoolkit.qt_app.main
pyinstaller --noconfirm --clean "packaging\i wanna toolkit.spec"
```

## 开源协议与反馈

使用 **GPL-2.0** 协议开源，见 [LICENSE](LICENSE) 和 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

- 感谢 **OpenGMK / gm8emulator** 开源项目，修改后的源码在 `third_party/opengmk/`。
- 遇到崩溃、报错或建议欢迎直接提 [Issue](https://github.com/applerzy/iwanna-toolkit/issues)，附上游戏名、版本号和报错截图就行。
