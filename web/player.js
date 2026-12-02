"use strict";
const player = (() => {
  const get = id => document.getElementById(id);
  const audio = get("deckAudio"), dock = get("playerDock"), seek = get("seek");
  const canvas = get("envelope"), pen = canvas.getContext("2d");
  const channel = typeof BroadcastChannel === "function" ? new BroadcastChannel("djmusic-playback") : null;
  let track = null, peaks = [], controller = null;
  if (channel) channel.onmessage = () => audio.pause();

  function clock(seconds) {
    const whole = Math.floor(seconds || 0);
    return Math.floor(whole/60)+":"+String(whole%60).padStart(2,"0");
  }
  function draw() {
    if (!track) return;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    const scale = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(w*scale) || canvas.height !== Math.round(h*scale)) {
      canvas.width = Math.round(w*scale); canvas.height = Math.round(h*scale);
    }
    pen.setTransform(scale,0,0,scale,0,0);
    pen.clearRect(0,0,w,h);
    const fraction = audio.duration > 0 ? audio.currentTime/audio.duration : 0;
    const bars = Math.max(1, Math.floor(w/4));
    for (let i=0; i<bars; i++) {
      const height = Math.max(2,(peaks[Math.floor(i*peaks.length/bars)] || 0)*(h-4));
      pen.fillStyle = i/bars < fraction ? "#c2f46c" : "#73866d";
      pen.fillRect(i*w/bars,(h-height)/2,Math.max(1,w/bars-1),height);
    }
    pen.fillStyle = "#f5ffe9";
    pen.fillRect(Math.min(w-2,fraction*w),0,2,h);
  }
  function timeline() {
    if (!track) return;
    const ready = Number.isFinite(audio.duration) && audio.duration > 0;
    seek.disabled = !ready;
    seek.value = ready ? 1000*audio.currentTime/audio.duration : 0;
    get("elapsed").textContent = clock(audio.currentTime);
    get("duration").textContent = clock(ready ? audio.duration : track.duration);
    seek.setAttribute("aria-valuetext",get("elapsed").textContent+" of "+get("duration").textContent);
    draw();
  }
  function label(button) {
    const active = button.dataset.track === track?.id && !audio.paused;
    button.textContent = active ? "Ⅱ" : "▶";
    const action = (active ? "Pause " : "Play ")+button.dataset.title;
    button.setAttribute("aria-label",action);
    button.title = action;
    button.classList.toggle("activeCue",active);
  }
  function sync() {
    document.querySelectorAll("button[data-track]").forEach(label);
    get("transport").textContent = audio.paused ? "▶" : "Ⅱ";
    get("transport").setAttribute("aria-label",(audio.paused ? "Play " : "Pause ")+(track?.title || "track"));
  }
  async function loadWave(id) {
    controller?.abort();
    controller = new AbortController();
    try {
      const response = await fetch("/api/waveform/"+id,{signal:controller.signal});
      if (!response.ok) throw new Error();
      const values = await response.json();
      if (track?.id === id) { peaks = values; draw(); }
    } catch (err) {
      if (err.name !== "AbortError" && track?.id === id && !audio.error)
        get("deckMessage").textContent = "Waveform unavailable · timeline still seekable";
    }
  }
  function start(t) {
    if (track?.id !== t.id) {
      track = t; peaks = [];
      get("deckMessage").textContent = "";
      audio.src = "/audio/"+t.id;
      get("nowTitle").textContent = t.title;
      get("nowMeta").textContent = [t.artist,t.bpm && t.bpm+" BPM",t.camelot].filter(Boolean).join(" · ");
      dock.hidden = false; document.body.classList.add("withPlayer");
      timeline(); loadWave(t.id);
    }
    audio.play().catch(err => {
      if (err.name !== "AbortError" && track?.id === t.id) get("deckMessage").textContent = "Playback unavailable for this track.";
    });
  }
  function toggle(t) {
    if (track?.id === t.id && !audio.paused) audio.pause();
    else start(t);
  }
  get("transport").onclick = () => { if (track) toggle(track); };
  seek.oninput = () => { if (!seek.disabled) audio.currentTime = audio.duration*Number(seek.value)/1000; };
  get("volume").oninput = e => { audio.volume = Number(e.target.value); };
  audio.addEventListener("play",()=>{channel?.postMessage("play");sync();});
  for (const type of ["pause","ended","emptied"]) audio.addEventListener(type,sync);
  for (const type of ["timeupdate","durationchange","loadedmetadata","seeked"]) audio.addEventListener(type,timeline);
  audio.addEventListener("error",()=>{if (track) get("deckMessage").textContent = "This browser could not play the audio.";sync();});
  new ResizeObserver(draw).observe(canvas);
  return {
    start,
    playingOther: t => !!track && track.id !== t.id && !audio.paused,
    button(t) {
      const b = document.createElement("button"); b.className = "cue playCue";
      b.dataset.track = t.id; b.dataset.title = t.title;
      b.onclick = () => toggle(t); label(b); return b;
    },
    remove(ids) {
      if (!track || (ids && !ids.includes(track.id))) return;
      track = null; peaks = []; controller?.abort();
      audio.pause(); audio.removeAttribute("src"); audio.load();
      dock.hidden = true; document.body.classList.remove("withPlayer"); sync();
    }
  };
})();
