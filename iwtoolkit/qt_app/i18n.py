"""Simplified Chinese / English / Japanese UI localization for i wanna toolkit."""

from __future__ import annotations

import re

from ..hotkeys import DEFAULT_KEYS, key_name

APP_VERSION = "v1.2.0"

LANGUAGES: tuple[tuple[str, str], ...] = (
    ("zh", "中文"),
    ("en", "EN"),
    ("ja", "日本語"),
)

_VALID_LANGS = {code for code, _ in LANGUAGES}
_current_lang = "zh"
_key_labels = {f"hk_{name}": key_name(code) for name, code in DEFAULT_KEYS.items()}
_key_labels["hk_pause"] = "P"


def set_shortcuts(inputs, pause_key):
    _key_labels.update((f"hk_{name}", key_name(inputs.hotkey(name))) for name in DEFAULT_KEYS)
    _key_labels["hk_pause"] = key_name(pause_key)


def get_lang() -> str:
    return _current_lang


def set_lang(lang: str) -> str:
    global _current_lang
    code = str(lang or "zh").strip().lower()
    if code.startswith("en"):
        code = "en"
    elif code.startswith("ja") or code.startswith("jp"):
        code = "ja"
    elif code not in _VALID_LANGS:
        code = "zh"
    _current_lang = code
    return _current_lang


_STRINGS: dict[str, dict[str, str]] = {
    # ---- Common ----
    "common.close": {"zh": "关闭", "en": "Close", "ja": "閉じる"},
    "common.cancel": {"zh": "取消", "en": "Cancel", "ja": "キャンセル"},
    "common.ok": {"zh": "确定", "en": "OK", "ja": "OK"},
    "common.save": {"zh": "保存", "en": "Save", "ja": "保存"},
    "common.reset": {"zh": "重置", "en": "Reset", "ja": "リセット"},
    "common.restore_defaults": {"zh": "恢复默认", "en": "Defaults", "ja": "初期値に戻す"},
    "common.delete": {"zh": "删除", "en": "Delete", "ja": "削除"},
    "common.refresh": {"zh": "刷新", "en": "Refresh", "ja": "更新"},
    "common.open_dir": {"zh": "打开目录", "en": "Open Folder", "ja": "フォルダ"},
    "common.dir": {"zh": "目录", "en": "Folder", "ja": "フォルダ"},
    "common.auto": {"zh": "自动", "en": "Auto", "ja": "自動"},
    "common.none": {"zh": "无", "en": "None", "ja": "なし"},
    "common.unset": {"zh": "未设", "en": "None", "ja": "未設定"},
    "common.done": {"zh": "完成", "en": "Done", "ja": "完了"},
    "common.ready": {"zh": "就绪", "en": "Ready", "ja": "準備完了"},
    "common.failed": {"zh": "失败", "en": "Error", "ja": "エラー"},
    "common.failed_msg": {"zh": "失败: {msg}", "en": "Error: {msg}", "ja": "エラー: {msg}"},
    "common.tip": {"zh": "提示", "en": "Notice", "ja": "お知らせ"},
    "common.not_loaded": {"zh": "未载入", "en": "No game loaded", "ja": "未読込"},
    "common.not_loaded_game": {"zh": "未载入游戏", "en": "No game loaded", "ja": "ゲーム未読込"},
    "common.lang_tooltip": {
        "zh": "切换界面语言（中文 / English / 日本語）",
        "en": "Switch UI language (中文 / English / 日本語)",
        "ja": "表示言語を切替（中文 / English / 日本語）",
    },

    # ---- Trainer Window: Titlebar & Game Slot ----
    "trainer.help_tip": {"zh": "使用帮助", "en": "Help & Hotkeys", "ja": "ヘルプ・ショートカット"},
    "trainer.keys_btn": {"zh": "键位", "en": "Keys", "ja": "キー"},
    "trainer.keys_tip": {
        "zh": "调整工具快捷键、游戏按键、微移、连射、JC 和 BH",
        "en": "Customize shortcuts, game controls, nudge, rapid fire, JC and BH",
        "ja": "ショートカット・ゲーム操作・微移動・連射・JC・BHを設定",
    },
    "trainer.drop_hint": {
        "zh": "拖入游戏或打开目录",
        "en": "Drop a game or open folder",
        "ja": "ゲームをドロップ / フォルダを開く",
    },
    "trainer.override_tip": {"zh": "目标覆写", "en": "Target Overrides", "ja": "検出対象を手動指定"},
    "trainer.open_file": {"zh": "打开文件", "en": "Open File", "ja": "ファイルを開く"},
    "trainer.open_dir": {"zh": "打开目录", "en": "Open Folder", "ja": "フォルダを開く"},
    "trainer.open_dir_tip": {
        "zh": "选择游戏目录或合集目录（自动列出子文件夹内所有 Iwanna）",
        "en": "Choose a game folder or collection (scans subfolders automatically)",
        "ja": "ゲームまたはコレクションのフォルダを選択（サブフォルダも自動検索）",
    },
    "trainer.list_btn": {"zh": "列表", "en": "List", "ja": "一覧"},
    "trainer.list_tip": {
        "zh": "打开当前游戏目录的快速切换列表",
        "en": "Open quick-switch list for the current folder",
        "ja": "現在のフォルダのゲーム一覧を開く",
    },

    # ---- Trainer Window: Cheat Rows ----
    "cheat.god": {"zh": "无敌", "en": "God Mode", "ja": "無敵"},
    "cheat.hit_count": {"zh": "计次", "en": "Hits", "ja": "被弾"},
    "cheat.hit_count_tip": {
        "zh": "统计碰撞次数（0.5秒无敌帧；{hk_hits} 开关 / {hk_reset_hits} 清零）",
        "en": "Count hits (0.5s i-frames; {hk_hits} toggle / {hk_reset_hits} reset)",
        "ja": "被弾回数を記録（0.5秒無敵時間；{hk_hits} 切替 / {hk_reset_hits} リセット）",
    },
    "cheat.hp": {"zh": "命数", "en": "HP", "ja": "残機"},
    "cheat.hp_tip": {
        "zh": "自定义无敌命数（实时生效）：\n• 留空或填 0 = 完全无敌并统计受击次数（0.5秒无敌帧）\n• 填正整数 N = 受击 N 次耗尽命数才死亡",
        "en": "Custom shield HP (live):\n• Empty or 0 = Full God Mode with hit counter (0.5s i-frames)\n• Positive N = Survive N-1 hits, die on the Nth hit",
        "ja": "残機シールド設定（リアルタイム反映）：\n・空欄または 0 = 完全無敵＋被弾カウント（0.5秒無敵時間）\n・正の整数 N = N 回目の被弾で死亡",
    },
    "cheat.god_tip": {
        "zh": "实时开关无敌（游戏内按 {hk_god} 同步）",
        "en": "Toggle God Mode live (syncs with {hk_god} in-game)",
        "ja": "無敵をリアルタイム切替（ゲーム内 {hk_god} と同期）",
    },
    "cheat.tp": {"zh": "瞬移", "en": "Teleport", "ja": "ワープ"},
    "cheat.tp_tip": {
        "zh": "游戏内按 {hk_teleport} 可随时开关鼠标瞬移",
        "en": "Press {hk_teleport} in-game to toggle mouse teleport",
        "ja": "ゲーム内で {hk_teleport} でマウスワープを切替",
    },
    "cheat.tp_mid": {"zh": "中键", "en": "Mid", "ja": "中"},
    "cheat.tp_ctrl_l": {"zh": "Ctrl+左", "en": "Ctrl+L", "ja": "Ctrl+左"},
    "cheat.tp_right": {"zh": "右键", "en": "Right", "ja": "右"},
    "cheat.tp_mode_tip": {
        "zh": "选择瞬移触发按键（实时生效；游戏内按 {hk_teleport} 随时开关瞬移）",
        "en": "Choose teleport mouse trigger (live; {hk_teleport} toggles teleport in-game)",
        "ja": "ワープ操作ボタンを選択（リアルタイム反映；{hk_teleport} で切替）",
    },
    "cheat.inf_jump": {"zh": "无限跳", "en": "Inf Jump", "ja": "無限ジャンプ"},
    "cheat.rapid": {"zh": "按住连射", "en": "Auto-Fire", "ja": "長押し連射"},
    "input.rapid_hold": {"zh": "连射按住键", "en": "Hold to fire", "ja": "連射キー"},
    "input.follow_game": {"zh": "跟随游戏", "en": "Automatic", "ja": "ゲームに従う"},
    "input.rapid_toggle": {"zh": "连射开关", "en": "Toggle auto-fire", "ja": "連射切替"},
    "input.shoot": {"zh": "游戏射击键", "en": "the shoot key", "ja": "射撃キー"},
    "cheat.interval": {"zh": "间隔", "en": "Int", "ja": "間隔"},
    "cheat.frames": {"zh": "帧", "en": "f", "ja": "F"},
    "cheat.rapid_int_tip": {
        "zh": "连射间隔帧数（实时生效，越小越快：1帧≈50发/s · 2帧≈25发/s · 4帧≈12.5发/s）",
        "en": "Rapid-fire interval in frames (live; lower is faster: 1f≈50/s · 2f≈25/s · 4f≈12.5/s)",
        "ja": "連射間隔フレーム数（小さいほど高速：1F≈50発/秒 · 2F≈25発/秒 · 4F≈12.5発/秒）",
    },
    "cheat.rapid_tip": {
        "zh": "按 {toggle} 切换连射，开启后按住{hold}持续射击。",
        "en": "Press {toggle} to toggle auto-fire. Hold {hold} to shoot.",
        "ja": "{toggle} で連射を切り替え、{hold}を長押しして連射します。",
    },
    "cheat.reveal": {"zh": "透视", "en": "Reveal Hidden", "ja": "隠し透視"},
    "cheat.timer_label": {"zh": "计时 ({hk_timer})", "en": "Timer ({hk_timer})", "ja": "タイマー ({hk_timer})"},
    "cheat.timer_tip": {
        "zh": "{hk_timer} 随时开关 / {hk_reset_timer} 清零",
        "en": "{hk_timer} toggle / {hk_reset_timer} reset",
        "ja": "{hk_timer} 切替 / {hk_reset_timer} リセット",
    },
    "cheat.splits_btn": {"zh": "分段窗", "en": "Splits", "ja": "スプリット"},
    "cheat.splits_tip": {
        "zh": "打开内置 LiveSplit 风格速通分段计时窗（支持 PB 对比与置顶）",
        "en": "Open LiveSplit-style segment timer window (PB diff & always-on-top)",
        "ja": "LiveSplit風の区間タイマーウィンドウを開く（PB比較・最前面表示対応）",
    },
    "cheat.hud_tip": {
        "zh": "实时开关左上角完整 HUD（游戏内按 {hk_hud} 同步）",
        "en": "Toggle top-left HUD live (syncs with {hk_hud} in-game)",
        "ja": "左上のHUD表示を切替（ゲーム内 {hk_hud} と同期）",
    },
    "cheat.default_state_tip": {
        "zh": "默认状态（游戏内按 {key_text} 随时开关）",
        "en": "Default state (press {key_text} in-game to toggle)",
        "ja": "初期状態（ゲーム内で {key_text} で切替）",
    },

    # ---- Trainer Window: Live Strip & Actions ----
    "live.standby": {"zh": "○ 待启动", "en": "○ Standby", "ja": "○ 待機中"},
    "live.standby_hint": {
        "zh": "启动后实时同步状态",
        "en": "Live sync starts on launch",
        "ja": "起動後にリアルタイム同期",
    },
    "live.connected": {"zh": "● 实时联动", "en": "● Live Sync", "ja": "● 連携中"},
    "live.connected_hint": {
        "zh": "已连接 · 开关实时生效",
        "en": "Connected · toggles apply live",
        "ja": "接続済・スイッチ即時反映",
    },
    "live.reset_hit": {"zh": "清零", "en": "Reset", "ja": "0化"},
    "live.reset_hit_tip": {
        "zh": "实时清零游戏内受击次数并回满血 ({hk_reset_hits})",
        "en": "Reset hit counter & refill shield HP live ({hk_reset_hits})",
        "ja": "被弾数をリセットし残機を全回復 ({hk_reset_hits})",
    },
    "live.spd_down_tip": {"zh": "实时减速 ({hk_slower})", "en": "Slow down live ({hk_slower})", "ja": "減速 ({hk_slower})"},
    "live.spd_reset_tip": {
        "zh": "点击一键还原 1x 原速 ({hk_normal_speed})",
        "en": "Click to restore 1x speed ({hk_normal_speed})",
        "ja": "クリックで 1x 等速に戻す ({hk_normal_speed})",
    },
    "live.spd_up_tip": {"zh": "实时加速 ({hk_faster})", "en": "Speed up live ({hk_faster})", "ja": "加速 ({hk_faster})"},
    "live.save_btn": {"zh": "存", "en": "Sav", "ja": "保存"},
    "live.save_tip": {
        "zh": "{hk_save} 保存当前完整现场与预览图（可先按暂停键定格再存）",
        "en": "{hk_save} save full state & screenshot (can pause first)",
        "ja": "{hk_save} 現在の完全ステートとスクリーンショットを保存（一時停止中も可）",
    },
    "live.load_btn": {"zh": "读", "en": "Lod", "ja": "読込"},
    "live.load_tip": {
        "zh": "{hk_load} 读当前槽位（延续原随机）；{hk_reroll} 保留现场并重抽随机",
        "en": "{hk_load} load slot (same RNG); {hk_reroll} load & reroll RNG",
        "ja": "{hk_load} スロット読込（乱数維持）；{hk_reroll} 乱数再抽選して読込",
    },
    "live.tp_on": {"zh": "瞬移:开", "en": "TP:ON", "ja": "TP:入"},
    "live.tp_off": {"zh": "瞬移:关", "en": "TP:OFF", "ja": "TP:切"},
    "live.tp_tip": {
        "zh": "实时开关鼠标瞬移 ({hk_teleport})",
        "en": "Toggle mouse teleport live ({hk_teleport})",
        "ja": "マウスワープをリアルタイム切替 ({hk_teleport})",
    },
    "live.copy_aux": {"zh": "附带资源", "en": "Assets", "ja": "付属"},
    "live.copy_aux_tip": {
        "zh": "复制原目录 DLL/音乐等依赖文件到输出目录",
        "en": "Copy DLLs, audio, and external assets to the output folder",
        "ja": "元フォルダの DLL・音楽などの付属ファイルを出力先へ複製",
    },
    "runner.native": {"zh": "原版运行器", "en": "Native Runner", "ja": "公式ランナー"},
    "runner.full": {"zh": "完整回档", "en": "Full Savestate", "ja": "完全ステート"},
    "runner.minimal": {"zh": "纯净回档", "en": "Minimal State", "ja": "最小ステート"},
    "runner.mode_tip": {
        "zh": "完整回档：任意时刻存读档；纯净回档：仅暂停与存读档；原版运行器：游戏自带运行器。",
        "en": "Full Savestate: pause + savestates + cheats; Minimal: pause & savestates only; Native Runner: original executable.",
        "ja": "完全ステート：一時停止＋完全セーブ＋練習機能；最小：一時停止とセーブのみ；公式ランナー：元実行ファイル。",
    },
    "live.core_keys_tip": {
        "zh": "在「键位与设置」自定义快捷键，点「?」查看当前键位",
        "en": "Customize shortcuts in Settings. Click ? to see your bindings.",
        "ja": "設定でキーを変更できます。「?」で現在のキーを表示します。",
    },
    "live.core_keys_pause": {"zh": "{key} 暂停 · ", "en": "{key} Pause · ", "ja": "{key} 停止 · "},
    "live.core_keys_fmt": {
        "zh": "{pause_txt}{hk_save} 存 · {hk_load}/{hk_reroll} 读",
        "en": "{pause_txt}{hk_save} Save · {hk_load}/{hk_reroll} Load",
        "ja": "{pause_txt}{hk_save} 保存 · {hk_load}/{hk_reroll} 読込",
    },
    "live.waiting_first_sync": {
        "zh": "游戏仍在启动，尚未收到首个联动状态",
        "en": "Game is still starting; waiting for initial sync",
        "ja": "ゲーム起動中です。初回同期を待っています",
    },

    # ---- Trainer Window: Bottom Action Row ----
    "action.export": {"zh": "导出", "en": "Export", "ja": "出力"},
    "action.export_tip": {
        "zh": "仅导出补丁版，不自动启动",
        "en": "Export patched build without launching",
        "ja": "パッチ版のみ出力し、自動起動しない",
    },
    "action.launch": {"zh": "补丁启动", "en": "Launch", "ja": "パッチ起動"},
    "action.saves": {"zh": "存档读档", "en": "Saves", "ja": "セーブ管理"},
    "action.saves_tip": {
        "zh": "管理 50 个存档槽位（暂停定格 · {hk_save} 存 · {hk_load} 读 · {hk_reroll} 换随机）",
        "en": "Manage 50 visual save slots (Pause · {hk_save} Save · {hk_load} Load · {hk_reroll} Reroll)",
        "ja": "50スロットのビジュアルセーブ管理（停止・{hk_save}保存・{hk_load}読込・{hk_reroll}再抽選）",
    },
    "action.rooms": {"zh": "查看房间", "en": "Rooms", "ja": "ルーム閲覧"},
    "action.rooms_tip": {
        "zh": "查看房间地图、GML 源码、选房游玩与导出工程",
        "en": "Browse room maps & GML scripts, warp to any room, or export project",
        "ja": "ルームマップ・GMLコード閲覧、指定ルームから練習、プロジェクト出力",
    },

    # ---- Startup & Protected Notice ----
    "notice.startup_title": {
        "zh": "使用前说明与作者立场",
        "en": "Before You Start & Author Statement",
        "ja": "ご利用前のご案内と制作者の立場",
    },
    "notice.startup_body": {
        "zh": (
            "感谢每一位 I Wanna 作者和社区玩家多年来的创作与热爱。\n"
            "做这个工具的初衷很简单：减少无意义的机械重复，提高个人练习、攻关与学习交流的效率。\n\n"
            "同时，工具作者本人明确不建议、也坚决反对以下行为，请务必共同遵守：\n\n"
            "· 严禁伪造通关录像：所有回档、无敌、护盾、变速、选房等状态仅限个人练习使用，"
            "切勿拿练习或辅助录像冒充原版正式通关、无伤或首通成绩。\n"
            "· 反对强破保护、抄袭与剧透：本工具不提供也不鼓励绕过加壳或反解析保护；"
            "如果作者明确表示不希望作品被解析查看或辅助练习，请以作者意愿为准。"
            "解析查看到的设计、代码与素材仅限个人研究学习，严禁搬运抄袭、二次分发或恶意剧透。\n"
            "· 保护原版文件与真存档：本工具理论上是在软件自身目录（output 及独立隔离存档目录）中"
            "模拟生成一份 Mod 副本，并在首次启动时将原版存档复制过去使用，正常情况下不会改动原版游戏与原版存档，"
            "通常不用担心存档消失；但为了以防万一，遇到特别重要的存档仍建议提前备份一份。"
            "初见新作品也建议先用原版体验开荒乐趣。"
        ),
        "en": (
            "Thank you to every I Wanna creator and player for years of passion and creativity.\n"
            "This tool was built with a simple goal: cut down tedious repetition and make personal practice, "
            "boss routing, and technical learning smoother.\n\n"
            "At the same time, the author strongly opposes the following and asks all users to respect these rules:\n\n"
            "• Never fake clear recordings: Savestates, God Mode, shields, speed control, and room warp are strictly "
            "for personal practice. Never pass practice footage off as a legitimate clear, no-death run, or first clear.\n"
            "• Respect creator wishes & no plagiarism/spoilers: This tool neither provides nor encourages bypassing "
            "packers or anti-inspection protections. If a creator asks not to inspect or use practice tools on their game, "
            "please honor their wishes. Any viewed maps, scripts, or assets are for personal study only—never plagiarize, "
            "redistribute, or spoil others.\n"
            "• Original files & save safety: Patched copies run in an isolated output folder and isolated save directory "
            "(seeding a read-only copy of your original save on first launch) without modifying original game files. "
            "Still, please back up important saves just in case, and enjoy blind playthroughs on the original build first."
        ),
        "ja": (
            "長年にわたり素晴らしい作品を生み出してきた I Wanna 制作者・コミュニティの皆さまに感謝いたします。\n"
            "本ツールは、単調なやり直しを減らし、個人練習・攻略検証・学習の効率を高めるために作られました。\n\n"
            "あわせて、制作者として以下の行為には明確に反対します。必ずお守りください：\n\n"
            "・クリア動画の偽装厳禁：ステートセーブ、無敵、シールド、速度変更、ルーム移動などの機能は個人練習専用です。"
            "練習・補助機能を使った録画を正規クリア・ノーミス・初クリア記録として公開しないでください。\n"
            "・保護解除・盗用・ネタバレの禁止：本ツールはパッカーや解析防止保護の回避を提供・推奨しません。"
            "作者が解析閲覧や練習ツールの使用を望まない場合は、作者の意向を尊重してください。"
            "閲覧した設計・コード・素材は個人の学習研究のみに留め、盗用・再配布・悪質なネタバレを禁じます。\n"
            "・元ファイルと正規セーブの保護：本ツールは独立した output フォルダと隔離セーブディレクトリで動作し、"
            "初回起動時に元セーブを複製して使用するため、通常は元ファイルや正規セーブを変更しません。"
            "ただし念のため大切なセーブは事前にバックアップを取り、初見プレイは元版で楽しむことをおすすめします。"
        ),
    },
    "notice.agree": {"zh": "同意并继续", "en": "Agree & Continue", "ja": "同意して続行"},
    "notice.protected_title": {"zh": "温馨提示", "en": "Creator Respect Notice", "ja": "ご注意"},
    "notice.protected_body": {
        "zh": (
            "检测到这款游戏带有保护或防解析特征，作者可能不太希望作品被解析查看或借助工具练习。\n"
            "请尊重作者意愿，慎重使用本工具；如果是首次游玩，也建议先体验原版，避免影响开荒乐趣。"
        ),
        "en": (
            "This game appears to use protection or anti-inspection features; the creator may prefer that it not be "
            "inspected or practiced with external tools.\n"
            "Please respect the creator's wishes and use with care. For a first playthrough, consider playing the original build."
        ),
        "ja": (
            "この作品には保護または解析防止の特徴が検出されました。作者が解析閲覧やツール利用を望んでいない可能性があります。\n"
            "作者の意向を尊重して慎重にご利用ください。初見プレイの場合は元版での体験をおすすめします。"
        ),
    },
    "notice.protected_ok": {"zh": "我知道了，继续", "en": "Understood, Continue", "ja": "了解して続行"},

    # ---- Workers / File Pickers / Status Messages ----
    "worker.scan_progress": {
        "zh": "扫描目录 ({idx}/{total})…",
        "en": "Scanning folder ({idx}/{total})…",
        "ja": "フォルダ検索中 ({idx}/{total})…",
    },
    "worker.parsing": {"zh": "解析中: {name} …", "en": "Parsing: {name} …", "ja": "解析中: {name} …"},
    "worker.indexing": {"zh": "整理资源索引…", "en": "Indexing assets…", "ja": "リソース整理中…"},
    "worker.load_done": {"zh": "读取完成", "en": "Loaded", "ja": "読込完了"},
    "worker.prep_out": {"zh": "准备输出目录…", "en": "Preparing output folder…", "ja": "出力フォルダを準備中…"},
    "worker.missing_opengmk": {
        "zh": "缺少完整回档运行器",
        "en": "Built-in full-savestate runner is missing",
        "ja": "完全ステート用内蔵ランナーが見つかりません",
    },
    "worker.patching": {"zh": "注入修改器补丁…", "en": "Applying practice patch…", "ja": "練習パッチを適用中…"},
    "worker.missing_runner": {"zh": "缺少可启动的 runner", "en": "No launchable runner found", "ja": "起動可能なランナーがありません"},
    "worker.sync_files": {"zh": "写入文件并同步资源…", "en": "Writing files & syncing assets…", "ja": "ファイル書込・素材同期中…"},
    "worker.launching": {"zh": "正在启动游戏…", "en": "Launching game…", "ja": "ゲームを起動中…"},
    "dlg.open_game_title": {"zh": "打开游戏", "en": "Open Game", "ja": "ゲームを開く"},
    "dlg.open_game_filter": {
        "zh": "GameMaker (*.exe data.win game.win *.lnk);;所有文件 (*.*)",
        "en": "GameMaker (*.exe data.win game.win *.lnk);;All Files (*.*)",
        "ja": "GameMaker (*.exe data.win game.win *.lnk);;すべてのファイル (*.*)",
    },
    "dlg.open_dir_title": {
        "zh": "选择游戏目录或合集文件夹",
        "en": "Select Game or Collection Folder",
        "ja": "ゲーム・コレクションフォルダを選択",
    },
    "status.scanning_dir": {"zh": "扫描目录: {name} …", "en": "Scanning: {name} …", "ja": "検索中: {name} …"},
    "status.no_games_in_dir": {
        "zh": "该目录下未找到 Iwanna 游戏",
        "en": "No I Wanna games found in folder",
        "ja": "このフォルダ内にゲームが見つかりませんでした",
    },
    "dlg.no_games_title": {"zh": "未找到游戏", "en": "No Games Found", "ja": "ゲーム未検出"},
    "dlg.no_games_body": {
        "zh": "在目录中没有扫描到可识别的游戏文件：\n{root}",
        "en": "No supported game files were found in:\n{root}",
        "ja": "対応するゲームファイルが見つかりませんでした：\n{root}",
    },
    "status.scanned_count": {
        "zh": "已扫描 {count} 个游戏",
        "en": "Found {count} games",
        "ja": "{count} 本のゲームを検出",
    },
    "status.scan_failed": {"zh": "扫描失败: {msg}", "en": "Scan failed: {msg}", "ja": "検索失敗: {msg}"},
    "dlg.scan_failed_title": {"zh": "扫描失败", "en": "Scan Failed", "ja": "検索失敗"},
    "status.keys_saved": {
        "zh": "键位设置已保存；当前游戏需关闭并重新启动才会生效",
        "en": "Keybinds saved; restart the running game to apply",
        "ja": "キー設定を保存しました（起動中のゲームは再起動で反映）",
    },
    "dlg.keys_save_failed_title": {"zh": "键位保存失败", "en": "Failed to Save Keys", "ja": "キー設定保存失敗"},
    "dlg.keys_save_failed_body": {
        "zh": "无法写入工具设置。请检查设置目录的写入权限。",
        "en": "Could not write toolkit settings. Please check folder permissions.",
        "ja": "設定ファイルを書き込めませんでした。フォルダ権限をご確認ください。",
    },
    "status.loading_file": {"zh": "读取中: {name} …", "en": "Loading: {name} …", "ja": "読込中: {name} …"},
    "dlg.view_only_title": {"zh": "仅支持查看与导出", "en": "View & Export Only", "ja": "閲覧・出力のみ対応"},
    "dlg.view_only_default": {
        "zh": "该游戏不支持补丁启动",
        "en": "Patched launch is not supported for this game",
        "ja": "この作品はパッチ起動に対応していません",
    },
    "dlg.load_failed_title": {"zh": "读取失败", "en": "Load Failed", "ja": "読込失敗"},
    "status.native_ext_badge": {"zh": " · 原生扩展(原版)", "en": " · Native Ext", "ja": " · ネイティブ拡張"},
    "status.native_ext_note": {
        "zh": "\n检测到原生核心扩展（{dlls}），已自动切换原版运行器",
        "en": "\nNative extension(s) detected ({dlls}); switched to native runner automatically",
        "ja": "\nネイティブ拡張（{dlls}）を検出したため公式ランナーへ自動切替しました",
    },
    "status.meta_summary": {
        "zh": "{rooms}房 {objects}物 · {p} / {k}{native_note}",
        "en": "{rooms} rooms · {objects} objs · {p} / {k}{native_note}",
        "ja": "{rooms}ルーム {objects}オブジェクト · {p} / {k}{native_note}",
    },
    "status.full_running": {"zh": "完整回档游戏正在运行", "en": "Full-savestate game running", "ja": "完全ステート版を実行中"},
    "status.generating_patch": {"zh": "正在生成补丁…", "en": "Building patch…", "ja": "パッチ生成中…"},
    "status.launched": {"zh": "已启动: {name}", "en": "Launched: {name}", "ja": "起動しました: {name}"},
    "status.exported": {"zh": "已生成: {name}", "en": "Exported: {name}", "ja": "出力しました: {name}"},
    "status.slot_waiting_stage": {"zh": "槽位 #{slot} · 等待原生阶段就绪", "en": "Slot #{slot} · Waiting for stage ready", "ja": "スロット #{slot} · ステージ準備待ち"},
    "status.slot_loaded": {"zh": "槽位 #{slot} · 已读回记录状态", "en": "Slot #{slot} · State restored", "ja": "スロット #{slot} · 状態を復元しました"},
    "status.slot_partial": {"zh": "槽位 #{slot} · 场景阶段未完全恢复", "en": "Slot #{slot} · Stage partially restored", "ja": "スロット #{slot} · 一部状態が未復元"},
    "status.slot_empty": {"zh": "槽位 #{slot} · 无可读存档", "en": "Slot #{slot} · Empty slot", "ja": "スロット #{slot} · セーブなし"},
    "status.slot_mismatch": {"zh": "槽位 #{slot} · 存档来自另一个游戏版本", "en": "Slot #{slot} · Save from another game version", "ja": "スロット #{slot} · 別バージョンのセーブです"},
    "status.slot_pos": {"zh": "槽位 #{slot} · 角色位置已恢复", "en": "Slot #{slot} · Player position restored", "ja": "スロット #{slot} · 自機位置を復元"},
    "status.slot_boss": {"zh": "槽位 #{slot} · 已读回记录的血量和弹幕", "en": "Slot #{slot} · Boss HP & bullets restored", "ja": "スロット #{slot} · HPと弾幕を復元"},
    "status.slot_phase": {"zh": "槽位 #{slot} · 已恢复换阶段后的计时和场上弹幕", "en": "Slot #{slot} · Phase timer & bullets restored", "ja": "スロット #{slot} · フェーズ時間と弾幕を復元"},
    "status.slot_endurance": {"zh": "槽位 #{slot} · 已恢复耐久阶段、计时和场上机关", "en": "Slot #{slot} · Endurance phase & hazards restored", "ja": "スロット #{slot} · 耐久フェーズとギミックを復元"},
    "status.slot_save_fail": {"zh": "槽位 #{slot} · 保存失败，详见存档目录 runner.log", "en": "Slot #{slot} · Save failed (see runner.log)", "ja": "スロット #{slot} · 保存失敗（runner.log 参照）"},
    "status.slot_gms_loaded": {"zh": "槽位 #{slot} · 已读回 GMS 场景快照", "en": "Slot #{slot} · GMS snapshot restored", "ja": "スロット #{slot} · GMS スナップショット復元完了"},
    "status.live_room_tip": {
        "zh": "当前房间: {room_name} (#{room_id}) · 目标帧率: {room_spd} fps",
        "en": "Room: {room_name} (#{room_id}) · Speed: {room_spd} fps",
        "ja": "現在ルーム: {room_name} (#{room_id}) · 速度: {room_spd} fps",
    },
    "status.live_tl_tip": {"zh": " · 时间轴帧: {tl_prog}", "en": " · Timeline: {tl_prog}", "ja": " · タイムライン: {tl_prog}"},
    "dlg.startup_exit_title": {"zh": "游戏启动阶段退出", "en": "Game Exited on Startup", "ja": "起動時に終了しました"},
    "dlg.startup_exit_msg": {
        "zh": "游戏进程在启动阶段退出（退出码 {status}）。",
        "en": "The game exited during startup (exit code {status}).",
        "ja": "起動処理中にゲームが終了しました（終了コード {status}）。",
    },
    "dlg.startup_abort_status": {"zh": "游戏启动中止", "en": "Game launch aborted", "ja": "起動を中止しました"},
    "dlg.retry_minimal": {"zh": "改用纯净模式重试", "en": "Retry Minimal Mode", "ja": "最小モードで再試行"},
    "dlg.retry_native": {"zh": "改用原版运行器重试", "en": "Retry Native Runner", "ja": "公式ランナーで再試行"},
    "dlg.retry_hint_compat": {
        "zh": "可直接切换兼容方式重试，或运行未修改的原版游戏。",
        "en": "You can retry with a compatibility mode, or launch the unmodified original game.",
        "ja": "互換モードへ切り替えて再試行するか、未改変の元版を起動できます。",
    },
    "dlg.retry_hint_orig": {
        "zh": "可尝试直接运行未修改的原版游戏。",
        "en": "You can try launching the unmodified original game.",
        "ja": "未改変の元版ゲームを直接起動して確認できます。",
    },
    "dlg.launch_original": {"zh": "启动原版游戏", "en": "Launch Original", "ja": "元版を起動"},
    "dlg.cannot_launch_orig": {"zh": "无法启动原版", "en": "Cannot Launch Original", "ja": "元版を起動できません"},
    "status.runtime_exit": {"zh": "游戏运行中退出", "en": "Game exited while running", "ja": "実行中にゲームが終了しました"},
    "status.game_connected": {"zh": "游戏已连接", "en": "Game connected", "ja": "ゲームに接続しました"},
    "status.no_window_hint": {
        "zh": "如果游戏窗口一直没有出现，可结束进程后尝试纯净模式或原版。",
        "en": "If no game window appears, close the process and try Minimal Mode or Native Runner.",
        "ja": "ウィンドウが表示されない場合はプロセスを終了し、最小モードまたは公式ランナーをお試しください。",
    },
    "status.quick_slot_set": {
        "zh": "{hk_save}/{hk_load} 快捷槽位已设为 #{slot}",
        "en": "{hk_save}/{hk_load} quick slot set to #{slot}",
        "ja": "{hk_save}/{hk_load} クイックスロットを #{slot} に設定しました",
    },
    "status.cmd_save_sent": {"zh": "已发送槽位 #{slot} 存档指令", "en": "Sent save command for slot #{slot}", "ja": "スロット #{slot} の保存コマンドを送信"},
    "status.cmd_load_sent": {
        "zh": "已发送槽位 #{slot} 读档指令 · {hk_save}/{hk_load} 绑定此槽位",
        "en": "Sent load command for slot #{slot} · bound to {hk_save}/{hk_load}",
        "ja": "スロット #{slot} の読込コマンドを送信（{hk_save}/{hk_load} に割当）",
    },
    "status.cmd_write_fail": {"zh": "实时指令写入失败", "en": "Failed to write live command", "ja": "リアルタイム指令の書込に失敗"},
    "dlg.unsupported_launch": {"zh": "不支持启动", "en": "Launch not supported", "ja": "起動未対応"},
    "status.keys_restart_suffix": {
        "zh": "（新改键位/微移/JC/BH 需关闭重开生效）",
        "en": " (re-launch game to apply new keybinds/nudge/JC/BH)",
        "ja": "（キー・微移動・JC/BH の変更は再起動後に反映）",
    },
    "status.cmd_room_sent": {
        "zh": "已发送 Room #{room_idx} 切换指令{suffix}",
        "en": "Sent warp command to Room #{room_idx}{suffix}",
        "ja": "Room #{room_idx} への移動コマンドを送信{suffix}",
    },

    # ---- Folder Library Dialog ----
    "folder.title": {"zh": "目录游戏列表", "en": "Folder Game List", "ja": "フォルダ内ゲーム一覧"},
    "folder.switch_btn": {"zh": "换目录", "en": "Change", "ja": "変更"},
    "folder.search_ph": {"zh": "搜索游戏名或子文件夹…", "en": "Search game name or subfolder…", "ja": "ゲーム名・フォルダ名で検索…"},
    "folder.count": {"zh": "共 {n} 个", "en": "{n} games", "ja": "全 {n} 件"},
    "folder.hint": {
        "zh": "单击选中 · 双击直接补丁启动",
        "en": "Click to select · Double-click to launch patched",
        "ja": "クリックで選択・ダブルクリックで直接パッチ起動",
    },
    "folder.load_btn": {"zh": "载入到工具", "en": "Load", "ja": "読み込む"},
    "folder.launch_btn": {"zh": "直接补丁启动", "en": "Launch Patched", "ja": "パッチ起動"},

    # ---- Override Dialog ----
    "override.title": {"zh": "目标覆写", "en": "Target Overrides", "ja": "検出対象の手動指定"},
    "override.player": {"zh": "玩家", "en": "Player", "ja": "自機"},
    "override.death": {"zh": "死亡", "en": "Death", "ja": "死亡"},
    "override.save": {"zh": "存档", "en": "Save", "ja": "セーブ"},

    # ---- Input Settings Dialog ----
    "input.tools": {"zh": "工具快捷键", "en": "Tool shortcuts", "ja": "ツールのキー"},
    "input.game": {"zh": "游戏按键与操作", "en": "Game controls", "ja": "ゲーム操作"},
    "input.keys_help": {"zh": "点击键位后按新键，可搭配 Shift。暂停使用单键。Backspace 清除，Esc 取消。", "en": "Click a binding, then press a key with or without Shift. Pause uses a single key. Backspace clears, Esc cancels.", "ja": "ボタンを押してキーを入力。Shift との組み合わせも可。一時停止は単独キー。Backspace で解除、Esc でキャンセル。"},
    "input.apply": {"zh": "保存后重新「补丁启动」生效。F2、F4 留给游戏。", "en": "Launch Patched again to apply. F2 and F4 stay with the game.", "ja": "保存後に再度「パッチ起動」で反映。F2・F4 はゲーム用です。"},
    "input.wait": {"zh": "请按键…", "en": "Press key…", "ja": "キー入力…"},
    "input.unsupported": {"zh": "这个组合不可用。请用字母、数字、功能键、方向键或导航键。", "en": "Use a letter, digit, function key, arrow or navigation key.", "ja": "英数字、ファンクションキー、矢印キー、移動キーを使用してください。"},
    "input.duplicate": {"zh": "{key} 同时分给了「{first}」和「{second}」，请改动其中一项。", "en": "{first} and {second} both use {key}. Change one binding.", "ja": "「{first}」と「{second}」が {key} で競合しています。一方を変更してください。"},
    "input.section_state": {"zh": "暂停与存读档", "en": "Pause & saves", "ja": "一時停止とセーブ"},
    "input.section_practice": {"zh": "练习辅助", "en": "Practice", "ja": "練習"},
    "input.section_movement": {"zh": "变速与选房", "en": "Speed & navigation", "ja": "速度と移動"},
    "input.section_hud": {"zh": "状态与计时", "en": "HUD & timer", "ja": "表示と計測"},
    "input.legacy": {"zh": "游戏内槽位菜单仅在使用旧版存档面板时生效。", "en": "The in-game slots menu applies only to legacy saves.", "ja": "ゲーム内スロット一覧は従来のセーブ方式でのみ有効です。"},
    "input.default_key": {"zh": "默认键为 {key}", "en": "Default key is {key}", "ja": "初期キーは {key}"},
    "input.alias": {"zh": "游戏按键映射", "en": "Game key alias", "ja": "追加キー"},
    "input.jc": {"zh": "一键 JC", "en": "Jump cancel", "ja": "ワンキー JC"},
    "input.bh": {"zh": "一键 BH", "en": "Bunny hop", "ja": "ワンキー BH"},
    "input.save": {"zh": "保存现场", "en": "Save state", "ja": "ステート保存"},
    "input.load": {"zh": "读档", "en": "Load state", "ja": "ステート読込"},
    "input.reroll": {"zh": "读档并重抽随机", "en": "Load & reroll RNG", "ja": "読込・乱数再抽選"},
    "input.slot_menu": {"zh": "游戏内槽位菜单", "en": "In-game slots", "ja": "スロット一覧"},
    "input.god": {"zh": "无敌开关", "en": "God mode", "ja": "無敵切替"},
    "input.shield": {"zh": "切换护盾命数", "en": "Cycle shield HP", "ja": "シールド残機変更"},
    "input.jump": {"zh": "无限跳", "en": "Infinite jump", "ja": "無限ジャンプ"},
    "input.teleport": {"zh": "鼠标瞬移开关", "en": "Mouse teleport", "ja": "マウスワープ"},
    "input.reveal": {"zh": "透视隐藏机关", "en": "Reveal hazards", "ja": "隠しトラップ表示"},
    "input.hits": {"zh": "受击计数开关", "en": "Hit counter", "ja": "被弾カウント"},
    "input.reset_hits": {"zh": "受击清零与回血", "en": "Reset hits & HP", "ja": "被弾リセット・回復"},
    "input.hud": {"zh": "状态条", "en": "HUD", "ja": "HUD 表示"},
    "input.timer": {"zh": "计时开关", "en": "Toggle timer", "ja": "タイマー切替"},
    "input.reset_timer": {"zh": "计时清零", "en": "Reset timer", "ja": "タイマーリセット"},
    "input.slower": {"zh": "减速", "en": "Slow down", "ja": "減速"},
    "input.faster": {"zh": "加速", "en": "Speed up", "ja": "加速"},
    "input.normal_speed": {"zh": "恢复原速", "en": "Restore 1×", "ja": "等速に戻す"},
    "input.normal_speed_alt": {"zh": "恢复原速（备用）", "en": "Restore 1× (alt)", "ja": "等速に戻す（予備）"},
    "input.previous_room": {"zh": "上一房间", "en": "Previous room", "ja": "前のルーム"},
    "input.next_room": {"zh": "下一房间", "en": "Next room", "ja": "次のルーム"},
    "input.home": {"zh": "回到选房起点", "en": "Selected start", "ja": "選択地点に戻る"},
    "input.rewind": {"zh": "时间轴后退 5 秒", "en": "Timeline −5 s", "ja": "時間軸 −5 秒"},
    "input.forward": {"zh": "时间轴快进 5 秒", "en": "Timeline +5 s", "ja": "時間軸 +5 秒"},
    "saves.quick_label": {"zh": "{hk_save}/{hk_load}", "en": "{hk_save}/{hk_load}", "ja": "{hk_save}/{hk_load}"},
    "input.title": {"zh": "游戏键位与练习输入", "en": "Keybinds & Practice Input", "ja": "キー設定と練習入力"},
    "input.hint": {
        "zh": "新增键和游戏原键都可操作。保存后，用「补丁启动」重新生成补丁即可生效。",
        "en": "Both added keys and original keys work together. Save and re-launch patched to apply.",
        "ja": "追加キーと元のキーの両方が有効になります。保存後、再度「パッチ起動」で反映されます。",
    },
    "input.game_key": {"zh": "游戏原键", "en": "Original Key", "ja": "元のキー"},
    "input.new_key": {"zh": "新增键", "en": "Added Key", "ja": "追加キー"},
    "input.enable_nudge": {"zh": "启用像素微移", "en": "Enable 1px Nudge", "ja": "1px 微移動を有効化"},
    "input.nudge_left": {"zh": "向左 1 像素", "en": "Left 1px", "ja": "左へ 1px"},
    "input.nudge_right": {"zh": "向右 1 像素", "en": "Right 1px", "ja": "右へ 1px"},
    "input.enable_jc": {"zh": "启用一键 JC 跳", "en": "Enable 1-Key JC (Jump Cancel)", "ja": "ワンキー JC を有効化"},
    "input.enable_bh": {"zh": "启用一键 BH（落地连跳）", "en": "Enable 1-Key BH (Bunny Hop)", "ja": "ワンキー BH（着地連跳）を有効化"},
    "input.jc_hint": {
        "zh": "JC 同帧起跳并截断高度；按住 BH 落地同帧自动起跳，松开截断。沿用游戏原生跳跃脚本。",
        "en": "JC jumps and releases on the same frame; holding BH auto-jumps on landing. Uses the game's native jump scripts.",
        "ja": "JC は同フレームでジャンプ＆離しを実行；BH 長押しで着地同フレーム自動ジャンプ。ゲーム本来のジャンプ処理を使用します。",
    },
    "input.pause": {"zh": "暂停", "en": "Pause", "ja": "一時停止"},
    "input.conflict_title": {"zh": "键位有冲突", "en": "Key Conflict", "ja": "キー競合"},

    # ---- Help Dialog ----
    "help.title": {
        "zh": f"使用说明 · {APP_VERSION}",
        "en": f"Quick Guide · {APP_VERSION}",
        "ja": f"クイックガイド · {APP_VERSION}",
    },
    "help.step1_title": {"zh": "载入游戏", "en": "Load Game", "ja": "ゲーム読込"},
    "help.step1_sub": {
        "zh": "拖入 .exe 或 data.win\n或从顶部按钮选择",
        "en": "Drop .exe / data.win\nor pick from toolbar",
        "ja": ".exe / data.win をドロップ\nまたは上部ボタンから選択",
    },
    "help.step2_title": {"zh": "补丁启动", "en": "Launch Patched", "ja": "パッチ起動"},
    "help.step2_sub": {
        "zh": "GM8 默认完整回档\n主界面开关实时生效",
        "en": "Full savestates on GM8\nLive toggles sync in-game",
        "ja": "GM8 は標準で完全ステート\n各スイッチは即時反映",
    },
    "help.step3_title": {"zh": "暂停与存读", "en": "Pause & Savestate", "ja": "停止とステート"},
    "help.step3_sub": {
        "zh": "{pause} 暂停 · {hk_save} 存档\n{hk_load} / {hk_reroll} 读档",
        "en": "{pause} Pause · {hk_save} Save\n{hk_load} / {hk_reroll} Load",
        "ja": "{pause} 停止 · {hk_save} 保存\n{hk_load} / {hk_reroll} 読込",
    },
    "help.sec_core": {"zh": "暂停与完整回档", "en": "Global Pause & Full Savestates", "ja": "一時停止と完全ステートセーブ"},
    "help.sec_core_sub": {"zh": "GM8 与 GMS 1.4 / 2 通用", "en": "Works on GM8 & GMS 1.4 / 2", "ja": "GM8・GMS 1.4 / 2 共通"},
    "help.core_pause": {"zh": "暂停 / 继续", "en": "Pause / Resume", "ja": "一時停止 / 再開"},
    "help.core_pause_desc": {
        "zh": "定格画面、逻辑与音乐，暂停中可按 {hk_save} 存档",
        "en": "Freezes visuals, logic & music; press {hk_save} while paused to save",
        "ja": "画面・処理・BGMを完全停止。停止中に {hk_save} で保存可能",
    },
    "help.core_save": {"zh": "存档", "en": "Save State", "ja": "ステート保存"},
    "help.core_save_desc": {
        "zh": "保存当前阶段、弹幕、计时、BGM 进度与截图",
        "en": "Saves phase, bullets, timers, BGM cursor & screenshot",
        "ja": "フェーズ・弾幕・時間・BGM再生位置・スクショを保存",
    },
    "help.core_load": {"zh": "读档（延续随机）", "en": "Load (Same RNG)", "ja": "読込（乱数維持）"},
    "help.core_load_desc": {
        "zh": "回到存档状态并自动继续运行",
        "en": "Restores the saved frame and resumes with the same RNG",
        "ja": "保存時点へ戻し、同じ乱数列のまま続行",
    },
    "help.core_reroll": {"zh": "读档（重抽随机）", "en": "Load (Reroll RNG)", "ja": "読込（乱数再抽選）"},
    "help.core_reroll_desc": {
        "zh": "保留存档现场与弹幕，后续新攻击重新随机",
        "en": "Keeps the saved state & bullets, rerolls future RNG",
        "ja": "保存時点の弾幕を維持しつつ、以降の攻撃乱数を再抽選",
    },
    "help.sec_keys": {"zh": "快捷键", "en": "Hotkeys", "ja": "ショートカットキー"},
    "help.grp_practice": {"zh": "练习功能", "en": "Practice", "ja": "練習機能"},
    "help.grp_flow": {"zh": "变速、切房与界面", "en": "Speed, Rooms & HUD", "ja": "速度・ルーム移動・HUD"},
    "help.k_native": {"zh": "保留给原游戏（重启 / 全屏）", "en": "Kept for game (Restart / Fullscreen)", "ja": "ゲーム本来の機能（再起動 / 全画面）"},
    "help.sec_notes": {"zh": "补充说明", "en": "Notes", "ja": "補足"},
    "help.note_slot_k": {"zh": "快捷槽位", "en": "Quick Slot", "ja": "クイックスロット"},
    "help.note_slot_v": {
        "zh": "在「存档读档」点击任意卡片可将其标红，之后 {hk_save} / {hk_load} 默认作用于该槽位（默认 #01）。",
        "en": "Click any slot card in Saves to highlight it as your active {hk_save}/{hk_load} quick slot (default #01).",
        "ja": "「セーブ管理」で任意のカードをクリックすると赤枠になり、{hk_save}/{hk_load} の対象になります（初期 #01）。",
    },
    "help.note_safe_k": {"zh": "原件保护", "en": "File Safety", "ja": "元ファイル保護"},
    "help.note_safe_v": {
        "zh": "所有补丁与存档均输出到独立目录，不修改原游戏与原存档。",
        "en": "Patched builds and saves are stored in isolated folders; original game & saves stay untouched.",
        "ja": "パッチ版とセーブは独立フォルダに保存され、元ゲームと正規セーブは変更されません。",
    },
    "help.note_keys_k": {"zh": "键位设置", "en": "Keybinds", "ja": "キー設定"},
    "help.note_keys_v": {
        "zh": "在「键位与设置」中调整工具快捷键和游戏操作。保存后重新「补丁启动」生效。",
        "en": "Change shortcuts and game controls in Keys. Launch Patched again to apply.",
        "ja": "「キー設定」で各機能のキーを変更し、再度「パッチ起動」で反映します。",
    },
    "help.note_audio_k": {"zh": "外置音频", "en": "External Audio", "ja": "外部オーディオ"},
    "help.note_audio_v": {
        "zh": "内置支持常见 FMOD、GM8.2 音频扩展与 SuperSound（含 .mod 音轨），暂停与存读档自动同步。",
        "en": "Built-in support for FMOD, GM8.2 sound & SuperSound (incl. .mod tracks), synced with pause & savestates.",
        "ja": "FMOD・GM8.2音声拡張・SuperSound（.mod 曲対応）を内蔵処理し、一時停止やステートと同期します。",
    },
    "help.note_rooms_k": {"zh": "查看房间与兼容", "en": "Room Viewer", "ja": "ルーム閲覧・互換"},
    "help.note_rooms_v": {
        "zh": "点「查看房间」浏览地图、代码、选房游玩或导出工程；YYC 仅支持查看与导出。",
        "en": "Click Rooms to inspect maps & code, warp directly into any room, or export projects; YYC is view/export only.",
        "ja": "「ルーム閲覧」からマップ・コード確認、指定ルーム練習、プロジェクト出力が可能（YYCは閲覧・出力のみ）。",
    },
    "help.footer": {
        "zh": "提示：右下角跳舞苹果水印用于区分练习录像；非标准引擎可在右上角齿轮手动指定对象。",
        "en": "Tip: The dancing apple watermark marks practice footage. Use the gear icon to override targets on custom engines.",
        "ja": "ヒント：右下のリンゴ透かしは練習録画の識別用です。独自エンジンは右上の歯車から対象を手動指定できます。",
    },

    # ---- Saves Window ----
    "saves.win_title": {"zh": "i wanna toolkit · 存档读档", "en": "i wanna toolkit · Saves", "ja": "i wanna toolkit · セーブ管理"},
    "saves.header": {"zh": "存档栏目", "en": "Save Slots", "ja": "セーブスロット"},
    "saves.header_game": {"zh": "存档快照 · {name}", "en": "Savestates · {name}", "ja": "ステート · {name}"},
    "saves.quick_tip": {
        "zh": "当前 {hk_save}/{hk_load} 快捷槽位（点击任意卡片可切换；点此跳转到当前快捷槽位页）",
        "en": "Active {hk_save}/{hk_load} quick slot (click any card to switch; click here to jump to its page)",
        "ja": "現在の {hk_save}/{hk_load} 対象スロット（カードクリックで切替・ここを押すと対象ページへ移動）",
    },
    "saves.only_used": {"zh": "仅看已存", "en": "Used Only", "ja": "保存済のみ"},
    "saves.boss_btn": {"zh": "Boss阶段", "en": "Boss Phases", "ja": "ボス段階"},
    "saves.boss_tip": {
        "zh": "按 Boss 时间轴关键帧直接跳阶段练习",
        "en": "Jump directly to Boss timeline keyframes for phase practice",
        "ja": "ボスタイムラインのキーフレームから指定フェーズを直接練習",
    },
    "saves.footer_default": {
        "zh": "{hk_pause} 暂停 · {hk_save} 存现场 · {hk_load} 读档 · {hk_reroll} 换随机（每 2 秒自动同步）",
        "en": "{hk_pause} Pause · {hk_save} Save · {hk_load} Load · {hk_reroll} Reroll (auto-syncs every 2s)",
        "ja": "{hk_pause} 一時停止 · {hk_save} 保存 · {hk_load} 読込 · {hk_reroll} 再抽選（2秒ごと自動同期）",
    },
    "saves.footer_tip": {
        "zh": "点击任意卡片可设为 {hk_save}/{hk_load} 快捷槽位（红框）",
        "en": "Click any card to set {hk_save}/{hk_load} quick slot (red border)",
        "ja": "カードをクリックして {hk_save}/{hk_load} 対象に設定（赤枠）",
    },
    "saves.footer_full": {
        "zh": "{tip} · {hk_pause} 暂停 · {hk_save} 存 · {hk_load}/{hk_reroll} 读 · {path}",
        "en": "{tip} · {hk_pause} Pause · {hk_save} Save · {hk_load}/{hk_reroll} Load · {path}",
        "ja": "{tip} · {hk_pause} 停止 · {hk_save} 保存 · {hk_load}/{hk_reroll} 読込 · {path}",
    },
    "saves.footer_live": {
        "zh": "{tip} · 已连接 PID {pid} · {path}",
        "en": "{tip} · Connected PID {pid} · {path}",
        "ja": "{tip} · 接続中 PID {pid} · {path}",
    },
    "saves.footer_idle": {
        "zh": "{tip} · 点击缩略图可放大 · {path}",
        "en": "{tip} · Click thumbnail to zoom · {path}",
        "ja": "{tip} · サムネイルをクリックで拡大 · {path}",
    },
    "saves.empty_list": {
        "zh": "当前还没有已保存的存档。\n进游戏后按 {hk_save} 即可保存进度并自动截屏，卡片会立刻出现在这里。",
        "en": "No savestates yet.\nPress {hk_save} in-game to save state & capture a screenshot; slots appear here automatically.",
        "ja": "保存済みステートはまだありません。\nゲーム内で {hk_save} を押すと現在の状態とスクショが保存され、ここに表示されます。",
    },
    "saves.card_tip": {"zh": "点击此槽位设为 {hk_save}/{hk_load} 快捷槽位", "en": "Click to set as {hk_save}/{hk_load} quick slot", "ja": "クリックで {hk_save}/{hk_load} クイックスロットに設定"},
    "saves.thumb_zoom_tip": {"zh": "点击放大查看完整画面快照", "en": "Click to zoom snapshot", "ja": "クリックで拡大表示"},
    "saves.thumb_no_shot": {"zh": "暂无截图\n运行中按 {hk_save} 抓拍", "en": "No screenshot\nPress {hk_save} in-game", "ja": "画像なし\nゲーム内 {hk_save} で撮影"},
    "saves.thumb_empty": {"zh": "空槽位 #{slot:02d}\n点击设为快捷槽", "en": "Empty #{slot:02d}\nClick to bind", "ja": "空き #{slot:02d}\nクリックで割当"},
    "saves.quick_tag_tip": {
        "zh": "当前 {hk_save} 存档 / {hk_load} 读档的默认目标槽位",
        "en": "Default target slot for {hk_save} Save / {hk_load} Load",
        "ja": "現在の {hk_save} 保存 / {hk_load} 読込の対象スロット",
    },
    "saves.rename_tip": {"zh": "点击修改存档名称", "en": "Click to rename slot", "ja": "クリックでスロット名を変更"},
    "saves.empty_title": {"zh": "空槽位", "en": "Empty Slot", "ja": "空きスロット"},
    "saves.slot_default_name": {"zh": "槽位 #{slot:02d}", "en": "Slot #{slot:02d}", "ja": "スロット #{slot:02d}"},
    "saves.unknown_room": {"zh": "未知房间", "en": "Unknown Room", "ja": "不明なルーム"},
    "saves.rev_grav": {"zh": " · 反重力", "en": " · Flip Grav", "ja": " · 反転重力"},
    "saves.btn_save": {"zh": "存档", "en": "Save", "ja": "保存"},
    "saves.btn_load": {"zh": "读档", "en": "Load", "ja": "読込"},
    "saves.btn_save_tip_overwrite": {
        "zh": "覆盖此槽位（会先确认）",
        "en": "Overwrite this slot (asks first)",
        "ja": "このスロットへ上書き保存（確認あり）",
    },
    "saves.btn_save_tip_new": {
        "zh": "保存当前画面与进度到此槽位",
        "en": "Save current state & frame to this slot",
        "ja": "現在の状態と画面をこのスロットに保存",
    },
    "saves.btn_save_tip_idle": {"zh": "请先启动游戏", "en": "Launch the game first", "ja": "先にゲームを起動してください"},
    "saves.btn_load_tip_live": {"zh": "实时读档", "en": "Load state live", "ja": "リアルタイム読込"},
    "saves.btn_load_tip_cold": {"zh": "直接启动到此存档", "en": "Launch directly into this save", "ja": "このセーブから直接起動"},
    "saves.empty_sub_quick": {
        "zh": "当前 {hk_save}/{hk_load} 快捷槽位。游戏内按 {hk_save} 存档，按 {hk_load} 读档。",
        "en": "Active {hk_save}/{hk_load} quick slot. Press {hk_save} to save and {hk_load} to load in-game.",
        "ja": "現在の {hk_save}/{hk_load} クイックスロット。ゲーム内で {hk_save} 保存・{hk_load} 読込。",
    },
    "saves.empty_sub_idle": {
        "zh": "点击此卡片设为 {hk_save}/{hk_load} 快捷槽位，或点下方「存档」。",
        "en": "Click to set as {hk_save}/{hk_load} quick slot, or click Save below.",
        "ja": "クリックで {hk_save}/{hk_load} 対象に設定、または下の「保存」を押します。",
    },
    "saves.preview_title": {"zh": "快照预览 · #{slot:02d} {title}", "en": "Snapshot Preview · #{slot:02d} {title}", "ja": "プレビュー · #{slot:02d} {title}"},
    "saves.overwrite_title": {"zh": "覆盖存档", "en": "Overwrite Save", "ja": "上書き確認"},
    "saves.overwrite_body": {
        "zh": "槽位 #{slot:02d} 已有存档{label}，是否覆盖？",
        "en": "Slot #{slot:02d} already has a save{label}. Overwrite it?",
        "ja": "スロット #{slot:02d} には既にセーブ{label}があります。上書きしますか？",
    },
    "saves.overwrite_btn": {"zh": "覆盖", "en": "Overwrite", "ja": "上書き"},
    "saves.rename_title": {"zh": "重命名存档", "en": "Rename Slot", "ja": "スロット名変更"},
    "saves.rename_prompt": {"zh": "槽位 #{slot:02d} 新名称：", "en": "New name for Slot #{slot:02d}:", "ja": "スロット #{slot:02d} の新しい名前："},
    "saves.rename_fail": {"zh": "改名失败", "en": "Rename Failed", "ja": "名前変更失敗"},
    "saves.delete_title": {"zh": "删除存档", "en": "Delete Save", "ja": "削除確認"},
    "saves.delete_body": {
        "zh": "确定删除槽位 #{slot:02d} 的存档{label}吗？",
        "en": "Delete the save in Slot #{slot:02d}{label}?",
        "ja": "スロット #{slot:02d} のセーブ{label}を削除しますか？",
    },
    "saves.delete_fail": {"zh": "删除失败", "en": "Delete Failed", "ja": "削除失敗"},
    "boss.title": {"zh": "Boss 分阶段快跳练习", "en": "Boss Phase Jump", "ja": "ボスフェーズ指定練習"},
    "boss.tip_live": {
        "zh": "选择 Boss 时间轴与阶段关键帧，双击即可实时切入该阶段（无需重启），再按 {hk_save} 存成固定练点。",
        "en": "Pick a Boss timeline and keyframe; double-click to jump live without restarting, then press {hk_save} to save.",
        "ja": "ボスタイムラインとキーフレームを選び、ダブルクリックで即移動（再起動不要）。{hk_save} で固定練習点に保存できます。",
    },
    "boss.tip_cold": {
        "zh": "选择 Boss 时间轴与阶段关键帧，双击即可直接启动到该阶段。",
        "en": "Pick a Boss timeline and keyframe; double-click to launch directly into that phase.",
        "ja": "ボスタイムラインとキーフレームを選び、ダブルクリックでそのフェーズから直接起動します。",
    },
    "boss.frames_count": {"zh": "{name}  ({n}帧)", "en": "{name}  ({n} frames)", "ja": "{name}  ({n}F)"},
    "boss.linked_room": {"zh": "关联房间: {name}", "en": "Linked Room: {name}", "ja": "関連ルーム: {name}"},
    "boss.unlinked_room": {"zh": "未识别关联房间", "en": "Unknown room", "ja": "関連ルーム未検出"},
    "boss.go_live": {"zh": "实时跳到此阶段", "en": "Jump Live", "ja": "この段階へ移動"},
    "boss.go_cold": {"zh": "从此阶段启动", "en": "Launch Phase", "ja": "この段階から起動"},

    # ---- Inspector (Room Viewer) Window ----
    "insp.win_title": {"zh": "i wanna toolkit · 查看房间", "en": "i wanna toolkit · View Rooms", "ja": "i wanna toolkit · ルーム閲覧"},
    "insp.gmk_only": {"zh": "GMK 格式仅适用于 GM8.0 游戏", "en": "GMK export is only available for GM8.0 games", "ja": "GMK 形式は GM8.0 作品のみ対応しています"},
    "insp.play_here": {"zh": "从此处游玩 ({rx}, {ry})", "en": "Play from here ({rx}, {ry})", "ja": "ここから練習 ({rx}, {ry})"},
    "insp.fit": {"zh": "适应", "en": "Fit", "ja": "全体表示"},
    "insp.grid32": {"zh": "32px网格", "en": "32px Grid", "ja": "32pxグリッド"},
    "insp.show_hidden": {"zh": "显形隐藏", "en": "Hidden", "ja": "隠し表示"},
    "insp.mark_killers": {"zh": "标红致命", "en": "Killers", "ja": "即死強調"},
    "insp.show_names": {"zh": "对象名", "en": "Names", "ja": "オブジェクト名"},
    "insp.play_room": {"zh": "从此房游玩", "en": "Play Room", "ja": "ここから練習"},
    "insp.play_room_tip": {
        "zh": "也可在房间画布任意位置右键选择「从此处游玩」",
        "en": "Tip: Right-click anywhere on the room map to Play from here",
        "ja": "マップ上の任意位置を右クリックして「ここから練習」も可能です",
    },
    "insp.export_btn": {"zh": "导出 GM 工程", "en": "Export", "ja": "出力"},
    "insp.search_ph": {"zh": "搜索代码…", "en": "Search GML…", "ja": "コード検索…"},
    "insp.search_btn": {"zh": "搜", "en": "Go", "ja": "検索"},
    "insp.coords_empty": {"zh": "坐标 (-, -)", "en": "Pos (-, -)", "ja": "座標 (-, -)"},
    "insp.coords_only": {"zh": "坐标 ({x}, {y})", "en": "Pos ({x}, {y})", "ja": "座標 ({x}, {y})"},
    "insp.coords_inst": {"zh": "坐标 ({x}, {y}) · {name}", "en": "Pos ({x}, {y}) · {name}", "ja": "座標 ({x}, {y}) · {name}"},
    "insp.select_room_hint": {
        "zh": "在左侧资源树选择任意房间开始查看",
        "en": "Select any room on the left to inspect",
        "ja": "左側のツリーからルームを選択してください",
    },
    "insp.props_header": {"zh": "属性与 GML 代码", "en": "Properties & GML", "ja": "属性と GML コード"},
    "insp.play_frame": {"zh": "从此帧开练", "en": "Play Frame", "ja": "このフレームから練習"},
    "insp.copy_code": {"zh": "复制代码", "en": "Copy Code", "ja": "コード複製"},
    "insp.exp_auto_gm81": {"zh": "自动推荐 (.gm81)", "en": "Recommended (.gm81)", "ja": "推奨 (.gm81)"},
    "insp.exp_gm81": {"zh": "GM8.1 工程 (.gm81)", "en": "GM8.1 Project (.gm81)", "ja": "GM8.1 プロジェクト (.gm81)"},
    "insp.exp_gmk": {"zh": "GM8.0 工程 (.gmk)", "en": "GM8.0 Project (.gmk)", "ja": "GM8.0 プロジェクト (.gmk)"},
    "insp.exp_folder_gm8": {"zh": "纯源码与贴图目录", "en": "Code & Sprites Folder", "ja": "コード・画像フォルダ"},
    "insp.exp_folder_rooms": {"zh": "房间与资源导出目录", "en": "Rooms & Assets Folder", "ja": "ルーム・素材出力フォルダ"},
    "insp.exp_gmx": {"zh": "GMS1.4 工程 (.project.gmx)", "en": "GMS 1.4 Project (.project.gmx)", "ja": "GMS 1.4 プロジェクト (.project.gmx)"},
    "insp.no_rooms": {"zh": "该作品没有可渲染的房间", "en": "No renderable rooms in this game", "ja": "表示可能なルームがありません"},
    "insp.err_room": {"zh": "读取房间失败：{exc}", "en": "Failed to load room: {exc}", "ja": "ルーム読込失敗：{exc}"},
    "insp.room_info": {
        "zh": "{name} (#{idx}) · {w}×{h} · {fps} FPS · {insts} 实例 · {tiles} 图块",
        "en": "{name} (#{idx}) · {w}×{h} · {fps} FPS · {insts} insts · {tiles} tiles",
        "ja": "{name} (#{idx}) · {w}×{h} · {fps} FPS · {insts} インスタンス · {tiles} タイル",
    },
    "insp.room_title": {"zh": "房间：{name}", "en": "Room: {name}", "ja": "ルーム：{name}"},
    "insp.room_sub": {
        "zh": "#{idx} · {w} × {h} · 背景色 {bg}",
        "en": "#{idx} · {w} × {h} · BG {bg}",
        "ja": "#{idx} · {w} × {h} · 背景色 {bg}",
    },
    "insp.no_room_cc": {"zh": "// (无房间创建代码)", "en": "// (No room creation code)", "ja": "// (ルーム作成コードなし)"},
    "insp.err_obj": {"zh": "读取对象失败：{exc}", "en": "Failed to load object: {exc}", "ja": "オブジェクト読込失敗：{exc}"},
    "insp.normal_obj": {"zh": "普通对象", "en": "Object", "ja": "通常オブジェクト"},
    "insp.visible": {"zh": "可见", "en": "Visible", "ja": "表示"},
    "insp.hidden": {"zh": "隐藏", "en": "Hidden", "ja": "非表示"},
    "insp.inst_title": {"zh": "实例：{name} (#{id})", "en": "Instance: {name} (#{id})", "ja": "インスタンス：{name} (#{id})"},
    "insp.inst_sub": {
        "zh": "坐标 ({x}, {y}) · 缩放 {sx}×{sy} · 旋转 {rot}° · {vis} · 标签: {tags}",
        "en": "Pos ({x}, {y}) · Scale {sx}×{sy} · Rot {rot}° · {vis} · Tags: {tags}",
        "ja": "座標 ({x}, {y}) · 拡大 {sx}×{sy} · 回転 {rot}° · {vis} · タグ: {tags}",
    },
    "insp.obj_title": {"zh": "对象：{name} (#{idx})", "en": "Object: {name} (#{idx})", "ja": "オブジェクト：{name} (#{idx})"},
    "insp.obj_sub": {
        "zh": "父类: {parent} · 深度: {depth} · {vis} · 标签: {tags}",
        "en": "Parent: {parent} · Depth: {depth} · {vis} · Tags: {tags}",
        "ja": "親: {parent} · 深度: {depth} · {vis} · タグ: {tags}",
    },
    "insp.empty_event": {"zh": "// (空事件)", "en": "// (Empty event)", "ja": "// (空イベント)"},
    "insp.note_tab": {"zh": "说明", "en": "Info", "ja": "説明"},
    "insp.no_code_events": {"zh": "// 该对象没有任何代码事件", "en": "// This object has no code events", "ja": "// このオブジェクトにコードイベントはありません"},
    "insp.err_script": {"zh": "读取脚本失败：{exc}", "en": "Failed to load script: {exc}", "ja": "スクリプト読込失敗：{exc}"},
    "insp.script_title": {"zh": "脚本：{name}", "en": "Script: {name}", "ja": "スクリプト：{name}"},
    "insp.empty_script": {"zh": "// (空脚本)", "en": "// (Empty script)", "ja": "// (空スクリプト)"},
    "insp.tl_title": {"zh": "时间轴：{name}", "en": "Timeline: {name}", "ja": "タイムライン：{name}"},
    "insp.tl_sub": {
        "zh": "Timeline #{idx} · {n} 关键帧 (按 50fps 估算时间)",
        "en": "Timeline #{idx} · {n} moments (estimated at 50fps)",
        "ja": "Timeline #{idx} · {n} キーフレーム (50fps換算)",
    },
    "insp.empty_moment": {"zh": "// (空关键帧)", "en": "// (Empty moment)", "ja": "// (空キーフレーム)"},
    "insp.empty_tl": {"zh": "空时间轴", "en": "Empty", "ja": "空タイムライン"},
    "insp.no_moments": {"zh": "// 无关键帧", "en": "// No moments", "ja": "// キーフレームなし"},
    "insp.copied": {"zh": "已复制当前 GML 代码到剪贴板！", "en": "Copied GML code to clipboard!", "ja": "GML コードをクリップボードにコピーしました"},
    "insp.search_results": {"zh": "搜索结果", "en": "Results", "ja": "検索結果"},
    "insp.search_title": {"zh": "搜索结果: '{q}' ({n})", "en": "Search: '{q}' ({n})", "ja": "検索結果: '{q}' ({n})"},
    "insp.search_status": {"zh": "搜索 '{q}' 共命中 {n} 处代码", "en": "Found {n} matches for '{q}'", "ja": "'{q}' は {n} 件ヒットしました"},
    "insp.exporting": {
        "zh": "正在后台导出 GameMaker 工程与贴图资源…",
        "en": "Exporting GameMaker project & assets in background…",
        "ja": "プロジェクトと素材をバックグラウンド出力中…",
    },
    "insp.export_ok": {
        "zh": "导出成功：{path} ({rooms}房 / {objects}对象 / {scripts}脚本 / {sprites}精灵)",
        "en": "Exported: {path} ({rooms} rooms / {objects} objs / {scripts} scripts / {sprites} sprites)",
        "ja": "出力完了：{path} ({rooms}ルーム / {objects}オブジェクト / {scripts}スクリプト / {sprites}スプライト)",
    },
    "insp.export_fail": {"zh": "导出失败：{msg}", "en": "Export failed: {msg}", "ja": "出力失敗：{msg}"},
    "insp.export_fail_title": {"zh": "导出失败", "en": "Export Failed", "ja": "出力失敗"},

    # ---- Splits Window ----
    "splits.win_title": {"zh": "速通分段计时 · LiveSplit", "en": "Speedrun Splits · LiveSplit", "ja": "区間タイマー · LiveSplit"},
    "splits.col_seg": {"zh": "分段 (房间)", "en": "Segment (Room)", "ja": "区間 (ルーム)"},
    "splits.col_delta": {"zh": "差值", "en": "Delta", "ja": "差分"},
    "splits.col_time": {"zh": "用时", "en": "Time", "ja": "タイム"},
    "splits.cur_seg": {"zh": "当前分段: {name}", "en": "Current: {name}", "ja": "現在区間: {name}"},
    "splits.start": {"zh": "开始 ({hk_timer})", "en": "Start ({hk_timer})", "ja": "開始 ({hk_timer})"},
    "splits.pause": {"zh": "暂停 ({hk_timer})", "en": "Pause ({hk_timer})", "ja": "一時停止 ({hk_timer})"},
    "splits.split": {"zh": "分段", "en": "Split", "ja": "ラップ"},
    "splits.split_tip": {"zh": "手动记下当前分段", "en": "Record split manually", "ja": "手動で現在区間を記録"},
    "splits.reset_tip": {"zh": "清零计时与分段 ({hk_reset_timer})", "en": "Reset timer & splits ({hk_reset_timer})", "ja": "タイマーと区間をリセット ({hk_reset_timer})"},
    "splits.save_pb": {"zh": "存PB", "en": "Save PB", "ja": "PB保存"},
    "splits.save_pb_tip": {
        "zh": "将本轮各分段与总时间保存为个人最佳纪录 (PB)",
        "en": "Save current segments & total time as Personal Best (PB)",
        "ja": "今回の各区間と合計タイムを自己ベスト(PB)として保存",
    },
    "splits.pin": {"zh": "置顶", "en": "Pin", "ja": "最前面"},

    # ---- Top Navigation Tabs & Update Button ----
    "tab.trainer": {"zh": "练习工具", "en": "Trainer", "ja": "練習ツール"},
    "tab.library": {"zh": "游戏下载库", "en": "Game Library", "ja": "ゲームDL"},
    "tab.settings": {"zh": "键位与设置", "en": "Settings", "ja": "設定"},
    "settings.lang": {"zh": "界面语言", "en": "Language", "ja": "表示言語"},
    "settings.keys_title": {"zh": "改键、单像素微移与一键 JC / BH", "en": "Keybinds, 1px Nudge & 1-Key JC/BH", "ja": "キー設定・1px微移動・ワンキーJC/BH"},
    "settings.keys_sub": {"zh": "调整工具快捷键、游戏按键与练习操作", "en": "Shortcuts, game controls and practice inputs", "ja": "ショートカット・ゲーム操作・練習キーの変更"},
    "settings.rapid_title": {"zh": "长按连射间隔", "en": "Rapid Fire Interval", "ja": "連射間隔"},
    "settings.override_title": {"zh": "高级识别覆盖", "en": "Detection Overrides", "ja": "自動検出の上書き"},
    "settings.override_sub": {"zh": "手动指定玩家对象、死亡脚本或存档脚本", "en": "Manually pick player object, death or save script", "ja": "プレイヤー・死亡・セーブスクリプトを手動指定"},
    "settings.export_title": {"zh": "导出补丁副本", "en": "Export Patched Copy", "ja": "パッチ済みを書き出し"},
    "settings.update_title": {"zh": "版本与更新", "en": "Version & Updates", "ja": "バージョンと更新"},
    "settings.open_btn": {"zh": "配置…", "en": "Configure…", "ja": "設定…"},
    "tab.df": {"zh": "Delicious Fruit", "en": "Delicious Fruit", "ja": "Delicious Fruit"},
    "tab.archive": {"zh": "Fangame Archive", "en": "Fangame Archive", "ja": "Fangame Archive"},
    "lib.source_label": {"zh": "数据源:", "en": "Source:", "ja": "ソース:"},
    "trainer.update_btn": {"zh": "更新", "en": "Update", "ja": "更新"},
    "trainer.update_tip": {
        "zh": "检查 GitHub 新版本与更新设置",
        "en": "Check GitHub for updates & update settings",
        "ja": "GitHub で最新バージョンを確認・更新設定",
    },

    # ---- Online Library Browser (Delicious Fruit / Fangame Archive) ----
    "lib.search_ph_df": {
        "zh": "搜索 Delicious Fruit 游戏名…",
        "en": "Search Delicious Fruit titles…",
        "ja": "Delicious Fruit の作品を検索…",
    },
    "lib.search_ph_archive": {
        "zh": "搜索 Fangame Archive（21,000+ 作品）…",
        "en": "Search Fangame Archive (21,000+ games)…",
        "ja": "Fangame Archive を検索（21,000+ 作品）…",
    },
    "lib.search_btn": {"zh": "搜索", "en": "Search", "ja": "検索"},
    "lib.sort_rating": {"zh": "高评分优先", "en": "Top Rated", "ja": "評価順"},
    "lib.sort_diff": {"zh": "高难度优先", "en": "Hardest", "ja": "難易度順"},
    "lib.sort_date": {"zh": "最新发布", "en": "Newest", "ja": "新着順"},
    "lib.sort_name": {"zh": "按名称排序", "en": "Name A-Z", "ja": "名前順"},
    "lib.tag_all": {"zh": "全部标签", "en": "All Tags", "ja": "全タグ"},
    "lib.direct_only": {"zh": "仅直链", "en": "Direct Only", "ja": "直リンクのみ"},
    "lib.direct_only_tip": {
        "zh": "只显示可直接一键下载并解压的作品",
        "en": "Show only games with direct one-click download links",
        "ja": "ワンクリック直接ダウンロード対応の作品のみ表示",
    },
    "lib.random_btn": {"zh": "随机", "en": "Random", "ja": "ランダム"},
    "lib.random_tip": {
        "zh": "随机抽取一批作品发现新坑",
        "en": "Pick a random batch of games",
        "ja": "ランダムに作品をピックアップ",
    },
    "lib.dl_dir_label": {"zh": "下载目录:", "en": "Save to:", "ja": "保存先:"},
    "lib.change_dir": {"zh": "更改", "en": "Change", "ja": "変更"},
    "lib.open_dl_dir": {"zh": "打开目录", "en": "Open", "ja": "開く"},
    "lib.choose_dl_dir": {"zh": "选择游戏下载目录", "en": "Choose Game Download Folder", "ja": "ゲーム保存先フォルダを選択"},
    "lib.badge_direct": {"zh": "直链下载", "en": "DIRECT", "ja": "直DL"},
    "lib.badge_web": {"zh": "外链页面", "en": "WEB LINK", "ja": "外部リンク"},
    "lib.badge_nolink": {"zh": "无链接", "en": "NO LINK", "ja": "リンクなし"},
    "lib.prev_page": {"zh": "< 上一页", "en": "< Prev", "ja": "< 前へ"},
    "lib.next_page": {"zh": "下一页 >", "en": "Next >", "ja": "次へ >"},
    "lib.page_info_total": {
        "zh": "第 {page} 页 · 共 {total} 款",
        "en": "Page {page} · {total} games",
        "ja": "{page} ページ・全 {total} 作品",
    },
    "lib.page_info_simple": {
        "zh": "第 {page} 页 · 本页 {count} 款",
        "en": "Page {page} · {count} shown",
        "ja": "{page} ページ・{count} 件表示",
    },
    "lib.loading": {"zh": "正在从在线游戏库加载…", "en": "Loading from online catalog…", "ja": "オンラインカタログを読込中…"},
    "lib.empty": {"zh": "没有找到匹配的游戏", "en": "No matching games found", "ja": "該当する作品が見つかりません"},
    "lib.load_err": {"zh": "加载失败：{msg}", "en": "Load failed: {msg}", "ja": "読込失敗：{msg}"},
    "lib.select_hint": {
        "zh": "点击左侧任意游戏查看详情、评分难度与下载方式",
        "en": "Select a game on the left to view ratings, tags, and download options",
        "ja": "左側の作品をクリックして詳細・評価・ダウンロード方法を表示",
    },
    "lib.stat_rating": {"zh": "评分", "en": "RATING", "ja": "評価"},
    "lib.stat_diff": {"zh": "难度", "en": "DIFF", "ja": "難易度"},
    "lib.stat_reviews": {"zh": "评价数", "en": "REVIEWS", "ja": "レビュー"},
    "lib.stat_size": {"zh": "大小", "en": "SIZE", "ja": "容量"},
    "lib.creator_unknown": {"zh": "未知作者", "en": "Unknown creator", "ja": "作者不明"},
    "lib.download_btn": {"zh": "下载并解压", "en": "Download && Extract", "ja": "ダウンロード＆展開"},
    "lib.open_dl_link": {"zh": "打开下载页", "en": "Open Download Page", "ja": "ダウンロードページを開く"},
    "lib.open_web_page": {"zh": "打开原网页", "en": "Open Page", "ja": "公式サイト"},
    "lib.copy_link": {"zh": "复制链接", "en": "Copy URL", "ja": "URLコピー"},
    "lib.copied": {"zh": "链接已复制到剪贴板", "en": "Link copied to clipboard", "ja": "リンクをコピーしました"},
    "lib.find_mirror": {"zh": "查找 Archive 直链镜像", "en": "Find Archive Direct Mirror", "ja": "Archive 直リンクを探す"},
    "lib.mirror_searching": {"zh": "正在 Fangame Archive 查找直链…", "en": "Searching Fangame Archive mirror…", "ja": "Fangame Archive の直リンクを検索中…"},
    "lib.mirror_found": {
        "zh": "已匹配 Archive 直链镜像（{size}），可直接一键下载",
        "en": "Archive direct mirror found ({size}) — ready for one-click download",
        "ja": "Archive 直リンクを発見（{size}）— ワンクリックDL可能",
    },
    "lib.mirror_not_found": {
        "zh": "Archive 暂未收录该作直链，可点上方按钮打开原下载页",
        "en": "No Archive direct mirror found; open the external download page above",
        "ja": "Archive に直リンクが見つかりません。外部ページをご利用ください",
    },
    "lib.downloading": {
        "zh": "下载中 {done} / {total} ({pct}%) · {speed} · 剩余 {eta}",
        "en": "Downloading {done} / {total} ({pct}%) · {speed} · ETA {eta}",
        "ja": "DL中 {done} / {total} ({pct}%) · {speed} · 残り {eta}",
    },
    "lib.downloading_unknown": {
        "zh": "下载中 {done} · {speed}",
        "en": "Downloading {done} · {speed}",
        "ja": "DL中 {done} · {speed}",
    },
    "lib.dl_dock_idle": {
        "zh": "支持直链高速多线程下载 · 解压后一键载入练习",
        "en": "Multi-connection direct download · auto-extract & 1-click load",
        "ja": "高速マルチスレッド直DL対応・展開後ワンクリック読込",
    },
    "lib.extracting": {"zh": "正在安全解压游戏文件…", "en": "Extracting game archive safely…", "ja": "ゲームを安全に展開中…"},
    "lib.dl_done_ready": {
        "zh": "下载完成：{name}",
        "en": "Ready: {name}",
        "ja": "完了：{name}",
    },
    "lib.dl_done_folder": {
        "zh": "已保存到目录（未自动识别入口，请打开目录查看）",
        "en": "Saved to folder (open folder to pick executable)",
        "ja": "フォルダに保存しました（フォルダを開いて確認してください）",
    },
    "lib.dl_cancelled": {"zh": "已取消下载", "en": "Download cancelled", "ja": "ダウンロードを中止しました"},
    "lib.dl_failed": {"zh": "下载失败：{msg}", "en": "Download failed: {msg}", "ja": "ダウンロード失敗：{msg}"},
    "lib.load_now_btn": {"zh": "立即载入练习", "en": "Load into Trainer", "ja": "すぐ練習ツールへ読込"},
    "lib.open_extracted": {"zh": "打开游戏目录", "en": "Open Game Folder", "ja": "フォルダを開く"},
    "lib.no_screenshot": {"zh": "暂无预览截图", "en": "No preview screenshot", "ja": "プレビュー画像なし"},
    "lib.loading_detail": {"zh": "正在加载详情与标签…", "en": "Loading details & tags…", "ja": "詳細とタグを読込中…"},
    "lib.filter_btn": {"zh": "筛选", "en": "Filters", "ja": "絞込"},
    "lib.filter_btn_n": {"zh": "筛选 ({n})", "en": "Filters ({n})", "ja": "絞込 ({n})"},
    "lib.filter_author": {"zh": "作者:", "en": "Author:", "ja": "作者:"},
    "lib.filter_author_ph": {"zh": "作者名…", "en": "Creator name…", "ja": "作者名…"},
    "lib.filter_rating": {"zh": "评分:", "en": "Rating:", "ja": "評価:"},
    "lib.filter_diff": {"zh": "难度:", "en": "Diff:", "ja": "難易度:"},
    "lib.filter_year": {"zh": "年份:", "en": "Year:", "ja": "公開年:"},
    "lib.filter_engine": {"zh": "引擎:", "en": "Engine:", "ja": "エンジン:"},
    "lib.filter_engine_all": {"zh": "全部引擎", "en": "All Engines", "ja": "全エンジン"},
    "lib.filter_exclude": {"zh": "排除:", "en": "Exclude:", "ja": "除外:"},
    "lib.filter_exclude_none": {"zh": "不排除", "en": "None", "ja": "なし"},
    "lib.filter_has_dl": {"zh": "仅有下载链接", "en": "Has Download", "ja": "DLリンクあり"},
    "lib.filter_apply": {"zh": "应用筛选", "en": "Apply", "ja": "適用"},
    "lib.sort_dir_desc": {"zh": "当前降序（点击切换升序）", "en": "Descending (click for Ascending)", "ja": "降順（クリックで昇順）"},
    "lib.sort_dir_asc": {"zh": "当前升序（点击切换降序）", "en": "Ascending (click for Descending)", "ja": "昇順（クリックで降順）"},
    "lib.tab_overview": {"zh": "概览", "en": "Overview", "ja": "概要"},
    "lib.tab_reviews": {"zh": "评论", "en": "Reviews", "ja": "レビュー"},
    "lib.tab_reviews_n": {"zh": "评论 ({n})", "en": "Reviews ({n})", "ja": "レビュー ({n})"},
    "lib.reviews_loading": {"zh": "正在加载玩家评论…", "en": "Loading community reviews…", "ja": "レビューを読込中…"},
    "lib.reviews_empty": {"zh": "暂无玩家评论", "en": "No player reviews yet", "ja": "レビューはまだありません"},
    "lib.reviews_no_comment": {"zh": "（仅评分，未写文字评论）", "en": "(Rating only, no written comment)", "ja": "（評価のみ・コメントなし）"},
    "lib.tag_click_tip": {"zh": "点击按此标签筛选", "en": "Click to filter by this tag", "ja": "クリックでこのタグで絞込"},
    "lib.local_ready": {"zh": "✓ 已在下载目录中找到本游戏，可直接载入", "en": "✓ Already downloaded locally — ready to load", "ja": "✓ ダウンロード済みです。すぐ読込できます"},
    "lib.redownload_btn": {"zh": "重新下载", "en": "Re-download", "ja": "再ダウンロード"},

    # ---- GitHub Update Dialog ----
    "upd.title": {"zh": "检查更新", "en": "Check for Updates", "ja": "アップデート確認"},
    "upd.cur_ver": {"zh": "当前版本：{ver}", "en": "Current version: {ver}", "ja": "現在のバージョン：{ver}"},
    "upd.auto_check": {
        "zh": "启动时自动检查更新",
        "en": "Automatically check for updates on startup",
        "ja": "起動時に自動で更新を確認する",
    },
    "upd.check_btn": {"zh": "检查更新", "en": "Check Now", "ja": "今すぐ確認"},
    "upd.checking": {"zh": "正在检查最新版本…", "en": "Checking for the latest version…", "ja": "最新バージョンを確認中…"},
    "upd.not_configured": {
        "zh": "在线更新通道尚未开启，敬请期待后续版本。",
        "en": "Online updates are not enabled yet. Stay tuned for upcoming releases.",
        "ja": "オンライン更新はまだ準備中です。今後のリリースをお待ちください。",
    },
    "upd.up_to_date": {
        "zh": "已是最新版本（{latest}）。",
        "en": "You are already on the latest version ({latest}).",
        "ja": "最新バージョン（{latest}）を使用中です。",
    },
    "upd.available": {
        "zh": "发现新版本：{latest}（当前 {current}）",
        "en": "New version available: {latest} (current {current})",
        "ja": "新しいバージョンが見つかりました：{latest}（現在 {current}）",
    },
    "upd.error": {"zh": "检查失败：{msg}", "en": "Update check failed: {msg}", "ja": "確認に失敗しました：{msg}"},
    "upd.open_release": {"zh": "打开 Release 页面", "en": "Open Release Page", "ja": "Release ページを開く"},
    "upd.download_btn": {"zh": "下载新版本", "en": "Download Update", "ja": "最新版をダウンロード"},
    "upd.dl_done": {
        "zh": "新版本已下载到：{path}",
        "en": "Update downloaded to: {path}",
        "ja": "最新版をダウンロードしました：{path}",
    },
    "upd.apply_confirm_title": {"zh": "准备替换并重启", "en": "Apply Update & Restart", "ja": "更新を適用して再起動"},
    "upd.apply_confirm_body": {
        "zh": "新版本已下载完成，是否立即关闭当前程序、替换为新版并重新启动？",
        "en": "The update has been downloaded. Close now, replace the executable, and restart?",
        "ja": "最新版のダウンロードが完了しました。アプリを終了して更新・再起動しますか？",
    },
}


def tr(_key: str, /, **kwargs) -> str:
    entry = _STRINGS.get(_key)
    if entry is None:
        text = _key
    else:
        text = entry.get(_current_lang) or entry.get("zh") or _key
    if "{hk_" in text:
        return text.format(**_key_labels, **kwargs)
    return text.format(**kwargs) if kwargs else text


_ACRV_RE = re.compile(r"此游戏含\s+(\w+)\s+资源，工具无法安全移动它")
_NON_GM_RE = re.compile(r"检测到\s+(.+?)。当前仅做识别提示，暂不支持补丁与(?:解析查看|拆包)。")


def tr_backend(msg: str) -> str:
    """Translate common Chinese backend diagnostic/status strings for EN/JA UI."""
    if not msg:
        return msg
    if _current_lang == "zh":
        return msg.replace("暂不支持补丁与拆包", "暂不支持补丁与解析查看").replace("仅支持拆包查看", "仅支持查看与导出")

    if "YYC 原生编译" in msg:
        if _current_lang == "en":
            return "This game uses YYC native compilation (no VM bytecode). Room viewing and export are supported; run the original build to play."
        return "この作品は YYC ネイティブコンパイルのため VM バイトコードがありません。閲覧・出力のみ対応しています。プレイは元版を実行してください。"

    m = _ACRV_RE.search(msg)
    if m:
        tag = m.group(1)
        if _current_lang == "en":
            return f"This game contains {tag} data (GMS 2.3+) which cannot be safely relocated yet. Room viewing and export are supported; run the original build to play."
        return f"この作品は {tag} リソース（GMS 2.3+）を含むため、まだ安全にパッチ出力できません。閲覧・出力のみ対応しています。プレイは元版を実行してください。"

    m = _NON_GM_RE.search(msg)
    if m:
        desc = m.group(1)
        if _current_lang == "en":
            return f"Detected {desc}. Identification only; patching and room inspection are not supported."
        return f"{desc} を検出しました。現在はエンジン判別のみ対応しており、パッチや解析閲覧には非対応です。"

    if "暂不支持此字节码版本" in msg or "BC13" in msg:
        if _current_lang == "en":
            return "This early GMS bytecode version is not supported for patching. Please run the original build."
        return "この旧 GMS バイトコード版はパッチ非対応です。元版をそのまま実行してください。"

    return msg
