"use strict";
const mapHost=el("mapHost"), near=el("near");
const athens={lat:37.9755,lng:23.736}, boundsAthens=[[37.971,23.730],[37.980,23.742]];
const hasCity = Boolean(mapHost.dataset.lat);
const startPoint = hasCity ? {lat:Number(mapHost.dataset.lat),lng:Number(mapHost.dataset.lng)} : athens;
const startZoom = hasCity ? 13 : 17;
let adapter, selected=Number(el("positions")?.dataset.selected)||0, busy=false, me;
const cards=()=>[...document.querySelectorAll("#positions [data-listing]")];
function locationOf(card){return {lat:Number(card.dataset.lat),lng:Number(card.dataset.lng)};}
function selectCard(id,pan){
  const all = cards();
  const chosen = all.find(card => Number(card.dataset.listing) === id);
  selected = chosen ? id : 0;
  for (const card of all) card.hidden = card !== chosen;
  if (chosen && pan) adapter?.focus(locationOf(chosen));
}
function osmAdapter(){
  mapHost.replaceChildren();
  const map=L.map(mapHost,{scrollWheelZoom:true,zoomControl:false}).setView(startPoint,startZoom);
  if (matchMedia("(min-width: 700px)").matches) L.control.zoom({position:"topright"}).addTo(map);
  L.imageOverlay("/athens-map.svg",boundsAthens,{interactive:false,zIndex:0,pane:"tilePane"}).addTo(map);
  const tiles=osmTiles().setZIndex(1).addTo(map);
  let loaded=0,failed=0;
  tiles.on("tileload",()=>loaded++);tiles.on("tileerror",()=>failed++);
  tiles.on("load",()=>{
    if(!loaded&&failed&&!L.latLngBounds(boundsAthens).contains(map.getCenter())&&!mapHost.querySelector(".tiles-hint")){
      const note=document.createElement("span");note.className="tiles-hint";note.textContent=t("tilesOffline");mapHost.append(note);
    }else if(loaded || L.latLngBounds(boundsAthens).contains(map.getCenter())){mapHost.querySelector(".tiles-hint")?.remove();}
    loaded=0;failed=0;
  });
  const group=L.layerGroup().addTo(map);let dot;
  return {
    markers(all,fit){group.clearLayers();all.forEach(c=>{
      const v=c.dataset;
      L.marker(locationOf(c),{title:v.title,alt:v.title,icon:L.divIcon({className:"map-price-wrap",iconSize:[76,34],iconAnchor:[38,32],
        html:'<span class="map-price">'+esc(v.price)+'</span>'})}).addTo(group).on("click",()=>selectCard(Number(v.listing),false));
    });if(fit&&all.length)map.fitBounds(L.latLngBounds(all.map(locationOf)),{padding:[35,40],maxZoom:16});},
    focus:(p,zoom)=>map.setView(p,zoom||Math.max(15,map.getZoom())),
    me(p){dot??=L.marker(p,{interactive:false,icon:L.divIcon({className:"me",iconSize:[20,20]})}).addTo(map);dot.setLatLng(p);},
    dispose:()=>map.remove()
  };
}
function googleAdapter(){
  mapHost.replaceChildren();
  const g=google.maps, map=new g.Map(mapHost,{center:startPoint,zoom:startZoom,fullscreenControl:false,zoomControl:false,mapId:mapHost.dataset.mapId,streetViewControl:false,
    mapTypeControl:false,colorScheme:document.documentElement.dataset.theme==="dark"?"DARK":"LIGHT"});
  let markers=[],dot;
  return {
    markers(all,fit){
      markers.forEach(m=>m.map=null);markers=[];const bounds=new g.LatLngBounds();
      all.forEach(c=>{
        const position=locationOf(c);bounds.extend(position);
        const mark=new g.marker.AdvancedMarkerElement({map,position,title:c.dataset.title,gmpClickable:true});
        const label=document.createElement("span");label.className="map-price";label.textContent=c.dataset.price;mark.append(label);
        mark.addListener("click",()=>selectCard(Number(c.dataset.listing),false));markers.push(mark);
      });
      if(fit&&all.length>1)map.fitBounds(bounds,40);else if(fit&&all.length)map.panTo(locationOf(all[0]));
    },focus:(p,zoom)=>{map.panTo(p);map.setZoom(zoom||16);},
    me(p){
      if(!dot){const content=document.createElement("span");content.className="me";dot=new g.marker.AdvancedMarkerElement({map,content});}
      dot.position=p;
    },
    dispose:()=>{markers.forEach(m=>m.map=null);if(dot)dot.map=null;}
  };
}
function initialize(factory){
  adapter?.dispose();adapter=factory();const all=cards();adapter.markers(all,true);selectCard(selected,Boolean(selected));
  if(me)adapter.focus(me,13);
}
initialize(osmAdapter);
if(mapHost.dataset.googleKey){
  window.gm_authFailure=()=>initialize(osmAdapter);
  window.parkTimeMapReady=async()=>{
    try{initialize(googleAdapter);}catch{initialize(osmAdapter);return;}
    const url=new URL(location.href),address=url.searchParams.get("q");
    if(!hasCity && address && !cards().length && !url.searchParams.has("glat")){
      try{
        const {Geocoder}=await google.maps.importLibrary("geocoding");
        const response=await new Geocoder().geocode({address,region:"gr"});
        const p=response.results[0].geometry.location.toJSON();
        url.searchParams.set("glat",p.lat);url.searchParams.set("glng",p.lng);location.replace(url);
      }catch{toast("addressMissing");}
    }
  };
  const s=document.createElement("script");s.async=true;
  s.src="https://maps.googleapis.com/maps/api/js?"+new URLSearchParams({key:mapHost.dataset.googleKey,callback:"parkTimeMapReady",libraries:"marker",loading:"async",language:state.lang});
  document.head.append(s);
}
async function refresh(manual){
  if(busy)return;busy=true;
  try{
    const response=await fetch(mapHost.dataset.source,{cache:"no-store"});
    if(response.redirected && new URL(response.url).pathname==="/login"){location.replace("/login");return;}
    if(!response.ok||response.redirected)throw Error("network");
    const html=await response.text(), doc=new DOMParser().parseFromString(html,"text/html"),next=doc.getElementById("positions");
    if(!next)throw Error("network");
    const sig=els=>els.map(c=>[c.dataset.listing,c.dataset.price,c.dataset.lat,c.dataset.lng].join("/")).join("|");
    const previous=cards(), signature=sig(previous);
    el("positions").replaceWith(next);linkNearest();const all=cards();
    if(sig(all)!==signature)adapter.markers(all,previous.length===0);
    selectCard(selected,false);if(manual)toast("mapUpdated");
  }catch{if(manual)toast("network");}finally{busy=false;}
}
document.addEventListener("click", e => {
  if (e.target.closest("[data-close-card]")) selectCard(0, false);
});
// The map opens near the user by itself. "Near me" asks the browser for the exact position.
async function findMe(manual) {
  const label = near.querySelector("span");
  label.textContent = t("locating");
  try {
    const allowed = manual || (await navigator.permissions?.query({name: "geolocation"}).catch(() => null))?.state === "granted";
    const exact = allowed && await locate().catch(() => null);
    me = exact || await approximate();
    if (exact) adapter.me(me);
    adapter.focus(me, exact ? 15 : 13);
    label.textContent = t("nearYou");
    linkNearest();
    const city = cityOf(await address(me, 12));
    if (city) label.textContent = city;
  } catch { label.textContent = t("nearMe"); if (manual) toast("geoFail"); }
}
// The count opens the list, sorted by distance once the position is known.
function linkNearest() {
  if (me) el("nearList").href = "/spaces?" + new URLSearchParams({sort: "near", lat: me.lat.toFixed(4), lng: me.lng.toFixed(4)});
}
near.onclick = () => findMe(true);
if (!hasCity && !selected && !new URLSearchParams(location.search).get("q")) findMe(false);
setInterval(() => { if (!document.hidden) refresh(false); }, 15000);
