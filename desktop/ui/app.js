// iSync — macOS-native shell over the local engine sidecar. Mock fallback in a plain browser.
// Windows build: the static copy in index.html says "Mac"; say "PC" there.
const PC = navigator.userAgent.includes("Windows");
if(PC){
  const w=document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for(let n; (n=w.nextNode()); )
    n.nodeValue=n.nodeValue.replace(/(Export to|On this) Mac/g,"$1 PC").replace("Cmd+Q on Mac, ","");
}
const FIELD_KEYS=["title","artist","album","album_artist","genre","year","track_number","disc_number"];
const ROWH=38;
let BASE=null, view="overview", tracks=[], fullTracks=[], devicesList=[], currentCpid=null, dragFrom=-1, sel=-1, orig={}, lastField="title", libLoaded=false, dirty=new Set();
const $=s=>document.querySelector(s), $$=s=>document.querySelectorAll(s);
const rowsEl=$("#rows"), vspace=$("#vspace"), insp=$("#insp");
const player=new Audio(); let playingIdx=-1, suppressClick=false, sortState={field:null,dir:1};
let selSet=new Set(), anchor=-1, currentArt=null, curTab="tags";
const fieldEls={}; $$(".field").forEach(f=>fieldEls[f.dataset.k]=f);

const IN_APP=!!window.__TAURI__;
let engineDown=null, muxMissing=false;   // why the engine is not running / Apple's device service is missing (Windows)
function connText(){
  if(engineDown) return "iSync\u2019s engine stopped. Quit and reopen iSync. Settings has Copy diagnostics for a bug report.";
  if(muxMissing) return "Windows needs Apple\u2019s device driver. Install the Apple Devices app from the Microsoft Store (or iTunes), then reopen iSync.";
  return "iPhone disconnected. Reconnect the cable to continue.";
}
function engineStopped(why){
  engineDown=why||"stopped"; connLost=true;
  $("#devname").textContent="Engine stopped"; $("#devsub").textContent="reopen iSync";
  showConnBanner(true);
}
async function boot(){
  if(IN_APP){
    setTimeout(()=>checkUpdate(false), 1800);   // runs even if the engine is down: an update may be the fix
    $("#devname").textContent="Starting\u2026"; $("#devsub").textContent="loading the engine";
    // A packaged engine can take many seconds to start (Windows, antivirus). Wait for it; give up only if it died.
    for(let i=0; BASE===null; i++){
      let st; try{ st=await window.__TAURI__.core.invoke("engine_status"); }catch(e){ st={}; }
      if(st.port){ BASE=`http://127.0.0.1:${st.port}`; break; }
      if(st.exited){ engineStopped(st.exited); return; }
      await new Promise(r=>setTimeout(r, i<80?120:500));
    }
  }
  await initDevices();
}
async function initDevices(){
  let r; try{ r=await api("/api/devices"); }catch(e){ r={devices:[]}; }
  devicesList=r.devices||[]; muxMissing = r.mux===false;
  if(!devicesList.length){ connLost=true; showConnBanner(true); }
  if(devicesList.length>1){ showPicker(); return; }
  if(devicesList[0]){ try{ await api("/api/select",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({udid:devicesList[0].udid})}); }catch(e){} }
  await loadDevice(); setView("overview");
}
function showPicker(){
  const g=$("#devgrid"); g.innerHTML="";
  devicesList.forEach(d=>{const c=document.createElement("div");c.className="devcard";
    c.innerHTML=`<div class="ph"><div></div></div><div class="nm">${esc(d.name)}</div>`+
      `<div class="ms">${esc(d.model||"")}${d.ios?" \u00b7 iOS "+d.ios:""}${d.battery!=null?" \u00b7 "+d.battery+"%":""}</div>`;
    c.onclick=()=>selectDevice(d.udid); g.appendChild(c);});
  $("#picker").hidden=false;
}
async function selectDevice(udid){
  try{ await api("/api/select",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({udid})}); }catch(e){}
  $("#picker").hidden=true;
  libLoaded=false; fullTracks=[]; tracks=[]; sel=-1; $("#plwrap").hidden=true;
  await loadDevice(); setView("overview");
}
let _pending=0, _barTimer=null, _poll=null;
function _startPoll(){ if(_poll) return; _poll=setInterval(async()=>{
  const fill=$("#progfill"); if(!BASE) return;
  try{ const r=await fetch(BASE+"/api/progress"); const p=await r.json();
    if(p.active && p.total>0){ fill.classList.add("det"); fill.style.width=Math.min(100,Math.round(p.done/p.total*100))+"%"; }
    else { fill.classList.remove("det"); fill.style.width=""; }
  }catch(e){} },160); }
function _stopPoll(){ if(_poll){clearInterval(_poll);_poll=null;} const fill=$("#progfill"); fill.classList.remove("det"); fill.style.width=""; }
function _busy(on){
  _pending=Math.max(0,_pending+(on?1:-1));
  if(_pending>0){ if(!_barTimer) _barTimer=setTimeout(()=>{ $("#progbar").hidden=false; _startPoll(); },180); }
  else { clearTimeout(_barTimer); _barTimer=null; _stopPoll(); $("#progbar").hidden=true; }
}
async function api(path,opts){
  if(!BASE){ if(IN_APP) throw new Error(engineDown?"iSync\u2019s engine is not running":"The engine is still starting"); return mock(path,opts); }
  _busy(true);
  const ctl=new AbortController(); const ms=(opts&&opts.timeout)||60000;
  const t=setTimeout(()=>ctl.abort(), ms);
  try{ const r=await fetch(BASE+path,Object.assign({signal:ctl.signal},opts||{})); const j=await r.json();
    if(!r.ok) throw new Error(j.error||("HTTP "+r.status)); return j; }
  catch(e){ if(e.name==="AbortError") throw new Error("iPhone didn\u2019t respond \u2014 reconnecting\u2026"); throw e; }
  finally{ clearTimeout(t); _busy(false); }
}

// ---- nav / views ----
$("#devhead").onclick=()=>{ if(devicesList.length>1) showPicker(); };
$$(".navitem").forEach(n=>n.onclick=async()=>{setView(n.dataset.view);
  if(n.dataset.view==="music"){await ensureLibrary();showAllSongs();}});
function setView(v){
  view=v;
  $$(".navitem").forEach(n=>n.classList.toggle("on",n.dataset.view===v));
  $$(".view").forEach(s=>s.hidden = s.id!=="v-"+v);
  const music = v==="music";
  insp.hidden = !music || sel<0;
  $("#plwrap").hidden = !music;
  if(music) ensureLibrary();
  if(v==="photos") loadPhotos();
  if(v==="settings") loadSettings();
  if(v==="files" && !filesInit){ filesInit=true; loadFiles("/"); }
  if(v==="backups") loadBackups();
  if(v==="apps") loadApps();
  if(v==="tones") loadTones();
  if(v==="profiles") loadProfiles();
}

// ---- device / overview ----
function gb(b){return (Number(b||0)/1e9).toFixed(1);}
async function loadDevice(){
  let d; try{ d=await api("/api/device"); }catch(e){ d=null; }
  if(!d){ $("#devname").textContent="No device"; $("#devsub").textContent=muxMissing?"Apple Devices app needed":"plug in + unlock"; return; }
  const model=d.ModelName||d.ProductType||"iPhone", ios=d.ProductVersion?("iOS "+d.ProductVersion):"";
  $("#devname").textContent=d.DeviceName||model;
  $("#devsub").textContent=[model,ios].filter(Boolean).join(" \u00b7 ");
  const batt=d.BatteryCurrentCapacity;
  const total=Number(d.TotalDiskCapacity||0), avail=Number(d.TotalDataAvailable||0);
  const used=Math.max(0,total-avail), pct=total?Math.round(used/total*100):0;
  let msz=0; try{ msz=(await api("/api/music-size")).bytes||0; }catch(e){}
  const music=Math.min(msz,used), oth=Math.max(0,used-music);
  const mPct=total?(music/total*100):0, oPct=total?(oth/total*100):0;
  const fields=[["Status","Connected via USB"],["Name",d.DeviceName],["Model",model],
    ["Model Identifier",d.ProductType],["iOS Version",d.ProductVersion?(d.ProductVersion+(d.BuildVersion?" ("+d.BuildVersion+")":"")):null],
    ["Phone Number",d.PhoneNumber],["Serial Number",d.SerialNumber],["Unique Device ID (UDID)",d.UniqueDeviceID],
    ["Model Number",d.ModelNumber],["Regulatory Model",d.RegulatoryModelNumber],["Region",d.RegionInfo],
    ["Wi-Fi Address",d.WiFiAddress],["Bluetooth",d.BluetoothAddress],["CPU",d.CPUArchitecture],["Time Zone",d.TimeZone]];
  $("#ovwrap").innerHTML=`
    <div class="ovtop">
      <div class="ovphone"><div></div></div>
      <div class="ovtitle"><h1>${esc(d.DeviceName||model)}</h1>
        <div class="meta">${esc(model)}${ios?" \u00b7 "+ios:""}</div>
        ${batt!=null?`<div class="batt"><span class="battbar"><span class="battfill" style="width:${batt}%;background:${batt<=20?'#ff3b30':'#34c759'}"></span></span>${batt}%${d.BatteryIsCharging?" \u26a1":""}</div>`:""}
      </div>
    </div>
    ${total?`<div class="card"><h3>Storage</h3><div class="storage">
      <div class="stbar">
        <div class="stseg" style="width:${mPct}%;background:#ff3b30"></div>
        <div class="stseg" style="width:${oPct}%;background:#ff9f0a"></div>
      </div>
      <div class="stleg">
        <span><i style="background:#ff3b30"></i>Music ${gb(music)} GB</span>
        <span><i style="background:#ff9f0a"></i>Other ${gb(oth)} GB</span>
        <span><i style="background:var(--art)"></i>Free ${gb(avail)} GB</span>
        <span style="margin-left:auto">${gb(used)} GB of ${gb(total)} GB used</span></div>
      <button class="fb" id="st-breakdown" style="margin-top:6px">Full breakdown (Photos, Apps…)</button></div></div>`:""}
    <div class="card"><h3>Device Information</h3>${fields.map(f=>row(f[0],f[1])).join("")}</div><div class="moreinfo"><button class="fb" id="dev-more">More Info</button></div>`;
  kickStorage();
}
function row(k,v){ return v!=null&&v!==""?`<div class="inforow"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>`:""; }

// ---- library (music) ----
async function ensureLibrary(force){
  if(libLoaded && !force) return;
  const data=await api("/api/library");
  fullTracks=data.tracks; tracks=fullTracks;
  const pl=$("#playlists"); pl.innerHTML="";
  data.playlists.forEach(p=>{const d=document.createElement("div");d.className="plitem";d.dataset.cpid=p.id;
    d.innerHTML=`<span><span class="ic">♫</span>${esc(p.name)}</span><span class="n">${p.count}</span>`;
    d.onclick=()=>loadPlaylist(p.id,p.name,d); pl.appendChild(d);});
  libLoaded=true;
  $("#count").textContent=tracks.length.toLocaleString()+" songs";
  renderList(); if(tracks.length) select(0,true);
}
function showAllSongs(){
  currentCpid=null; tracks=fullTracks; sel=-1;
  document.querySelectorAll(".plitem.on").forEach(e=>e.classList.remove("on"));
  $("#count").textContent=tracks.length.toLocaleString()+" songs";
  rowsEl.scrollTop=0; renderList(); if(tracks.length) select(0,true);
}
async function loadPlaylist(cpid,name,el){
  currentCpid=cpid;
  document.querySelectorAll(".plitem.on").forEach(e=>e.classList.remove("on")); el&&el.classList.add("on");
  const data=await api("/api/playlist?cpid="+encodeURIComponent(cpid));
  tracks=data.tracks||[]; sel=-1;
  $("#count").textContent=name+" \u2014 "+tracks.length.toLocaleString()+" songs";
  rowsEl.scrollTop=0; renderList(); if(tracks.length) select(0,true);
}
function mmss(ms){const s=Math.round((ms||0)/1000);return Math.floor(s/60)+":"+String(s%60).padStart(2,"0");}
function artGlyph(i){ return (i===playingIdx && !player.paused) ? "\u23f8" : "\u25b6"; }
function refreshArtIcons(){ rowsEl.querySelectorAll(".r .art.play").forEach(a=>{ const i=+a.parentElement.dataset.i; const g=a.querySelector(".artplay"); if(g) g.textContent=artGlyph(i); a.classList.toggle("on", i===playingIdx && !player.paused); }); }

/* ---- data-driven columns ---- */
const ALLCOLS=[
  {id:"art",          label:"",            w:44,  fixed:true, align:"left"},
  {id:"title",        label:"Title",       w:320, sort:"title",       ek:"title",        cls:"title", align:"left"},
  {id:"artist",       label:"Artist",      w:200, sort:"artist",      ek:"artist",       cls:"sub",   align:"left"},
  {id:"album",        label:"Album",       w:210, sort:"album",       ek:"album",        cls:"sub",   align:"left"},
  {id:"album_artist", label:"Album Artist",w:180, sort:"album_artist",ek:"album_artist", cls:"sub",   align:"left", off:true},
  {id:"composer",     label:"Composer",    w:180, sort:"composer",    ek:"composer",     cls:"sub",   align:"left", off:true},
  {id:"genre",        label:"Genre",       w:130, sort:"genre",       ek:"genre",        cls:"sub",   align:"left"},
  {id:"year",         label:"Year",        w:60,  sort:"year",        key:"year",        cls:"sub num",align:"right",off:true},
  {id:"track",        label:"#",           w:48,  sort:"track",       key:"track",       cls:"sub num",align:"right",off:true},
  {id:"disc",         label:"Disc",        w:52,  sort:"disc",        key:"disc",        cls:"sub num",align:"right",off:true},
  {id:"comment",      label:"Comment",     w:240,                     ek:"comment",      cls:"sub",   align:"left", off:true},
  {id:"dur",          label:"Time",        w:62,  sort:"dur",         fmt:"dur",         cls:"dur",   align:"right"},
];
function loadCols(){
  const def={order:ALLCOLS.map(c=>c.id), widths:{}, vis:{}};
  ALLCOLS.forEach(c=>{ def.widths[c.id]=c.w; def.vis[c.id]=!c.off; });
  try{ const sv=JSON.parse(localStorage.getItem("isync.cols")||"null");
    if(sv){ if(Array.isArray(sv.order)) def.order=sv.order.filter(id=>ALLCOLS.some(c=>c.id===id));
      ALLCOLS.forEach(c=>{ if(!def.order.includes(c.id)) def.order.push(c.id);
        if(sv.widths&&sv.widths[c.id]) def.widths[c.id]=sv.widths[c.id];
        if(sv.vis&&(c.id in sv.vis)&&!c.fixed) def.vis[c.id]=!!sv.vis[c.id]; }); }
  }catch(e){}
  def.vis.art=true; return def;
}
let colState=loadCols();
function saveCols(){ try{ localStorage.setItem("isync.cols",JSON.stringify(colState)); }catch(e){} }
function colDef(id){ return ALLCOLS.find(c=>c.id===id); }
function visCols(){ return colState.order.map(colDef).filter(c=>c&&colState.vis[c.id]); }
function cellVal(c,t){ if(c.fmt==="dur") return mmss(t.dur); const v=t[c.key||c.ek||c.id]; return v==null?"":String(v); }
function applyGrid(){
  const cols=visCols(); const tw=$(".tablewrap");
  tw.style.setProperty("--grid", cols.map(c=>colState.widths[c.id]+"px").join(" "));
  tw.style.setProperty("--tblw", cols.reduce((a,c)=>a+colState.widths[c.id],0)+"px");
}
function buildHead(){
  const head=$(".thead"); head.innerHTML="";
  visCols().forEach(c=>{
    const h=document.createElement("div"); h.className="hc"+(c.align==="right"?" rt":""); h.dataset.col=c.id;
    let lbl=c.label;
    if(c.sort){ h.classList.add("sortable"); h.dataset.sort=c.sort;
      if(sortState.field===c.sort){ h.classList.add("sorted"); lbl+=sortState.dir>0?" \u25b2":" \u25bc"; } }
    h.appendChild(document.createTextNode(lbl));
    if(!c.fixed){ const g=document.createElement("span"); g.className="colgrip"; g.dataset.col=c.id; h.appendChild(g); }
    head.appendChild(h);
  });
  head.querySelectorAll("[data-sort]").forEach(h=>h.onclick=e=>{ if(e.target.classList.contains("colgrip"))return; sortBy(h.dataset.sort); });
  head.querySelectorAll(".colgrip").forEach(g=>g.addEventListener("mousedown",startColResize));
}
let rz=null;
function startColResize(e){ e.preventDefault(); e.stopPropagation();
  const id=e.currentTarget.dataset.col; rz={id,x:e.clientX,w0:colState.widths[id]};
  document.addEventListener("mousemove",colResizeMove); document.addEventListener("mouseup",colResizeUp); }
function colResizeMove(e){ if(!rz)return; colState.widths[rz.id]=Math.max(36, rz.w0+(e.clientX-rz.x)); applyGrid(); }
function colResizeUp(){ if(rz){ saveCols(); rz=null; }
  document.removeEventListener("mousemove",colResizeMove); document.removeEventListener("mouseup",colResizeUp); }

function renderList(){
  const all = currentCpid!=null;  // playlist view renders all rows so drag-reorder works
  vspace.style.height=(tracks.length*ROWH)+"px";
  let start,end;
  if(all){ start=0; end=tracks.length; }
  else{ const top=rowsEl.scrollTop,h=rowsEl.clientHeight||600;
    start=Math.max(0,Math.floor(top/ROWH)-6); end=Math.min(tracks.length,Math.ceil((top+h)/ROWH)+6); }
  [...rowsEl.querySelectorAll(".r")].forEach(e=>e.remove());
  const frag=document.createDocumentFragment();
  for(let i=start;i<end;i++){
    const t=tracks[i], d=document.createElement("div");
    d.className="r"+(selSet.has(i)?" sel":"")+(dirty.has(t.sync_id)?" dirty":"");
    d.style.top=(i*ROWH)+"px"; d.dataset.i=i;
    d.innerHTML=visCols().map(c=>{
      if(c.id==="art"){ const on=i===playingIdx&&!player.paused;
        return `<div class="art play${on?' on':''}${showArt?'':' noart'}">`+
          (showArt?`<img class="rowart" loading="lazy" src="${(BASE||'')}/api/art-thumb?sync_id=${encodeURIComponent(t.sync_id)}" onerror="this.closest('.art').classList.add('noart')">`:'')+
          `<span class="artplay">${artGlyph(i)}</span></div>`; }
      const cls=(c.cls||"sub")+(c.align==="right"?" rt":"");
      return `<div class="${cls}"${c.ek?` data-ek="${c.ek}"`:""}>${esc(cellVal(c,t))}</div>`;
    }).join("");
    d.onclick=(e)=>{ if(suppressClick){suppressClick=false;return;} rowClick(i,e); };
    d.querySelectorAll("[data-ek]").forEach(c=>c.ondblclick=e=>{e.stopPropagation();editCell(c,i,c.dataset.ek);});
    d.querySelector(".art").onclick=e=>{e.stopPropagation(); if(i===playingIdx) togglePlay(); else playTrack(i);};
    addDrag(d,i);
    frag.appendChild(d);
  }
  rowsEl.appendChild(frag);
}
function markSel(){ rowsEl.querySelectorAll(".r").forEach(e=>e.classList.toggle("sel",selSet.has(+e.dataset.i))); const eb=$("#exportbtn"); if(eb) eb.disabled=selSet.size===0; }
function rowClick(i,e){
  if(e.shiftKey && anchor>=0){ selSet=new Set(); const a=Math.min(anchor,i),b=Math.max(anchor,i); for(let j=a;j<=b;j++)selSet.add(j); sel=i; afterSelect(); }
  else if(e.metaKey||e.ctrlKey){ if(selSet.has(i))selSet.delete(i); else selSet.add(i); sel=i; anchor=i; afterSelect(); }
  else { select(i); }
}
function afterSelect(){ markSel(); insp.hidden=selSet.size===0; if(selSet.size>1) populateMulti(); else if(selSet.size===1) selectPopulate([...selSet][0]); }
function clearDropHL(){ rowsEl.querySelectorAll(".dragover").forEach(x=>x.classList.remove("dragover"));
  document.querySelectorAll(".plitem.droptarget").forEach(x=>x.classList.remove("droptarget")); }
async function addTracksToPlaylist(cpid, syncIds, plEl){
  if(!syncIds.length) return;
  try{ const r=await api("/api/playlist-add",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({container_pid:cpid,sync_ids:syncIds})});
    if(plEl){ const n=plEl.querySelector(".n"); if(n && r && r.count!=null) n.textContent=r.count;
      plEl.classList.add("flash"); setTimeout(()=>plEl.classList.remove("flash"),500); }
    const old=$("#count").textContent; $("#count").textContent="\u2713 Added to playlist";
    setTimeout(()=>{$("#count").textContent=old;},1600);
    // if currently viewing that playlist, refresh it
    if(String(currentCpid)===String(cpid)) loadPlaylist(cpid, (plEl&&plEl.textContent)||"Playlist", plEl);
  }catch(e){ toast("Add to playlist failed: "+e.message, {type:"error"}); }
}
function addDrag(d,i){
  d.onmousedown=e=>{
    if(e.button!==0 || e.target.classList.contains("art") || e.target.tagName==="INPUT") return;
    e.preventDefault();  // stop native text-selection / element drag from stealing the gesture
    const sx=e.clientX, sy=e.clientY; let moved=false, mode=null, toIdx=i, plTarget=null;
    const rect=rowsEl.getBoundingClientRect();
    const mv=ev=>{
      if(!moved && Math.hypot(ev.clientX-sx,ev.clientY-sy)<4) return;
      moved=true; d.classList.add("dragging"); clearDropHL();
      const el=document.elementFromPoint(ev.clientX,ev.clientY);
      const pl=el&&el.closest(".plitem");
      if(pl){ mode="playlist"; plTarget=pl; pl.classList.add("droptarget"); }
      else if(currentCpid!=null){ mode="reorder";
        toIdx=Math.max(0,Math.min(tracks.length-1,Math.floor((ev.clientY-rect.top+rowsEl.scrollTop)/ROWH)));
        const tgt=rowsEl.querySelector('.r[data-i="'+toIdx+'"]'); if(tgt&&toIdx!==i) tgt.classList.add("dragover");
      } else mode=null;
    };
    const up=(ev)=>{
      document.removeEventListener("mousemove",mv); document.removeEventListener("mouseup",up);
      d.classList.remove("dragging"); clearDropHL();
      if(moved){ suppressClick=true; setTimeout(()=>suppressClick=false,60);
        const idxs = selSet.has(i) ? [...selSet] : [i];
        const el = document.elementFromPoint(ev.clientX, ev.clientY);
        const pl = el && el.closest(".plitem");
        if(pl && pl.dataset.cpid){ addTracksToPlaylist(pl.dataset.cpid, idxs.map(j=>tracks[j].sync_id).filter(Boolean), pl); }
        else if(currentCpid!=null && toIdx!==i){ const[mm]=tracks.splice(i,1); tracks.splice(toIdx,0,mm); sel=toIdx; renderList(); persistOrder(); }
      }
    };
    document.addEventListener("mousemove",mv); document.addEventListener("mouseup",up);
  };
}
async function persistOrder(){
  if(tracks.some(t=>!t.sync_id)){ $("#count").textContent="Can't reorder: playlist has streamed songs"; return; }
  try{ await api("/api/playlist-set",{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({container_pid:currentCpid,members:tracks.map(t=>t.sync_id),name:null,commit:true})});
  }catch(e){ toast("Reorder failed: "+e.message, {type:"error"}); }
}
let raf; rowsEl.addEventListener("scroll",()=>{cancelAnimationFrame(raf);raf=requestAnimationFrame(renderList);});

// ---- selection + tagger ----
async function select(i,noFocus){
  if(i<0||i>=tracks.length) return;
  selSet=new Set([i]); anchor=i; sel=i; markSel(); insp.hidden=false;
  await selectPopulate(i);
}
async function selectPopulate(i){
  const t=tracks[i];
  fill({title:t.title,artist:t.artist,album:t.album,genre:t.genre});
  let meta; try{ meta=await api("/api/track?sync_id="+encodeURIComponent(t.sync_id)); }catch(e){ meta=t.meta||null; }
  if(meta) fill(meta);
  loadArt(t.sync_id);
  if(curTab==="props") loadProps(); else if(curTab==="file") loadFileInfo();
  dirtyCheck();
}
async function loadArt(sync_id){
  const img=$("#artimg"), ph=$("#artph");
  img.hidden=true; ph.textContent="\u2026";
  $("#coverinfo").textContent=""; if(!BASE || !sync_id){ ph.textContent="No Artwork"; currentArt=null; return; }
  try{
    const r=await fetch(BASE+"/api/artwork?sync_id="+encodeURIComponent(sync_id));
    if(r.status===200){ const blob=await r.blob(); const url=URL.createObjectURL(blob);
      if(img.dataset.url) URL.revokeObjectURL(img.dataset.url);
      img.src=url; img.dataset.url=url; img.hidden=false; ph.textContent="";
      currentArt={blob,url,type:blob.type};
      img.onload=()=>{ const fmt=(blob.type.split("/")[1]||"").toUpperCase();
        $("#coverinfo").textContent=img.naturalWidth+"\u00d7"+img.naturalHeight+" px  \u00b7  "+fmt+"  \u00b7  "+_kb(blob.size); };
    } else { ph.textContent="No Artwork"; currentArt=null; $("#coverinfo").textContent=""; }
  }catch(e){ ph.textContent="No Artwork"; }
}
function populateMulti(){
  $("#artimg").hidden=true; $("#coverinfo").textContent=""; currentArt=null;
  const items=[...selSet].map(j=>tracks[j]);
  FIELD_KEYS.forEach(k=>{
    const inp=fieldEls[k].querySelector("input");
    if(["title","artist","album","genre"].includes(k)){
      const uniq=[...new Set(items.map(t=>(t[k]==null?"":String(t[k]))))];
      if(uniq.length===1){ inp.value=uniq[0]; orig[k]=uniq[0]; inp.placeholder=""; }
      else { inp.value=""; orig[k]=""; inp.placeholder="Mixed"; }
    } else { inp.value=""; orig[k]=""; inp.placeholder="Mixed"; }
    fieldEls[k].classList.remove("changed");
  });
  $("#artph").textContent=selSet.size+" tracks selected";
  $("#save").disabled=true;
}
function fill(meta){
  FIELD_KEYS.forEach(k=>{const inp=fieldEls[k].querySelector("input"); inp.placeholder="";
    if(meta[k]!=null){inp.value=meta[k];orig[k]=String(meta[k]);} });
  FIELD_KEYS.forEach(k=>fieldEls[k].classList.remove("changed"));
}
function changed(){const c={};FIELD_KEYS.forEach(k=>{const v=fieldEls[k].querySelector("input").value;
  const ch=v!==(orig[k]??"");fieldEls[k].classList.toggle("changed",ch);if(ch)c[k]=v;});return c;}
function dirtyCheck(){const c=changed();const any=Object.keys(c).length>0;$("#save").disabled=!any;
  const t=tracks[sel]; if(t){ any?dirty.add(t.sync_id):dirty.delete(t.sync_id); }
  const el=rowsEl.querySelector('.r[data-i="'+sel+'"]'); el?.classList.toggle("dirty",any);
  return c;}
function multiChanges(){ const c={}; FIELD_KEYS.forEach(k=>{const v=fieldEls[k].querySelector("input").value;
  const ch = v!=="" && v!==(orig[k]||""); fieldEls[k].classList.toggle("changed",ch); if(ch)c[k]=v; }); return c; }
function multiDirty(){ $("#save").disabled=!Object.keys(multiChanges()).length; }
async function bulkSave(){
  const c=multiChanges(); if(!Object.keys(c).length) return;
  const ids=[...selSet].map(j=>tracks[j].sync_id).filter(Boolean); if(!ids.length) return;
  $("#save").disabled=true;
  try{ await api("/api/tag-bulk",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sync_ids:ids,changes:c,commit:true})});
    const entry=[]; [...selSet].forEach(j=>{const t=tracks[j]; Object.keys(c).forEach(k=>{ entry.push({sync_id:t.sync_id,field:k,old:(t[rowKey(k)]??""),new:c[k]}); });});
    recordEdit(entry);
    const nt=selSet.size;
    [...selSet].forEach(j=>{const t=tracks[j]; Object.keys(c).forEach(k=>{ const rk=rowKey(k); if(rk in t) t[rk]=c[k]; });});
    renderList(); markSel(); populateMulti();
    toast("Edited "+nt+" track"+(nt===1?"":"s"), {action:"Undo", onAction:undo});
  }catch(e){ toast("Bulk save failed: "+e.message, {type:"error"}); }
}

/* ---- toasts ---- */
function toast(msg,opts){
  opts=opts||{};
  const wrap=$("#toasts"); const el=document.createElement("div");
  el.className="toast"+(opts.type==="error"?" err":"");
  const m=document.createElement("span"); m.className="tmsg"; m.textContent=msg; el.appendChild(m);
  let dismissed=false;
  const close=()=>{ if(dismissed)return; dismissed=true; el.classList.add("out"); setTimeout(()=>el.remove(),200); };
  if(opts.action){ const b=document.createElement("button"); b.className="taction"; b.textContent=opts.action;
    b.onclick=()=>{ close(); try{opts.onAction&&opts.onAction();}catch(e){} }; el.appendChild(b); }
  wrap.appendChild(el);
  setTimeout(close, opts.ms||(opts.action?6000:3200));
  return el;
}

/* ---- in-app confirm (window.confirm is unreliable in the webview) ---- */
function confirmDialog(msg, yesLabel){
  return new Promise(res=>{
    $("#conf-msg").textContent=msg; $("#conf-yes").textContent=yesLabel||"Confirm";
    $("#confirm").hidden=false;
    const done=v=>{ $("#confirm").hidden=true; $("#conf-yes").onclick=null; $("#conf-no").onclick=null; res(v); };
    $("#conf-yes").onclick=()=>done(true); $("#conf-no").onclick=()=>done(false);
  });
}
function promptDialog(msg, defVal, yesLabel){
  return new Promise(res=>{
    $("#conf-msg").textContent=msg; $("#conf-yes").textContent=yesLabel||"Save";
    const inp=$("#conf-input"); inp.hidden=false; inp.value=defVal||"";
    $("#confirm").hidden=false; setTimeout(()=>{inp.focus();inp.select();},30);
    const done=v=>{ $("#confirm").hidden=true; inp.hidden=true; $("#conf-yes").onclick=null; $("#conf-no").onclick=null; inp.onkeydown=null; res(v); };
    $("#conf-yes").onclick=()=>done(inp.value.trim()||null);
    $("#conf-no").onclick=()=>done(null);
    inp.onkeydown=e=>{ if(e.key==="Enter")done(inp.value.trim()||null); if(e.key==="Escape")done(null); };
  });
}

/* ---- updates (native Tauri updater plugin) ---- */
async function checkUpdate(manual){
  if(!window.__TAURI__){ if(manual) toast("Updates are available in the installed app."); return; }
  const stat=$("#upd-status"), btn=$("#upd-check");
  if(manual){ if(stat) stat.textContent="Checking\u2026"; if(btn) btn.disabled=true; }
  let info;
  try{ info=await window.__TAURI__.core.invoke("check_for_update"); }
  catch(e){ if(manual){ if(stat) stat.textContent="Check failed"; toast("Update check failed: "+(e.message||e),{type:"error"}); } if(btn) btn.disabled=false; return; }
  if(btn) btn.disabled=false;
  if(!info){ if(manual && stat) stat.textContent="You\u2019re up to date"; return; }
  if(stat) stat.textContent="Version "+info.version+" available";
  showUpdate(info);
}
function showUpdate(info){
  $("#upd-ver").textContent="Version "+info.version+(info.date?" \u00b7 "+info.date.slice(0,10):"");
  $("#upd-notes").textContent=(info.notes&&info.notes.trim())||"No release notes provided.";
  const btn=$("#upd-install"); btn.disabled=false; btn.textContent="Install & Restart";
  $("#updmodal").hidden=false;
  $("#upd-later").onclick=()=>{ $("#updmodal").hidden=true; };
  btn.onclick=async()=>{
    btn.disabled=true; btn.textContent="Downloading\u2026";
    try{ await window.__TAURI__.core.invoke("install_update"); /* app relaunches on success */ }
    catch(e){ btn.disabled=false; btn.textContent="Install & Restart"; toast("Install failed: "+(e.message||e),{type:"error"}); }
  };
}
document.getElementById("upd-check")?.addEventListener("click",()=>checkUpdate(true));
document.getElementById("diag-copy")?.addEventListener("click",async()=>{
  const st=$("#diag-status");
  try{
    let txt=IN_APP ? await window.__TAURI__.core.invoke("diagnostics") : "iSync (browser preview)";
    txt+="\nui: base="+BASE+" engineDown="+engineDown+" muxMissing="+muxMissing+" connLost="+connLost+"\n"+navigator.userAgent;
    await navigator.clipboard.writeText(txt); st.textContent="Copied. Paste it into your bug report.";
  }catch(e){ st.textContent="Couldn\u2019t copy: "+e.message; }
});

/* ---- undo / redo (tag edits) ---- */
let undoStack=[], redoStack=[];
const META2ROW={track_number:"track",disc_number:"disc"};
const rowKey=f=>META2ROW[f]||f;
function recordEdit(edits){ if(edits&&edits.length){ undoStack.push(edits); if(undoStack.length>100)undoStack.shift(); redoStack=[]; } }
async function applyEditList(edits){
  await api("/api/apply-edits",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({edits})});
  const bySid={}; edits.forEach(e=>{ (bySid[e.sync_id]=bySid[e.sync_id]||[]).push(e); });
  fullTracks.forEach(t=>{ (bySid[t.sync_id]||[]).forEach(e=>{ const rk=rowKey(e.field); if(rk in t) t[rk]=e.value; }); });
  renderList();
  if(selSet.size===1){ const j=[...selSet][0]; if(tracks[j]&&bySid[tracks[j].sync_id]) selectPopulate(j); }
}
async function undo(){ if(!undoStack.length)return; const entry=undoStack.pop();
  try{ await applyEditList(entry.map(e=>({sync_id:e.sync_id,field:e.field,value:e.old}))); redoStack.push(entry); }
  catch(e){ undoStack.push(entry); toast("Undo failed: "+e.message, {type:"error"}); } }
async function redo(){ if(!redoStack.length)return; const entry=redoStack.pop();
  try{ await applyEditList(entry.map(e=>({sync_id:e.sync_id,field:e.field,value:e.new}))); undoStack.push(entry); }
  catch(e){ redoStack.push(entry); toast("Redo failed: "+e.message, {type:"error"}); } }

async function save(advance){
  if(selSet.size>1) return bulkSave();
  const c=dirtyCheck();
  if(Object.keys(c).length){
    const t=tracks[sel];
    try{ await api("/api/tag",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({sync_id:t.sync_id,changes:c,commit:true})});
      recordEdit(Object.keys(c).map(k=>({sync_id:t.sync_id,field:k,old:(orig[k]??""),new:c[k]})));
      Object.assign(t,c); dirty.delete(t.sync_id);
      FIELD_KEYS.forEach(k=>orig[k]=fieldEls[k].querySelector("input").value);
      changed(); $("#save").disabled=true; renderList();
    }catch(e){ toast("Save failed: "+e.message, {type:"error"}); return; }
  }
  if(advance && sel<tracks.length-1){ const fld=lastField; await select(sel+1,true);
    fieldEls[fld]?.querySelector("input").focus(); scrollToSel(); }
}
function scrollToSel(){const y=sel*ROWH; if(y<rowsEl.scrollTop||y>rowsEl.scrollTop+rowsEl.clientHeight-ROWH){rowsEl.scrollTop=y-rowsEl.clientHeight/2;}}

// ---- events ----
$("#q").addEventListener("input",debounce(async e=>{const q=e.target.value.trim();
  const data=await api("/api/library"+(q?("?q="+encodeURIComponent(q)):""));
  tracks=data.tracks;sel=-1;$("#count").textContent=tracks.length.toLocaleString()+" songs";
  rowsEl.scrollTop=0;renderList(); if(tracks.length) select(0,true);},200));
$("#save").onclick=()=>save(false);
$("#revert").onclick=()=>{FIELD_KEYS.forEach(k=>fieldEls[k].querySelector("input").value=orig[k]??"");dirtyCheck();};
$("#closei").onclick=()=>{insp.hidden=true;};
function proprows(pairs){ return pairs.filter(x=>x[1]!=null&&x[1]!=="").map(x=>`<div class="prow"><span class="k">${esc(x[0])}</span><span class="v">${esc(x[1])}</span></div>`).join("")||`<div class="prow"><span class="k">No data</span></div>`; }
function setTab(name){ curTab=name;
  document.querySelectorAll(".itab").forEach(b=>b.classList.toggle("on",b.dataset.tab===name));
  ["tags","props","file"].forEach(k=>$("#tab-"+k).hidden=(k!==name));
  if(name==="props") loadProps(); else if(name==="file") loadFileInfo();
}
document.querySelectorAll(".itab").forEach(b=>b.onclick=()=>setTab(b.dataset.tab));
async function loadProps(){
  const sid=(sel>=0&&tracks[sel])?tracks[sel].sync_id:null; const box=$("#proplist");
  if(!sid){ box.innerHTML='<div class="prow"><span class="k">No track</span></div>'; return; }
  box.innerHTML='<div class="prow"><span class="k">Reading\u2026</span></div>';
  try{ const p=await api("/api/props?sync_id="+encodeURIComponent(sid));
    box.innerHTML=proprows([["Bitrate",p.bitrate?p.bitrate+" kbps":null],["Sample Rate",p.sample_rate?p.sample_rate+" Hz":null],
      ["Bit Depth",p.bit_depth||"None"],["Duration",p.duration_ms?mmss(p.duration_ms):null],["Channels",p.channels],
      ["Channel Mode",p.channel_mode],["Kind",p.kind],["Tag Formats",p.tag_formats],["Has DRM",p.has_drm]]);
  }catch(e){ box.innerHTML='<div class="prow"><span class="k">Couldn\u2019t read properties</span></div>'; }
}
async function loadFileInfo(){
  const sid=(sel>=0&&tracks[sel])?tracks[sel].sync_id:null; const box=$("#filelist");
  if(!sid){ box.innerHTML='<div class="prow"><span class="k">No track</span></div>'; return; }
  box.innerHTML='<div class="prow"><span class="k">Reading\u2026</span></div>';
  try{ const f=await api("/api/fileinfo?sync_id="+encodeURIComponent(sid));
    box.innerHTML=proprows([["File Name",f.file_name],["File Path",f.file_path],["Extension",f.extension],
      ["File Size",f.file_size?_kb(f.file_size):null],["Date Created",f.date_created],["Date Modified",f.date_modified]]);
  }catch(e){ box.innerHTML='<div class="prow"><span class="k">Couldn\u2019t read file info</span></div>'; }
}
function _abToB64(buf){let s="";const u=new Uint8Array(buf);for(let i=0;i<u.length;i++)s+=String.fromCharCode(u[i]);return btoa(s);}
async function setArt(file){
  if(sel<0||!tracks[sel]||!tracks[sel].sync_id) return;
  const sid=tracks[sel].sync_id;
  try{ const b64=_abToB64(await file.arrayBuffer()); $("#artph").textContent="Saving\u2026";
    await api("/api/art-set",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sync_id:sid,image:b64})});
    loadArt(sid);
  }catch(e){ toast("Change artwork failed: "+e.message, {type:"error"}); loadArt(sid); }
}
async function removeArt(){
  if(sel<0||!tracks[sel]||!tracks[sel].sync_id) return; const sid=tracks[sel].sync_id;
  if(!await confirmDialog("Remove this track's artwork from the phone?")) return;
  try{ await api("/api/art-remove",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sync_id:sid})});
    const img=$("#artimg"); img.hidden=true; $("#artph").textContent="No Artwork";
  }catch(e){ toast("Remove artwork failed: "+e.message, {type:"error"}); }
}
function _kb(n){ return n<1024?n+" B":(n<1048576?(n/1024).toFixed(0)+" KB":(n/1048576).toFixed(1)+" MB"); }
function quickLook(){ if(!currentArt) return; $("#qlimg").src=currentArt.url; $("#quicklook").hidden=false; }
$("#quicklook").onclick=()=>{ $("#quicklook").hidden=true; };
function exportCover(){ if(!currentArt) return; const a=document.createElement("a");
  a.href=currentArt.url; a.download=((tracks[sel]&&tracks[sel].title)||"cover")+"."+((currentArt.type.split("/")[1])||"jpg");
  document.body.appendChild(a); a.click(); a.remove(); }
async function copyCover(){ if(!currentArt) return;
  try{ await navigator.clipboard.write([new ClipboardItem({[currentArt.type]:currentArt.blob})]); }
  catch(e){ toast("Copy image isn't supported here.", {type:"error"}); } }
// right-click menu on the artwork
async function findCover(){
  if(sel<0||!tracks[sel]) return; const t=tracks[sel];
  $("#covhead").textContent="Find Cover \u2014 "+(t.title||"");
  const grid=$("#covgrid"); grid.innerHTML='<div class="covmsg">Searching\u2026</div>'; $("#covers").hidden=false;
  try{
    const q=new URLSearchParams({artist:t.artist||"",title:t.title||"",album:t.album||""});
    const r=await api("/api/find-covers?"+q.toString());
    grid.innerHTML="";
    if(!r.results||!r.results.length){ grid.innerHTML='<div class="covmsg">No covers found</div>'; return; }
    r.results.forEach(c=>{ const d=document.createElement("div"); d.className="covcell";
      d.innerHTML=`<img src="${c.art}" loading="lazy"><div class="covmeta">${esc(c.album||c.title||c.artist)}</div>`;
      d.onclick=()=>applyCover(t.sync_id,c.art,d); grid.appendChild(d); });
  }catch(e){ grid.innerHTML='<div class="covmsg">Error: '+esc(e.message)+'</div>'; }
}
async function applyCover(sid,url,cell){
  cell.classList.add("busy");
  try{ await api("/api/set-cover-url",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sync_id:sid,url})});
    $("#covers").hidden=true; loadArt(sid);
  }catch(e){ toast("Set cover failed: "+e.message, {type:"error"}); cell.classList.remove("busy"); }
}
$("#cov-close").onclick=()=>$("#covers").hidden=true;
document.getElementById("artbox").addEventListener("contextmenu",e=>{
  e.preventDefault(); e.stopPropagation();
  const m=$("#artmenu"); const has=!!currentArt;
  m.innerHTML="";
  const item=(label,fn,disabled)=>{const b=document.createElement("button");b.textContent=label;b.disabled=!!disabled;b.onclick=()=>{m.hidden=true;fn();};m.appendChild(b);};
  item("Change\u2026",()=>$("#art-file").click());
  item("Find Cover\u2026",findCover);
  item("Export\u2026",exportCover,!has);
  item("Quick Look",quickLook,!has);
  item("Copy",copyCover,!has);
  const hr=document.createElement("hr"); m.appendChild(hr);
  item("Remove",removeArt,!has);
  m.style.left=Math.min(e.clientX,innerWidth-180)+"px"; m.style.top=Math.min(e.clientY,innerHeight-200)+"px"; m.hidden=false;
});
document.addEventListener("mousedown",e=>{ const m=$("#artmenu"); if(!m.hidden && !m.contains(e.target)) m.hidden=true; });
$("#artimg").addEventListener("click",quickLook);
$("#art-change").onclick=()=>$("#art-file").click();
$("#art-file").onchange=e=>{ if(e.target.files[0]) setArt(e.target.files[0]); e.target.value=""; };
$("#art-remove").onclick=removeArt;
(function(){ const box=document.getElementById("artbox");
  box.ondragover=e=>{e.preventDefault();box.classList.add("dragover");};
  box.ondragleave=()=>box.classList.remove("dragover");
  box.ondrop=e=>{e.preventDefault();box.classList.remove("dragover");const f=e.dataTransfer.files[0];if(f&&f.type.startsWith("image/"))setArt(f);};
})();
document.addEventListener("input",e=>{if(e.target.matches(".field input")){ selSet.size>1?multiDirty():dirtyCheck(); }});
document.addEventListener("focusin",e=>{const f=e.target.closest(".field");if(f)lastField=f.dataset.k;});
rowsEl.tabIndex=0;
document.addEventListener("keydown",e=>{
  const inField=e.target.matches(".field input"), inSearch=e.target===$("#q");
  if((e.metaKey||e.ctrlKey)&&e.key==="f"){e.preventDefault();$("#q").focus();return;}
  if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="z" && !/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)){ e.preventDefault(); if(e.shiftKey) redo(); else undo(); return; }
  if(view!=="music") return;
  if(e.key==="Enter"&&inField){e.preventDefault();save(true);return;}
  if((e.key==="ArrowDown"||e.key==="ArrowUp")&&!inSearch){
    e.preventDefault(); const ni=sel+(e.key==="ArrowDown"?1:-1);
    if(ni>=0&&ni<tracks.length){const fld=inField?lastField:null;
      select(ni,true).then(()=>{scrollToSel();if(fld)fieldEls[fld]?.querySelector("input").focus();});}
  }
});
$("#dedupe").onclick=findDupes;
$("#exportbtn").onclick=async()=>{
  const ids=[...selSet].map(j=>tracks[j].sync_id).filter(Boolean); if(!ids.length) return;
  const b=$("#exportbtn"), lbl=b.textContent; b.disabled=true; b.textContent="Exporting\u2026";
  try{ const r=await api("/api/export",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sync_ids:ids})});
    $("#count").textContent="Exported "+r.exported+" to "+r.folder;
  }catch(e){ toast("Export failed: "+e.message, {type:"error"}); }
  finally{ b.textContent=lbl; b.disabled=selSet.size===0; }
};
$("#addbtn").onclick=()=>$("#fileimport").click();
function fileB64(f){ return new Promise((res,rej)=>{ const r=new FileReader();
  r.onload=()=>res(String(r.result).split(",")[1]||""); r.onerror=rej; r.readAsDataURL(f); }); }
$("#fileimport").onchange=async e=>{
  const files=[...e.target.files]; e.target.value=""; if(!files.length) return;
  const b=$("#addbtn"), lbl=b.textContent; b.disabled=true; let ok=0;
  for(let k=0;k<files.length;k++){ const f=files[k];
    b.textContent="Importing "+(k+1)+"/"+files.length+"\u2026";
    try{ await api("/api/import",{method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({name:f.name, b64:await fileB64(f)})}); ok++; }
    catch(err){ console.log("import failed:",f.name,err&&err.message); }
  }
  b.textContent=lbl; b.disabled=false;
  await ensureLibrary(true); showAllSongs();
  $("#count").textContent="Imported "+ok+" of "+files.length;
};

async function editCell(cell,i,key){
  const t=tracks[i], old=t[key]||"";
  const inp=document.createElement("input"); inp.className="celled"; inp.value=old;
  cell.textContent=""; cell.appendChild(inp); inp.focus(); inp.select();
  let fin=false;
  const done=async(commit)=>{ if(fin)return; fin=true; const val=inp.value;
    if(commit && val!==old){ try{
      await api("/api/tag",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({sync_id:t.sync_id,changes:{[key]:val},commit:true})});
      t[key]=val;
    }catch(e){ toast("Save failed: "+e.message, {type:"error"}); } }
    renderList(); };
  inp.onkeydown=e=>{ if(e.key==="Enter"){e.preventDefault();done(true);} else if(e.key==="Escape"){e.preventDefault();done(false);} };
  inp.onblur=()=>done(true);
}
function playTrack(i){
  if(i<0||i>=tracks.length) return;
  const t=tracks[i];
  if(!t.sync_id){ $("#ttime").textContent="--:--"; return; }
  select(i,true); playingIdx=i;
  player.src=(BASE||"")+"/api/audio?sync_id="+encodeURIComponent(t.sync_id);
  player.play().catch(()=>{});
}
function togglePlay(){
  if(player.src && !player.paused){ player.pause(); return; }
  if(player.src && player.paused && playingIdx>=0){ player.play().catch(()=>{}); return; }
  if(sel>=0) playTrack(sel);
}
$("#tplay").onclick=togglePlay;
$("#tprev").onclick=()=>playTrack((playingIdx>=0?playingIdx:sel)-1);
$("#tnext").onclick=()=>playTrack((playingIdx>=0?playingIdx:sel)+1);
$("#vol").oninput=e=>{ player.volume=e.target.value/100; };
player.volume=0.8;
$("#scrub").onclick=e=>{ if(!player.duration) return;
  const r=e.currentTarget.getBoundingClientRect(); player.currentTime=((e.clientX-r.left)/r.width)*player.duration; };
player.onplay=()=>{ $("#tplay").textContent="\u23f8"; refreshArtIcons(); };
player.onpause=()=>{ $("#tplay").textContent="\u25b6"; refreshArtIcons(); };
player.onended=()=>{ $("#tplay").textContent="\u25b6"; playTrack(playingIdx+1); };
player.ontimeupdate=()=>{
  const d=player.duration||0, c=player.currentTime||0;
  $("#scrubfill").style.width=(d?(c/d*100):0)+"%";
  $("#ttime").textContent=mmss(c*1000);
};
function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));}
function debounce(fn,ms){let t;return(...a)=>{clearTimeout(t);t=setTimeout(()=>fn(...a),ms);};}

// ---- mock (browser preview) ----
// Demo data for previewing the UI in a plain browser. Never used inside the app (see api()).
// Keep every value invented: this file is public.
function mock(path){
  if(path.startsWith("/api/devices")) return {devices:[
    {udid:"A1",name:"Demo iPhone",model:"iPhone 17 Pro Max",ios:"26.6.1",battery:89},
    {udid:"B2",name:"Demo iPhone 2",model:"iPhone 16 Pro Max",ios:"18.5",battery:52}]};
  if(path.startsWith("/api/select")) return {ok:true};
  if(path.startsWith("/api/device")) return {DeviceName:"Demo iPhone",ModelName:"iPhone 17 Pro Max",
    ProductType:"iPhone18,2",ProductVersion:"26.6.1",SerialNumber:"DEMO00000000",
    TotalDiskCapacity:2048e9,TotalDataAvailable:976.5e9,BatteryCurrentCapacity:100,BatteryIsCharging:true};
  if(path.startsWith("/api/library")){
    const d=[["Juicy Fruit","Mtume","Juicy Fruit","R&B",352533],["Love Come Down","Evelyn King","Get Loose","Disco",330000],
    ["Ghetto Life","Rick James","Street Songs","Funk",251000],["Forget Me Nots","Patrice Rushen","Straight From The Heart","Soul",372000],
    ["Computer Love","Zapp","The New Zapp IV U","Funk",281000],["Between The Sheets","The Isley Brothers","Between The Sheets","R&B",338000],
    ["Square Biz","Teena Marie","It Must Be Magic","R&B",295000],["Outstanding","The Gap Band","Gap Band IV","Funk",289000]];
    return {playlists:[{id:1,name:"Disco / Boogie",count:214},{id:2,name:"Boleros",count:88},{id:3,name:"Bangers",count:302},{id:4,name:"Soul Classics",count:120}],
      tracks:d.map((x,i)=>({title:x[0],artist:x[1],album:x[2],genre:x[3],dur:x[4],sync_id:"m"+i,
        meta:{title:x[0],artist:x[1],album:x[2],album_artist:x[1],genre:x[3],year:1982,track_number:i+1,disc_number:1}}))};
  }
  if(path.startsWith("/api/playlist")) return {tracks:tracks.slice(0,3)};
  if(path.startsWith("/api/track")){const id=new URLSearchParams(path.split("?")[1]).get("sync_id");
    const t=tracks.find(x=>x.sync_id===id);return t?t.meta:{};}
  return {ok:true};
}
function _cmp(a,b){a=(a==null?"":a).toString().toLowerCase();b=(b==null?"":b).toString().toLowerCase();return a<b?-1:a>b?1:0;}
function sortBy(field){
  if(sortState.field===field) sortState.dir*=-1; else { sortState.field=field; sortState.dir=1; }
  const d=sortState.dir;
  tracks.sort((x,y)=>{
    if(field==="dur"||field==="year"||field==="track"||field==="disc") return (((+x[field]||0)-(+y[field]||0)))*d;
    if(field==="artist") return (_cmp(x.artist,y.artist)||_cmp(x.album,y.album)||_cmp(x.title,y.title))*d;
    if(field==="album") return (_cmp(x.album,y.album)||_cmp(x.title,y.title))*d;
    return _cmp(x[field],y[field])*d;
  });
  sel=-1; rowsEl.scrollTop=0; buildHead(); renderList();
}
/* right-click header -> choose columns */
$(".thead").addEventListener("contextmenu",e=>{
  e.preventDefault(); const m=$("#artmenu"); m.innerHTML="";
  ALLCOLS.filter(c=>!c.fixed).forEach(c=>{
    const b=document.createElement("button");
    b.textContent=(colState.vis[c.id]?"\u2713 ":"\u2007\u2007")+(c.label||c.id);
    b.onclick=()=>{ colState.vis[c.id]=!colState.vis[c.id]; saveCols(); buildHead(); applyGrid(); renderList(); m.hidden=true; };
    m.appendChild(b);
  });
  m.style.left=e.clientX+"px"; m.style.top=e.clientY+"px"; m.hidden=false;
});
buildHead(); applyGrid();

// duplicates
function findDupes(){
  const map={};
  fullTracks.forEach(t=>{const k=(t.title||"").trim().toLowerCase()+"|"+(t.artist||"").trim().toLowerCase();
    if(k==="|") return; (map[k]=map[k]||[]).push(t);});
  showDupes(Object.values(map).filter(g=>g.length>1));
}
function showDupes(groups){
  const box=$("#dupelist"); box.innerHTML="";
  $("#dupecount").textContent=groups.length?(groups.length+" duplicate "+(groups.length===1?"group":"groups")):"No duplicates found";
  groups.forEach(g=>{
    const G=document.createElement("div"); G.className="dupegroup";
    const hd=document.createElement("div"); hd.className="dupehd"; hd.textContent=(g[0].title||"")+"  \u00b7  "+(g[0].artist||"");
    G.appendChild(hd);
    g.forEach(t=>{
      const row=document.createElement("div"); row.className="duperow";
      const info=document.createElement("span"); info.textContent=(t.album||"Unknown album")+"  \u00b7  "+mmss(t.dur)+(t.genre?("  \u00b7  "+t.genre):"");
      const del=document.createElement("button"); del.className="fb danger"; del.textContent="Delete"; del.disabled=!t.sync_id;
      del.onclick=async()=>{ if(!await confirmDialog("Delete this copy from the phone? This can't be undone.")) return;
        try{ await api("/api/delete-track",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sync_id:t.sync_id,commit:true})});
          row.remove(); fullTracks=fullTracks.filter(x=>x!==t);
        }catch(e){ toast("Delete failed: "+e.message, {type:"error"}); } };
      row.appendChild(info); row.appendChild(del); G.appendChild(row);
    });
    box.appendChild(G);
  });
  $("#dupes").hidden=false;
}
$("#dupes-close").onclick=()=>{ $("#dupes").hidden=true; showAllSongs(); };

window.addEventListener("contextmenu",e=>e.preventDefault());
/* ---- activity panel: what the engine is doing right now ---- */
let _actOpen=false;
(function initActivity(){
  const btn=document.getElementById("act-btn"), panel=document.getElementById("act-panel");
  if(!btn) return;
  btn.onclick=()=>{ _actOpen=!_actOpen; panel.hidden=!_actOpen; if(_actOpen) pollActivity(); };
  document.addEventListener("mousedown",e=>{ const d=document.getElementById("actdock"); if(_actOpen && d && !d.contains(e.target)){ _actOpen=false; panel.hidden=true; } });
  setInterval(pollActivity, 1200);
})();
function fmtDur(ms){ ms=ms||0; return ms<1000?(ms+"ms"):((ms/1000).toFixed(ms<10000?1:0)+"s"); }
async function pollActivity(){
  if(!BASE) return;
  let r; try{ const resp=await fetch(BASE+"/api/activity"); r=await resp.json(); }catch(e){ return; }
  const running=r.running||0, rows=r.activity||[];
  const dot=document.getElementById("act-dot"), label=document.getElementById("act-label");
  if(dot) dot.classList.toggle("on", running>0);
  if(label) label.textContent = running>0 ? ("Status \u00b7 "+running+" running\u2026") : "Status";
  if(!_actOpen) return;
  const list=document.getElementById("act-list");
  if(!rows.length){ list.innerHTML='<div class="actempty">Nothing yet</div>'; return; }
  list.innerHTML="";
  rows.slice(0,25).forEach(a=>{
    const el=document.createElement("div"); el.className="actrow "+(a.status==="running"?"run":a.status);
    const ic=a.status==="running"?"\u25cf":(a.status==="error"?"\u2715":"\u2713");
    el.innerHTML='<span class="ai">'+ic+'</span><span class="an"></span><span class="at"></span>';
    el.querySelector(".an").textContent=a.name+(a.error?(" \u2014 "+a.error):"");
    el.querySelector(".at").textContent=a.status==="error"?"failed":fmtDur(a.ms);
    list.appendChild(el);
  });
}

/* ---- full device info (More Info) ---- */
const DI_LABELS={DeviceName:"Name",ProductType:"Model Identifier",ModelName:"Model",ProductVersion:"iOS Version",
  BuildVersion:"iOS Build",SerialNumber:"Serial Number",UniqueDeviceID:"UDID",ModelNumber:"Model Number",
  RegulatoryModelNumber:"Regulatory Model",RegionInfo:"Region",PhoneNumber:"Phone Number",WiFiAddress:"Wi-Fi Address",
  BluetoothAddress:"Bluetooth Address",EthernetAddress:"Ethernet Address",CPUArchitecture:"CPU Architecture",
  TimeZone:"Time Zone",DeviceClass:"Device Class",HardwareModel:"Hardware Model",HardwarePlatform:"Hardware Platform",
  ChipID:"Chip ID",UniqueChipID:"ECID",ActivationState:"Activation State",FirmwareVersion:"Firmware Version",
  BasebandVersion:"Baseband Version",BasebandSerialNumber:"Baseband Serial",
  InternationalMobileEquipmentIdentity:"IMEI",InternationalMobileEquipmentIdentity2:"IMEI 2",
  InternationalMobileSubscriberIdentity:"IMSI",IntegratedCircuitCardIdentity:"ICCID",MobileEquipmentIdentifier:"MEID",
  DeviceColor:"Device Color",DeviceEnclosureColor:"Enclosure Color",Language:"Language",Locale:"Locale",
  TelephonyCapability:"Telephony",SIMStatus:"SIM Status",BatteryCurrentCapacity:"Battery %",
  ProductionSOC:"Production SOC",TrustedHostAttached:"Trusted Host",HostAttached:"Host Attached",
  TotalDiskCapacity:"Total Capacity (bytes)",TotalDataAvailable:"Available (bytes)"};
const DI_ORDER=["DeviceName","ModelName","ProductType","ProductVersion","BuildVersion","SerialNumber","UniqueDeviceID",
  "PhoneNumber","InternationalMobileEquipmentIdentity","InternationalMobileEquipmentIdentity2",
  "IntegratedCircuitCardIdentity","InternationalMobileSubscriberIdentity","ActivationState","RegionInfo","TimeZone",
  "Language","Locale","CPUArchitecture","HardwareModel","HardwarePlatform","ChipID","UniqueChipID","BasebandVersion",
  "FirmwareVersion","WiFiAddress","BluetoothAddress","EthernetAddress","BatteryCurrentCapacity"];
function diLabel(k){ return DI_LABELS[k] || k.replace(/([a-z0-9])([A-Z])/g,"$1 $2").replace(/_/g," "); }
async function openDeviceInfo(){
  const list=document.getElementById("di-list"); if(!list) return;
  document.getElementById("devinfo").hidden=false; list.innerHTML='<div class="phmsg">Loading…</div>';
  let r; try{ r=await api("/api/device-full"); }catch(e){ list.innerHTML='<div class="phmsg">'+esc(e.message||"Couldn’t load")+'</div>'; return; }
  if(r.error){ list.innerHTML='<div class="phmsg">'+esc(r.error)+'</div>'; return; }
  const info=r.info||{}, keys=Object.keys(info);
  keys.sort((a,b)=>{ const ia=DI_ORDER.indexOf(a),ib=DI_ORDER.indexOf(b);
    if(ia>=0&&ib>=0) return ia-ib; if(ia>=0) return -1; if(ib>=0) return 1; return diLabel(a).localeCompare(diLabel(b)); });
  if(!keys.length){ list.innerHTML='<div class="phmsg">No information available</div>'; return; }
  list.innerHTML=keys.map(k=>'<div class="dirow"><span class="dk">'+esc(diLabel(k))+'</span><span class="dv">'+esc(String(info[k]))+'</span></div>').join("");
}
document.addEventListener("click",e=>{ if(e.target&&e.target.id==="dev-more") openDeviceInfo(); });
(function(){ const c=document.getElementById("di-close"); if(c) c.onclick=()=>{ document.getElementById("devinfo").hidden=true; };
  const x=document.getElementById("di-export"); if(x) x.onclick=async()=>{
    try{ const r=await api("/api/tool",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action:"export-info"})});
      toast("Saved "+(r&&r.path?r.path.split("/").pop():"device info")+" to Downloads/iSync",{type:"ok"});
    }catch(e){ toast("Export failed: "+e.message,{type:"error"}); } }; })();

boot();

/* ---- Find & Replace ---- */
function openFindReplace(){
  const n=selSet.size;
  $("#fr-all").checked = n===0;
  $("#fr-status").textContent = n>0 ? (n+" selected") : "whole library";
  $("#fr-results").innerHTML=""; $("#fr-apply").disabled=true; $("#fr-apply").textContent="Apply";
  $("#frmodal").hidden=false; $("#fr-find").focus();
}
function frParams(preview){
  const all=$("#fr-all").checked;
  const ids=(!all && selSet.size)?[...selSet].map(j=>tracks[j].sync_id).filter(Boolean):undefined;
  const fields=[...document.querySelectorAll(".fr-f:checked")].map(x=>x.value);
  return { fields, find:$("#fr-find").value, replace:$("#fr-repl").value,
           case_sensitive:$("#fr-case").checked, all:(all||!ids), sync_ids:ids, preview, commit:!preview };
}
const FR_LABELS={title:"Title",artist:"Artist",album:"Album",album_artist:"Album Artist",composer:"Composer",genre:"Genre",comment:"Comment"};
async function frPreview(){
  if(!$("#fr-find").value){ $("#fr-status").textContent="enter text to find"; return; }
  $("#fr-status").textContent="searching…";
  try{
    const r=await api("/api/find-replace",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(frParams(true))});
    const box=$("#fr-results"); box.innerHTML="";
    (r.sample||[]).forEach(c=>{const d=document.createElement("div");d.className="frrow";
      d.innerHTML=`<span class="old">${esc(c.old)}</span><span class="new">${esc(c.new)}</span>`; box.appendChild(d);});
    $("#fr-status").textContent=r.matches?(r.matches+" match"+(r.matches===1?"":"es")):"no matches";
    $("#fr-apply").disabled=!r.matches;
    $("#fr-apply").textContent=r.matches?("Apply ("+r.matches+")"):"Apply";
  }catch(e){ $("#fr-status").textContent="error: "+e.message; }
}
async function frApply(){
  $("#fr-apply").disabled=true; $("#fr-status").textContent="applying…";
  try{
    const r=await api("/api/find-replace",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(frParams(false))});
    recordEdit((r.changed||[]).map(c=>({sync_id:c.sync_id,field:c.field,old:c.old,new:c.new})));
    const byId={}; (r.changed||[]).forEach(c=>{ (byId[c.sync_id]=byId[c.sync_id]||[]).push(c); });
    fullTracks.forEach(t=>{ (byId[t.sync_id]||[]).forEach(c=>{ if(c.field in t) t[c.field]=c.new; }); });
    renderList();
    $("#fr-status").textContent="applied to "+(r.applied||0);
    if(r.applied) toast("Replaced in "+r.applied+" track"+(r.applied===1?"":"s"), {action:"Undo", onAction:undo});
    setTimeout(()=>{ $("#frmodal").hidden=true; }, 800);
  }catch(e){ $("#fr-status").textContent="error: "+e.message; $("#fr-apply").disabled=false; }
}
$("#frbtn").onclick=openFindReplace;
$("#fr-close").onclick=()=>$("#frmodal").hidden=true;
$("#fr-preview").onclick=frPreview;
$("#fr-apply").onclick=frApply;
$("#fr-find").addEventListener("input",()=>{ $("#fr-apply").disabled=true; });
$("#fr-all-f").onclick=()=>{ document.querySelectorAll(".fr-f").forEach(x=>x.checked=true); $("#fr-apply").disabled=true; };
$("#fr-none-f").onclick=()=>{ document.querySelectorAll(".fr-f").forEach(x=>x.checked=false); $("#fr-apply").disabled=true; };
document.querySelectorAll(".fr-f").forEach(x=>x.addEventListener("change",()=>{ $("#fr-apply").disabled=true; }));
document.addEventListener("keydown",e=>{ if(e.key==="Escape" && !$("#frmodal").hidden) $("#frmodal").hidden=true; });



/* ---- row context menu ---- */
async function exportSel(ids){
  if(!ids.length) return;
  try{ const r=await api("/api/export",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sync_ids:ids})});
    toast("Exported "+r.exported+" to Downloads/iSync Export");
  }catch(e){ toast("Export failed: "+e.message,{type:"error"}); }
}
async function deleteSel(ids){
  if(!ids.length) return;
  if(!await confirmDialog("Delete "+ids.length+" track"+(ids.length===1?"":"s")+" from the phone? This cannot be undone.")) return;
  let ok=0;
  for(const sid of ids){ try{ await api("/api/delete-track",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sync_id:sid,commit:true})}); ok++; }catch(e){} }
  const gone=new Set(ids); fullTracks=fullTracks.filter(x=>!gone.has(x.sync_id)); tracks=tracks.filter(x=>!gone.has(x.sync_id));
  selSet.clear(); sel=-1; insp.hidden=true; renderList();
  toast("Deleted "+ok+" track"+(ok===1?"":"s"));
}
function rowMenu(e,i){
  e.preventDefault(); e.stopPropagation();
  if(!selSet.has(i)){ selSet=new Set([i]); anchor=i; sel=i; markSel(); afterSelect(); }
  const ids=[...selSet].map(j=>tracks[j].sync_id).filter(Boolean);
  const m=$("#rowmenu"); m.innerHTML="";
  const item=(label,fn,cls)=>{const b=document.createElement("button"); if(cls)b.className=cls; b.textContent=label; b.onclick=()=>{m.hidden=true; fn();}; m.appendChild(b);};
  const hr=()=>m.appendChild(document.createElement("hr"));
  item(selSet.size>1?("Play \u201c"+(tracks[i].title||"")+"\u201d"):"Play", ()=>playTrack(i));
  item("Find Cover\u2026", ()=>{ sel=i; findCover(); });
  item(PC?"Export to PC":"Export to Mac", ()=>exportSel(ids));
  item("Get Info", ()=>{ select(i,true); });
  const pls=document.querySelectorAll("#playlists .plitem");
  if(pls.length){ hr(); pls.forEach(pl=>{ const name=(pl.querySelector("span")&&pl.querySelector("span").textContent)||"Playlist";
    item("Add to "+name, ()=>addTracksToPlaylist(pl.dataset.cpid, ids, pl)); }); }
  hr();
  item("Delete", ()=>deleteSel(ids), "danger");
  const mw=200, mh=Math.min(360, m.childElementCount*30+10);
  m.style.left=Math.min(e.clientX, innerWidth-mw)+"px"; m.style.top=Math.min(e.clientY, innerHeight-mh)+"px"; m.hidden=false;
}
rowsEl.addEventListener("contextmenu",e=>{ const r=e.target.closest(".r"); if(!r)return; rowMenu(e, +r.dataset.i); });
document.addEventListener("mousedown",e=>{ const m=$("#rowmenu"); if(m && !m.hidden && !m.contains(e.target)) m.hidden=true; });

/* ---- Photos ---- */
let showArt=(()=>{try{return localStorage.getItem('isync.rowart')!=='0';}catch(e){return true;}})();
let photosLoaded=false, phSel=new Set(), phList=[];
let phAlbums=[], phMoments={}, phFilter={album:null, type:"all"};
let phObserver=null, phQueue=[], phWorking=false;
let phFiltered=[], phRendered=0, phSecEl=null, phLastDay=null, phScrollBound=false;
const PH_PAGE=240;

const PH_TYPES=[["all","All Photos"],["photo","Photos"],["video","Videos"],
  ["live","Live"],["portrait","Portrait"],["screenshot","Screenshots"],
  ["panorama","Panoramas"],["favorite","Favorites"],["burst","Bursts"]];

async function loadPhotos(force){
  if(photosLoaded && !force && phFilter.album===null) return;
  const grid=$("#phgrid"); grid.innerHTML='<div class="phmsg">Loading photos\u2026</div>';
  try{
    const q = phFilter.album!=null ? "?album="+encodeURIComponent(phFilter.album) : "";
    const r=await api("/api/photo-library"+q);
    if(r && r.building){
      grid.innerHTML='<div class="phmsg">Building your Photos library\u2026<br><span style="opacity:.6">first time only, this can take a minute</span></div>';
      if(!$("#v-photos").hidden) setTimeout(()=>loadPhotos(true), 3000);
      return;
    }
    if(r && r.ok){
      phList=r.assets||[]; phAlbums=r.albums||phAlbums; phMoments=r.moments||{};
    }else{
      // DB unavailable: flat DCIM walk, no metadata
      phList=(r&&r.photos||[]).map(p=>({path:p.path,name:p.name,kind:p.kind,w:0,h:0,
        date:p.mtime?parseFloat(p.mtime):null}));
      phAlbums=[]; phMoments={};
    }
    photosLoaded=true; phSel.clear();
    renderRail(); renderPhotos();
  }catch(e){ grid.innerHTML='<div class="phmsg">Error: '+esc(e.message)+'</div>'; }
}

function renderRail(){
  const side=$("#phside"); if(!side) return;
  const chip=(id,label,n)=>'<div class="pschip'+(phFilter.type===id&&phFilter.album===null?" on":"")
    +'" data-type="'+id+'">'+esc(label)+(n!=null?'<span class="pcount">'+n+'</span>':'')+'</div>';
  let html='<div class="psec">Library</div>';
  html+=PH_TYPES.map(t=>chip(t[0],t[1])).join("");
  if(phAlbums.length){
    html+='<div class="psec">Albums</div>';
    html+=phAlbums.map(a=>'<div class="palbum'+(phFilter.album==a.uid?" on":"")+'" data-album="'+a.uid+'">'
      +'<span class="pname">'+esc(a.title||"Album")+'</span>'
      +(a.count!=null?'<span class="pcount">'+a.count+'</span>':'')+'</div>').join("");
  }
  side.innerHTML=html;
  side.querySelectorAll(".pschip").forEach(c=>c.onclick=()=>{
    phFilter.type=c.dataset.type;
    if(phFilter.album!=null){ phFilter.album=null; loadPhotos(true); } else { renderRail(); renderPhotos(); }
  });
  side.querySelectorAll(".palbum").forEach(c=>c.onclick=()=>{
    phFilter.album=(phFilter.album==c.dataset.album)?null:c.dataset.album;
    phFilter.type="all"; loadPhotos(true);
  });
}

function phMatch(a){
  const t=phFilter.type;
  if(t==="all") return true;
  if(t==="photo") return a.kind!=="video";
  if(t==="video") return a.kind==="video";
  return !!a[t];  // live / portrait / favorite / hdr / burst
}

function fmtVidDur(s){ s=Math.round(s||0); const m=Math.floor(s/60); return m+":"+String(s%60).padStart(2,"0"); }
function phDayKey(ts){ const d=new Date(ts*1000); return d.getFullYear()+"-"+d.getMonth()+"-"+d.getDate(); }
function phDayLabel(ts){
  const d=new Date(ts*1000), n=new Date();
  const same=(a,b)=>a.getFullYear()==b.getFullYear()&&a.getMonth()==b.getMonth()&&a.getDate()==b.getDate();
  if(same(d,n)) return "Today";
  const y=new Date(n); y.setDate(n.getDate()-1); if(same(d,y)) return "Yesterday";
  return d.toLocaleDateString(undefined,{weekday:"short",month:"short",day:"numeric",year:"numeric"});
}

function renderPhotos(){
  const grid=$("#phgrid"); grid.innerHTML="";
  if(phObserver){ phObserver.disconnect(); phObserver=null; } phQueue=[]; phWorking=false;
  phFiltered=phList.filter(phMatch); phRendered=0; phSecEl=null; phLastDay=null;
  if(!phFiltered.length){ grid.innerHTML='<div class="phmsg">No photos here</div>'; phUpdateBar(); return; }
  phObserver=new IntersectionObserver((ents)=>{
    for(const e of ents){ if(e.isIntersecting){ phObserver.unobserve(e.target); phQueue.push(e.target); } }
    phPump();
  }, {root:grid, rootMargin:"500px"});
  if(!phScrollBound){
    grid.addEventListener("scroll",()=>{
      if(phRendered<phFiltered.length && grid.scrollTop+grid.clientHeight > grid.scrollHeight-700) renderNextPage();
    });
    phScrollBound=true;
  }
  renderNextPage();
}

function renderNextPage(){
  const grid=$("#phgrid");
  const end=Math.min(phRendered+PH_PAGE, phFiltered.length);
  for(let i=phRendered;i<end;i++){
    const ph=phFiltered[i], ts=ph.date||0, key=ts?phDayKey(ts):"nodate";
    if(key!==phLastDay){
      phLastDay=key;
      const h=document.createElement("div"); h.className="phhead";
      const m=ph.moment!=null?phMoments[ph.moment]:null;
      const title=(m&&m.title&&m.title.trim())?m.title.trim():null;
      h.textContent=(ts?phDayLabel(ts):"No date")+(title?"  \u00b7  "+title:"");
      grid.appendChild(h);
      phSecEl=document.createElement("div"); phSecEl.className="phsec"; grid.appendChild(phSecEl);
    }
    const d=document.createElement("div"); d.className="phcell";
    d.dataset.path=ph.path; d.dataset.kind=ph.kind; d.dataset.i=i;
    if(phSel.has(ph.path)) d.classList.add("sel");
    let badges="";
    if(ph.kind==="video") badges+='<span class="vbadge">\u25b6 '+fmtVidDur(ph.dur)+'</span>';
    else if(ph.live) badges+='<span class="ptag">LIVE</span>';
    else if(ph.portrait) badges+='<span class="ptag">PORTRAIT</span>';
    if(ph.favorite) badges+='<span class="pfav">\u2665</span>';
    d.innerHTML='<div class="noimg phpending"></div>'+badges;
    d.onclick=()=>{ if(phSel.has(ph.path)){phSel.delete(ph.path);d.classList.remove("sel");}
      else {phSel.add(ph.path);d.classList.add("sel");} phUpdateBar(); };
    if(ph.path) d.ondblclick=()=>{ $("#qlimg").src=(BASE||"")+"/api/photo-full?path="+encodeURIComponent(ph.path); $("#quicklook").hidden=false; };
    phSecEl.appendChild(d); phObserver.observe(d);
  }
  phRendered=end; phUpdateBar();
}

async function phPump(){
  if(phWorking) return; phWorking=true; phUpdateBar();
  while(phQueue.length){
    phQueue.sort((a,b)=>(+a.dataset.i)-(+b.dataset.i));
    const batch=[]; while(batch.length<12 && phQueue.length){ const c=phQueue.shift(); if(c && !c.dataset.loaded) batch.push(c); }
    if(!batch.length) continue;
    const paths=batch.map(c=>c.dataset.path);
    try{
      const r=await api("/api/photo-thumbs",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({paths})});
      const thumbs=(r&&r.thumbs)||{};
      batch.forEach(cell=>{
        const u=thumbs[cell.dataset.path]; const n=cell.querySelector(".noimg");
        if(u){ const img=new Image(); img.onload=()=>{ if(n) n.remove(); cell.insertBefore(img, cell.firstChild); };
          img.onerror=()=>{ if(n) n.classList.remove("phpending"); }; img.src=u; }
        else if(n){ n.classList.remove("phpending"); }
        cell.dataset.loaded="1";
      });
    }catch(e){ batch.forEach(cell=>{ const n=cell.querySelector(".noimg"); if(n) n.classList.remove("phpending"); cell.dataset.loaded="1"; }); }
  }
  phWorking=false; phUpdateBar();
}

function phUpdateBar(){
  const total=phFiltered.length||phList.length;
  $("#phcount").textContent = total.toLocaleString()+" items"
    +(phWorking?"  \u00b7  loading\u2026":"")+(phSel.size?("  \u00b7  "+phSel.size+" selected"):"");
  $("#ph-export").disabled = phSel.size===0;
}
$("#ph-refresh").onclick=()=>{ photosLoaded=false; loadPhotos(true); };
$("#ph-selall").onclick=()=>{
  if(phFiltered.length && phSel.size>=phFiltered.length){ phSel.clear(); }
  else { phFiltered.forEach(p=>phSel.add(p.path)); }
  document.querySelectorAll("#phgrid .phcell").forEach(c=>c.classList.toggle("sel",phSel.has(c.dataset.path)));
  phUpdateBar();
};
$("#ph-export").onclick=async()=>{
  const paths=[...phSel]; if(!paths.length) return;
  const b=$("#ph-export"), lbl=b.textContent; b.disabled=true; b.textContent="Exporting\u2026";
  try{
    const r=await api("/api/photos-export",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({paths})});
    if(r&&r.ok) toast("Exported "+r.exported+" to "+r.folder,{type:"ok"});
    else toast((r&&r.error)||"Export failed",{type:"error"});
  }catch(e){ toast("Export failed: "+e.message,{type:"error"}); }
  finally{ b.textContent=lbl; b.disabled=phSel.size===0; }
};
function setStBtn(txt,dis){ const b=$("#st-breakdown"); if(b){ b.textContent=txt; b.disabled=!!dis; } }
async function computeStorage(){
  stRunning=true; setStBtn("Measuring\u2026",true);
  try{
    const r=await api("/api/storage-compute",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});
    if(!r.ok){ stRunning=false; setStBtn("Recalculate",false); toast(r.error||"Couldn\u2019t start",{type:"error"}); return; }
    if(stPoll) clearInterval(stPoll);
    stPoll=setInterval(async()=>{
      const st=await api("/api/storage-breakdown").catch(()=>null); if(!st) return;
      if(st.running) setStBtn("Measuring "+(st.phase||"")+"\u2026",true);
      if(!st.running){ clearInterval(stPoll); stPoll=null; stRunning=false;
        if(st.error){ setStBtn("Recalculate",false); toast("Breakdown failed: "+st.error,{type:"error"}); }
        else if(st.result){ storageResult=st.result; renderStorage(st.result); } }
    }, 1500);
  }catch(e){ stRunning=false; setStBtn("Recalculate",false); toast("Breakdown failed: "+e.message,{type:"error"}); }
}
function renderStorage(res){
  const el=document.querySelector("#ovwrap .storage"); if(!el) return;
  const total=res.total||1;
  const segs=ST_CATS.map(([k,,color])=>`<div class="stseg" style="width:${(res[k]||0)/total*100}%;background:${color}"></div>`).join("");
  const legs=ST_CATS.map(([k,label,color])=>`<span><i style="background:${color}"></i>${label} ${gb(res[k]||0)} GB</span>`).join("")
    +`<span><i style="background:var(--art)"></i>Free ${gb(res.free||0)} GB</span><span style="margin-left:auto">${gb(res.used||0)} GB of ${gb(total)} GB used</span>`;
  el.innerHTML=`<div class="stbar">${segs}</div><div class="stleg">${legs}</div><button class="fb" id="st-breakdown" style="margin-top:6px">Recalculate</button>`;
}
document.addEventListener("click",e=>{ if(e.target&&e.target.id==="st-breakdown") computeStorage(); });

/* ---- Settings ---- */
function applyTheme(mode){
  const h=document.documentElement; h.classList.remove("theme-dark","theme-light");
  if(mode==="dark") h.classList.add("theme-dark"); else if(mode==="light") h.classList.add("theme-light");
  try{ localStorage.setItem("isync.theme",mode); }catch(e){}
  document.querySelectorAll("#theme-seg button").forEach(b=>b.classList.toggle("on",b.dataset.theme===mode));
}
applyTheme((()=>{ try{ return localStorage.getItem("isync.theme")||"auto"; }catch(e){ return "auto"; } })());
document.querySelectorAll("#theme-seg button").forEach(b=>b.onclick=()=>applyTheme(b.dataset.theme));
(function(){ const v=showArt?"1":"0"; document.querySelectorAll("#art-seg button").forEach(b=>b.classList.toggle("on",b.dataset.art===v)); })();
document.querySelectorAll("#art-seg button").forEach(b=>b.onclick=()=>{
  showArt=b.dataset.art==="1"; try{ localStorage.setItem("isync.rowart",showArt?"1":"0"); }catch(e){}
  document.querySelectorAll("#art-seg button").forEach(x=>x.classList.toggle("on",x===b));
  if(view==="music") renderList();
});
$("#set-switch").onclick=()=>{ if(devicesList.length>1) showPicker(); else toast("Only one device connected.", {type:"error"}); };
async function loadSettings(){
  try{
    const d=await api("/api/device");
    window._devName=d.DeviceName||"iPhone";
    $("#set-device").textContent=(d.DeviceName||"iPhone")+(d.ModelName?("  \u00b7  "+d.ModelName):"")+(d.ProductVersion?("  \u00b7  iOS "+d.ProductVersion):"");
    const total=Number(d.TotalDiskCapacity||0), avail=Number(d.TotalDataAvailable||0);
    if(total) $("#set-storage").textContent=gb(total-avail)+" / "+gb(total)+" GB used";
    const batt=d.BatteryCurrentCapacity;
    if(batt!=null) $("#set-battery").textContent=batt+"%"+(d.BatteryIsCharging?" (charging)":"");
    try{ const bi=await api("/api/battery");
      if(bi && !bi.error){
        const bits=[];
        if(batt!=null) bits.push(batt+"%"+(bi.is_charging||d.BatteryIsCharging?" (charging)":""));
        if(bi.health_pct!=null) bits.push(bi.health_pct+"% health");
        if(bi.cycle_count!=null) bits.push(bi.cycle_count+" cycles");
        if(bi.temperature_c!=null) bits.push(bi.temperature_c+"\u00b0C");
        if(bits.length) $("#set-battery").textContent=bits.join("  \u00b7  ");
      }
    }catch(e){}
  }catch(e){}
  try{
    const m=await api("/api/mcp-info");
    const cp=(txt)=>{ if(!txt) return; navigator.clipboard.writeText(txt); const ok=$("#mcp-copied");
      if(ok){ ok.hidden=false; setTimeout(()=>ok.hidden=true,1500); } };
    const set=(id,txt)=>{ const el=$("#"+id); if(el){ el.textContent=txt||""; el.onclick=()=>cp(txt); } };
    set("mcp-cmd", m.claude_cmd || "Starting MCP server\u2026 reopen Settings in a moment.");
    set("mcp-codex", m.codex_cmd);
    set("mcp-opencode", m.opencode_cmd);
    set("mcp-url", m.url);
    set("mcp-snippet", m.config_json);
    const st=$("#mcp-status");
    if(st){ st.textContent = m.registered ? "Registered with the Claude desktop app. If this is the first run, quit and reopen Claude once." : "Setting up\u2026 reopen Settings in a moment."; if(m.registered) st.classList.add("ok"); }
    const b=$("#mcp-copy"); if(b) b.onclick=()=>cp(m.config_json);
  }catch(e){}
  loadEncryption(); loadSecurity();
}

async function loadEncryption(){
  const st=document.getElementById("enc-state"), ctl=document.getElementById("enc-ctl");
  if(!st||!ctl) return;
  let r; try{ r=await api("/api/backup-encryption"); }catch(e){ st.textContent="Unavailable"; return; }
  if(r.error){ st.textContent="Unavailable"; return; }
  const on=!!r.will_encrypt;
  st.textContent=on?"On":"Off";
  ctl.innerHTML=""; const btn=document.createElement("button"); btn.className="fb"; btn.textContent=on?"Turn off\u2026":"Turn on\u2026";
  btn.onclick=()=>encForm(on); ctl.appendChild(btn);
}
function encForm(on){
  const ctl=document.getElementById("enc-ctl"); ctl.innerHTML="";
  const pw=document.createElement("input"); pw.type="password"; pw.className="celled"; pw.style.width="180px";
  pw.placeholder=on?"Current backup password":"New backup password";
  const save=document.createElement("button"); save.className="fb"; save.textContent=on?"Turn off":"Turn on";
  const cancel=document.createElement("button"); cancel.className="fb"; cancel.textContent="Cancel";
  ctl.appendChild(pw); ctl.appendChild(document.createTextNode(" ")); ctl.appendChild(save); ctl.appendChild(document.createTextNode(" ")); ctl.appendChild(cancel);
  pw.focus();
  cancel.onclick=()=>loadEncryption();
  save.onclick=async()=>{
    const v=pw.value; if(!v){ toast("Enter the password first",{type:"error"}); return; }
    save.disabled=true; save.textContent="Working\u2026";
    const body=on?{enable:false,old:v}:{enable:true,new:v};
    try{ const r=await api("/api/backup-encryption",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
      if(r.ok){ toast(on?"Backup encryption turned off":"Backup encryption turned on",{type:"ok"}); }
      else{ toast("Failed: "+(r.error||"check the password"),{type:"error"}); }
    }catch(e){ toast("Failed: "+e.message,{type:"error"}); }
    loadEncryption();
  };
  pw.onkeydown=(e)=>{ if(e.key==="Enter") save.onclick(); if(e.key==="Escape") cancel.onclick(); };
}


/* ---- Files (AFC browser) ---- */
let filesInit=false, flPath="/", flSel=new Set();
async function loadFiles(path){
  flPath=path||"/"; flSel.clear();
  $("#fl-path").textContent=flPath;
  $("#fl-up").disabled = flPath==="/";
  const box=$("#fllist"); box.innerHTML='<div class="phmsg">Loading\u2026</div>';
  try{
    const r=await api("/api/files?path="+encodeURIComponent(flPath));
    box.innerHTML="";
    if(r.error){ box.innerHTML='<div class="phmsg">Can\u2019t open: '+esc(r.error)+'</div>'; return; }
    const ents=r.entries||[];
    if(!ents.length){ box.innerHTML='<div class="phmsg">Empty folder</div>'; }
    ents.forEach(e=>{
      const row=document.createElement("div"); row.className="flrow"+(e.dir?" dir":""); row.dataset.name=e.name; row.dataset.dir=e.dir?"1":"";
      row.innerHTML=`<span class="fi">${e.dir?"\uD83D\uDCC1":"\uD83D\uDCC4"}</span><span class="fn">${esc(e.name)}</span>`+
        `<span class="fsz">${e.dir?"":_kb(e.size)}</span><span class="fdt"></span>`;
      if(e.dir){ row.querySelector(".fn").onclick=()=>loadFiles(joinPath(flPath,e.name)); row.ondblclick=()=>loadFiles(joinPath(flPath,e.name)); }
      else{ row.onclick=()=>{ const p=joinPath(flPath,e.name);
        if(flSel.has(p)){flSel.delete(p);row.classList.remove("sel");} else {flSel.add(p);row.classList.add("sel");} flUpdateBar(); }; }
      box.appendChild(row);
    });
    flUpdateBar();
  }catch(err){ box.innerHTML='<div class="phmsg">Error: '+esc(err.message)+'</div>'; }
}
function joinPath(base,name){ return base==="/"?("/"+name):(base.replace(/\/$/,"")+"/"+name); }
function flUpdateBar(){ const n=flSel.size; $("#fl-export").disabled=n===0; $("#fl-del").disabled=n===0; }
$("#fl-up").onclick=()=>{ if(flPath==="/")return; const parts=flPath.replace(/\/$/,"").split("/"); parts.pop(); loadFiles(parts.join("/")||"/"); };
$("#fl-export").onclick=async()=>{
  const paths=[...flSel]; if(!paths.length) return;
  const b=$("#fl-export"), lbl=b.textContent; b.disabled=true; b.textContent="Exporting\u2026";
  try{ const r=await api("/api/files-export",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({paths})});
    $("#fl-path").textContent="Exported "+r.exported+" to "+r.folder;
  }catch(e){ toast("Export failed: "+e.message, {type:"error"}); }
  finally{ b.textContent=lbl; b.disabled=flSel.size===0; }
};
$("#fl-del").onclick=async()=>{
  const paths=[...flSel]; if(!paths.length) return;
  if(!await confirmDialog("Delete "+paths.length+" file"+(paths.length===1?"":"s")+" from the phone? This cannot be undone.")) return;
  for(const p of paths){ try{ await api("/api/file-delete",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({path:p})}); }catch(e){ console.log("delete failed",p,e.message); } }
  loadFiles(flPath);
};


/* ---- Backups ---- */
let bkPoll=null;
async function loadBackups(){
  loadDataExport();
  await refreshBackupList();
  const st=await api("/api/backup-status").catch(()=>({}));
  if(st.running){ startBackupPolling(); } else { showBackupStatus(st); }
}
async function refreshBackupList(){
  try{ const r=await api("/api/backup-list");
    $("#bk-dir").textContent=r.dir;
    if(!r.backups||!r.backups.length){ $("#bk-list").textContent="No backups yet"; return; }
    $("#bk-list").innerHTML=r.backups.map(b=>`${esc(b.device||b.udid)} \u00b7 ${_gb(b.size)} GB${b.date?(" \u00b7 "+esc(b.date.slice(0,10))):""}`).join("<br>");
  }catch(e){ $("#bk-list").textContent="\u2014"; }
}
function _gb(b){ return (Number(b||0)/1e9).toFixed(2); }
let bkTick=null;
function fmtElapsed(s){ s=Math.max(0,Math.round(s)); const m=Math.floor(s/60); return (m?m+"m ":"")+(s%60)+"s"; }
function startElapsed(started){
  if(!started || bkTick) return;
  const upd=()=>{ const e=$("#bk-elapsed"); if(e) e.textContent=fmtElapsed(Date.now()/1000-started); };
  upd(); bkTick=setInterval(upd,1000);
}
function stopElapsed(){ if(bkTick){ clearInterval(bkTick); bkTick=null; } const e=$("#bk-elapsed"); if(e) e.textContent=""; }
function showBackupStatus(st){
  const btn=$("#bk-start"), wrap=$("#bk-progwrap"), fill=$("#bk-fill"), bar=fill&&fill.parentElement;
  if(st && st.running){
    btn.disabled=true; wrap.hidden=false; $("#bk-status").textContent="";
    const pct=st.pct||0, gb=st.bytes?(" \u00b7 "+_gb(st.bytes)+" GB"):"", nf=st.files?(" \u00b7 "+st.files.toLocaleString()+" files"):"";
    if(pct>0){ bar.classList.remove("indet"); fill.style.width=pct+"%"; $("#bk-pct").textContent="Backing up\u2026 "+pct.toFixed(0)+"%"+gb+nf; }
    else if(st.bytes){ bar.classList.add("indet"); fill.style.width=""; $("#bk-pct").textContent="Copying\u2026"+gb+nf; }
    else { bar.classList.add("indet"); fill.style.width=""; $("#bk-pct").textContent="Preparing backup\u2026"; }
    startElapsed(st.started);
  } else {
    stopElapsed(); if(bar) bar.classList.remove("indet"); if(fill) fill.style.width="0%";
    if(st && st.error){ btn.disabled=false; wrap.hidden=true; $("#bk-status").textContent="Failed: "+st.error; }
    else if(st && st.done){ btn.disabled=false; wrap.hidden=true; $("#bk-status").textContent="Backup complete"; }
    else { btn.disabled=false; wrap.hidden=true; $("#bk-status").textContent=""; }
  }
}
function startBackupPolling(){
  if(bkPoll) clearInterval(bkPoll);
  bkPoll=setInterval(async()=>{
    const st=await api("/api/backup-status").catch(()=>null); if(!st) return;
    showBackupStatus(st);
    if(!st.running){ clearInterval(bkPoll); bkPoll=null; refreshBackupList(); }
  }, 1500);
}
$("#bk-start").onclick=async()=>{
  if(!await confirmDialog("Start a full backup of the phone to this "+(PC?"PC":"Mac")+"? This can take a while and use a lot of disk space.")) return;
  $("#bk-start").disabled=true; $("#bk-status").textContent="Starting\u2026";
  try{ const r=await api("/api/backup-start",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({})});
    if(!r.ok){ $("#bk-status").textContent=r.error||"Could not start"; $("#bk-start").disabled=false; return; }
    $("#bk-progwrap").hidden=false; startBackupPolling();
  }catch(e){ $("#bk-status").textContent="Error: "+e.message; $("#bk-start").disabled=false; }
};


/* ---- device connect/disconnect watcher ---- */
let connLost=false;
function showConnBanner(on){ const b=$("#connbanner"); if(!b) return; if(on) b.textContent=connText(); b.hidden=!on; }
async function watchConn(){
  if(engineDown || (IN_APP && !BASE)) return;   // engine gone, or still starting
  const ctl=new AbortController(); const t=setTimeout(()=>ctl.abort(),6000);
  try{
    const resp=await fetch((BASE||"")+"/api/connected",{signal:ctl.signal}); const r=await resp.json();
    const has=!!r.connected, wasMissing=muxMissing; muxMissing = r.mux===false;
    if(!has){ connLost=true; showConnBanner(true); if(wasMissing!==muxMissing) loadDevice().catch(()=>{}); }   // refresh the sidebar hint
    else if(connLost){ connLost=false; showConnBanner(false); toast("iPhone reconnected"); reloadCurrentView(); }
  }catch(e){
    // the engine did not answer: ask the shell whether it is still alive before blaming the cable
    if(IN_APP){ try{ const st=await window.__TAURI__.core.invoke("engine_status"); if(st.exited){ engineStopped(st.exited); return; } }catch(_){} }
    if(!connLost){ connLost=true; showConnBanner(true); }
  }
  finally{ clearTimeout(t); }
}
async function reloadCurrentView(){
  try{ await loadDevice(); }catch(e){}
  const v=view;
  try{
    if(v==="music"){ await ensureLibrary(true); showAllSongs(); }
    else if(v==="tones") loadTones();
    else if(v==="photos") loadPhotos(true);
    else if(v==="settings") loadSettings();
    else if(v==="backups") loadBackups();
    else if(v==="apps") loadApps(true);
    else if(v==="profiles") loadProfiles();
    else if(v==="files") loadFiles("/");
  }catch(e){}
}
setInterval(watchConn, 4000);


/* ---- Apps (installed app management) ---- */
let appsInit=false, appsCache=null;
function renderApps(list, withSizes){
  const box=$("#applist"); box.innerHTML="";
  if(!list.length){ box.innerHTML='<div class="phmsg">No user apps found</div>'; return; }
  const tot=withSizes?gb(list.reduce((a,x)=>a+(x.size||0),0))+" GB":"\u2026";
  $("#appcount").textContent=list.length+" apps \u00b7 "+tot;
  list.forEach(app=>{
    const row=document.createElement("div"); row.className="approw";
    row.innerHTML=`<div class="appmain"><div class="an">${esc(app.name)}${app.version?(' <span class="ab">'+esc(app.version)+'</span>'):''}</div><div class="ab">${esc(app.bundle)}</div></div>`+
      `<div class="asz">${withSizes?(gb(app.size)+" GB"):"\u2026"}</div><div class="aact"></div>`;
    const del=document.createElement("button"); del.className="fb danger"; del.textContent="Uninstall";
    del.onclick=async()=>{ if(!await confirmDialog("Uninstall "+app.name+"? Its app data on the phone will be deleted.")) return;
      del.disabled=true; del.textContent="Removing\u2026";
      try{ await api("/api/app-uninstall",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({bundle:app.bundle})});
        row.remove(); if(appsCache) appsCache=appsCache.filter(x=>x.bundle!==app.bundle); toast("Uninstalled "+app.name);
      }catch(e){ del.disabled=false; del.textContent="Uninstall"; toast("Uninstall failed: "+e.message,{type:"error"}); } };
    row.querySelector(".aact").appendChild(del);
    box.appendChild(row);
  });
}
async function loadApps(force){
  const box=$("#applist");
  if(appsCache && !force){ renderApps(appsCache, true); return; }
  box.innerHTML='<div class="phmsg">Loading apps\u2026</div>';
  try{
    const fast=await api("/api/apps?sizes=0");
    const list=(fast.apps||[]).slice().sort((a,b)=>a.name.localeCompare(b.name));
    renderApps(list, false);                              // instant, no sizes
    api("/api/apps?sizes=1").then(r=>{ appsCache=r.apps||[]; renderApps(appsCache, true); }).catch(()=>{});  // sizes fill in + re-sort
  }catch(e){ box.innerHTML='<div class="phmsg">Error: '+esc(e.message)+'</div>'; }
}
$("#app-refresh").onclick=()=>loadApps(true);


/* ---- Tools ---- */
async function startSysdiagnose(){
  const r = await api("/api/tool",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action:"export-sysdiagnose"})}).catch(e=>({ok:false,error:e.message}));
  if(!r || r.ok===false){ toast((r&&r.error)||"Couldn't start sysdiagnose", {type:"error"}); return; }
  toast("On your iPhone, hold Volume Up + Volume Down + Side for ~1s to start the sysdiagnose, then wait.");
  const t0=Date.now();
  const iv=setInterval(async()=>{
    const st=await api("/api/sysdiagnose-status");
    if(!st) return;
    if(st.done){ clearInterval(iv); toast("Sysdiagnose saved to Downloads/iSync", {type:"ok"}); }
    else if(st.error){ clearInterval(iv); toast("Sysdiagnose failed: "+st.error, {type:"error"}); }
    else if(Date.now()-t0>620000){ clearInterval(iv); toast("Sysdiagnose timed out waiting for the device", {type:"error"}); }
  }, 3000);
}
async function runTool(action, label){
  try{ const r=await api("/api/tool",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action})});
    if(r.path) toast(label+" \u2192 saved to Downloads/iSync"); else toast(label+" sent to the device");
  }catch(e){ toast(label+" failed: "+e.message,{type:"error"}); }
}
document.addEventListener("click",async e=>{
  const card=e.target.closest(".toolcard"); if(!card) return;
  const tool=card.dataset.tool;
  if(tool==="restart"){ if(!await confirmDialog("Restart this iPhone now?","Restart")) return; runTool("restart","Restart"); }
  else if(tool==="shutdown"){ if(!await confirmDialog("Shut down this iPhone now? You\u2019ll need to power it back on by hand.","Shut Down")) return; runTool("shutdown","Shut down"); }
  else if(tool==="export-info"){ runTool("export-info","Device info"); }
  else if(tool==="export-ioreg"){ runTool("export-ioreg","I/O Registry"); }
  else if(tool==="export-processes"){ runTool("export-processes","Process list"); }
  else if(tool==="export-crash"){ runTool("export-crash","Crash reports"); }
  else if(tool==="export-logs"){ toast("Collecting unified logs\u2026 this can take a minute"); runTool("export-logs","Unified logs"); }
  else if(tool==="export-sysdiagnose"){ startSysdiagnose(); }
  else if(tool==="console"){ openConsole(); }
});


/* ---- Device console ---- */
let consPoll=null, consSince=0, consLines=[];
async function openConsole(){
  consSince=0; consLines=[]; $("#conslog").textContent="Starting\u2026\n"; $("#console").hidden=false;
  try{ await api("/api/console-start",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"}); }
  catch(e){ $("#conslog").textContent="Error: "+e.message; return; }
  $("#conslog").textContent="";
  if(consPoll) clearInterval(consPoll);
  consPoll=setInterval(pollConsole, 900);
  pollConsole();
}
async function pollConsole(){
  try{
    const r=await api("/api/console?since="+consSince);
    if(r.error){ consLines.push("[console error] "+r.error); }
    if(r.lines&&r.lines.length){ consLines.push(...r.lines); if(consLines.length>5000) consLines=consLines.slice(-5000); consSince=r.next; renderConsole(); }
  }catch(e){}
}
function renderConsole(){
  const f=$("#cons-filter").value.trim().toLowerCase();
  const el=$("#conslog"); const atBottom=el.scrollTop+el.clientHeight>=el.scrollHeight-40;
  const shown=f?consLines.filter(l=>l.toLowerCase().includes(f)):consLines;
  el.textContent=shown.join("\n");
  if(atBottom) el.scrollTop=el.scrollHeight;
}
function closeConsole(){
  $("#console").hidden=true; if(consPoll){ clearInterval(consPoll); consPoll=null; }
  api("/api/console-stop",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"}).catch(()=>{});
}
$("#cons-close").onclick=closeConsole;
$("#cons-clear").onclick=()=>{ consLines=[]; renderConsole(); };
$("#cons-filter").addEventListener("input",renderConsole);
$("#cons-export").onclick=()=>{ const blob=new Blob([consLines.join("\n")],{type:"text/plain"});
  const a=document.createElement("a"); a.href=URL.createObjectURL(blob); a.download="device-console.txt"; a.click(); URL.revokeObjectURL(a.href); };


// ---- Ringtones ----
let toneSel = new Set();
async function loadTones(){
  const el=document.getElementById("tonelist");
  el.innerHTML='<div class="phmsg">Loading ringtones…</div>';
  let r; try{ r=await api("/api/ringtones"); }catch(e){ el.innerHTML='<div class="phmsg">'+(e.message||"Couldn’t load")+'</div>'; return; }
  renderTones((r&&r.ringtones)||[]);
}
function fmtKB(n){ n=Number(n)||0; return n>=1048576?(n/1048576).toFixed(1)+" MB":Math.max(1,Math.round(n/1024))+" KB"; }
function renderTones(list){
  toneSel=new Set();
  const el=document.getElementById("tonelist");
  document.getElementById("tonecount").textContent = list.length ? (list.length+" ringtone"+(list.length>1?"s":"")+" on device") : "Ringtones";
  if(!list.length){ el.innerHTML='<div class="phmsg">No ringtones on this device. Use “Convert audio…” to make one for Downloads/iSync.</div>'; syncToneExport(); return; }
  el.innerHTML="";
  list.forEach(e=>{
    const row=document.createElement("div"); row.className="trow";
    const secs=e.total_time_ms?Math.round(e.total_time_ms/1000)+"s":"";
    row.innerHTML='<label class="flsel"><input type="checkbox"></label><span class="tn">♪ '+escapeHtml(e.name)+'</span><span class="tmeta">'+secs+'</span>';
    const cb=row.querySelector("input");
    cb.onchange=()=>{ cb.checked?toneSel.add(e.file):toneSel.delete(e.file); syncToneExport(); };
    const acts=document.createElement("span"); acts.className="tacts";
    const rn=document.createElement("button"); rn.className="fb"; rn.textContent="Rename";
    rn.onclick=async(ev)=>{ ev.stopPropagation();
      const nm=await promptDialog("Rename ringtone", e.name, "Rename");
      if(!nm) return;
      try{ const r=await api("/api/ringtone-rename",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({ident:e.file,name:nm})});
        if(r.ok){ toast("Renamed to \u201c"+nm+"\u201d (reopen Settings on the phone to see it)",{type:"ok"}); loadTones(); }
        else toast("Rename failed: "+(r.error||"unknown"),{type:"error"});
      }catch(err){ toast("Rename failed: "+err.message,{type:"error"}); }
    };
    acts.appendChild(rn);
    const del=document.createElement("button"); del.className="fb danger"; del.textContent="Remove";
    del.onclick=async(ev)=>{ ev.stopPropagation();
      if(!await confirmDialog("Remove the ringtone “"+e.name+"” from this iPhone?","Remove")) return;
      del.disabled=true; del.textContent="Removing…";
      try{ const r=await api("/api/ringtone-remove",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({ident:e.file})});
        if(r.ok){ toast("Removed “"+e.name+"”",{type:"ok"}); loadTones(); }
        else{ toast("Remove failed: "+(r.error||"unknown"),{type:"error"}); del.disabled=false; del.textContent="Remove"; }
      }catch(err){ toast("Remove failed: "+err.message,{type:"error"}); del.disabled=false; del.textContent="Remove"; }
    };
    acts.appendChild(del);
    row.appendChild(acts);
    el.appendChild(row);
  });
  syncToneExport();
}
function syncToneExport(){ const b=document.getElementById("tone-export"); if(b) b.disabled=toneSel.size===0; }
function escapeHtml(s){ return String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])); }

document.getElementById("tone-refresh").onclick=()=>loadTones();
document.getElementById("tone-add").onclick=()=>document.getElementById("toneimport").click();
document.getElementById("tone-export").onclick=async()=>{
  if(!toneSel.size) return;
  try{ const r=await api("/api/ringtone-export",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({names:[...toneSel]})});
    toast("Exported "+(r.exported||0)+" to Downloads/iSync/Ringtones",{type:"ok"});
  }catch(e){ toast("Export failed: "+e.message,{type:"error"}); }
};
document.getElementById("toneimport").onchange=async e=>{
  const files=[...e.target.files]; e.target.value=""; if(!files.length) return;
  const b=document.getElementById("tone-add"), lbl=b.textContent; b.disabled=true;
  let ok=0;
  for(let k=0;k<files.length;k++){ const f=files[k]; b.textContent="Converting "+(k+1)+"/"+files.length+"…";
    try{ const r=await api("/api/ringtone-convert",{method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({name:f.name,b64:await fileB64(f),start:0,duration:40})});
      if(r.ok) ok++; else toast("Convert failed: "+(r.error||"ffmpeg"),{type:"error"});
    }catch(err){ toast("Convert failed: "+(err.message||f.name),{type:"error"}); }
  }
  b.textContent=lbl; b.disabled=false;
  if(ok) toast("Made "+ok+" ringtone"+(ok>1?"s":"")+" → Downloads/iSync/Ringtones",{type:"ok"});
};

document.getElementById("tone-push").onclick=()=>{
  let inp=document.getElementById("tonepushinput");
  if(!inp){ inp=document.createElement("input"); inp.type="file"; inp.id="tonepushinput";
    inp.accept="audio/*,.mp3,.m4a,.m4r,.wav,.aac,.flac"; inp.hidden=true; document.body.appendChild(inp);
    inp.onchange=async e=>{ const f=e.target.files[0]; e.target.value=""; if(!f) return;
      const b=document.getElementById("tone-push"), lbl=b.textContent; b.disabled=true; b.textContent="Adding…";
      try{ const r=await api("/api/ringtone-add",{method:"POST",headers:{"Content-Type":"application/json"},
            body:JSON.stringify({name:f.name,b64:await fileB64(f)})});
        if(r.ok){ toast("Added “"+(r.title||f.name)+"” to iPhone (experimental — check Settings > Sounds)",{type:"ok"}); loadTones(); }
        else toast("Add failed: "+(r.error||"the phone didn’t finalize the sync"),{type:"error"});
      }catch(err){ toast("Add failed: "+(err.message||f.name),{type:"error"}); }
      b.textContent=lbl; b.disabled=false;
    };
  }
  inp.click();
};

const _renameBtn=document.getElementById("set-rename");
if(_renameBtn) _renameBtn.onclick=async()=>{
  const cur=window._devName||"";
  const cell=document.getElementById("set-device");
  const prev=cell.textContent;
  cell.innerHTML='';
  const inp=document.createElement("input"); inp.className="celled"; inp.value=cur; inp.style.width="200px";
  const save=document.createElement("button"); save.className="fb"; save.textContent="Save";
  const cancel=document.createElement("button"); cancel.className="fb"; cancel.textContent="Cancel";
  cell.appendChild(inp); cell.appendChild(document.createTextNode(" ")); cell.appendChild(save); cell.appendChild(document.createTextNode(" ")); cell.appendChild(cancel);
  inp.focus(); inp.select();
  const done=(txt)=>{ cell.textContent=txt; };
  cancel.onclick=()=>done(prev);
  save.onclick=async()=>{
    const name=inp.value.trim(); if(!name){ done(prev); return; }
    save.disabled=true; save.textContent="Saving\u2026";
    try{ const r=await api("/api/device-rename",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name})});
      if(r.ok){ window._devName=name; toast("Renamed to \u201c"+name+"\u201d",{type:"ok"}); loadSettings(); }
      else{ toast("Rename failed: "+(r.error||"unknown"),{type:"error"}); done(prev); }
    }catch(e){ toast("Rename failed: "+e.message,{type:"error"}); done(prev); }
  };
  inp.onkeydown=(e)=>{ if(e.key==="Enter") save.onclick(); if(e.key==="Escape") cancel.onclick(); };
};

// ---- Configuration profiles ----
async function loadProfiles(){
  const sup=document.getElementById("prof-sup"), el=document.getElementById("proflist");
  if(sup) sup.textContent="Checking…";
  try{
    const sv=await api("/api/supervision");
    if(sup){
      if(sv && !sv.error && (sv.supervised || sv.mdm)){
        const bits=[]; if(sv.supervised) bits.push("supervised"); if(sv.mdm) bits.push("MDM enrolled");
        sup.innerHTML='<span class="mgbad">Managed</span>'+(sv.organization?(" by "+esc(sv.organization)):"")+(bits.length?(" · "+bits.join(" · ")):"");
      } else if(sv && sv.error){ sup.textContent="Unavailable"; }
      else { sup.innerHTML='<span class="mgok">Not managed</span>'; }
    }
  }catch(e){ if(sup) sup.textContent="Unavailable"; }
  if(!el) return;
  el.innerHTML='<div class="phmsg">Loading…</div>';
  let r; try{ r=await api("/api/profiles"); }catch(e){ el.innerHTML='<div class="phmsg">'+esc(e.message||"Couldn’t load")+'</div>'; return; }
  if(r.error){ el.innerHTML='<div class="phmsg">'+esc(r.error)+'</div>'; return; }
  const list=r.profiles||[];
  if(!list.length){
    el.innerHTML='<div class="profempty"><div class="profempty-i">✓</div><div><div class="profempty-h">No configuration profiles installed</div>'
      +'<div class="profempty-s">Nothing is managing or reconfiguring this device. That’s the clean, expected state for a personal iPhone.</div></div></div>';
    return;
  }
  el.innerHTML="";
  list.forEach(p=>{
    const row=document.createElement("div"); row.className="profrow";
    const meta=[p.organization,p.description].filter(Boolean).join("  ·  ");
    row.innerHTML='<div class="profmain"><div class="pn"></div><div class="pm"></div></div><div class="pact"></div>';
    row.querySelector(".pn").textContent=p.name;
    row.querySelector(".pm").textContent=meta;
    const btn=document.createElement("button"); btn.className="fb danger"; btn.textContent="Remove";
    btn.onclick=async()=>{
      if(!await confirmDialog("Remove the profile “"+p.name+"” from this iPhone?","Remove")) return;
      btn.disabled=true; btn.textContent="Removing…";
      try{ const res=await api("/api/profile-remove",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({identifier:p.identifier})});
        if(res.ok){ toast("Removed “"+p.name+"”",{type:"ok"}); loadProfiles(); }
        else{ toast("Remove failed: "+(res.error||"unknown"),{type:"error"}); btn.disabled=false; btn.textContent="Remove"; }
      }catch(e){ toast("Remove failed: "+e.message,{type:"error"}); btn.disabled=false; btn.textContent="Remove"; }
    };
    row.querySelector(".pact").appendChild(btn); el.appendChild(row);
  });
}
const _profRefresh=document.getElementById("prof-refresh");
if(_profRefresh) _profRefresh.onclick=()=>loadProfiles();

async function loadDataExport(){
  const st=document.getElementById("dx-state"), btn=document.getElementById("dx-run");
  if(!btn) return;
  let a; try{ a=await api("/api/data-export-available"); }catch(e){ return; }
  if(a && !a.available){
    st.textContent = a.encrypted ? "Backup is encrypted — make an unencrypted backup to export" : "Run a backup first to enable export";
    btn.disabled = true;
  } else {
    st.textContent = "Notes, call history and voicemail";
    btn.disabled = false;
  }
  btn.onclick=async()=>{
    const cats=[...document.querySelectorAll(".dxcat:checked")].map(c=>c.value);
    if(!cats.length){ toast("Pick at least one",{type:"error"}); return; }
    const lbl=btn.textContent; btn.disabled=true; btn.textContent="Exporting…";
    try{ const r=await api("/api/data-export",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({categories:cats})});
      if(r.ok){ toast("Exported to Downloads/iSync/Data",{type:"ok"}); }
      else{ toast("Export failed: "+(r.error||"unknown"),{type:"error"}); }
    }catch(e){ toast("Export failed: "+e.message,{type:"error"}); }
    btn.textContent=lbl; btn.disabled=false;
  };
}

async function loadSecurity(){
  const sup=document.getElementById("sup-state");
  if(sup){ try{ const s=await api("/api/supervision");
    if(s.error) sup.textContent="Unknown";
    else if(s.supervised) sup.textContent="Supervised"+(s.organization?(" by "+s.organization):"");
    else sup.textContent="Not supervised";
  }catch(e){ sup.textContent="Unknown"; } }
  const btn=document.getElementById("spy-run");
  if(btn) btn.onclick=async()=>{
    const res=document.getElementById("spy-result"), det=document.getElementById("spy-detail");
    det.hidden=true; det.innerHTML=""; res.textContent="Scanning… (fetching indicators + reading backup)";
    btn.disabled=true;
    try{ const r=await api("/api/spyware-scan",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({})});
      if(r.status==="error"){ res.innerHTML='<span class="spybad">'+esc(r.error||"scan failed")+'</span>'; }
      else if(r.status==="clean"){ res.innerHTML='<span class="spyok">No indicators found</span> · '+r.indicators+' indicators checked'; }
      else {
        res.innerHTML='<span class="spybad">⚠ '+r.detections.length+' match(es) found</span>';
        det.hidden=false;
        det.innerHTML='<div>Matches against public spyware indicators. Investigate before acting:</div>'+
          r.detections.map(d=>'<div class="hit">['+esc(d.type)+'] '+esc(d.value)+'  —  '+esc(d.where)+'</div>').join("");
      }
    }catch(e){ res.innerHTML='<span class="spybad">'+esc(e.message)+'</span>'; }
    btn.disabled=false;
  };
}
