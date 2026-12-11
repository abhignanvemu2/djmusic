"use strict";
const $ = id => document.getElementById(id);
const state = {tracks: [], genres: [], positions: [], view: "Library", folder: "", selected: "",
  matching: new Set(["Same Energy"]), importing: false, customTrack: "", page: 1, matchPage: 1, loading: true};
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
function energyLabel(track) {
  return Number.isInteger(track.energyScore) ? "Energy "+track.energyScore+"/10" :
    (track.energy || "Unknown")+" · score pending";
}
function compatible(a,b) {
  if (!a || !b) return false;
  const x = Number(a.slice(0,-1)), y = Number(b.slice(0,-1));
  return x === y || (a.at(-1) === b.at(-1) && [1,11].includes(Math.abs(x-y)));
}
function pageControls(total, size, page, change) {
  const pages = Math.ceil(total/size), group = el("div",undefined,"pager");
  if (pages <= 1) return group;
  for (const [text,target] of [["Previous",page-1],["Next",page+1]]) {
    if (text === "Next") group.append(el("span","Page "+page+" of "+pages));
    const button = el("button",text);
    button.disabled = target < 1 || target > pages;
    button.onclick = () => change(target);
    group.append(button);
  }
  return group;
}
function matchList(track, container) {
  const list = el("ul", undefined, "matchlist");
  const matches = state.tracks.filter(t => t.id !== track.id && [...state.matching].every(rule => ({
    "Same Energy": Number.isInteger(track.energyScore) && track.energyScore === t.energyScore,
    "Same BPM": track.bpm != null && track.bpm === t.bpm,
    "Same Key": !!track.camelot && track.key === t.key,
    "Camelot Compatible": compatible(track.camelot,t.camelot)
  })[rule]));
  const distance = t => track.bpm && t.bpm ? Math.abs(track.bpm - t.bpm) : Infinity;
  matches.sort((a,b) => distance(a) - distance(b) || a.title.localeCompare(b.title));
  const summary = el("p", matches.length+" matching "+(matches.length === 1 ? "track" : "tracks"), "matchcount");
  summary.setAttribute("role","status");
  state.matchPage = Math.min(state.matchPage, Math.max(1, Math.ceil(matches.length/10)));
  for (const t of matches.slice((state.matchPage-1)*10,state.matchPage*10)) {
    const item = el("li",undefined,"candidate");
    const info = el("div",undefined,"candidateTitle");
    info.append(el("strong", t.title), el("span", [t.artist,t.genre].filter(Boolean).join(" · ")));
    const stats = el("div",undefined,"candidateStats");
    for (const value of [t.bpm ? t.bpm+" BPM" : "Unknown BPM", [t.camelot,t.key].filter(Boolean).join(" · "), energyLabel(t)]) {
      stats.append(el("span",value));
    }
    const cue = player.button(t);
    item.append(info,stats,cue); list.append(item);
  }
  container.replaceChildren(summary,matches.length ? list : el("p","Try switching off a filter or importing more tracks.", "noMatches"));
  container.append(pageControls(matches.length,10,state.matchPage,page=>{state.matchPage=page;matchList(track,container);}));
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
  if (!Number.isInteger(track.energyScore)) box.append(el("p","Use Score existing tracks to enable Same Energy matching for this song."));
  const controls = el("div",undefined,"matchOptions"), results = el("div");
  for (const rule of ["Same Energy","Same BPM","Same Key","Camelot Compatible"]) {
    const label = el("label"), input = el("input");
    input.type = "checkbox"; input.checked = state.matching.has(rule);
    input.onchange = () => {
      if (input.checked) state.matching.add(rule); else state.matching.delete(rule);
      state.matchPage = 1; matchList(track,results);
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
  editors.append(tempo); box.append(editors,el("p",(track.positionReason || "Earlier set suggestion")+" · "+track.source+" · "+track.filename));
  return box;
}
const markedTracks = new Set();
function syncSelection(visible) {
  const all = $("selectAll");
  const selectedVisible = visible.filter(t=>markedTracks.has(t.id)).length;
  all.checked = visible.length > 0 && selectedVisible === visible.length;
  all.indeterminate = selectedVisible > 0 && !all.checked;
  all.disabled = !visible.length || state.importing;
  $("selectionCount").textContent = markedTracks.size+" selected";
  $("bulkMove").disabled = !markedTracks.size || state.importing;
  $("deselect").disabled = !markedTracks.size;
}
function showFolders() {
  const genre = $("moveField").value === "genre";
  options($("moveFolder"),genre ? state.genres : state.positions,"Choose a folder");
  if (genre) $("moveFolder").add(new Option("Create genre folder…","/new"));
  $("moveFolder").value = "";
  updateDestination();
}
function updateDestination() {
  const custom = $("moveFolder").value === "/new";
  $("newFolderLabel").hidden = !custom;
  $("newFolder").required = custom;
  $("applyMove").disabled = !$("moveFolder").value;
}
$("moveField").onchange = showFolders;
$("moveFolder").onchange = updateDestination;
$("bulkMove").onclick = () => {
  $("moveHeading").textContent = "Move "+markedTracks.size+" selected";
  $("moveField").value = state.view === "Position" ? "position" : "genre";
  $("newFolder").value = ""; $("moveError").textContent = "";
  showFolders(); $("moveDialog").showModal();
};
$("deselect").onclick = () => {markedTracks.clear(); render();};
$("moveForm").onsubmit = async event => {
  event.preventDefault();
  const field = $("moveField").value;
  const folder = $("moveFolder").value === "/new" ? $("newFolder").value.trim() : $("moveFolder").value;
  const ids = [...markedTracks];
  $("applyMove").disabled = true; $("moveError").textContent = "";
  try {
    const updated = await request("/api/move?"+new URLSearchParams({field,folder}),{method:"POST",body:JSON.stringify(ids)});
    const byId = new Map(updated.map(t=>[t.id,t]));
    state.tracks = state.tracks.map(t=>byId.get(t.id) || t);
    const destination = updated[0][field];
    if (field === "genre" && !state.genres.includes(destination)) state.genres.push(destination);
    markedTracks.clear(); $("moveDialog").close();
    $("status").textContent = "Moved "+updated.length+" tracks to "+destination+".";
    render();
  } catch (err) { $("moveError").textContent = err.message; }
  finally { updateDestination(); }
};
const boardPages = new Map();
let generated = [];
let exportPlaylist = false;
function render() {
  document.querySelectorAll("[data-view]").forEach(b => b.setAttribute("aria-pressed", b.dataset.view === state.view));
  const folders = $("folders"); folders.replaceChildren();
  const field = state.view === "Genre" ? "genre" : "position";
  const key = $("key").value;
  options($("key"), [...new Set(state.tracks.map(t=>t.key))].sort(), "Any key");
  $("key").value = key;
  const query = $("search").value.trim().toLocaleLowerCase();
  const visible = state.tracks.filter(t =>
    (!query || [t.title,t.artist,t.filename].some(v=>v?.toLocaleLowerCase().includes(query))) &&
    (!$("bpm").value || t.bpm === Number($("bpm").value)) &&
    (!key || t.key === key) && (!$("energy").value || t.energyScore === Number($("energy").value)));
  const visibleIds = new Set(visible.map(t=>t.id));
  const liveIds = new Set(state.tracks.map(t=>t.id));
  for (const id of markedTracks) if (!liveIds.has(id)) markedTracks.delete(id);
  $("bulkTools").hidden = !state.tracks.length;
  syncSelection(visible);
  $("selectAll").onchange = () => {
    if ($("selectAll").checked) for (const id of visibleIds) markedTracks.add(id);
    else for (const id of visibleIds) markedTracks.delete(id);
    render();
  };
  if (state.view === "Position") visible.sort((a,b) =>
    state.positions.indexOf(a.position) - state.positions.indexOf(b.position) ||
    (a.position === "Opening" ? byOpening(a,b) : a.title.localeCompare(b.title)));
  $("heading").textContent = ({Genre:"Genre folders",Position:"Set positions",Playlist:"Generate playlist"})[state.view] || "All tracks";
  const folderTotal = state.tracks.length;
  $("count").textContent = visible.length+" / "+folderTotal+" tracks";
  $("export").disabled = !state.tracks.length || state.importing || (state.view === "Playlist" && !generated.length);
  $("import").disabled = state.importing || state.loading;
  $("activity").hidden = !(state.loading || state.importing);
  if (state.importing && !$("progress").hasAttribute("value")) $("activityText").textContent = "Working…";
  $("scoreEnergy").hidden = !state.tracks.length;
  $("scoreEnergy").disabled = state.importing;
  for (const id of ["starter","classify","clearLibrary"]) $(id).disabled = $("export").disabled;
  const list = $("list"); list.replaceChildren();
  $("pages").replaceChildren();
  if (state.view === "Genre" || state.view === "Position") { renderBoard(list,visible,field); return; }
  if (state.view === "Playlist") { renderPlanner(list,visible); return; }
  if (!visible.length) {
    const empty = el("div",undefined,"empty");
    empty.append(el("span",undefined,"disc"),el("h3",state.tracks.length ? "No tracks here" : "Import your first tracks"),
      el("p",state.tracks.length ? (folderTotal ? "Clear filters to see the tracks in this view." : "No tracks are assigned to this folder.") : "Choose music files or a folder to analyze BPM, key and energy."));
    list.append(empty);
  }
  state.page = Math.min(state.page, Math.max(1, Math.ceil(visible.length/25)));
  $("pages").replaceChildren(pageControls(visible.length,25,state.page,page=>{state.page=page;render();}));
  for (const t of visible.slice((state.page-1)*25,state.page*25)) appendTrack(list,t,visible);
}
function appendTrack(list,t,visible,draggable=false) {
    const row = el("button",undefined,"row");
    const title = el("strong",t.title,"title"); title.append(el("span",[t.artist,t.genre,t.position].filter(Boolean).join(" · ")));
    if (state.view === "Position") title.append(el("span",t.positionReason || "Recheck to see the reason for this placement."));
    row.append(title,el("span",t.bpm ? t.bpm+" BPM" : "BPM unknown","metric"),
      el("span",[t.key,t.camelot].filter(Boolean).join(" · "),"metric"),el("span",energyLabel(t),"metric"));
    row.setAttribute("aria-expanded", state.selected === t.id);
    row.onclick = () => {
      state.matchPage = 1; state.selected = state.selected === t.id ? "" : t.id;
      state.matching = new Set(["Same Energy"]); render();
    };
    const line = el("div",undefined,"trackLine");
    const checkbox = el("input",undefined,"trackCheck");
    checkbox.type = "checkbox"; checkbox.checked = markedTracks.has(t.id);
    checkbox.disabled = state.importing;
    checkbox.setAttribute("aria-label","Select "+t.title);
    checkbox.onchange = () => {
      if (checkbox.checked) markedTracks.add(t.id); else markedTracks.delete(t.id);
      if (draggable) render(); else syncSelection(visible);
    };
    if (draggable && !state.importing) {
      line.draggable = true;
      line.ondragstart = event => {
        const ids = markedTracks.has(t.id) ? [...markedTracks] : [t.id];
        event.dataTransfer.setData("application/x-djmusic-tracks", JSON.stringify(ids));
        event.dataTransfer.effectAllowed = "move";
      };
    }
    line.append(player.button(t),row,checkbox); list.append(line);
    if (state.selected === t.id) list.append(detail(t));
}
async function ingest(input) {
  const files = [...input.files].filter(f => f.type.startsWith("audio/") ||
    /\.(mp3|wav|wave|flac|m4a|aac|ogg|opus|aiff?|aifc|alac|wma|mka)$/i.test(f.name));
  input.value = ""; $("errors").replaceChildren();
  if (!files.length) { $("status").textContent = "No supported music files selected."; return; }
  let next = 0, completed = 0, imported = 0, duplicates = 0, failed = 0;
  const progress = $("progress");
  progress.max = files.length; progress.value = 0;
  const update = () => {
    progress.value = completed;
    $("activityText").textContent = completed+" / "+files.length+" processed · "+imported+" added · "+duplicates+" duplicates · "+failed+" failed";
  };
  state.importing = true; render(); update();
  async function worker() {
    while (next < files.length) {
      const file = files[next++];
      const args = new URLSearchParams({name:file.name,folder:(file.webkitRelativePath || "").split("/").slice(0,-1).join("/")});
      try {
        const track = await request("/api/import?"+args,{method:"PUT",body:file});
        if (track.duplicate) duplicates++;
        else { state.tracks.push(track); imported++; }
      } catch (err) { failed++; error(file.name+" — "+err.message); }
      completed++; update();
      if (completed === 1 || completed%10 === 0) render();
    }
  }
  try {
    await Promise.all([worker(),worker()]);
    Object.assign(state,await request("/api/library"));
  } catch (err) { error(err.message); }
  finally {
    $("status").textContent = $("activityText").textContent;
    progress.removeAttribute("value"); state.importing = false; render();
  }
}
$("chooseXml").onclick = () => { $("importDialog").close(); $("xml").click(); };
$("xml").onchange = async () => {
  const file = $("xml").files[0]; $("xml").value = "";
  if (!file) return;
  try {
    state.importing = true; render(); $("status").textContent = "Reading rekordbox BPM and cue points…";
    const data = await request("/api/rekordbox",{method:"POST",body:file});
    Object.assign(state,await request("/api/library"));
    $("status").textContent = "Imported rekordbox metadata for "+data.matched+" tracks. Matched by filename and file size.";
  } catch (err) { error(err.message); $("status").textContent = "Could not import rekordbox metadata."; }
  finally { state.importing = false; render(); }
};
$("import").onclick = () => $("importDialog").showModal();
function openExport(playlist=false) {
  exportPlaylist = playlist;
  const tracks = playlist ? generated : state.tracks;
  $("layout").disabled = playlist;
  $("exportDescription").textContent = playlist ? "Save the ordered playlist without clearing your library." : "Save the ZIP to finish this set. DJMusic then clears the exported tracks from this library.";
  $("cueNotice").textContent = tracks.filter(t=>t.cuePoints?.length).length+" / "+tracks.length+" tracks have imported cues. Missing cues are not fabricated. Import a rekordbox XML first if needed.";
  $("download").textContent = playlist ? "Save playlist ZIP" : "Save ZIP and clear tracks";
  $("exportDialog").showModal();
}
$("export").onclick = () => openExport(state.view === "Playlist" && generated.length > 0);
function byOpening(a,b) {
  return (a.openingRank ?? 2) - (b.openingRank ?? 2) || a.title.localeCompare(b.title);
}
$("starter").onclick = () => {
  const first = state.tracks.filter(t=>t.position === "Opening").sort(byOpening)[0];
  state.page = 1; state.matchPage = 1; state.view = "Position"; state.folder = "Opening"; state.selected = first?.id || "";
  for (const id of ["search","bpm","key","energy"]) $(id).value = "";
  state.matching = new Set(["Same Energy"]);
  render();
  $("status").textContent = first ? "Try "+first.title+" first. "+(first.positionReason || "Recheck the library for updated suggestions.") :
    "No opening tracks suggested. Recheck older tracks or assign an opener after listening.";
  document.querySelector(".row[aria-expanded=true]")?.scrollIntoView({block:"center"});
};
$("classify").onclick = () => recheck(false);
$("scoreEnergy").onclick = () => recheck(true);
async function recheck(energyOnly) {
  if (!energyOnly && !confirm("Recheck genre, energy and set position for all tracks? Earlier versions did not record manual set-position edits, so those positions may change.")) return;
  state.importing = true; render();
  let done = 0;
  try {
    const tracks = [...state.tracks];
    const endpoint = energyOnly ? "/api/energy/" : "/api/classify/";
    for (const [i,t] of tracks.entries()) {
      $("status").textContent = "Rechecking "+(i+1)+" of "+tracks.length+" · "+t.title;
      try { Object.assign(t,await request(endpoint+t.id,{method:"POST"})); done++; }
      catch (err) { error(t.title+" — "+err.message); }
    }
    $("status").textContent = energyOnly ? "Energy scored for "+done+" of "+tracks.length+" tracks." : "Rechecked "+done+" of "+tracks.length+" tracks. "+
      state.tracks.filter(t=>t.position === "Opening").length+" in Opening.";
  } finally { state.importing = false; render(); }
}
async function clearTracks(ids) {
  await request(ids ? "/api/clear-exported" : "/api/reset", {method:"POST",body:ids ? JSON.stringify(ids) : null});
  player.remove(ids);
  state.tracks = ids ? state.tracks.filter(t=>!ids.includes(t.id)) : [];
  generated = []; markedTracks.clear();
  state.selected = ""; state.view = "Library"; state.folder = "";
  for (const id of ["search","bpm","key","energy"]) $(id).value = "";
  Object.assign(state,await request("/api/library"));
}
$("clearLibrary").onclick = async () => {
  if (!confirm("Remove all imported songs and their assignments from DJMusic? Your original music folder stays on your drive.")) return;
  state.importing = true; render();
  try { await clearTracks(null); $("status").textContent = "Library cleared."; }
  catch (err) { error(err.message); }
  finally { state.importing = false; render(); }
};
let downloadedIds = [];
$("saved").onclick = async () => {
  $("saved").disabled = true;
  try {
    await clearTracks(downloadedIds); $("savedDialog").close();
    $("status").textContent = "Exported tracks cleared.";
  } catch (err) { error(err.message); }
  finally { $("saved").disabled = false; render(); }
};
$("download").onclick = async () => {
  const isPlaylist = exportPlaylist;
  const layout = isPlaylist ? "playlist" : $("layout").value, name = "DJMusic-"+layout+".zip";
  const ids = (isPlaylist ? generated : state.tracks).map(t=>t.id);
  const cues = $("exportCues").value;
  $("exportDialog").close(); state.importing = true; render();
  try {
    const handle = window.showSaveFilePicker ? await window.showSaveFilePicker({suggestedName:name,
      types:[{description:"ZIP archive",accept:{"application/zip":[".zip"]}}]}) : null;
    $("status").textContent = "Preparing ZIP for "+ids.length+" tracks…";
    const response = await fetch("/api/export?"+new URLSearchParams({layout,cues}),{method:"POST",body:JSON.stringify(ids)});
    if (!response.ok) throw new Error("Export failed. Your tracks are still available.");
    if (handle) {
      await response.body.pipeTo(await handle.createWritable());
      if (!isPlaylist) await clearTracks(ids);
      $("status").textContent = isPlaylist ? "Playlist ZIP saved." : "ZIP saved. Exported tracks cleared.";
    } else {
      const url = URL.createObjectURL(await response.blob());
      const link = el("a"); link.href = url; link.download = name;
      document.body.append(link); link.click(); link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),60000);
      if (!isPlaylist) { downloadedIds = ids; $("savedDialog").showModal(); }
      $("status").textContent = isPlaylist ? "Playlist download started." : "Download started. Confirm once the ZIP is saved.";
    }
  } catch (err) {
    $("status").textContent = err.name === "AbortError" ? "Export canceled." : "Could not complete export and cleanup.";
    if (err.name !== "AbortError") error(err.message);
  } finally { state.importing = false; render(); }
};
for (const [button,input] of [["chooseFolder","directory"],["chooseFiles","files"]]) {
  $(button).onclick = () => { $("importDialog").close(); $(input).click(); };
  $(input).onchange = () => ingest($(input));
}
document.querySelectorAll(".dismiss").forEach(b=>b.onclick = () => b.closest("dialog").close());
document.querySelectorAll("[data-view]").forEach(b => b.onclick = () => {
  state.page = 1; state.view = b.dataset.view; state.selected = "";
  state.folder = "";
  render();
});
$("customForm").onsubmit = e => {
  e.preventDefault(); const track = state.tracks.find(t=>t.id === state.customTrack);
  $("customDialog").close(); edit(track,"genre",$("custom").value);
};
options($("energy"),Array.from({length:10},(_,i)=>String(i+1)),"Any energy");
for (const id of ["search","bpm","energy","key"]) $(id).oninput = () => {state.page=1; boardPages.clear(); if(state.view==="Playlist")generated=[]; render();};
$("reset").onclick = () => { state.page=1; if(state.view==="Playlist")generated=[]; for (const id of ["bpm","energy","key"]) $(id).value = ""; render(); };
request("/api/library").then(data=>Object.assign(state,data)).catch(err=>error(err.message)).finally(()=>{state.loading=false;render();});

async function dropTracks(ids,field,folder) {
  if (state.importing || !ids.length) return;
  state.importing = true; render();
  try {
    const updated = await request("/api/move?"+new URLSearchParams({field,folder}),{method:"POST",body:JSON.stringify(ids)});
    const byId = new Map(updated.map(t=>[t.id,t]));
    state.tracks = state.tracks.map(t=>byId.get(t.id)||t);
    markedTracks.clear();
    $("status").textContent = "Moved "+updated.length+" tracks to "+folder+".";
  } catch(err) { error(err.message); }
  finally { state.importing=false; render(); }
}
function renderBoard(list,visible,field) {
  const grid = el("div",undefined,"trackBoard");
  for (const folder of field==="genre" ? state.genres : state.positions) {
    const tracks = visible.filter(t=>t[field]===folder);
    const block = el("section",undefined,"trackBlock");
    const header = el("div",undefined,"blockHeader");
    const select = el("input"); select.type="checkbox";
    select.setAttribute("aria-label","Select all "+folder+" tracks");
    const selected = tracks.filter(t=>markedTracks.has(t.id)).length;
    select.checked=tracks.length>0 && selected===tracks.length;
    select.indeterminate=selected>0 && selected<tracks.length;
    select.disabled=!tracks.length || state.importing;
    select.onchange=()=>{for(const t of tracks) select.checked?markedTracks.add(t.id):markedTracks.delete(t.id); render();};
    header.append(select,el("h3",folder),el("span",tracks.length+" tracks"));
    block.append(header);
    block.ondragover=e=>{if(!state.importing && e.dataTransfer.types.includes("application/x-djmusic-tracks")){e.preventDefault();e.dataTransfer.dropEffect="move";block.classList.add("dropTarget");}};
    block.ondragleave=e=>{if(!block.contains(e.relatedTarget))block.classList.remove("dropTarget");};
    block.ondrop=e=>{e.preventDefault();block.classList.remove("dropTarget");try{const ids=JSON.parse(e.dataTransfer.getData("application/x-djmusic-tracks"));if(Array.isArray(ids))dropTracks(ids,field,folder);}catch{}};
    const pageKey=field+":"+folder;
    let page=Math.min(boardPages.get(pageKey)||1,Math.max(1,Math.ceil(tracks.length/8)));
    const activeIndex=tracks.findIndex(t=>t.id===state.selected);
    if(activeIndex>=0 && state.folder===folder){page=Math.floor(activeIndex/8)+1;state.folder="";}
    if(!tracks.length)block.append(el("p","Drop tracks here","dropHint"));
    for(const t of tracks.slice((page-1)*8,page*8))appendTrack(block,t,visible,true);
    block.append(pageControls(tracks.length,8,page,p=>{boardPages.set(pageKey,p);render();}));
    grid.append(block);
  }
  list.append(grid);
}
const planner = {curve:"journey",count:15,genre:"",bpmJump:6,harmonic:true};
function plotCurve(values,actual=[]) {
  const ns="http://www.w3.org/2000/svg", svg=document.createElementNS(ns,"svg");
  svg.setAttribute("viewBox","0 0 320 130");svg.setAttribute("role","img");svg.setAttribute("aria-label","Energy from 1 to 10 over track order");
  const add=(tag,attrs)=>{const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);svg.append(n);return n;};
  for(const y of [1,5,10]){const yy=112-(y-1)*10;add("line",{x1:25,x2:310,y1:yy,y2:yy,stroke:"currentColor",opacity:".15"});add("text",{x:3,y:yy+4,fill:"currentColor","font-size":10}).textContent=y;}
  const points=arr=>arr.map((v,i)=>(25+i*285/Math.max(1,arr.length-1))+","+(112-(v-1)*10)).join(" ");
  add("polyline",{points:points(values),fill:"none",stroke:"#9b83ff","stroke-width":3,"stroke-linejoin":"round"});
  if(actual.length)add("polyline",{points:points(actual),fill:"none",stroke:"#4bd8ad","stroke-width":2,"stroke-dasharray":"5 3"});
  return svg;
}
function renderPlanner(list,visible) {
  generated=generated.map(t=>state.tracks.find(x=>x.id===t.id)).filter(Boolean);
  const curves=el("div",undefined,"curveGrid");
  for(const [id,curve] of Object.entries(DJPlaylist.curves)){
    const card=el("button",undefined,"curveCard");card.type="button";card.setAttribute("aria-pressed",planner.curve===id);
    card.append(el("strong",curve.name),plotCurve(curve.values));card.onclick=()=>{planner.curve=id;generated=[];render();};curves.append(card);
  }
  list.append(el("p","Choose a target energy curve. Purple = target; green = actual. Built-in shapes are DJ-programming templates; import measured reference data to use a real set curve."),curves);
  const reference=el("label","Import measured reference curve (CSV: energy column, 1–10)");
  const csv=el("input");csv.type="file";csv.accept=".csv,text/csv";csv.onchange=async()=>{try{const values=DJPlaylist.readCurve(await csv.files[0].text());DJPlaylist.curves.reference={name:"Imported reference",values};planner.curve="reference";generated=[];render();}catch(err){error(err.message);}};reference.append(csv);list.append(reference);
  const controls=el("div",undefined,"plannerControls");
  const input=(title,field,type,min,max)=>{const label=el("label",title),n=el("input");n.type=type;n.min=min;n.max=max;n.value=planner[field];n.onchange=()=>{planner[field]=Math.min(max,Math.max(min,Number(n.value)||min));n.value=planner[field];generated=[];render();};label.append(n);controls.append(label);};
  input("Track count","count","number",1,1000);input("Preferred BPM change","bpmJump","number",0,30);
  const genre=el("label","Genre"),select=el("select");options(select,state.genres,"All genres");select.value=planner.genre;select.onchange=()=>{planner.genre=select.value;generated=[];render();};genre.append(select);controls.append(genre);
  const h=el("label","Prefer harmonic mixes"),check=el("input");check.type="checkbox";check.checked=planner.harmonic;check.onchange=()=>{planner.harmonic=check.checked;generated=[];render();};h.prepend(check);controls.append(h);
  const generate=el("button","Generate playlist","primary");
  generate.disabled=state.importing;generate.onclick=()=>{generated=DJPlaylist.generate(visible.filter(t=>!planner.genre||t.genre===planner.genre),planner);render();};
  controls.append(generate);list.append(controls);
  if(!generated.length){list.append(el("p","Generate from the current library filters. Tracks without a 1–10 score are excluded."));return;}
  const values=generated.map((_,i)=>DJPlaylist.target(planner.curve,i/Math.max(1,generated.length-1)));
  list.append(plotCurve(values,generated.map(t=>t.energyScore)));
  const save=el("button","Export generated playlist","primary");save.onclick=()=>openExport(true);save.disabled=state.importing;list.append(save);
  list.append(el("p",generated.length+" tracks · "+(generated.length<planner.count?"Not enough scored tracks for requested count. ":"")+"Review transitions before playing."));
  const result=el("ol",undefined,"playlistResults");
  for(const [i,t] of generated.entries()){
    const li=el("li"),prev=generated[i-1], warning=prev && ((prev.bpm&&t.bpm&&Math.abs(prev.bpm-t.bpm)>planner.bpmJump)|| (planner.harmonic&&!DJPlaylist.compatible(prev.camelot,t.camelot)));
    li.append(player.button(t),el("span",t.title+" · "+(t.bpm||"?")+" BPM · "+(t.camelot||"?")+" · "+energyLabel(t)+(warning?" · Review transition":"")));result.append(li);
  }list.append(result);
}
