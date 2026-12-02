const {test} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

test("view changes keep one transport and seeking and switching use that transport", async () => {
  class Element extends EventTarget {
    dataset = {}; children = []; value = ""; paused = true; duration = 180; currentTime = 0;
    classList = {toggle(){}, add(){}, remove(){}};
    append(...nodes) {this.children.push(...nodes);}
    add(option) {this.append(option);}
    replaceChildren(...nodes) {this.children = nodes;}
    getContext() {return {};}
    setAttribute(name,value) {this[name] = value;}
    play() {this.paused = false; this.dispatchEvent(new Event("play")); return Promise.resolve();}
    pause() {this.paused = true; this.dispatchEvent(new Event("pause"));}
  }
  const nodes = new Map();
  const tracks = ["one","two"].map(id=>({id,title:id,duration:180,genre:"Techno",energy:"High",position:id === "one" ? "Peak Time" : "Closing"}));
  const view = new Element(); view.dataset.view = "Genre";
  const document = {
    body:new Element(), createElement:()=>new Element(),
    querySelectorAll:selector=>selector === "[data-view]" ? [view] : [],
    getElementById(id) {if (!nodes.has(id)) nodes.set(id,new Element()); return nodes.get(id);}
  };
  const ctx = vm.createContext({
    document, AbortController, Option:Element, ResizeObserver:class {observe(){}},
    fetch:async url=>({ok:true,json:async()=>url === "/api/library" ?
      {tracks, genres:["Techno"], positions:["Opening","Peak Time","Closing"]} : [.4,.8]})
  });
  for (const name of ["player.js","app.js"])
    vm.runInContext(readFileSync(path.join(__dirname,"../web",name),"utf8"),ctx);
  await new Promise(resolve=>setImmediate(resolve));
  const list = nodes.get("list"), audio = nodes.get("deckAudio");
  list.children[0].children[0].onclick();
  assert.equal(audio.src,"/audio/one");
  audio.currentTime = 37;
  for (const expanded of [true,false]) {
    list.children[1].children[1].onclick();
    assert.equal(list.children[1].children[1]["aria-expanded"],expanded);
    assert.equal(audio.src,"/audio/one");
    assert.equal(audio.paused,false);
    assert.equal(audio.currentTime,37);
  }
  view.onclick();
  vm.runInContext("state.importing=true; render();",ctx);
  assert.equal(audio.currentTime,37); assert.equal(audio.paused,false);
  list.children[1].children[0].onclick();
  assert.equal(audio.src,"/audio/two");
  nodes.get("seek").value = 500; nodes.get("seek").oninput();
  assert.equal(audio.currentTime,90);
  view.dataset.view = "Position"; view.onclick();
  assert.equal(nodes.get("heading").textContent,"All positions");
  assert.equal(list.children.length,2);
  const folders = () => nodes.get("folders").children[0].children;
  folders()[1].onclick(); assert.equal(nodes.get("count").textContent,"0 / 0 tracks");
  folders()[2].onclick(); assert.equal(list.children[0].children[0].dataset.track,"one");
  folders()[3].onclick(); assert.equal(list.children[0].children[0].dataset.track,"two");
  nodes.get("transport").onclick(); assert.equal(audio.paused,true);
});
