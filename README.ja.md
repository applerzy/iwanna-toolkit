# i wanna toolkit

<p align="center">
  <a href="README.md">简体中文</a> · <a href="README.en.md">English</a> · <strong>日本語</strong>
</p>

<p align="center">
  <a href="https://github.com/applerzy/iwanna-toolkit/releases/latest">ダウンロード</a> ·
  <a href="COMPATIBILITY.md">互換性テスト</a> ·
  <a href="UserGuide_JA.txt">使い方ガイド</a> ·
  <a href="https://github.com/applerzy/iwanna-toolkit/issues">不具合報告</a>
</p>

I Wanna 系ゲーム向けの汎用練習ツールです（Windows 10/11 64bit 対応）。作品ごとの個別設定は不要で、UI は簡体字中国語 / English / 日本語をいつでも切り替えられます。

**[Releases](https://github.com/applerzy/iwanna-toolkit/releases/latest)** から `i wanna toolkit.exe`（約 30 MB・インストール不要）またはガイド同梱の `.zip` をダウンロードして使えます。

<p align="center">
  <img src="docs/media/ui_main.png" alt="i wanna toolkit メイン画面" width="620" />
</p>

## 動作デモ

> 練習機能の紹介として *I Wanna Be The LoveTrap* を使用しています。

| 一時停止（`P`）・保存（`F7`）・元乱数読込（`F8`）・乱数再抽選（`Shift+F8`） | ゲーム終了後の再起動・スロット #1 直接ロード |
| :---: | :---: |
| ![一時停止と完全ステートセーブ](docs/media/demo_pause_savestate.gif) | ![再起動後の直接ロード](docs/media/demo_cold_boot.gif) |

## できること

- **一時停止と完全ステートセーブ**：`P` で画面・弾幕・タイマー・BGM をまとめて一時停止。`F7` で保存、`F8` で元乱数のまま読込、`Shift+F8` で後続乱数を再抽選。スクリーンショット付きで最大 50 スロット保存でき、ゲームを閉じても再起動後にそのまま読み込めます。
- **練習アシスト**：無敵、残機シールド、被弾カウント、無限ジャンプ、押しっぱなし連射、マウスワープ、隠し針・偽壁透視、速度変更、タイムライン ±5 秒スキップ、ルーム移動、スプリットタイマー。追加キー設定、1px 微移動（`A`/`D`）、ワンキー JC / BH にも対応しています。
- **ルーム閲覧と直接移動**：マップ・オブジェクト・スクリプト・タイムラインを確認し、好きなルームから直接開始したり画像・音声を書き出せます。
- **内蔵ゲームライブラリ**：Fangame Archive と Delicious Fruit をツール内で閲覧・検索し、レビュー確認からマルチスレッド高速ダウンロード・自動解凍・練習開始まで行えます。
- **元データ保護と更新チェック**：パッチ済みコピーと練習セーブは別フォルダに隔離され、元のゲームや実セーブを書き換えません。GitHub Releases の更新チェックも内蔵しています。

## 対応状況

一括テスト結果と制限事項は [COMPATIBILITY.md](COMPATIBILITY.md) を参照してください。

| エンジン | ルーム閲覧 / 書出 | 練習アシスト | 完全ステートセーブ / 再起動読込 |
| --- | :---: | :---: | :---: |
| **GM8.0 / 8.1** | 対応 | 対応 | 対応（内蔵 OpenGMK） |
| **GM8.2（Renex）** | 対応 | 対応 | 大多数に対応（物理/カスタムシェーダーは純正ランナー） |
| **GMS 1.4 / 2.0（VM）** | 対応 | 対応 | 対応 |
| **GMS 2.3+（ACRV）/ YYC** | 対応 | 未対応 | 未対応 |
| **その他エンジン** | 読込時に表示 | 非対応 | 非対応 |

## 主なショートカットキー

表は初期設定です。設定の「ツールのキー」でボタンを押し、単独キーまたは Shift との組み合わせを入力します。Backspace で解除、Esc でキャンセル。保存後にもう一度「パッチ起動」してください。

| キー | 機能 |
| --- | --- |
| `P` | 一時停止 / 再開 |
| `F7` | 完全状態とスクリーンショットを保存 |
| `F8` / `Shift + F8` | スロット読込（元乱数維持 / 乱数再抽選） |
| `F1` / `Shift + F1` | 無敵切替 / シールド残機変更（3、5、10、20、無制限） |
| `F10` / `Shift + F10` | 被弾リセット＆シールド回復 / 被弾表示切替 |
| `Insert` / `End` | 無限ジャンプ（本来の二段目を優先）/ 連射（長押し・切替キーを変更可能） |
| `Shift + F3` / `F3` | マウスワープ / 隠し針・偽壁透視 |
| `F5` / `F6` | 減速 / 加速（`Shift` 押しで等倍） |
| `[` / `]` | タイムライン前後 5 秒スキップ |
| `PgUp` / `PgDn` / `Home` | 前のルーム / 次のルーム / 開始ルームへ戻る |
| `F9` / `F12` | ステータス HUD / タイマー表示切替 |

詳しい使い方は [UserGuide_JA.txt](UserGuide_JA.txt)（[简体中文](使用说明.txt) / [English](UserGuide_EN.txt)）をご覧ください。

## 利用上の注意

- 個人練習・研究目的のみでお使いください。アシストやステートセーブを使った映像を正規クリア・ノーデス記録として提出しないでください。
- 制作者を尊重し、閲覧したマップ・コード・素材の転載や悪意あるネタバレはお控えください。
- 練習用セーブは隔離されますが、大切なセーブデータは普段からバックアップしておくことをおすすめします。

## ソースからのビルド

Windows 64bit と Python 3.12+ が必要です。内蔵 GM8 ランナーも自前でビルドする場合は Rust・VS C++ Build Tools・CMake が必要です。

```powershell
# 1. 依存関係のインストールと任意 C 拡張のビルド
pip install -r requirements.txt setuptools
python setup.py build_ext --inplace

# 2. 単体テスト（ローカル素材が必要なテストは自動スキップ）
$env:QT_QPA_PLATFORM = "offscreen"
python -B -m unittest discover -s tests -v
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue

# 3. 改変版 OpenGMK ランナーのビルド
cd third_party\opengmk
$env:CMAKE_GENERATOR = "NMake Makefiles"
cargo build --release --locked -p gm8emulator
Copy-Item target\release\gm8emulator.exe ..\..\iwtoolkit\gm8\runner\gm8emulator.exe -Force
cd ..\..

# 4. 起動または EXE パッケージング（pyinstaller が必要）
python -m iwtoolkit.qt_app.main
pyinstaller --noconfirm --clean "packaging\i wanna toolkit.spec"
```

## ライセンス

**GPL-2.0** で公開しています。詳細は [LICENSE](LICENSE) と [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) をご覧ください。

- **OpenGMK / gm8emulator** プロジェクトに感謝します（改変済みソースは `third_party/opengmk/` にあります）。
- 不具合や要望は [Issue](https://github.com/applerzy/iwanna-toolkit/issues) へ（作品名・バージョン・ルーム名・エラー画面のスクショがあると助かります）。
