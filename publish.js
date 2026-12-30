"use strict";
/* The "+" sheet: place, space details, photos. */
const sheet = el("publishSheet"), form = el("publishForm"), steps = [...form.querySelectorAll(".sheet-body > fieldset")];
const problem = key => { form.querySelector(".error").textContent = key ? t(key) : ""; };
let step = 0, pickMap, pin, photos = [], tapped = false, searched = "", rough = false, lookup;

function showStep(next) {
  step = next;
  problem();
  steps.forEach((s, i) => { s.hidden = i !== step; });
  form.querySelectorAll(".steps li").forEach((li, i) => {
    li.classList.toggle("done", i < step);
    if (i === step) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
  });
  form.querySelector("[data-prev]").hidden = step === 0;
  form.querySelector("[type=submit]").textContent = t(step === 2 ? "publishOnMap" : "continue");
}

function openSheet() {
  if (!sheet.open) sheet.showModal();
  showStep(step);
  if (!pickMap) {
    pickMap = L.map("pickMap", {zoomControl: false}).setView([37.9755, 23.736], 14);
    osmTiles().addTo(pickMap);
    pickMap.on("click", e => place(e.latlng));
    startNearby();
  }
  pickMap.invalidateSize();
}

// Open the map around the user and suggest their city.
async function startNearby() {
  try {
    const point = await approximate();
    if (!pin) pickMap.setView(point, 13);
    const city = cityOf(await address(point, 12));
    if (!pin) fill("city", city);
  } catch { /* The map stays on Athens. */ }
}
function setPin(point) {
  if (!pin) pin = L.circleMarker(point, {radius: 10, color: "#fff", weight: 3, fillColor: "#1f7ae0", fillOpacity: 1}).addTo(pickMap);
  pin.setLatLng(point);
  form.elements.lat.value = point.lat.toFixed(6);
  form.elements.lng.value = point.lng.toFixed(6);
}
// A point chosen by hand fills in the address.
async function place(point) {
  tapped = true; rough = false;
  setPin(point);
  problem();
  const a = await address(point, 18);
  if (!pin.getLatLng().equals(point)) return;            // the pin has moved since
  fill("street", [a.road, a.house_number].filter(Boolean).join(" "));
  fillArea(a);
}
function fillArea(a) {
  fill("area", a.neighbourhood || a.quarter || a.suburb || a.city_district || cityOf(a));
  fill("city", cityOf(a));
}
// A typed address finds its own point.
async function findPin() {
  const street = form.elements.street.value.trim(), city = form.elements.city.value.trim(), key = street + "|" + city;
  if (tapped || !street || !city || key === searched) return;
  searched = key;
  problem("locating");
  try {
    const response = await fetch("/api/place?" + new URLSearchParams({street, city})), found = await response.json();
    if (key !== searched) return;                        // a newer address is being looked up
    if (!response.ok) throw Error(found.error);
    const point = L.latLng(found.lat, found.lng);
    setPin(point);
    pickMap.setView(point, found.exact ? 17 : 13);
    fillArea(found.address);
    searched = street + "|" + form.elements.city.value.trim();
    rough = !found.exact;
    problem(rough ? "pinRough" : "");
  } catch {
    if (key !== searched) return;
    searched = form.elements.lat.value = form.elements.lng.value = "";
    pin?.remove(); pin = null;
    problem("pinNeeded");
  }
}
for (const name of ["street", "city"]) form.elements[name].addEventListener("change", () => { lookup = findPin(); });
function fill(name, value) {                             // never replace what the user typed
  const input = form.elements[name];
  if (value && input.value === (input.dataset.auto || "")) input.value = input.dataset.auto = value;
}

/* Photos are resized here, so large phone pictures upload quickly. */
async function addPhotos(files) {
  problem();
  for (const file of files) {
    try {
      if (photos.length === 2) throw Error();
      // Many AI tools label their files with this standard IPTC tag.
      if ((await file.text()).includes("/trainedAlgorithmicMedia")) { problem("aiPhoto"); continue; }
      const image = await createImageBitmap(file), scale = Math.min(1, 1600 / Math.max(image.width, image.height));
      const canvas = document.createElement("canvas");
      canvas.width = image.width * scale; canvas.height = image.height * scale;
      canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise(done => canvas.toBlob(done, "image/jpeg", .86));
      photos.push({blob, url: URL.createObjectURL(blob)});
    } catch { problem("pictures"); }
  }
  drawPhotos();
}
function drawPhotos() {
  el("preview").innerHTML = photos.map((p, i) => `<figure><img src="${p.url}" alt="">${i ? "" : `<figcaption>${esc(t("coverPhoto"))}</figcaption>`}
    <button type="button" class="iconbtn" data-remove="${i}" aria-label="${esc(t("removePhoto"))}">${icon("close")}</button></figure>`).join("");
  drop.hidden = photos.length === 2;
}
const drop = form.querySelector(".photo-drop");
form.elements.files.onchange = e => { addPhotos([...e.target.files]); e.target.value = ""; };
drop.ondragover = e => e.preventDefault();
drop.ondrop = e => { e.preventDefault(); addPhotos([...e.dataTransfer.files]); };
el("preview").onclick = e => {
  const button = e.target.closest("[data-remove]");
  if (!button) return;
  URL.revokeObjectURL(photos.splice(Number(button.dataset.remove), 1)[0].url);
  drawPhotos();
};

form.onsubmit = async e => {
  e.preventDefault();
  if (step === 0) { await lookup; await findPin(); }     // this may fill in the area too
  if (![...steps[step].elements].every(input => input.reportValidity())) return;
  if (step === 0) {
    if (!form.elements.lat.value) return problem("pinNeeded");
    if (rough) { rough = false; return problem("pinRough"); }   // shown once, then the user may go on
  }
  if (step < 2) return showStep(step + 1);
  if (!photos.length) return problem("pictures");
  const button = form.querySelector("[type=submit]"), data = new FormData(form);
  data.delete("files");
  photos.forEach((p, i) => data.append("files", p.blob, `photo${i}.jpg`));
  button.disabled = true;
  try {
    const response = await fetch(form.action, {method: "POST", body: data, headers: {Accept: "application/json"}});
    if (response.ok) return location.assign(response.url);
    problem((await response.json()).error);
  } catch { problem("network"); }
  button.disabled = false;
};
form.querySelector("[data-prev]").onclick = () => showStep(step - 1);
form.querySelector("[data-dismiss]").onclick = () => sheet.close();
form.querySelector("[data-locate]").onclick = async () => {
  try { const p = L.latLng(await locate()); pickMap.setView(p, 17); place(p); } catch { problem("geoFail"); }
};
document.querySelector(".dock-add").onclick = e => { e.preventDefault(); openSheet(); };
if (new URLSearchParams(location.search).has("publish")) { history.replaceState(null, "", "/"); openSheet(); }
