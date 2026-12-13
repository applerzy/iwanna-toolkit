# i wanna toolkit

<p align="center">
  <a href="README.md">简体中文</a> · <a href="README.en.md">English</a> · <strong>日本語</strong>
</p>

<p align="center">
  <a href="https://github.com/applerzy/iwanna-toolkit/releases/latest">最新版をダウンロード</a> ·
  <a href="COMPATIBILITY.md">互換性レポート</a> ·
  <a href="UserGuide_JA.txt">使い方ガイド</a> ·
  <a href="https://github.com/applerzy/iwanna-toolkit/issues">不具合報告</a>
</p>

**個別作品向けのハードコードなし**で動作する、I Wanna 系ゲーム向けの汎用練習・MAME 風完全ステートセーブ・ルーム閲覧・ゲームダウンロードツールです（Windows 10 / 11 64bit 対応、簡体字中国語 / English / 日本語のリアルタイム切替）。

> **ポータブル配布**：**[Releases](https://github.com/applerzy/iwanna-toolkit/releases/latest)** から単一実行ファイル `i wanna toolkit.exe`（約 30 MB・インストール不要）または三言語ガイド同梱の `.zip` を入手できます。

---

## 主な機能

- **完全ステートセーブ＆再起動後の直接ロード**
  - `P` で画面・弾幕・タイマー・BGM を一括停止 / 再開。
  - `F7` で完全状態を保存、`F8` で元乱数のまま再開、`Shift+F8` で後続乱数を再抽選。
  - **スクリーンショット付き 50 スロット**を管理でき、ゲームを終了して再起動した後でも同じ弾幕フレーム・BGM 位置から直接ロード可能です。
- **練習アシスト一式**
  - プレイ中リアルタイム切替：無敵 / 残機シールド、被弾カウント、無限ジャンプ、押しっぱなし連射、マウスワープ、隠し針・偽壁透視、速度変更、タイムライン ±5 秒スキップ、ルーム移動、スプリットタイマー。
  - キー設定：追加キー割り当て、1px 微移動（`A`/`D`）、ワンキー JC / BH、一時停止キー変更。
- **ルーム閲覧＆指定ルーム直行**
  - マップ・オブジェクト・スクリプト・タイムラインを一覧表示し、任意のルームから直接練習開始したり画像・音声素材を書き出せます。
- **内蔵「ゲームライブラリ」**
  - **Fangame Archive** と **Delicious Fruit** を切り替え閲覧、詳細フィルタ、ユーザーレビュー表示、マルチスレッド Range 分割高速ダウンロード、安全解凍、ワンクリック読込に対応。
- **安全な隔離設計＆更新チェック**
  - パッチ済みコピーと練習セーブは専用フォルダに隔離され、元の実行ファイルや実セーブを変更しません。GitHub Releases の自動更新チェックも内蔵しています。

---

## 互換性概要

3 つのゲームライブラリで 1,086 作品の実機自動検証を実施しています。詳細は **[互換性レポート (COMPATIBILITY.md)](COMPATIBILITY.md)** をご覧ください。

| エンジン種別 | ルーム閲覧・書出 | 練習アシスト | 完全ステートセーブ / 再起動ロード |
| --- | :---: | :---: | :---: |
| **GM8.0 / GM8.1** | 対応 | 対応 | 対応（内蔵改変 OpenGMK） |
| **GM8.2（Renex）** | 対応 | 対応 | 大多数に対応（物理/カスタムシェーダーは自動で純正ランナーへ） |
| **GMS 1.4 / 2.0（VM）** | 対応 | 対応 | 対応（動的データ構造追跡・Win11 遅延修正含む） |
| **GMS 2.3+（ACRV）/ YYC** | 対応 | 未対応 | 未対応 |
| **GameMaker 以外のエンジン** | 自動判定表示 | 非対応 | 非対応 |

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

## ご利用前のスタンス

- **個人練習・研究目的に限る**：無敵・アシスト・速度変更・ステートセーブを使った映像で、正規クリア・ノーデス・初クリア記録を偽装しないでください（練習モード時は右下に透かしを表示します）。
- **制作者の尊重**：パッカーや解析防止保護の回避は推奨しません。閲覧したマップ・コード・素材の無断転載や悪意あるネタバレはお控えください。
- **バックアップ推奨**：通常は元データや実セーブを保護しますが、大切なセーブデータは事前のバックアップをおすすめします。

---

## ソースからのビルドとテスト

### 必要な環境
- Windows 10 / 11 64bit、Python 3.12+
- 内蔵 OpenGMK ランナーも自前ビルドする場合：Rust（`stable-x86_64-pc-windows-msvc`）、Visual Studio C++ Build Tools（x64）、CMake

### 手順

```powershell
# 1. Python 依存関係のインストールと任意 C 拡張のビルド
pip install -r requirements.txt setuptools
python setup.py build_ext --inplace

# 2. 公開単体テストの実行（ローカルゲーム素材が無いテストは自動スキップ）
$env:QT_QPA_PLATFORM = "offscreen"
python -B -m unittest discover -s tests -v
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue

# 3. 改変版 OpenGMK ランナーのビルド（GM8 完全ステートセーブ用）
cd third_party\opengmk
$env:CMAKE_GENERATOR = "NMake Makefiles"
cargo build --release --locked -p gm8emulator
Copy-Item target\release\gm8emulator.exe ..\..\iwtoolkit\gm8\runner\gm8emulator.exe -Force
cd ..\..

# 4. 起動または軽量単一 EXE のパッケージング（pyinstaller が必要）
python -m iwtoolkit.qt_app.main
pyinstaller --noconfirm --clean "packaging\i wanna toolkit.spec"
```

---

## ライセンスと謝辞

本プロジェクトは **GNU General Public License v2.0 (GPL-2.0)** のもとで公開されています。詳細は [LICENSE](LICENSE) および [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) をご確認ください。

- **OpenGMK / gm8emulator** プロジェクトに深く感謝いたします（改変済み Rust ソース一式は `third_party/opengmk/` に収録しています）。
- 不具合報告や互換性に関するフィードバックは [GitHub Issues](https://github.com/applerzy/iwanna-toolkit/issues) まで（作品名・バージョン・該当ルーム・エラー画面のスクリーンショットを添えていただけると助かります）。
