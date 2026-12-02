"use strict";
const $ = id => document.getElementById(id);
const state = {tracks: [], genres: [], positions: [], view: "Library", folder: "", selected: "",
  matching: new Set(["Same Energy"]), importing: false, customTrack: ""};
function el(tag, content, cls) {
  const node = document.createElement(tag);
  if (content !== undefined) node.textContent = content;
  if (cls) node.className = cls;
  return node;
}
function options(select, values, first) {
  select.replaceChildren();
  if (first) select.add(new Option(first, ""));
  for (const value of values) select.add(new Option(value, value));
}
function error(message) { $("errors").append(el("li", message)); }
async function request(url, config) {
  const response = await fetch(url, config);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed.");
  return data;
}
function compatible(a,b) {
  if (!a || !b) return false;
  const x = Number(a.slice(0,-1)), y = Number(b.slice(0,-1));
  return x === y || (a.at(-1) === b.at(-1) && [1,11].includes(Math.abs(x-y)));
}
function matchList(track, container) {
  const list = el("ul", undefined, "matchlist");
  const matches = state.tracks.filter(t => t.id !== track.id && [...state.matching].every(rule => ({
    "Same Energy": track.energy === t.energy,
    "Same BPM": track.bpm != null && track.bpm === t.bpm,
    "Same Key": !!track.camelot && track.key === t.key,
    "Camelot Compatible": compatible(track.camelot,t.camelot)
  })[rule]));
  const distance = t => track.bpm && t.bpm ? Math.abs(track.bpm - t.bpm) : Infinity;
  matches.sort((a,b) => distance(a) - distance(b) || a.title.localeCompare(b.title));
  const summary = el("p", matches.length+" matching "+(matches.length === 1 ? "track" : "tracks"), "matchcount");
  summary.setAttribute("role","status");
  const deck = el("div",undefined,"audition");
  for (const t of matches) {
    const item = el("li",undefined,"candidate");
    const info = el("div",undefined,"candidateTitle");
    info.append(el("strong", t.title), el("span", [t.artist,t.genre].filter(Boolean).join(" · ")));
    const stats = el("div",undefined,"candidateStats");
    for (const value of [t.bpm ? t.bpm+" BPM" : "Unknown BPM", [t.camelot,t.key].filter(Boolean).join(" · "), t.energy+" energy"]) {
      stats.append(el("span",value));
    }
    const cue = el("button","▶ Preview","cue");
    cue.setAttribute("aria-label","Preview "+t.title);
    cue.onclick = () => {
      document.querySelectorAll("audio").forEach(audio=>audio.pause());
      const audio = el("audio");
      audio.controls = true; audio.src = "/audio/"+t.id;
      deck.replaceChildren(el("strong","Preview · "+t.title),audio);
      item.append(deck);
      audio.play().catch(()=>{});
    };
    item.append(info,stats,cue); list.append(item);
  }
  container.replaceChildren(summary,matches.length ? list : el("p","Try switching off a filter or importing more tracks.", "noMatches"));

}
async function edit(track, field, value) {
  try {
    const updated = await request("/api/tracks/"+track.id, {method:"PATCH",
      headers:{"Content-Type":"application/json"},body:JSON.stringify({[field]:value})});
    Object.assign(track,updated);
    if (!state.genres.includes(updated.genre)) state.genres.push(updated.genre);
    $("status").textContent = track.title+" moved to "+value+".";
  } catch (err) { error(err.message); }
  render();
}
function detail(track) {
  const box = el("section", undefined,"detail");
  const header = el("div", undefined, "matchHeader");
  header.append(el("h3","Matching Tracks"), el("span","For "+track.title));
  box.append(header);
  const controls = el("div",undefined,"matchOptions"), results = el("div");
  for (const rule of ["Same Energy","Same BPM","Same Key","Camelot Compatible"]) {
    const label = el("label"), input = el("input");
    input.type = "checkbox"; input.checked = state.matching.has(rule);
    input.onchange = () => {
      if (input.checked) state.matching.add(rule); else state.matching.delete(rule);
      matchList(track,results);
    };
    label.append(input,rule); controls.append(label);
  }
  matchList(track,results);
  box.append(controls,results);
  const editors = el("div",undefined,"matches");
  for (const [field,title,values] of [["genre","Genre folder",state.genres],["position","Set position",state.positions]]) {
    const label = el("label",title), select = el("select");
    options(select,values);
    if (field === "genre") select.add(new Option("＋ Custom folder…",""));
    select.value = track[field];
    select.onchange = () => {
      if (select.value) return edit(track,field,select.value);
      select.value = track.genre;
      state.customTrack = track.id; $("custom").value = ""; $("customDialog").showModal();
      $("custom").focus();
    };
    label.append(select); editors.append(label);
  }
  const player = el("audio"); player.controls = true; player.preload = "none"; player.src = "/audio/"+track.id;
  const tempo = el("div",undefined,"tempoTools");
  tempo.append(el("span",(track.bpm ? track.bpm+" BPM" : "Unknown BPM")+" · "+(track.bpmSource || "Earlier estimate")));
  if (track.bpmSource !== "rekordbox XML") {
    const recheck = el("button","Recheck BPM");
    recheck.onclick = async () => {
      recheck.disabled = true; recheck.textContent = "Analyzing…";
      try {
        Object.assign(track,await request("/api/tempo/"+track.id,{method:"POST"})); render();
      } catch (err) { error(err.message); recheck.disabled = false; recheck.textContent = "Recheck BPM"; }
    };
    tempo.append(recheck);
  }
  editors.append(player,tempo); box.append(editors,el("p",track.source+" · "+track.filename));
  return box;
}
function render() {
  document.querySelectorAll("[data-view]").forEach(b => b.setAttribute("aria-pressed", b.dataset.view === state.view));
  const folders = $("folders"); folders.replaceChildren();
  const field = state.view === "Genre" ? "genre" : "position";
  if (state.view !== "Library") {
    const grid = el("div",undefined,"foldergrid");
    for (const name of state.view === "Genre" ? state.genres : state.positions) {
      const button = el("button",name,"folder");
      button.setAttribute("aria-pressed", name === state.folder);
      button.append(el("span",state.tracks.filter(t=>t[field] === name).length));
      button.onclick = () => {state.folder = name; state.selected = ""; render();};
      grid.append(button);
    }
    folders.append(grid);
  }
  const key = $("key").value;
  options($("key"), [...new Set(state.tracks.map(t=>t.key))].sort(), "Any key");
  $("key").value = key;
  const visible = state.tracks.filter(t =>
    (!state.folder || t[field] === state.folder) &&
    (!$("bpm").value || t.bpm === Number($("bpm").value)) &&
    (!key || t.key === key) && (!$("energy").value || t.energy === $("energy").value));
  $("heading").textContent = state.folder || "All tracks";
  $("count").textContent = visible.length+" / "+state.tracks.length+" tracks";
  $("export").disabled = !state.tracks.length || state.importing;
  $("import").disabled = state.importing;
  const list = $("list"); list.replaceChildren();
  if (!visible.length) {
    const empty = el("div",undefined,"empty");
    empty.append(el("span",undefined,"disc"),el("h3",state.tracks.length ? "No tracks here" : "Import your first tracks"),
      el("p",state.tracks.length ? "Try another folder or adjust your filters." : "Choose music files or a folder to analyze BPM, key and energy."));
    list.append(empty);
  }
  for (const t of visible) {
    const row = el("button",undefined,"row");
    const title = el("strong",t.title,"title"); title.append(el("span",[t.artist,t.genre,t.position].filter(Boolean).join(" · ")));
    row.append(title,el("span",t.bpm ? t.bpm+" BPM" : "BPM unknown","metric"),
      el("span",[t.key,t.camelot].filter(Boolean).join(" · "),"metric"),el("span",t.energy+" energy","metric"));
    row.setAttribute("aria-expanded", state.selected === t.id);
    row.onclick = () => {
      state.selected = state.selected === t.id ? "" : t.id;
      state.matching = new Set(["Same Energy"]); render();
    };
    list.append(row);
    if (state.selected === t.id) list.append(detail(t));
  }
}
async function ingest(input) {
  const files = [...input.files].filter(f => f.type.startsWith("audio/") ||
    /\.(mp3|wav|wave|flac|m4a|aac|ogg|opus|aiff?|aifc|alac|wma|mka)$/i.test(f.name));
  input.value = ""; $("errors").replaceChildren();
  if (!files.length) { $("status").textContent = "No supported music files selected."; return; }
  state.importing = true; render(); let imported = 0, duplicates = 0;
  try {
    for (const [index,file] of files.entries()) {
      $("status").textContent = "Analyzing "+(index+1)+" of "+files.length+" · "+file.name;
      const args = new URLSearchParams({name:file.name,folder:(file.webkitRelativePath || "").split("/").slice(0,-1).join("/")});
      try {
        const result = await request("/api/import?"+args,{method:"PUT",body:file});
        if (result.duplicate) { duplicates++; continue; }
        state.tracks.push(result); imported++; render();
      } catch (err) { error(file.name+" — "+err.message); }
    }
  } finally {
    try { Object.assign(state,await request("/api/library")); } catch (err) { error(err.message); }
    state.importing = false; render();
    $("status").textContent = "Imported "+imported+" of "+files.length+" tracks. Skipped "+duplicates+" duplicates.";
  }
}
$("chooseXml").onclick = () => { $("importDialog").close(); $("xml").click(); };
$("xml").onchange = async () => {
  const file = $("xml").files[0]; $("xml").value = "";
  if (!file) return;
  try {
    state.importing = true; render(); $("status").textContent = "Reading rekordbox tempos…";
    const data = await request("/api/rekordbox",{method:"POST",body:file});
    Object.assign(state,await request("/api/library"));
    $("status").textContent = "Applied rekordbox BPM to "+data.matched+" tracks. Matched by filename and file size.";
  } catch (err) { error(err.message); $("status").textContent = "Could not import rekordbox tempos."; }
  finally { state.importing = false; render(); }
};
$("import").onclick = () => $("importDialog").showModal();
$("export").onclick = () => $("exportDialog").showModal();
$("layout").onchange = () => { $("download").href = "/api/export?layout="+$("layout").value; };
$("download").onclick = () => $("exportDialog").close();
for (const [button,input] of [["chooseFolder","directory"],["chooseFiles","files"]]) {
  $(button).onclick = () => { $("importDialog").close(); $(input).click(); };
  $(input).onchange = () => ingest($(input));
}
document.querySelectorAll(".dismiss").forEach(b=>b.onclick = () => b.closest("dialog").close());
document.querySelectorAll("[data-view]").forEach(b => b.onclick = () => {
  state.view = b.dataset.view; state.selected = "";
  state.folder = state.view === "Genre" ? state.genres[0] : state.view === "Position" ? state.positions[0] : "";
  render();
});
$("customForm").onsubmit = e => {
  e.preventDefault(); const track = state.tracks.find(t=>t.id === state.customTrack);
  $("customDialog").close(); edit(track,"genre",$("custom").value);
};
options($("energy"),["Low","Medium","High"],"Any energy");
for (const id of ["bpm","energy","key"]) $(id).oninput = render;
$("reset").onclick = () => { for (const id of ["bpm","energy","key"]) $(id).value = ""; render(); };
request("/api/library").then(data=>{Object.assign(state,data);render();}).catch(err=>error(err.message));
