"use strict";
// Flask has already rendered the page. These controls add convenient interactions.
const el=id=>document.getElementById(id);
const state={lang:document.documentElement.lang};
const labelNodes=new Map([...document.querySelectorAll("#ui-labels [data-key]")].map(node=>[node.dataset.key,node.textContent]));
const t=key=>labelNodes.get(key)||key;
const esc=value=>String(value??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const icon=name=>`<svg class="ico" aria-hidden="true"><use href="/icons.svg#${name}"></use></svg>`;
const dateText=seconds=>new Intl.DateTimeFormat(state.lang,{dateStyle:"medium",timeStyle:"short"}).format(seconds*1000);
const sec=value=>value?new Date(value).getTime()/1000:null;
const localDate=ms=>{const d=new Date(ms);return new Date(ms-d.getTimezoneOffset()*60000).toISOString().slice(0,16);};
const money=cents=>new Intl.NumberFormat(state.lang,{style:"currency",currency:"EUR"}).format(cents/100);
const locate=()=>new Promise((resolve,reject)=>{
  if(!navigator.geolocation){reject(Error("geoFail"));return;}
  navigator.geolocation.getCurrentPosition(p=>resolve({lat:p.coords.latitude,lng:p.coords.longitude}),()=>reject(Error("geoFail")),{timeout:10000});
});
const osmTiles=()=>L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{maxZoom:19,
  attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>'});
// Street and city names for a point on the map. Empty when offline.
async function address(point,zoom){
  const digits=zoom>14?5:2;  // the city lookup needs only an approximate position
  try{
    const response=await fetch("/api/address?"+new URLSearchParams({zoom,lat:point.lat.toFixed(digits),lng:point.lng.toFixed(digits)}));
    return response.ok?await response.json():{};
  }catch{return {};}
}
// Approximate position from the internet connection (GeoJS). It needs no permission and is kept for this visit.
async function approximate(){
  const saved=sessionStorage.getItem("position");
  if(saved)return JSON.parse(saved);
  const place=await (await fetch("https://get.geojs.io/v1/ip/geo.json",{signal:AbortSignal.timeout(6000)})).json();
  const point={lat:Number(place.latitude),lng:Number(place.longitude)};
  if(!place.latitude||!Number.isFinite(point.lat+point.lng))throw Error("geoFail");
  sessionStorage.setItem("position",JSON.stringify(point));
  return point;
}
const cityOf=a=>a.city||a.town||a.village||a.municipality||"";
let toastTimer;
function toast(key){
  const box=el("toast");box.textContent=t(key);box.hidePopover();box.showPopover();
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>box.hidePopover(),3500);
}
const notice=new URLSearchParams(location.search).get("notice");
if(["published","saved","booked"].includes(notice))toast(notice);
function applyTheme(mode){
  document.documentElement.dataset.theme=mode==="system"?(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light"):mode;
}
applyTheme(document.body.dataset.mode);
// Theme and language are saved as soon as they are chosen.
const settings=el("settingsForm");
settings?.addEventListener("change",e=>{
  if(e.target.name==="lang")settings.submit();
  if(e.target.name==="theme"){
    applyTheme(e.target.value);
    fetch("/profile",{method:"POST",body:new FormData(settings)}).then(r=>toast(r.ok?"saved":"network"),()=>toast("network"));
  }
});
matchMedia("(prefers-color-scheme: dark)").addEventListener("change",()=>applyTheme(document.querySelector("input[name=theme]:checked")?.value||document.body.dataset.mode));
for(const input of document.querySelectorAll("input[type=datetime-local]")){
  const button=document.createElement("button"),caption=input.parentElement.querySelector("span").textContent;
  button.type="button";button.className="choice-trigger";button.setAttribute("aria-haspopup","dialog");
  function paint(){const label=input.value?dateText(sec(input.value)):t("chooseDate");button.innerHTML=icon("date")+"<span>"+esc(label)+"</span>";button.setAttribute("aria-label",caption+" · "+label);}
  button.onclick=()=>calendarPicker(input,caption);
  input.addEventListener("change",paint);input.hidden=true;input.after(button);paint();
}
document.querySelector("[data-eye]")?.addEventListener("click",e=>{
  const input=el("authForm").elements.password;input.type=input.type==="password"?"text":"password";
});
// Login and registration share one form, so switching keeps the scene and the typed email.
for(const tab of document.querySelectorAll("[data-auth]"))tab.onclick=e=>{
  e.preventDefault();
  const joining=tab.dataset.auth==="register",form=el("authForm"),password=form.elements.password;
  el("login").classList.toggle("joining",joining);
  form.action=tab.href;form.elements.name.disabled=!joining;
  password.minLength=joining?8:0;password.autocomplete=joining?"new-password":"current-password";
  form.querySelector(".error")?.remove();
  history.replaceState(null,"",tab.href);
};
for(const node of document.querySelectorAll("[data-month]")){
  node.textContent=new Intl.DateTimeFormat(state.lang,{month:"short"}).format(new Date(node.dataset.month+"-02"));
}
for(const f of document.querySelectorAll("[data-cancel]")){
  f.onsubmit=e=>{
    e.preventDefault();
    const panel=pickerPanel(t("cancel"),`<p>${esc(t("confirmCancel"))}</p><div class="actions"><button type="button" class="secondary" data-keep>${esc(t("cancelKeep"))}</button><button type="button" class="primary" data-confirm>${esc(t("cancel"))}</button></div>`);
    panel.querySelector("[data-keep]").onclick=()=>panel.close();
    panel.querySelector("[data-confirm]").onclick=()=>{panel.close();f.submit();};
  };
}
const book=el("bookForm");
if(book)book.oninput=()=>{
  const seconds=sec(book.elements.end.value)-sec(book.elements.start.value);
  el("quote").textContent=seconds>0?money(Math.ceil(seconds*Number(book.dataset.rate)/3600)):"—";
};
const chat=el("messages");
if(chat){
  let pending=false;
  chat.scrollTop=chat.scrollHeight;
  setInterval(async()=>{
    if(pending||document.hidden)return;pending=true;
    try{
      const response=await fetch(chat.dataset.url,{cache:"no-store"});
      if(!response.ok||response.redirected){if([404,410].includes(response.status)||response.redirected)location.assign("/bookings");return;}
      const html=await response.text();if(html.trim()===chat.innerHTML.trim())return;
      const atEnd=chat.scrollHeight-chat.scrollTop-chat.clientHeight<45;
      chat.innerHTML=html;if(atEnd)chat.scrollTop=chat.scrollHeight;
    }catch{/* Retry on the next poll. */}finally{pending=false;}
  },3500);
}

