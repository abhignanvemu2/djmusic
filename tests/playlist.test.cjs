const test=require("node:test"),assert=require("node:assert/strict"),p=require("../web/playlist.js");
test("curve selection and unique ordered tracks",()=>{
 const tracks=Array.from({length:10},(_,i)=>({id:i,energyScore:i+1,bpm:128,camelot:"8A"}));
 const out=p.generate(tracks,{curve:"warmup",count:5,bpmJump:6,harmonic:true});
 assert.equal(out.length,5);assert.equal(new Set(out.map(t=>t.id)).size,5);assert.ok(out[0].energyScore<out.at(-1).energyScore);
 assert.equal(p.compatible("12A","1A"),true);assert.equal(p.compatible("1A","2B"),false);
});
