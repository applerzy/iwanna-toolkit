"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  config: null, library: null, game: null, room: null, selected: null, tab: "cheats",
  mode: "scripts", hits: [], objects: new Map(), images: new Map(),
  browseRequest: 0, loadRequest: 0, roomRequest: 0, inspectRequest: 0, readerRequest: 0, searchRequest: 0,
  offsetX: 0, offsetY: 0, zoom: 1, fit: true, pendingImages: 0
};

function element(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(text, action, className = "") {
  const node = element("button", text, className);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}

function option(value, label) {
  return new Option(label, value);
}

function feedback(id, text, error = false) {
  const node = $(id);
  node.textContent = text;
  node.classList.toggle("error", error);
}

function resultBox(id, message = "", path = "", error = false) {
  const box = $(id);
  box.hidden = !message;
  box.classList.toggle("error", error);
  box.replaceChildren(element("span", message));
  if (path) {
    box.append(button("打开输出目录", async () => {
      try {
        await api("/api/open-folder", { body: { path } });
      } catch (error) {
        feedback("work-status", error.message, true);
      }
    }));
  }
}

async function api(endpoint, { params, body } = {}) {
  const url = endpoint + (params ? "?" + new URLSearchParams(params) : "");
  const response = await fetch(url, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "请求失败（" + response.status + "）");
  return data;
}

function resource(kind, index, game = state.game) {
  return api("/api/" + kind + "/" + index, { params: { path: game.path } });
}

function getObject(index) {
  if (!state.objects.has(index)) {
    const cache = state.objects;
    cache.set(index, resource("object", index).catch((error) => {
      cache.delete(index);
      throw error;
    }));
  }
  return state.objects.get(index);
}

function setTab(tab) {
  state.tab = tab;
  for (const node of document.querySelectorAll('[role="tab"]')) {
    const active = node.dataset.tab === tab;
    node.setAttribute("aria-selected", active);
    node.tabIndex = active ? 0 : -1;
    $(node.getAttribute("aria-controls")).hidden = !active;
  }
  if (tab === "rooms") {
    resizeMap();
    if (!state.room && state.game?.rooms.length && state.roomChoice == null) {
      selectRoom(state.game.rooms[0].index);
    }
  }
}

const tabs = [...document.querySelectorAll('[role="tab"]')];
for (const item of document.querySelectorAll("[data-tab]")) {
  item.addEventListener("click", () => setTab(item.dataset.tab));
}
for (const tab of tabs) {
  tab.addEventListener("keydown", (event) => {
    const index = tabs.indexOf(tab);
    const next = { ArrowLeft: (index + tabs.length - 1) % tabs.length,
      ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setTab(tabs[next].dataset.tab);
    tabs[next].focus();
  });
}

async function browse(path) {
  const request = ++state.browseRequest;
  feedback("library-status", "正在读取目录…");
  try {
    const data = await api("/api/browse", { params: { dir: path } });
    if (request !== state.browseRequest) return;
    state.library = data;
    $("library-path").value = data.dir;
    $("library-path").title = data.dir;
    $("browse-up").disabled = !data.parent;
    renderLibrary();
  } catch (error) {
    if (request === state.browseRequest) feedback("library-status", error.message, true);
  }
}

function renderLibrary() {
  if (!state.library) return;
  const query = $("library-filter").value.trim().toLowerCase();
  const list = document.createDocumentFragment();
  let count = 0;
  for (const [items, label] of [[state.library.directories, "目录"], [state.library.games, "游戏"]]) {
    for (const item of items) {
      if (!item.name.toLowerCase().includes(query)) continue;
      const row = button("", () => {
        if (label === "目录") {
          $("library-filter").value = "";
          browse(item.path);
        } else {
          $("game-path").value = item.path;
          loadGame(item.path);
        }
      }, "item library-item");
      row.title = item.path;
      const badge = element("span", label === "目录" ? "DIR" : "IW", "file-kind" + (label === "游戏" ? " is-game" : ""));
      row.append(badge, element("span", item.name));
      if (state.game?.path === item.path) row.setAttribute("aria-current", "true");
      list.append(row);
      count++;
    }
  }
  $("library-list").replaceChildren(list);
  feedback("library-status", count ? count + " 项" : "当前目录没有匹配的条目。");
}

$("browse-form").addEventListener("submit", (event) => {
  event.preventDefault();
  $("library-filter").value = "";
  browse($("library-path").value.trim());
});
$("browse-up").addEventListener("click", () => {
  $("library-filter").value = "";
  if (state.library?.parent) browse(state.library.parent);
});
$("browse-samples").addEventListener("click", () => {
  $("library-filter").value = "";
  if (state.config) browse(state.config.samples_dir);
});
$("library-filter").addEventListener("input", renderLibrary);

function gm8(game = state.game) {
  return game?.engine === "gm80" || game?.engine === "gm81";
}

function engineLabel(game) {
  if (game.yyc) return "GMS YYC";
  if (game.engine.startsWith("gms_")) {
    const generation = game.version?.startsWith("1.") ? "1.4 " : "";
    return "GMS " + generation + "VM";
  }
  return { gm7: "Game Maker 7.0", gm80: "GM8.0", gm81: "GM8.1", mmf2: "Clickteam MMF2", unknown: "未知引擎" }[game.engine];
}

async function loadGame(path) {
  if (!path) return;
  const request = ++state.loadRequest;
  $("load-button").disabled = true;
  $("load-button").textContent = "加载中…";
  feedback("work-status", "正在识别引擎并读取游戏资源…");
  try {
    const game = await api("/api/load", { body: { path } });
    if (request !== state.loadRequest) return;
    state.game = game;
    state.room = state.selected = null;
    state.roomChoice = null;
    state.objects = new Map();
    state.images = new Map();
    state.hits = [];
    state.pendingImages = 0;
    state.roomRequest++;
    state.inspectRequest++;
    state.readerRequest++;
    state.searchRequest++;
    $("game-path").value = game.path;
    const heroTitle = $("hero-game-title");
    if (heroTitle) heroTitle.textContent = game.name || "已载入游戏";
    const title = engineLabel(game);
    $("engine").textContent = title;
    $("engine").classList.toggle("warning", !game.can_patch);
    $("engine").title = [title, game.upx ? "UPX" : "", game.protection || ""].filter(Boolean).join(" · ");
    const { rooms, objects, scripts, sprites } = game.resources;
    $("counts").textContent = game.can_export ? rooms + " 房间 · " + objects + " 对象 · " + scripts + " 脚本 · " + sprites + " 精灵" : (game.status || "非 GameMaker 引擎");
    closeDrawer();
    feedback("work-status", [game.name, game.status, game.upx ? "UPX" : "", game.protection || ""].filter(Boolean).join(" · "));
    feedback("map-status", "");
    $("map-empty").textContent = rooms ? "选择房间" : "此游戏没有可查看的房间";
    $("map-empty").hidden = false;
    feedback("room-info", "选择房间后显示尺寸与创建代码。");
    $("instance-info").replaceChildren();
    $("room-filter").value = "";
    $("coords").textContent = "坐标 —";
    $("zoom-level").textContent = "";
    $("search-button").disabled = !game.can_export;
    $("code-query").value = "";
    $("reader-title").textContent = "代码阅读器";
    $("reader-content").replaceChildren("选择脚本、对象或搜索结果。");
    resultBox("patch-result");
    resultBox("export-result");
    configureCheats(game);
    configureExport(game);
    renderLibrary();
    renderRooms();
    setMode("scripts");
    drawMap();
    if (state.tab === "rooms" && rooms) selectRoom(game.rooms[0].index);
  } catch (error) {
    if (request === state.loadRequest) feedback("work-status", error.message, true);
  } finally {
    if (request === state.loadRequest) {
      $("load-button").textContent = "加载游戏";
      $("load-button").disabled = false;
    }
  }
}

$("load-form").addEventListener("submit", (event) => {
  event.preventDefault();
  loadGame($("game-path").value.trim());
});

function matchesLabel(names) {
  if (!names.length) return "未识别";
  return names.slice(0, 3).join("、") + (names.length > 3 ? " 等 " + names.length + " 项" : "");
}

function configureCheats(game) {
  $("patch-content").hidden = !game.can_patch;
  $("patch-notice").hidden = game.can_patch;
  $("patch-message").textContent = game.status || "当前 VM 版本可用于查看资源和导出工程。";
  $("patch-fields").disabled = !game.can_patch;
  const matches = game.matches;
  const players = matches.player_objects.length ? matches.player_objects : matches.world_objects;
  $("player-match").textContent = matchesLabel(players);
  $("kill-match").textContent = matchesLabel([
    ...matches.kill_scripts, ...matches.kill_events.map((hit) => hit.object + " · " + hit.name)
  ]);
  $("save-match").textContent = gm8(game) ? matchesLabel(matches.save_scripts) : "GM8 功能";
  $("player-override").replaceChildren(option("", "自动识别"),
    ...game.objects.map((obj) => option(obj.index, obj.name + "  #" + obj.index)));
  $("save-override").replaceChildren(option("", "自动识别"),
    ...game.scripts.map((script) => option(script.index, script.name + "  #" + script.index)));
  const scripts = element("optgroup");
  scripts.label = "脚本";
  scripts.append(...game.scripts.map((script) => option("script:" + script.index, script.name + "  #" + script.index)));
  const manual = element("optgroup");
  manual.label = "选择对象中的事件";
  manual.append(...game.objects.map((obj) => option("object:" + obj.index, obj.name + "  #" + obj.index)));
  const suggestions = element("optgroup");
  suggestions.label = "识别到的事件";
  for (const hit of matches.kill_events) {
    const select = { object_index: hit.object_index, kind: hit.kind, subtype: hit.subtype };
    suggestions.append(option("event:" + JSON.stringify(select), hit.object + " · " + hit.name));
  }
  $("kill-override").replaceChildren(option("", "自动识别"));
  for (const group of [suggestions, scripts, manual]) {
    if (group.children.length) $("kill-override").append(group);
  }
  $("death-event-field").hidden = true;
  $("kill-event").required = false;
  $("kill-event").replaceChildren(option("", "选择事件"));
  for (const id of ["reveal", "use-save", "hud", "save-override", "copy-aux"]) {
    $(id).disabled = !gm8(game);
    if (!gm8(game) && id !== "copy-aux") $(id).checked = false;
  }
  $("engine-features").textContent = gm8(game) ? "F7 / F8 保存与恢复当前位置，勾选后 F7 同时调用原存档脚本。"
    : "GMS VM 自动复制 runner 和关联资源。游戏内透视、随地存档与 HUD 适用于 GM8。";
  renderHotkeys();
}

function renderHotkeys(configured) {
  const middle = { middle: "中键", ctrl_left: "Ctrl + 左键", right: "右键" }[$("teleport").value];
  const rows = [["F1", "切换无敌"], [middle, "鼠标位置瞬移"], ["Insert", "切换无限跳"], ["End", "切换长按射击键连射"],
    ["F5 / F6", "减速 / 加速"], ["Page Up / Page Down", "上一房间 / 下一房间"]];
  if (!state.game || gm8()) rows.push(["F3", "切换隐藏机关透视"], ["F7 / F8", "保存 / 恢复临时位置"], ["F9", "切换 HUD"]);
  const items = (configured || rows.map(([key, description]) => ({ key, description }))).map((row) => {
    const item = element("div");
    const term = element("dt");
    term.append(element("kbd", row.key));
    item.append(term, element("dd", row.description));
    return item;
  });
  $("shortcuts").replaceChildren(...items);
}

$("teleport").addEventListener("change", () => renderHotkeys());
$("save-override").addEventListener("change", () => {
  if ($("save-override").value) $("use-save").checked = true;
});
$("kill-override").addEventListener("change", async () => {
  const value = $("kill-override").value;
  const game = state.game;
  const isObject = value.startsWith("object:");
  $("death-event-field").hidden = !isObject;
  $("kill-event").required = isObject;
  $("kill-event").replaceChildren(option("", isObject ? "正在读取事件…" : "选择事件"));
  if (!isObject) return;
  try {
    const index = Number(value.slice(7));
    const obj = await getObject(index);
    if (game !== state.game || $("kill-override").value !== value) return;
    $("kill-event").replaceChildren(option("", obj.events.length ? "选择事件" : "该对象没有事件"),
      ...obj.events.map((event) => option(JSON.stringify({ object_index: index, kind: event.kind, subtype: event.subtype }), event.name)));
  } catch (error) {
    if (game === state.game && $("kill-override").value === value) {
      $("kill-event").replaceChildren(option("", error.message));
    }
  }
});

$("patch-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const game = state.game;
  if (!game?.can_patch || $("patch-fields").disabled) return;
  const launch = event.submitter?.value === "launch";
  const config = {
    god_default: $("god").checked, teleport_button: $("teleport").value,
    inf_jump: $("jump").checked, reveal: $("reveal").checked && gm8(game), hud: $("hud").checked && gm8(game),
    use_save_script: $("use-save").checked && gm8(game)
  };
  const player = $("player-override").value;
  const kill = $("kill-override").value;
  const save = $("save-override").value;
  if (player) config.player_override = Number(player);
  if (kill.startsWith("script:")) config.kill_override = Number(kill.slice(7));
  if (kill.startsWith("event:")) config.kill_override = JSON.parse(kill.slice(6));
  if (kill.startsWith("object:")) {
    if (!$("kill-event").value) return;
    config.kill_override = JSON.parse($("kill-event").value);
  }
  if (save && config.use_save_script) config.save_override = Number(save);
  $("patch-fields").disabled = true;
  resultBox("patch-result", launch ? "正在生成并启动…" : "正在生成修改版…");
  try {
    const result = await api("/api/patch", { body: { path: game.path, config, launch, copy_aux: $("copy-aux").checked } });
    if (state.game !== game) return;
    resultBox("patch-result", (launch ? "已启动 " : "已生成 ") + (launch ? result.launch_exe : result.patched_path), result.output_dir);
    renderHotkeys(result.hotkeys);
  } catch (error) {
    if (state.game === game) resultBox("patch-result", error.message, "", true);
  } finally {
    if (state.game === game) $("patch-fields").disabled = false;
  }
});

function configureExport(game) {
  const choices = [option("auto", "自动推荐")];
  if (gm8(game)) {
    choices.push(option("gm81", "GM8.1 工程 .gm81"));
    if (game.engine === "gm80") choices.push(option("gmk", "GM8.0 工程 .gmk"));
  } else if (game.can_export && !game.yyc) {
    choices.push(option("gmx", "GMS 工程 .project.gmx"));
  }
  if (game.can_export) choices.push(option("folder", "源码与资源目录"));
  $("export-format").replaceChildren(...choices);
  $("export-format").disabled = $("export-button").disabled = !game.can_export;
  $("export-hint").textContent = game.yyc ? "YYC 可导出房间、对象和贴图资源。" : game.can_export
    ? "自动匹配当前引擎的工程格式，并导出可读资源。" : game.status;
}

$("export-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const game = state.game;
  if (!game?.can_export || $("export-button").disabled) return;
  $("export-button").disabled = true;
  resultBox("export-result", "正在导出工程和素材…");
  try {
    const result = await api("/api/export", { body: { path: game.path, format: $("export-format").value } });
    if (state.game !== game) return;
    const { rooms, objects, scripts, sprites } = result.stats;
    resultBox("export-result", result.output_path + " · " + rooms + " 房间 / " + objects + " 对象 / "
      + scripts + " 脚本 / " + sprites + " 精灵", result.output_dir);
  } catch (error) {
    if (state.game === game) resultBox("export-result", error.message, "", true);
  } finally {
    if (state.game === game) $("export-button").disabled = false;
  }
});

const GML_TOKEN = /(\/\/[^\n]*|\/\*[\s\S]*?\*\/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b(?:if|else|for|while|do|until|repeat|switch|case|default|break|continue|exit|return|var|globalvar|with|and|or|xor|not|div|mod|true|false|noone|all|self|other|global)\b|\b(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?)\b|\b([a-zA-Z_]\w*)(?=\s*\()|\b(?:x|y|xprevious|yprevious|hspeed|vspeed|speed|direction|gravity|friction|sprite_index|image_index|image_speed|image_xscale|image_yscale|image_angle|image_alpha|visible|solid|depth|room|room_speed|room_width|room_height|mouse_x|mouse_y|vk_\w+)\b)/g;

function highlightGmlLine(line) {
  const frag = document.createDocumentFragment();
  if (!line) {
    frag.append(" ");
    return frag;
  }
  let last = 0;
  GML_TOKEN.lastIndex = 0;
  let m;
  while ((m = GML_TOKEN.exec(line)) !== null) {
    if (m.index > last) frag.append(line.slice(last, m.index));
    const tok = m[0];
    let cls = "tok-var";
    if (tok.startsWith("//") || tok.startsWith("/*")) cls = "tok-com";
    else if (tok[0] === '"' || tok[0] === "'") cls = "tok-str";
    else if (/^(?:0x|\d)/.test(tok)) cls = "tok-num";
    else if (m[1]) cls = "tok-fn";
    else if (/^(?:if|else|for|while|do|until|repeat|switch|case|default|break|continue|exit|return|var|globalvar|with|and|or|xor|not|div|mod|true|false|noone|all|self|other|global)$/.test(tok)) cls = "tok-kw";
    frag.append(element("span", tok, cls));
    last = GML_TOKEN.lastIndex;
  }
  if (last < line.length) frag.append(line.slice(last));
  return frag;
}

function codeBlock(code, title, highlight = 0) {
  const block = element("div", "", "code-block");
  const header = element("div", "", "code-head");
  header.append(element("span", title, "muted"));
  const copy = button("复制", async () => {
    try {
      await navigator.clipboard.writeText(code);
      copy.textContent = "已复制";
    } catch {
      copy.textContent = "复制失败";
    }
  });
  copy.disabled = !code;
  header.append(copy);
  block.append(header);
  if (!code) {
    block.append(element("p", "无可显示的代码", "muted"));
    return block;
  }
  const lines = element("pre", "", "code-lines");
  lines.tabIndex = 0;
  const rows = document.createDocumentFragment();
  let selected;
  code.split(/\r\n?|\n/).forEach((line, index) => {
    const row = element("span", "", "code-line");
    const number = element("span", String(index + 1));
    number.setAttribute("aria-hidden", "true");
    const body = element("span");
    body.append(highlightGmlLine(line));
    row.append(number, body);
    if (index + 1 === highlight) {
      row.classList.add("highlight");
      selected = row;
    }
    rows.append(row);
  });
  lines.append(rows);
  block.append(lines);
  if (selected) requestAnimationFrame(() => {
    lines.scrollTop = selected.offsetTop - lines.offsetTop - 30;
  });
  return block;
}

function collapsibleCode(title, code, expanded = false, highlight = 0) {
  const details = element("details");
  details.open = expanded;
  details.append(element("summary", title), codeBlock(code, "GML", highlight));
  return details;
}

function eventBlocks(events, eventIndex = -1, line = 0) {
  if (!events.length) return [element("p", "此对象没有事件。", "muted")];
  return events.map((event) => collapsibleCode(event.name, event.code, event.index === eventIndex,
    event.index === eventIndex ? line : 0));
}

function setMode(mode) {
  state.mode = mode;
  for (const item of document.querySelectorAll("[data-mode]")) {
    item.setAttribute("aria-pressed", item.dataset.mode === mode);
  }
  renderCodeIndex();
}

function renderCodeIndex() {
  const game = state.game;
  const rows = state.mode === "results" ? state.hits : game?.[state.mode] || [];
  const list = document.createDocumentFragment();
  for (const item of rows) {
    const kind = ({ scripts: "script", objects: "object" })[state.mode] || item.type;
    const entry = button(item.name, () => readCode(kind, item), "item");
    if (state.mode === "results") {
      const name = { script: "脚本", object: item.event_name, room: "房间创建代码", instance: item.object_name + " 实例" }[kind];
      entry.append(element("small", name + " · 第 " + item.line + " 行 · " + item.snippet));
    } else {
      entry.append(element("small", "#" + item.index + (item.tags?.length ? " · " + item.tags.join(" / ") : "")));
    }
    list.append(entry);
  }
  if (!rows.length) {
    const text = !game ? "加载游戏后显示代码索引。" : state.mode === "results" ? "没有匹配结果。" : "此游戏没有该类代码资源。";
    list.append(element("p", text, "muted"));
  }
  $("code-list").replaceChildren(list);
}

document.querySelectorAll("[data-mode]").forEach((item) => {
  item.addEventListener("click", () => setMode(item.dataset.mode));
});

$("search-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const game = state.game;
  const q = $("code-query").value.trim();
  if (!game || !q) return;
  const request = ++state.searchRequest;
  setMode("results");
  $("code-list").replaceChildren(element("p", "正在搜索代码…", "muted"));
  try {
    const data = await api("/api/search", { params: { path: game.path, q } });
    if (request !== state.searchRequest) return;
    state.hits = data.results;
    renderCodeIndex();
  } catch (error) {
    if (request === state.searchRequest && state.mode === "results") {
      $("code-list").replaceChildren(element("p", error.message, "error"));
    }
  }
});

async function readCode(kind, item) {
  const request = ++state.readerRequest;
  const content = $("reader-content");
  $("reader-title").textContent = item.name;
  content.replaceChildren("正在读取代码…");
  try {
    const data = kind === "object" ? await getObject(item.index)
      : await resource(kind === "script" ? "script" : "room", item.index);
    if (request !== state.readerRequest) return;
    if (kind === "object") {
      content.replaceChildren(element("p", "对象 #" + data.index + " · 父类 " + (data.parent_name || "无")
        + " · 深度 " + data.depth, "muted"), ...eventBlocks(data.events, item.event_index, item.line));
    } else if (kind === "script") {
      content.replaceChildren(codeBlock(data.code, "脚本 #" + data.index, item.line));
    } else {
      const inst = kind === "instance" ? data.instances.find((row) => row.id === item.instance_id) : null;
      $("reader-title").textContent = inst ? data.name + " · " + inst.object_name : data.name;
      content.replaceChildren(button("在房间地图查看", () => {
        // Start the targeted room request before switching tabs, so the initial room
        // request cannot displace a search result.
        selectRoom(data.index, inst?.id);
        setTab("rooms");
      }), codeBlock(inst ? inst.creation_code : data.creation_code,
        inst ? "实例创建代码 · #" + inst.id : "房间创建代码", item.line));
    }
  } catch (error) {
    if (request === state.readerRequest) content.replaceChildren(element("p", error.message, "error"));
  }
}


const canvas = $("room-canvas");
const context = canvas.getContext("2d");
const view = { width: 0, height: 0, ratio: 1 };
let scene = null;
let nextFrame = 0;
let drag = null;

function renderRooms() {
  const rooms = state.game?.rooms || [];
  const filter = $("room-filter").value.trim().toLowerCase();
  const list = document.createDocumentFragment();
  for (const room of rooms) {
    if (!room.name.toLowerCase().includes(filter) && !String(room.index).includes(filter)) continue;
    const row = button(room.name, () => selectRoom(room.index), "item");
    row.append(element("small", "#" + room.index + " · " + room.width + " × " + room.height
      + " · " + room.instance_count + " 实例"));
    if (state.roomChoice === room.index) row.setAttribute("aria-current", "true");
    list.append(row);
  }
  if (!list.childElementCount) list.append(element("p", rooms.length ? "没有匹配的房间。" : "暂无房间。", "muted"));
  $("room-list").replaceChildren(list);
}

$("room-filter").addEventListener("input", renderRooms);

async function selectRoom(index, instanceId) {
  if (!state.game) return;
  const request = ++state.roomRequest;
  state.roomChoice = index;
  state.room = state.selected = null;
  state.inspectRequest++;
  scene = null;
  $("instance-info").replaceChildren();
  $("room-info").classList.remove("error");
  $("room-info").textContent = "正在读取房间…";
  $("map-empty").textContent = "正在读取房间…";
  $("map-empty").hidden = false;
  $("tooltip").hidden = true;
  $("coords").textContent = "坐标 —";
  feedback("map-status", state.pendingImages ? "正在载入贴图…" : "");
  renderRooms();
  drawMap();
  try {
    const room = await resource("room", index);
    if (request !== state.roomRequest) return;
    state.room = room;
    const scenery = room.backgrounds.filter((bg) => bg.visible).map((bg) => ({
      ...bg, image: mapImage(bg.sprite_index >= 0 ? "sprite" : "background",
        bg.sprite_index >= 0 ? bg.sprite_index : bg.background_index)
    }));
    const tiles = room.tiles.map((tile) => ({
      ...tile, image: mapImage(tile.sprite_index >= 0 ? "sprite" : "background",
        tile.sprite_index >= 0 ? tile.sprite_index : tile.bg_index)
    }));
    const instances = room.instances.map((inst) => {
      const hasBounds = inst.sprite_w > 0 && inst.sprite_h > 0;
      const bounds = hasBounds ? { x: -inst.origin_x, y: -inst.origin_y, w: inst.sprite_w, h: inst.sprite_h }
        : { x: -8, y: -8, w: 16, h: 16 };
      return { ...inst, bounds, image: inst.visible ? mapImage("sprite", inst.sprite_index) : null,
        hidden: !inst.visible || inst.tags.includes("hidden") || inst.tags.includes("trigger"),
        trigger: inst.tags.includes("trigger"),
        killer: inst.tags.includes("killer") || inst.tags.includes("spike") };
    });
    scene = {
      behind: scenery.filter((bg) => !bg.foreground),
      foreground: scenery.filter((bg) => bg.foreground),
      items: [...tiles, ...instances].sort((a, b) => b.depth - a.depth),
      instances
    };
    $("room-info").replaceChildren(
      element("h3", room.name),
      element("p", "#" + room.index + " · " + room.width + " × " + room.height + " · " + room.speed + " FPS"),
      element("p", room.instance_count + " 实例 · " + room.tiles.length + " 图块"),
      collapsibleCode("Room Creation Code", room.creation_code)
    );
    $("map-empty").hidden = true;
    fitMap();
    if (instanceId !== undefined) {
      const inst = instances.find((row) => row.id === instanceId);
      if (inst) {
        state.fit = false;
        centerOn(inst.x, inst.y);
        selectInstance(inst);
      }
    }
  } catch (error) {
    if (request !== state.roomRequest) return;
    state.roomChoice = null;
    $("map-empty").textContent = "房间读取失败";
    feedback("room-info", error.message, true);
    renderRooms();
  }
}

function mapImage(kind, index) {
  if (index === undefined || index < 0) return null;
  const key = kind + ":" + index;
  if (state.images.has(key)) return state.images.get(key);
  const game = state.game;
  const image = new Image();
  const asset = { image, ready: false };
  state.images.set(key, asset);
  state.pendingImages++;
  feedback("map-status", "正在载入贴图…");
  const finish = (ready) => {
    asset.ready = ready;
    if (state.game !== game) return;
    state.pendingImages--;
    if (!state.pendingImages) feedback("map-status", "");
    drawMap();
  };
  image.onload = () => finish(true);
  image.onerror = () => finish(false);
  image.src = "/api/" + kind + "/" + index + ".png?" + new URLSearchParams({ path: game.path });
  return asset;
}

function resizeMap() {
  const { width, height } = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const ratio = window.devicePixelRatio || 1;
  if (width === view.width && height === view.height && ratio === view.ratio) return;
  view.width = width;
  view.height = height;
  view.ratio = ratio;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  if (state.fit) fitMap();
  else drawMap();
}

function centerOn(x, y) {
  state.offsetX = view.width / 2 - x * state.zoom;
  state.offsetY = view.height / 2 - y * state.zoom;
  drawMap();
}

function fitMap() {
  const room = state.room;
  if (!room || !view.width || !view.height) return;
  state.fit = true;
  state.zoom = Math.max(.001, Math.min(2, (view.width - 24) / Math.max(room.width, 1),
    (view.height - 24) / Math.max(room.height, 1)));
  centerOn(room.width / 2, room.height / 2);
}

function zoomAt(factor, x = view.width / 2, y = view.height / 2) {
  if (!state.room) return;
  const zoom = Math.max(.001, Math.min(16, state.zoom * factor));
  const ratio = zoom / state.zoom;
  state.offsetX = x - (x - state.offsetX) * ratio;
  state.offsetY = y - (y - state.offsetY) * ratio;
  state.zoom = zoom;
  state.fit = false;
  drawMap();
}

function drawMap() {
  if (!nextFrame) nextFrame = requestAnimationFrame(paintMap);
}

function paintMap() {
  nextFrame = 0;
  const ctx = context;
  ctx.setTransform(view.ratio, 0, 0, view.ratio, 0, 0);
  ctx.clearRect(0, 0, view.width, view.height);
  if (!scene || !state.room || state.tab !== "rooms") return;
  const { width, height, bg_color } = state.room;
  const zoom = state.zoom;
  $("zoom-level").textContent = (zoom < .1 ? (zoom * 100).toFixed(1) : Math.round(zoom * 100)) + "%";
  ctx.save();
  ctx.translate(state.offsetX, state.offsetY);
  ctx.scale(zoom, zoom);
  ctx.imageSmoothingEnabled = false;
  ctx.fillStyle = bg_color;
  ctx.fillRect(0, 0, width, height);
  ctx.beginPath();
  ctx.rect(0, 0, width, height);
  ctx.clip();
  for (const bg of scene.behind) drawBackground(bg, width, height);
  const minX = -state.offsetX / zoom;
  const minY = -state.offsetY / zoom;
  const maxX = (view.width - state.offsetX) / zoom;
  const maxY = (view.height - state.offsetY) / zoom;
  const hidden = $("hidden-objects").checked;
  const hazards = $("hazards").checked;
  const names = $("object-names").checked;
  const overlays = [];
  // Larger GameMaker depths are further back.
  for (const item of scene.items) {
    if (item.object_index !== undefined) {
      const { x, y, w, h } = item.bounds;
      const radius = Math.hypot(Math.max(Math.abs(x), Math.abs(x + w)) * Math.abs(item.scale_x),
        Math.max(Math.abs(y), Math.abs(y + h)) * Math.abs(item.scale_y)) + 8 / zoom;
      if (item.x + radius < minX || item.x - radius > maxX || item.y + radius < minY || item.y - radius > maxY) continue;
      if (item.visible && item.image?.ready) {
        transformInstance(item, () => ctx.drawImage(item.image.image, x, y, w, h));
      }
      const showHidden = hidden && item.hidden;
      if (item.visible || showHidden) overlays.push({ item, showHidden });
    } else if (item.image?.ready && item.w > 0 && item.h > 0 && item.scale_x && item.scale_y) {
      const endX = item.x + item.w * item.scale_x;
      const endY = item.y + item.h * item.scale_y;
      if (Math.max(item.x, endX) < minX || Math.min(item.x, endX) > maxX ||
          Math.max(item.y, endY) < minY || Math.min(item.y, endY) > maxY) continue;
      ctx.save();
      ctx.translate(item.x, item.y);
      ctx.scale(item.scale_x, item.scale_y);
      ctx.drawImage(item.image.image, item.bg_x, item.bg_y, item.w, item.h, 0, 0, item.w, item.h);
      ctx.restore();
    }
  }
  for (const bg of scene.foreground) drawBackground(bg, width, height);
  if ($("grid").checked && zoom >= .12) {
    ctx.beginPath();
    for (let x = Math.max(0, Math.ceil(minX / 32) * 32); x < Math.min(maxX, width); x += 32) {
      ctx.moveTo(x, Math.max(0, minY));
      ctx.lineTo(x, Math.min(maxY, height));
    }
    for (let y = Math.max(0, Math.ceil(minY / 32) * 32); y < Math.min(maxY, height); y += 32) {
      ctx.moveTo(Math.max(0, minX), y);
      ctx.lineTo(Math.min(maxX, width), y);
    }
    ctx.strokeStyle = "#a3badc50";
    ctx.lineWidth = 1 / zoom;
    ctx.stroke();
  }
  for (const { item, showHidden } of overlays) {
    const isPlainBlock = item.tags.includes("block") && !item.trigger && !item.killer;
    if (showHidden) drawOutline(item, item.trigger ? "#f6b74b" : isPlainBlock ? "#818cf8" : "#f0abfc", true);
    if (hazards && item.killer) drawOutline(item, "#ff3b5c", false, showHidden ? 3 : 0);
    if (!item.image?.ready && !showHidden) drawOrigin(item);
    if ((names || (showHidden && !isPlainBlock)) && zoom >= .35) {
      annotate(item, showHidden ? (item.trigger ? "#fde68a" : "#f5d0fe") : "#e2f5ff");
    }
  }
  if (state.selected) {
    drawOutline(state.selected, "#70ffee", false, 3);
    annotate(state.selected, "#93ffef");
  }
  ctx.restore();
}

function drawBackground(bg, width, height) {
  if (!bg.image?.ready) return;
  const ctx = context;
  const { image } = bg.image;
  if (bg.stretch) {
    ctx.drawImage(image, bg.x, bg.y, width, height);
  } else if (bg.tile_h || bg.tile_v) {
    ctx.save();
    ctx.translate(bg.x, bg.y);
    ctx.fillStyle = ctx.createPattern(image, bg.tile_h && bg.tile_v ? "repeat" : bg.tile_h ? "repeat-x" : "repeat-y");
    ctx.fillRect(-bg.x, -bg.y, width, height);
    ctx.restore();
  } else {
    ctx.drawImage(image, bg.x, bg.y);
  }
}

function transformInstance(inst, paint, applyScale = true) {
  const ctx = context;
  ctx.save();
  ctx.translate(inst.x, inst.y);
  ctx.rotate(-inst.rotation * Math.PI / 180);
  if (applyScale) ctx.scale(inst.scale_x, inst.scale_y);
  paint();
  ctx.restore();
}

function scaledBounds(inst) {
  const { x, y, w, h } = inst.bounds;
  const left = Math.min(x * inst.scale_x, (x + w) * inst.scale_x);
  const top = Math.min(y * inst.scale_y, (y + h) * inst.scale_y);
  const width = w * Math.abs(inst.scale_x);
  const height = h * Math.abs(inst.scale_y);
  const minimum = 8 / state.zoom;
  return { x: left - Math.max(0, minimum - width) / 2,
    y: top - Math.max(0, minimum - height) / 2,
    w: Math.max(width, minimum), h: Math.max(height, minimum) };
}

function drawOutline(inst, color, dashed, padding = 0) {
  const ctx = context;
  transformInstance(inst, () => {
    const { x, y, w, h } = scaledBounds(inst);
    const pad = padding / state.zoom;
    if (dashed) {
      ctx.fillStyle = color + "33";
      ctx.fillRect(x, y, w, h);
      ctx.setLineDash([4 / state.zoom, 3 / state.zoom]);
    }
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.5 / state.zoom;
    ctx.strokeRect(x - pad, y - pad, w + pad * 2, h + pad * 2);
  }, false);
}

function drawOrigin(inst) {
  const ctx = context;
  const size = 4 / state.zoom;
  ctx.fillStyle = "#9aabc6a8";
  ctx.fillRect(inst.x - size / 2, inst.y - size / 2, size, size);
}

function annotate(inst, color) {
  const ctx = context;
  const zoom = state.zoom;
  const x = inst.x + 6 / zoom;
  const y = inst.y - 8 / zoom;
  ctx.font = 11 / zoom + "px Consolas, monospace";
  ctx.lineWidth = 3 / zoom;
  ctx.strokeStyle = "#101219";
  ctx.strokeText(inst.object_name, x, y);
  ctx.fillStyle = color;
  ctx.fillText(inst.object_name, x, y);
}

function pointer(event) {
  const box = canvas.getBoundingClientRect();
  return { x: event.clientX - box.left, y: event.clientY - box.top };
}

function pointInRoom(point) {
  return { x: (point.x - state.offsetX) / state.zoom, y: (point.y - state.offsetY) / state.zoom };
}

function hitTest({ x, y }) {
  if (!scene || x < 0 || y < 0 || x >= state.room.width || y >= state.room.height) return null;
  const hidden = $("hidden-objects").checked;
  for (let i = scene.instances.length - 1; i >= 0; i--) {
    const inst = scene.instances[i];
    if (!inst.visible && !hidden) continue;
    const dx = x - inst.x;
    const dy = y - inst.y;
    const angle = inst.rotation * Math.PI / 180;
    const u = dx * Math.cos(angle) - dy * Math.sin(angle);
    const v = dx * Math.sin(angle) + dy * Math.cos(angle);
    const bounds = scaledBounds(inst);
    if (u >= bounds.x && u <= bounds.x + bounds.w && v >= bounds.y && v <= bounds.y + bounds.h) return inst;
  }
  return null;
}

async function selectInstance(inst) {
  const request = ++state.inspectRequest;
  state.selected = inst;
  const info = $("instance-info");
  info.replaceChildren();
  drawMap();
  if (!inst) return;
  const tags = element("div", "", "tags");
  for (const name of inst.tags) tags.append(element("span", name, "badge tag-" + name));
  const eventList = element("div", "正在读取对象事件…", "muted");
  info.append(
    element("h3", inst.object_name),
    element("p", "实例 #" + inst.id + " · (" + inst.x + ", " + inst.y + ")", "muted"),
    element("p", "缩放 " + inst.scale_x + " × " + inst.scale_y + " · 旋转 " + inst.rotation + "°", "muted"),
    element("p", inst.visible ? "可见" : "隐藏", "muted"),
    tags, collapsibleCode("Instance Creation Code", inst.creation_code), element("p", "对象事件"), eventList
  );
  try {
    const obj = await getObject(inst.object_index);
    if (request === state.inspectRequest) eventList.replaceChildren(...eventBlocks(obj.events));
  } catch (error) {
    if (request === state.inspectRequest) eventList.replaceChildren(element("p", error.message, "error"));
  }
}

$("zoom-in").addEventListener("click", () => zoomAt(1.25));
$("zoom-out").addEventListener("click", () => zoomAt(.8));
$("zoom-fit").addEventListener("click", fitMap);
$("zoom-reset").addEventListener("click", () => zoomAt(1 / state.zoom));
for (const id of ["grid", "hidden-objects", "hazards", "object-names"]) {
  $(id).addEventListener("change", drawMap);
}
canvas.addEventListener("wheel", (event) => {
  if (!state.room) return;
  event.preventDefault();
  const { x, y } = pointer(event);
  const units = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? view.height : 1;
  zoomAt(Math.exp(-Math.max(-400, Math.min(400, event.deltaY * units)) * .0016), x, y);
}, { passive: false });
canvas.addEventListener("pointerdown", (event) => {
  if (!state.room || event.button !== 0) return;
  drag = { ...pointer(event), id: event.pointerId, offsetX: state.offsetX, offsetY: state.offsetY, moved: false };
  canvas.setPointerCapture(event.pointerId);
});
canvas.addEventListener("pointermove", (event) => {
  if (!state.room) return;
  const pos = pointer(event);
  const tooltip = $("tooltip");
  if (drag?.id === event.pointerId) {
    const dx = pos.x - drag.x;
    const dy = pos.y - drag.y;
    if (drag.moved || Math.hypot(dx, dy) > 4) {
      drag.moved = true;
      state.fit = false;
      state.offsetX = drag.offsetX + dx;
      state.offsetY = drag.offsetY + dy;
      canvas.classList.add("dragging");
      tooltip.hidden = true;
      drawMap();
    }
  }
  const point = pointInRoom(pos);
  const coords = "(" + Math.round(point.x) + ", " + Math.round(point.y) + ")";
  $("coords").textContent = "坐标 " + coords;
  if (drag) return;
  const inst = hitTest(point);
  tooltip.hidden = false;
  tooltip.textContent = inst ? inst.object_name + " · " + coords : coords;
  tooltip.style.left = Math.max(0, Math.min(pos.x + 12, view.width - tooltip.offsetWidth - 4)) + "px";
  tooltip.style.top = Math.max(0, Math.min(pos.y + 14, view.height - tooltip.offsetHeight - 4)) + "px";
});
canvas.addEventListener("pointerup", (event) => {
  if (drag?.id !== event.pointerId) return;
  if (!drag.moved) selectInstance(hitTest(pointInRoom(pointer(event))));
  drag = null;
  canvas.classList.remove("dragging");
});
canvas.addEventListener("lostpointercapture", () => {
  drag = null;
  canvas.classList.remove("dragging");
});
canvas.addEventListener("pointerleave", () => { $("tooltip").hidden = true; });
new ResizeObserver(resizeMap).observe($("viewport"));

function openDrawer() {
  const drawer = $("library-drawer");
  const backdrop = $("library-backdrop");
  if (!drawer || !backdrop) return;
  drawer.hidden = false;
  backdrop.hidden = false;
  $("library-filter")?.focus();
}

function closeDrawer() {
  const drawer = $("library-drawer");
  const backdrop = $("library-backdrop");
  if (drawer) drawer.hidden = true;
  if (backdrop) backdrop.hidden = true;
}

$("tb-library-btn")?.addEventListener("click", () => {
  const drawer = $("library-drawer");
  if (drawer?.hidden) openDrawer(); else closeDrawer();
});
$("btn-open-library")?.addEventListener("click", openDrawer);
$("drawer-close")?.addEventListener("click", closeDrawer);
$("library-backdrop")?.addEventListener("click", closeDrawer);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeDrawer();
});

$("toggle-overrides")?.addEventListener("click", () => {
  const tray = $("override-tray");
  const btn = $("toggle-overrides");
  if (!tray || !btn) return;
  const open = tray.hidden;
  tray.hidden = !open;
  btn.setAttribute("aria-expanded", String(open));
});

document.querySelectorAll(".tp-segment button[data-tp]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const val = btn.dataset.tp;
    $("teleport").value = val;
    document.querySelectorAll(".tp-segment button[data-tp]").forEach((item) => {
      item.setAttribute("aria-pressed", String(item.dataset.tp === val));
    });
    renderHotkeys();
  });
});

function setupDesktopBridge() {
  const apiBridge = window.pywebview?.api;
  const controls = $("win-controls");
  if (!apiBridge) return;
  if (controls) controls.hidden = false;
  $("win-min")?.addEventListener("click", () => apiBridge.minimize());
  $("win-max")?.addEventListener("click", () => apiBridge.toggle_maximize());
  $("win-close")?.addEventListener("click", () => apiBridge.close());
}

window.addEventListener("pywebviewready", setupDesktopBridge);
if (window.pywebview?.api) setupDesktopBridge();

$("btn-pick-file")?.addEventListener("click", async () => {
  const apiBridge = window.pywebview?.api;
  if (apiBridge?.pick_game_file) {
    try {
      const chosen = await apiBridge.pick_game_file();
      if (chosen) {
        $("game-path").value = chosen;
        loadGame(chosen);
      }
      return;
    } catch (error) {
      feedback("work-status", String(error), true);
    }
  }
  openDrawer();
  $("game-path")?.focus();
});

window.__iwDropPath = (fullPath) => {
  const overlay = $("drop-overlay");
  if (overlay) overlay.hidden = true;
  if (fullPath) {
    $("game-path").value = fullPath;
    loadGame(fullPath);
  }
};

let dragDepth = 0;
document.addEventListener("dragenter", (event) => {
  event.preventDefault();
  dragDepth++;
  const overlay = $("drop-overlay");
  if (overlay) overlay.hidden = false;
});
document.addEventListener("dragover", (event) => { event.preventDefault(); });
document.addEventListener("dragleave", () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0) {
    const overlay = $("drop-overlay");
    if (overlay) overlay.hidden = true;
  }
});
document.addEventListener("drop", (event) => {
  event.preventDefault();
  dragDepth = 0;
  const overlay = $("drop-overlay");
  if (overlay) overlay.hidden = true;
});

async function initialize() {
  renderHotkeys();
  renderRooms();
  renderCodeIndex();
  try {
    state.config = await api("/api/config");
    $("game-path").title = "默认输出到 " + state.config.output_dir;
    await browse(state.config.library_dir);
  } catch (error) {
    feedback("library-status", error.message, true);
  }
}

initialize();

