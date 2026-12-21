'use strict';
const $ = id => document.getElementById(id);
const map = $('map'), ctx = map.getContext('2d');
const base = document.createElement('canvas');
const unit = 24, zones = [...'ABCDEF'];
const colors = ['#49d5ba','#67adfa','#b197f9','#efaa69','#75d19b','#f18fa5'];
const states = {
  TRAVEL_TO_PICKUP: ['To pickup','#62cdff'], TRAVEL_TO_DROPOFF: ['To drop-off','#48edc2'],
  PICKING: ['Picking','#fbc962'], DROPPING_OFF: ['Dropping off','#fbc962'],
  WAITING: ['Waiting','#ff7367'], RETURN_TO_PARKING: ['Parking','#c0acf7'], IDLE: ['Idle','#a7b6c6']
};
let meta, frame, previous, animStart = 0, animation, playing = false, pending = false, timer;
let pinned = null;
const timeText = t => [Math.floor(t/3600),Math.floor(t/60)%60,t%60].map(v=>String(v).padStart(2,'0')).join(':');
const clockText = t => timeText(t + meta.offset);
const point = p => [p%meta.spec.width+.5, Math.floor(p/meta.spec.width)+.5];
const percent = x => Math.round(100*x)+'%';
const format = v => v.toLocaleString('en-US');
function rect(c,x,y,w,h,color,r=0) {
  c.fillStyle=color;
  if (!r) c.fillRect(x,y,w,h);
  else { c.beginPath(); c.roundRect(x,y,w,h,r); c.fill(); }
}
function line(c,x,y,u,v,color,width=.05) {
  c.beginPath(); c.moveTo(x,y); c.lineTo(u,v); c.strokeStyle=color; c.lineWidth=width; c.stroke();
}
function dot(c,x,y,r,color) {
  c.beginPath(); c.arc(x,y,r,0,Math.PI*2); c.fillStyle=color; c.fill();
}
function text(c,x,y,t,size,color,weight=600) {
  c.font=weight+' '+size*unit+'px -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif';
  c.save(); c.scale(1/unit,1/unit);
  c.fillStyle=color; c.textAlign='center'; c.textBaseline='middle';
  c.fillText(t,x*unit,y*unit);
  c.restore();
}
function bounds(z) {
  const blocks=meta.blocks[z];
  const x=Math.min(...blocks.map(b=>b[0])), y=Math.min(...blocks.map(b=>b[1]));
  return [x,y,Math.max(...blocks.map(b=>b[0]+b[2]))-x,Math.max(...blocks.map(b=>b[1]+b[3]))-y];
}
function floorPlan() {
  const spec=meta.spec;
  base.width=map.width=spec.width*unit;
  base.height=map.height=spec.height*unit;
  const c=base.getContext('2d');
  c.scale(unit,unit);
  rect(c,0,0,64,48,'#102336');
  rect(c,.82,.82,62.36,46.36,'#425970',.5);
  rect(c,.94,.94,62.12,46.12,'#1b3146',.4);
  for(let x=2;x<63;x++) line(c,x,1,x,47,'#ffffff0a');
  for(let y=2;y<47;y++) line(c,1,y,63,y,'#ffffff0a');
  for(const p of meta.parking) {
    const [x,y]=point(p);
    rect(c,x-.44,y-.44,.88,.88,'#91afc15c',.13);
    rect(c,x-.36,y-.37,.72,.74,'#243e54',.09);
  }
  for(const y of [1.55,46.5]) for(const x of [3,22.5,43,61.5]) text(c,x,y,'P',.82,'#97b2c6');
  c.save(); c.setLineDash([.45,.5]);
  for(const [x,y,u,v] of [[23,3,23,45],[42.5,3,42.5,45],[2,24,8,24],[18,24,44,24],[54,24,62,24]]){
    line(c,x,y,u,v,'#9bb5cb83',.09);
  }
  c.restore();
  for(const [x,y,w,h] of Object.values(spec.intersections)){
    rect(c,x,y,w,h,'#ffe29612');
    c.save(); c.beginPath(); c.rect(x,y,w,h); c.clip();
    for(let k=-h;k<w;k+=.67) line(c,x+k,y,x+k+h,y+h,'#ffde9240',.07);
    c.restore();
  }
  zones.forEach((z,i)=>{
    const col=colors[i];
    const [bx,by,bw,bh]=bounds(z);
    rect(c,bx-.45,by-.45,bw+.9,bh+.9,col+'0d',.45);
    for(const [x,y,w,h] of meta.blocks[z]){
      const vert=spec.zones[z].axis==='y';
      rect(c,x+.09,y+.18,w-.1,h-.13,'#0c2034',.19);
      rect(c,x+.04,y+.04,w-.13,h-.13,col+'cc',.15);
      rect(c,x+.12,y+.13,w-.29,h-.31,'#0c2135',.07);
      for(let a=0;a<w;a++) for(let b=0;b<h;b++){
        rect(c,x+a+.13,y+b+.14,.7,.68,col+((a+2*b)%4?'75':'94'),.055);
        if(vert) rect(c,x+a+.13,y+b+.14,.1,.68,col+'76');
        else rect(c,x+a+.13,y+b+.14,.7,.1,col+'76');
      }
      if(vert) line(c,x+w/2-.025,y+.05,x+w/2-.025,y+h-.09,col+'95',.06);
      else line(c,x+.05,y+h/2-.025,x+w-.1,y+h/2-.025,col+'95',.06);
    }
    for(const p of meta.pickups[z]) {
      const [x,y]=point(p);
      dot(c,x,y,.15,col);
    }
  });
  for(const [x,y,w,h] of spec.pack_islands) {
    rect(c,x,y,w,h,'#376088',.2);
    for(let i=0;i<2;i++){
      rect(c,x+i*3+.1,y+.1,2.8,1.8,'#132b41',.13);
      text(c,x+i*3+1.5,y+1.05,'O'+((x===10?1:3)+i),1.02,'#cbe6ff',700);
    }
  }
  for(const [p,name] of Object.entries(meta.bays)) {
    const [x,y]=point(+p), inbound=name[0]==='I';
    rect(c,x-.48,y-.47,.96,.94,inbound?'#44dcc4':'#92caff',.17);
    if(inbound) {
      const lx=x<32?x+1.56:x-1.56;
      rect(c,lx-.92,y-.73,1.84,1.46,'#0e2537',.2);
      text(c,lx,y+.05,name,1,'#90f3de',700);
    }
  }
}
function labelZones(c){
  zones.forEach((z,i)=>{
    const col=colors[i], spec=meta.spec;
    const [bx,by,bw,bh]=bounds(z);
    const x=bx+bw/2,y=[12.48,8,15,31,34.5,37][i];
    const name=spec.zones[z].name;
    const width=name.length*.51+2.36;
    rect(c,x-width/2,y-.73,width,1.46,'#0b1d30f5',.28);
    rect(c,x-width/2+.12,y-.6,1.23,1.2,col,.2);
    text(c,x-width/2+.74,y+.04,z,.94,'#102537',750);
    text(c,x+.6,y+.04,name,.91,'#eff6fc',600);
  });
}
function legend() {
  const layer=$('layer').value;
  if(layer==='off'){
    const labels=[['To pickup','#3899d0'],['To drop-off','#1bb89d'],['Service','#efb23d'],['Waiting','#ff7367'],['Parking','#a894e4'],['Idle','#a7b6c6']];
    $('legend').innerHTML=labels.map(([k,c])=>'<span class="item"><i style="background:'+c+'"></i>'+k+'</span>').join('');
  }else{
    const labels={expected:'Expected share by zone · now',releases:'Orders by storage site · 5 min',traffic:'Robot entries per cell · 5 min',waits:'Wait seconds per cell · 5 min',history:'Wait seconds per cell · since midnight'};
    if(meta.recorded) {
      labels.history='Stationary seconds per cell · since start';
      labels.waits='Stationary seconds per cell · 5 min';
    }
    const top=layer==='expected'?percent(Math.max(...frame.expected)):Math.max(0,...Object.values(frame.layers[layer]));
    $('legend').innerHTML='<span>'+labels[layer]+'</span><span>0</span><span class="scale"></span><b>'+top+'</b>';
    $('legend').querySelector('.scale').style.background='linear-gradient(90deg,#e2eaf1,'+layerColor(layer)+')';
  }
}
function layerColor(layer) {
  return {expected:'#b896ff', releases:'#5ce8c7',traffic:'#44caff',waits:'#ff6138',history:'#ff6138'}[layer];
}
function overlay(){
  const layer=$('layer').value;
  if(layer==='off') return;
  const color=layerColor(layer);
  ctx.save();
  if(layer==='expected'){
    zones.forEach((z,i)=>{
      const [x,y,w,h]=bounds(z);
      ctx.globalAlpha=.75*frame.expected[i]/Math.max(...frame.expected);
      rect(ctx,x-.4,y-.4,w+.8,h+.8,color,.4);
      ctx.globalAlpha=1;
      rect(ctx,x+w/2-2,y+h-2.5,4,1.5,'#0a1b2f',.24);
      text(ctx,x+w/2,y+h-1.7,percent(frame.expected[i]),1,'#fff');
    });
  }else{
    const values=frame.layers[layer], top=Math.max(1,...Object.values(values));
    for(const [cell,n] of Object.entries(values)){
      const [x,y]=point(+cell);
      ctx.globalAlpha=.2+.8*n/top;
      rect(ctx,x-.5,y-.5,1,1,color,.13);
    }
  }
  ctx.restore();
}
function draw(now=performance.now()){
  cancelAnimationFrame(animation);
  ctx.setTransform(1,0,0,1,0,0); ctx.drawImage(base,0,0);
  ctx.scale(unit,unit);
  if(!frame) return;
  overlay();
  if(!$('robots').checked) {labelZones(ctx);return;}
  const alpha=previous?Math.min(1,Math.max(0,(now-animStart)*Number($('speed').value)/900)):1;
  for(const r of frame.robots){
    const col=states[r.state][1];
    if(($('paths').checked && r.state!=='IDLE') || pinned===r.id){
      ctx.strokeStyle=col+'ab'; ctx.lineWidth=.16;ctx.lineJoin='round';
      ctx.beginPath();
      r.path.forEach((p,i)=>{const [x,y]=point(p);if(!i)ctx.moveTo(x,y);else ctx.lineTo(x,y);});
      ctx.stroke();
    }
  }
  labelZones(ctx);
  for(const r of frame.robots){
    const [tx,ty]=point(r.cell);
    const [px,py]=previous?point(previous.robots[r.id].cell):[tx,ty];
    const x=px+(tx-px)*alpha,y=py+(ty-py)*alpha;
    const col=states[r.state][1], idle=r.state==='IDLE';
    if(pinned===r.id) {
      const [gx,gy]=point(r.goal);
      dot(ctx,gx,gy,.62,'#fff');dot(ctx,gx,gy,.38,'#0a1830');
      dot(ctx,x,y,1.04,'#fff');
    }
    const size=idle ? .46 : .50;
    dot(ctx,x,y,size+.06,'#0a1a2a');
    dot(ctx,x,y,size,col);
    if($('ids').checked) text(ctx,x,y+.027,r.id,idle ? .62 : .71,'#0b2031',780);
    else dot(ctx,x,y,size*.47,'#143149');
  }
  if(alpha<1) animation=requestAnimationFrame(draw);
}
function update() {
  $('time').textContent=clockText(frame.time);
  $('seek').value=frame.time;
  for(const k of ['released','pending','active','completed']) $(k).textContent=format(frame[k]);
  $('busy').textContent=$('utilbar').style.width=percent(frame.busy);
  $('rate').textContent=Math.round(frame.rate)+' orders/h';
  $('zones').innerHTML=zones.map((z,i)=>{
    const c=colors[i], share=percent(frame.expected[i]);
    return '<tr><td><b style="background:'+c+'7f">'+z+'</b></td><td><div class="share"><div class="track"><i style="background:'+c+';width:'+share+'"></i></div><span>'+share+'</span></div></td><td>'+(frame.arrivals[z]||0)+'</td><td>'+(frame.entries[z]||0)+'</td><td>'+(frame.exits[z]||0)+'</td></tr>';
  }).join('');
  $('stations').innerHTML=Object.keys(frame.service).map(s=>{
    const share=percent(frame.service[s]), inbound=s[0]==='I';
    return '<div class="station '+(inbound?'in':'')+'"><b title="'+(inbound?'Inbound':'Outbound')+'" style="background:'+(inbound?'#ccf0e8':'#dfebfb')+'">'+s+'</b><div class="track"><i style="width:'+share+'"></i></div><span>'+share+'</span><span>'+(frame.queue[s]||0)+'</span></div>';
  }).join('');
  $('quality').textContent='Service utilization · 5 min   /   '+frame.failed+' failed plans today';
  if(meta.recorded) {
    $('seed').textContent='LSMART · ARGoS '+(frame.verified?'replay':'live to '+clockText(frame.available))+' · Seed '+meta.seed;
    $('quality').textContent='Service · 5 min   /   '+frame.failed+' PIBT fallbacks since start';
  }
  legend(); draw(); showTip();
}
let cursor=null;
function showTip(){
  const tip=$('tooltip');
  tip.hidden=true;
  if(!frame || (!cursor && pinned===null)) return;
  const {x,y}=cursor||{x:0,y:0};
  const p=Math.floor(x)+Math.floor(y)*meta.spec.width;
  const r=!$('robots').checked ? null : pinned!==null ? frame.robots[pinned] : frame.robots.find(r=>r.cell===p);
  const layer=$('layer').value;
  const measure={traffic:'entries',releases:'orders',waits:'wait s',history:'wait s'};
  const lines=[];
  let a=x,b=y;
  if(r) {
    [a,b]=point(r.cell);
    lines.push('Robot '+r.id+' · '+states[r.state][0]);
    if(r.order) lines.push('Order '+r.order+' · Target cell '+r.goal);
  }
  if(!r && meta.bays[p]) lines.push(meta.bays[p]+(meta.bays[p][0]==='I'?' · Inbound':' · Outbound'));
  if(!r) for(const z of zones) if(meta.pickups[z].includes(p)) lines.push('Storage site · Zone '+z);
  if(measure[layer] && frame.layers[layer][p]) lines.push(frame.layers[layer][p]+' '+measure[layer]);
  if(!lines.length) return;
  tip.textContent=lines.join('\n');tip.hidden=false;
  tip.style.left=Math.min(map.clientWidth-tip.offsetWidth-5,Math.max(4,a/64*map.clientWidth+12))+'px';
  tip.style.top=Math.max(4,b/48*map.clientHeight-tip.offsetHeight-8)+'px';
}
function pause(){
  playing=false; clearTimeout(timer);
  $('status').textContent='Paused';
  $('play').setAttribute('aria-label','Play');
  $('play').querySelector('path').setAttribute('d','M6 4l13 8-13 8z');
}
async function seek(target,animate=false){
  if(pending) return;
  pending=true;
  const start=performance.now();
  const mode=$('mode').value, fleet=Number($('fleet').value);
  const reset=!frame || frame.mode!==mode || frame.robots.length!==fleet || target<frame.time;
  if(reset) pinned=null;
  const wait=setTimeout(()=>{$('loading').hidden=false;},150);
  $('error').hidden=true;
  try{
    const res=await fetch('/frame?'+new URLSearchParams({time:target,mode,fleet}));
    const data=await res.json();
    if(!res.ok) throw new Error(data.error);
    previous=animate && !reset && data.time-frame.time===1?frame:null;
    frame=data; animStart=performance.now();update();
    if(frame.time===meta.duration) pause();
  }catch(e){
    pause();$('error').textContent='Simulation stopped · '+e.message; $('error').hidden=false;
  }finally{
    clearTimeout(wait); $('loading').hidden=true; pending=false;
  }
  if(playing) {
    const speed=Number($('speed').value), delta=Math.max(1,Math.round(speed/12));
    const waiting=meta.recorded && frame.time===frame.available;
    timer=setTimeout(()=>seek(Math.min(meta.duration,frame.time+delta),true),waiting?600:Math.max(0,delta*1000/speed-(performance.now()-start)));
  }
}
async function init(){
  meta={offset:0,duration:86400,...await (await fetch('/floor')).json()};
  $('fleet').value=meta.fleet; $('mode').value=meta.mode;
  $('seed').textContent='64 × 48 grid   ·   Seed '+meta.seed+'   ·   '+meta.scale+'× demand';
  if(meta.recorded){
    for(const k of ['mode','fleet','less','more']) $(k).disabled=true;
    $('seek').max=meta.duration;
    document.querySelectorAll('.timeline span').forEach((el,i)=>{
      const t=clockText(Math.round(meta.duration*i/4));
      el.textContent=meta.duration<300?t.slice(3):t.slice(0,5);
    });
    document.querySelector('.heading small').textContent='Since start';
    $('loading').textContent='Reading ARGoS recording…';
    $('reset').title='Reset to start';
    $('reset').setAttribute('aria-label','Reset to start');
    $('layer').querySelector('[value="history"]').textContent='Stationary · since start';
    $('layer').querySelector('[value="waits"]').textContent='Stationary · last 5 min';
    document.title='Dynamic Warehouse · LSMART';
  }
  floorPlan();draw();
  $('play').onclick=()=>{
    if(playing) return pause();
    if(pending || !frame) return;
    playing=true;
    $('status').textContent='Playing';
    $('play').setAttribute('aria-label','Pause');
    $('play').querySelector('path').setAttribute('d','M7 5h3v14H7zM14 5h3v14h-3z');
    seek(frame.time===meta.duration?0:frame.time+1,true);
  };
  function change(t){
    pause();
    if(pending){clearTimeout(timer);timer=setTimeout(()=>change(t),45);return;}
    seek(t);
  }
  $('step').onclick=()=>change(Math.min(meta.duration,Number($('seek').value)+1));
  $('reset').onclick=()=>change(0);
  $('seek').oninput=()=>{pause();$('time').textContent=clockText(+$('seek').value);};
  $('seek').onchange=()=>change(+$('seek').value);
  for(const name of ['layer','paths','ids','robots']) $(name).onchange=()=>{if(frame){legend();draw();showTip();}};
  const fleet=n=>{$('fleet').value=Math.max(10,Math.min(100,Math.round(n)));change(+$('seek').value);};
  $('more').onclick=()=>fleet(+$('fleet').value+5);
  $('less').onclick=()=>fleet(+$('fleet').value-5);
  $('fleet').onchange=()=>fleet(+$('fleet').value);
  $('mode').onchange=()=>change(+$('seek').value);
  map.onmousemove=e=>{cursor={x:e.offsetX/map.clientWidth*64,y:e.offsetY/map.clientHeight*48};showTip();};
  map.onmouseleave=()=>{cursor=null;showTip();};
  map.onclick=e=>{
    if(!frame || !$('robots').checked) return;
    const p=Math.floor(e.offsetX/map.clientWidth*64)+Math.floor(e.offsetY/map.clientHeight*48)*64;
    const id=frame.robots.find(r=>r.cell===p)?.id;
    pinned=id===pinned?null:id??null;
    showTip();draw();
  };
  await seek(meta.initial);
}
init().catch(e=>{$('loading').textContent=e.message;});
