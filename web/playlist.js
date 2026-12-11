"use strict";
const DJPlaylist = (() => {
  const curves = {
    journey:{name:"Full journey",values:[3,4,5,6,7,8,9,9,7,5]},
    warmup:{name:"Warm-up build",values:[2,3,3,4,4,5,5,6]},
    peak:{name:"Peak time",values:[7,8,9,9,8,9,10,9]},
    waves:{name:"Energy waves",values:[4,6,8,6,5,7,9,7,6,8,9]},
    closing:{name:"Closing",values:[8,8,7,7,6,5,5,4]},
    afterhours:{name:"After-hours groove",values:[5,5,6,6,5,6,6,5]}
  };
  function target(id,t){
    const v=curves[id].values,p=Math.max(0,Math.min(1,t))*(v.length-1),i=Math.floor(p);
    return v[i]+((v[i+1]??v[i])-v[i])*(p-i);
  }
  function compatible(a,b){
    if(!/^(?:[1-9]|1[0-2])[AB]$/.test(a||"")||!/^(?:[1-9]|1[0-2])[AB]$/.test(b||""))return false;
    const x=Number(a.slice(0,-1)),y=Number(b.slice(0,-1));
    return x===y||(a.at(-1)===b.at(-1)&&[1,11].includes(Math.abs(x-y)));
  }
  function generate(tracks,opts){
    const pool=tracks.filter(t=>Number.isInteger(t.energyScore)&&t.energyScore>=1&&t.energyScore<=10);
    const count=Math.min(opts.count,pool.length),out=[];
    for(let i=0;i<count;i++){
      const goal=target(opts.curve,i/Math.max(1,count-1)),prev=out.at(-1);
      const cost=t=>{
        let c=3*Math.abs(t.energyScore-goal);
        if(prev){
          if(t.bpm&&prev.bpm){const d=Math.abs(t.bpm-prev.bpm);c+=d*.12+Math.max(0,d-opts.bpmJump)*.8;}else c+=2;
          if(opts.harmonic&&!compatible(prev.camelot,t.camelot))c+=2.5;
        }
        return c;
      };
      let best=0,bestCost=Infinity;
      for(let j=0;j<pool.length;j++){const score=cost(pool[j]);if(score<bestCost){best=j;bestCost=score;}}
      out.push(pool.splice(best,1)[0]);
    }return out;
  }
  return {curves,target,compatible,generate};
})();
if(typeof module!=="undefined")module.exports=DJPlaylist;
