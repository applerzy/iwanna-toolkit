# i wanna toolkit

<p align="center">
  <a href="README.md">简体中文</a> · <a href="README.en.md">English</a> · <strong>日本語</strong>
</p>

**個別作品向けのハードコードなし**で動作する、I Wanna 系ゲーム向けの汎用練習・完全ステートセーブ・ルーム閲覧・ゲームダウンロードツールです（Windows 10 / 11 64bit 対応、簡体字中国語 / English / 日本語のリアルタイム切替）。

> **ダウンロード**：**[Releases](https://github.com/applerzy/iwanna-toolkit/releases/latest)** から単一実行ファイル `i wanna toolkit.exe`（約 30 MB・インストール不要）を入手できます。

---

## 主な機能

- **汎用一時停止＆完全ステートセーブ（GM8 / GM8.2 / GMS 1.4 & 2.0）**
  - `P` で画面・弾幕・タイマー・BGM を一括停止 / 再開。
  - `F7` / `F8` / `Shift+F8` でフェーズ・弾幕・速度・タイマー・BGM 再生位置まで完全保存＆復元（元乱数の維持 / 乱数再抽選に対応、スクリーンショット付き 50 スロット管理、再起動後の直接ロード対応）。
- **練習アシスト一式**
  - 無敵 / 残機シールド、被弾カウント、無限ジャンプ、押しっぱなし連射、マウスワープ、隠し針・偽壁透視、速度変更、タイムライン ±5 秒スキップ、ルーム移動、スプリットタイマーをプレイ中リアルタイム切替。
  - キー設定：追加キー割り当て、1px 微移動（`A`/`D`）、ワンキー JC / BH、一時停止キー変更。
- **ルーム閲覧＆指定ルーム直行**
  - マップ・オブジェクト・スクリプト・タイムラインを一覧表示し、任意のルームへ直接開始したりリソースを書き出せます。
- **内蔵「ゲームライブラリ」**
  - **Fangame Archive** と **Delicious Fruit** を切り替え閲覧、詳細フィルタ、ユーザーレビュー表示、マルチスレッド Range 分割高速ダウンロード、安全解凍、ワンクリック読込に対応。
- **安全な隔離設計**
  - パッチ済みコピーはローカルの `output/` と隔離セーブ領域で動作し、元ファイルや実セーブを変更しません。GitHub リリース自動更新チェックも内蔵しています。

---

## ご利用前のスタンス

- **個人練習・研究目的に限る**：無敵・アシスト・速度変更・ステートセーブを使った映像で、正規クリア・ノーデス・初クリア記録を偽装しないでください（練習モード時は右下に透かしを表示します）。
- **制作者の尊重**：パッカーや解析防止保護の回避は推奨しません。閲覧したマップ・コード・素材の無断転載や悪意あるネタバレはお控えください。
- **バックアップ推奨**：通常は元データや実セーブを保護しますが、大切なセーブデータは事前のバックアップをおすすめします。

---

## 主なショートカットキー

| キー | 機能 |
| --- | --- |
| `P` | 全体一時停止 / 再開 |
| `F7` | 完全状態とスクリーンショットを保存 |
| `F8` / `Shift + F8` | スロット読込（元乱数維持 / 乱数再抽選） |
| `F1` / `Shift + F1` | 無敵切替（残機入力で回数制シールド） |
| `F10` / `Shift + F10` | 被弾リセット＆シールド回復 / 被弾表示切替 |
| `Insert` / `End` | 無限ジャンプ / 連射切替 |
| `Shift + F3` / `F3` | マウスワープ / 隠し針・偽壁透視 |
| `F5` / `F6` | 減速 / 加速（`Shift` 押しで 1 倍速） |
| `[` / `]` | タイムライン前後 5 秒スキップ |
| `PgUp` / `PgDn` / `Home` | 前のルーム / 次のルーム / 開始ルームへ戻る |
| `F9` / `F12` | ステータス HUD / タイマー表示切替 |

詳細は [UserGuide_JA.txt](UserGuide_JA.txt)（[简体中文](使用说明.txt) / [English](UserGuide_EN.txt)）をご覧ください。

---

## ソースからのビルド手順

### 必要な環境
- Python 3.12+（Windows 64bit）
- Rust（`stable-x86_64-pc-windows-msvc`）＋ Visual Studio C++ Build Tools ＋ CMake（内蔵 OpenGMK ランナーをビルドする場合）

### ビルドと起動
```powershell
# 1. Python 依存関係のインストールと任意 C 拡張のビルド
pip install -r requirements.txt
python setup.py build_ext --inplace

# 2. 改変版 OpenGMK ランナーのビルド（GM8 完全ステートセーブ用）
cd third_party\opengmk
cargo build --release -p gm8emulator
Copy-Item target\release\gm8emulator.exe ..\..\iwtoolkit\gm8\runner\gm8emulator.exe -Force
cd ..\..

# 3. 起動・単体テスト
python -m iwtoolkit.qt_app.main

$env:QT_QPA_PLATFORM = "offscreen"
python -B -m unittest discover -s tests -q

# 4. 軽量単一 EXE のビルド（pyinstaller が必要）
pyinstaller --noconfirm --clean "packaging\i wanna toolkit.spec"
```

---

## ライセンスと謝辞

本プロジェクトは **GNU General Public License v2.0 (GPL-2.0)** のもとで公開されています。詳細は [LICENSE](LICENSE) および [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) をご確認ください。

- **OpenGMK / gm8emulator** プロジェクトに深く感謝いたします（改変済みソース一式は `third_party/opengmk/` に収録しています）。
- 不具合報告やご要望は [GitHub Issues](https://github.com/applerzy/iwanna-toolkit/issues) までお気軽にどうぞ。
