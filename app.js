"use strict";
const $=id=>document.getElementById(id), token=document.querySelector('meta[name="nexus-token"]').content;
let pages=[], index=-1, history=[], future=[], zoom=1, busy=false, importing=false, previewSeq=0, previewURL=null, cropURL=null, points=[], job=null, stream=null, toastTimer, health={};
const current=()=>pages[index], clone=x=>JSON.parse(JSON.stringify(x));
async function api(path,body,raw=false){
  const headers={"X-Nexus-Token":token}; let init={headers};
  if(body!==undefined){init.method="POST";headers["Content-Type"]="application/json";init.body=JSON.stringify(body);}
  const r=await fetch("/api/"+path,init);
  if(!r.ok){let e;try{e=await r.json()}catch{}throw Error(e?.error||"Error del motor local");}
  return raw?r.blob():r.json();
}
function toast(s){$("toast").textContent=s;$("toast").hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$("toast").hidden=true,5000);}
function status(s){$("status").textContent=s;}
function snapshot(){return {pages:clone(pages),index};}
function remember(){history.push(snapshot());if(history.length>25)history.shift();future=[];}
function restore(s){pages=s.pages;index=s.index;render();}
function edit(fn){if(!current()||busy||importing)return;remember();fn(current());render();}
function select(i){if(i<0||i>=pages.length)return;index=i;zoom=1;render();}
function updateControls(){
 const locked=busy||importing, has=!!current();
 for(const id of ["import","emptyimport","camera","new"])$(id).disabled=locked;
 $("wia").disabled=locked||!health.windows;
 for(const id of ["left","right","deskew","crop","clearcrop","allfilter","duplicate","remove"])$(id).disabled=locked||!has;
 $("up").disabled=locked||index<=0;$("down").disabled=locked||index<0||index>=pages.length-1;
 $("prev").disabled=index<=0;$("next").disabled=index<0||index>=pages.length-1;
 $("undo").disabled=locked||!history.length;$("redo").disabled=locked||!future.length;
 $("export").disabled=locked||!has||(!health.ocr&&["searchable","text","docx"].includes($("format").value));
 for(const b of $("filters").querySelectorAll("button"))b.disabled=locked||!has;
 for(const id of ["lang","psm","profile","force","format","title"])$(id).disabled=busy;
}
function render(pre=true){
 const p=current(), list=$("pages");list.replaceChildren();
 pages.forEach((pg,i)=>{
  const b=document.createElement("button");b.className="pageitem"+(i===index?" active":"");b.setAttribute("aria-current",i===index?"true":"false");
  const icon=document.createElement("span");icon.className="pageicon";icon.textContent=String(i+1).padStart(2,"0");
  const label=document.createElement("span");label.className="pageinfo";const name=document.createElement("b");name.textContent=pg.name;const small=document.createElement("small");small.textContent=pg.kind.toUpperCase()+" · pág. "+(pg.index+1);label.append(name,small);b.append(icon,label);b.onclick=()=>select(i);list.append(b);
 });
 $("pagecount").textContent=pages.length;$("doccount").textContent=pages.length+" "+(pages.length===1?"página":"páginas");
 $("position").textContent=p?(index+1)+" / "+pages.length:"— / —";$("filename").textContent=p?p.name+" · página "+(p.index+1):"Ningún documento seleccionado";
 $("empty").hidden=!!p;$("paper").hidden=!p;$("deskew").value=p?.deskew||0;$("degree").textContent=(p?.deskew||0)+"°";
 for(const b of $("filters").querySelectorAll("button"))b.classList.toggle("selected",b.dataset.filter===(p?.filter||"original"));
 updateControls();if(pre)preview();applyZoom();
}
function applyZoom(){$("pageimage").style.transform="scale("+zoom+")";$("zoomlabel").textContent=Math.round(zoom*100)+"%";}
async function preview(){
 const p=current(), seq=++previewSeq;
 if(!p){if(previewURL)URL.revokeObjectURL(previewURL);previewURL=null;$("pageimage").removeAttribute("src");return;}
 $("loading").hidden=false;
 try{const blob=await api("preview",{page:p},true);if(seq!==previewSeq)return;const url=URL.createObjectURL(blob);if(previewURL)URL.revokeObjectURL(previewURL);previewURL=url;$("pageimage").src=url;}
 catch(e){if(seq===previewSeq)toast(e.message);}
 finally{if(seq===previewSeq)$("loading").hidden=true;}
}
async function addFiles(files){
 if(busy||importing||!files.length)return;importing=true;updateControls();let added=0;
 const saved=snapshot();for(const file of files){
  try{status("Importando "+file.name+"…");const r=await fetch("/api/import",{method:"POST",headers:{"X-Nexus-Token":token,"X-Nexus-Filename":encodeURIComponent(file.name),"Content-Type":"application/octet-stream"},body:file});const data=await r.json();if(!r.ok)throw Error(data.error);pages.push(...data.pages);added+=data.pages.length;}
  catch(e){toast(file.name+": "+e.message);}
 }
 if(added){history.push(saved);future=[];index=pages.length-added;if(saved.pages.length===0)$("title").value=files[0].name.replace(/\.[^.]+$/,"").slice(0,120);}
 importing=false;status(added+" páginas importadas");render();
}
$("import").onclick=$("emptyimport").onclick=()=>$("files").click();$("files").onchange=()=>{const f=Array.from($("files").files);$("files").value="";addFiles(f);};
for(const evt of ["dragenter","dragover"])$("drop").addEventListener(evt,e=>{e.preventDefault();$("drop").classList.add("drag");});
$("drop").addEventListener("dragleave",()=>$("drop").classList.remove("drag"));$("drop").addEventListener("drop",e=>{e.preventDefault();$("drop").classList.remove("drag");addFiles(Array.from(e.dataTransfer.files));});
$("prev").onclick=()=>select(index-1);$("next").onclick=()=>select(index+1);
$("zoomout").onclick=()=>{zoom=Math.max(.4,zoom-.2);applyZoom();};$("zoomin").onclick=()=>{zoom=Math.min(3,zoom+.2);applyZoom();};$("fit").onclick=()=>{zoom=1;applyZoom();};
$("left").onclick=()=>edit(p=>{p.rotation=(p.rotation+270)%360;p.crop=null;});$("right").onclick=()=>edit(p=>{p.rotation=(p.rotation+90)%360;p.crop=null;});
$("deskew").oninput=()=>$("degree").textContent=$("deskew").value+"°";$("deskew").onchange=()=>{const n=Number($("deskew").value);edit(p=>p.deskew=n);};
$("clearcrop").onclick=()=>edit(p=>p.crop=null);
$("filters").onclick=e=>{const b=e.target.closest("[data-filter]");if(b)edit(p=>p.filter=b.dataset.filter);};
$("allfilter").onclick=()=>edit(p=>pages.forEach(q=>q.filter=p.filter));
$("up").onclick=()=>edit(()=>{[pages[index-1],pages[index]]=[pages[index],pages[index-1]];index--;});
$("down").onclick=()=>edit(()=>{[pages[index+1],pages[index]]=[pages[index],pages[index+1]];index++;});
$("duplicate").onclick=()=>edit(p=>{const q=clone(p);q.id=crypto.randomUUID();pages.splice(++index,0,q);});
$("remove").onclick=()=>edit(()=>{pages.splice(index,1);index=Math.min(index,pages.length-1);});
$("undo").onclick=()=>{if(history.length){future.push(snapshot());restore(history.pop());}};
$("redo").onclick=()=>{if(future.length){history.push(snapshot());restore(future.pop());}};
$("new").onclick=async()=>{if(pages.length&&!confirm("¿Descartar esta sesión? Los archivos originales no se borrarán."))return;try{await api("reset",{});$("download").removeAttribute("href");pages=[];index=-1;history=[];future=[];$("title").value="Documento sin título";$("download").hidden=true;render();status("Nuevo documento");}catch(e){toast(e.message);}};
const initial=()=>[[0,0],[1,0],[1,1],[0,1]];
function drawPoints(){$("polygon").setAttribute("points",points.map(([x,y])=>(x*1000)+","+(y*1000)).join(" "));document.querySelectorAll(".handle").forEach((b,i)=>{b.style.left=(points[i][0]*100)+"%";b.style.top=(points[i][1]*100)+"%";});}
$("crop").onclick=async()=>{if(!current())return;try{const blob=await api("preview",{page:current(),raw:true},true);if(cropURL)URL.revokeObjectURL(cropURL);cropURL=URL.createObjectURL(blob);points=clone(current().crop||initial());$("cropimage").src=cropURL;$("cropdialog").showModal();drawPoints();}catch(e){toast(e.message);}};
$("closecrop").onclick=()=>$("cropdialog").close();$("resetpoints").onclick=()=>{points=initial();drawPoints();};
$("autocrop").onclick=async()=>{try{const r=await api("autocrop",{page:current()});points=r.crop||initial();drawPoints();}catch(e){toast(e.message);}};
for(const b of document.querySelectorAll(".handle")){b.onpointerdown=e=>{b.setPointerCapture(e.pointerId);};b.onpointermove=e=>{if(!b.hasPointerCapture(e.pointerId))return;const r=$("cropframe").getBoundingClientRect();points[Number(b.dataset.point)]=[Math.min(1,Math.max(0,(e.clientX-r.left)/r.width)),Math.min(1,Math.max(0,(e.clientY-r.top)/r.height))];drawPoints();};b.onkeydown=e=>{const n=Number(b.dataset.point),d={ArrowUp:[0,-.01],ArrowDown:[0,.01],ArrowLeft:[-.01,0],ArrowRight:[.01,0]}[e.key];if(d){e.preventDefault();points[n]=points[n].map((v,i)=>Math.max(0,Math.min(1,v+d[i])));drawPoints();}};}
$("applycrop").onclick=async()=>{const p={...current(),crop:clone(points)};try{await api("preview",{page:p},true);$("cropdialog").close();edit(q=>q.crop=p.crop);}catch(e){toast(e.message);}};
$("cropdialog").onclose=()=>{if(cropURL)URL.revokeObjectURL(cropURL);cropURL=null;};
$("format").onchange=updateControls;
$("export").onclick=async()=>{if(!pages.length||busy)return;busy=true;$("download").hidden=true;$("progress").hidden=false;$("cancel").disabled=false;$("progressbar").style.width="0%";$("progressmsg").textContent="Preparando…";updateControls();try{const r=await api("export",{pages:clone(pages),options:{mode:$("format").value,profile:$("profile").value,lang:$("lang").value,psm:Number($("psm").value),force:$("force").checked,title:$("title").value}});job=r.id;await poll();}catch(e){finish();toast(e.message);}};
async function poll(){while(job){const r=await api("job?id="+encodeURIComponent(job));$("progressbar").style.width=(100*r.done/Math.max(1,r.total))+"%";$("progressmsg").textContent=r.message+" · "+r.done+"/"+r.total;status(r.message);if(r.status!=="running"){if(r.status==="done"){$("download").href="/api/download?id="+encodeURIComponent(job)+"&ticket="+encodeURIComponent(r.ticket);$("download").download=r.file;$("download").textContent="↓ Descargar "+r.file;$("download").hidden=false;}else toast(r.message);finish();return;}await new Promise(resolve=>setTimeout(resolve,450));}}
function finish(){busy=false;job=null;$("cancel").disabled=true;updateControls();}
$("cancel").onclick=async()=>{if(job){$("cancel").disabled=true;try{await api("cancel",{id:job});$("progressmsg").textContent="Cancelando después de la página actual…";}catch(e){toast(e.message);}}};
$("camera").onclick=async()=>{try{stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:"environment"},width:{ideal:1920},height:{ideal:1080}},audio:false});$("video").srcObject=stream;$("camdialog").showModal();}catch(e){toast("No se pudo acceder a la cámara: "+e.message);}};
$("closecam").onclick=()=>$("camdialog").close();$("camdialog").onclose=()=>{if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;$("video").srcObject=null;};
$("capture").onclick=()=>{const v=$("video");if(!v.videoWidth)return;const c=document.createElement("canvas");c.width=v.videoWidth;c.height=v.videoHeight;c.getContext("2d").drawImage(v,0,0);c.toBlob(b=>{if(b){$("camdialog").close();addFiles([new File([b],"Captura-"+Date.now()+".jpg",{type:"image/jpeg"})]);}},"image/jpeg",.95);};
$("wia").onclick=async()=>{importing=true;updateControls();try{const r=await api("wia",{});remember();pages.push(...r.pages);index=pages.length-r.pages.length;render();}catch(e){toast(e.message);}finally{importing=false;updateControls();}};
$("theme").onclick=()=>{document.body.classList.toggle("light");$("theme").textContent=document.body.classList.contains("light")?"☾":"☼";};
$("exit").onclick=async()=>{if(busy){toast("Cancela primero la exportación.");return;}if(pages.length&&!confirm("Salir y eliminar las copias temporales del proyecto?"))return;try{await api("close",{});document.body.replaceChildren();const p=document.createElement("p");p.textContent="Nexus Scan Pro se cerró. Ya puedes cerrar esta pestaña.";document.body.append(p);}catch(e){toast(e.message);}};
document.addEventListener("keydown",e=>{if(e.ctrlKey&&e.key.toLowerCase()==="o"){e.preventDefault();if(!busy&&!importing)$("files").click();}if(["INPUT","SELECT","TEXTAREA","BUTTON"].includes(e.target.tagName)||document.querySelector("dialog[open]"))return;if(e.key==="ArrowLeft")select(index-1);if(e.key==="ArrowRight")select(index+1);});
(async()=>{try{health=await api("status");$("ocrbadge").textContent=health.ocr?"Local · activo":"No disponible";$("ocrbadge").classList.toggle("ok",!!health.ocr);}catch(e){toast(e.message);$("ocrbadge").textContent="Error";}render(false);})();
