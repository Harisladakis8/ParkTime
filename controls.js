/* Form controls use real form values and a keyboard-accessible ParkTime dialog. */
function pickerPanel(title, html) {
  const panel = el("picker");
  panel.setAttribute("aria-label", title);
  panel.innerHTML = `<header class="modalheader"><strong>${esc(title)}</strong>
    <button class="iconbtn" type="button" aria-label="${t("close")}" data-dismiss>${icon("close")}</button></header>
    <div class="picker-body">${html}</div>`;
  panel.querySelector("[data-dismiss]").onclick = () => panel.close();
  if (!panel.open) panel.showModal();
  return panel;
}
function calendarPicker(input, caption) {
  const initial=input.value?new Date(input.value):new Date(Math.ceil((Date.now()+60000)/900000)*900000);
  let picked = new Date(initial), month = new Date(initial.getFullYear(),initial.getMonth(),1);
  const panel=pickerPanel(caption,`<div class="calendar-head"><button type="button" data-prev aria-label="${t("previous")}">‹</button><strong></strong><button type="button" data-next aria-label="${t("next")}">›</button></div>
    <div class="calendar-grid"></div><div class="time-row"><strong>${t("clockTime")}</strong>
    <input type="number" aria-label="${t("clockHour")}" min="0" max="23" value="${initial.getHours()}"><span>:</span>
    <input type="number" aria-label="${t("minute")}" min="0" max="59" value="${initial.getMinutes()}"></div>
    <div class="actions"><button type="button" class="secondary" data-clear>${t("clear")}</button><button type="button" class="primary" data-apply>${t("apply")}</button></div>`);
  function render() {
    panel.querySelector(".calendar-head strong").textContent=new Intl.DateTimeFormat(state.lang,{month:"long",year:"numeric"}).format(month);
    const fmt=new Intl.DateTimeFormat(state.lang,{weekday:"short"});
    let cells=Array.from({length:7},(_,i)=>`<small>${fmt.format(new Date(2024,0,1+i))}</small>`).join("");
    cells+="<i></i>".repeat((month.getDay()+6)%7);
    for(let d=1;d<=new Date(month.getFullYear(),month.getMonth()+1,0).getDate();d++){
      const date=new Date(month.getFullYear(),month.getMonth(),d);
      cells+=`<button type="button" data-day="${d}" aria-label="${esc(date.toLocaleDateString(state.lang,{dateStyle:"full"}))}" aria-pressed="${date.toDateString()===picked.toDateString()}">${d}</button>`;
    }
    panel.querySelector(".calendar-grid").innerHTML=cells;
  }
  render();
  panel.querySelector("[data-prev]").onclick=()=>{month.setMonth(month.getMonth()-1);render();};
  panel.querySelector("[data-next]").onclick=()=>{month.setMonth(month.getMonth()+1);render();};
  panel.querySelector(".calendar-grid").onclick=e=>{
    const button=e.target.closest("[data-day]");if(button){picked=new Date(month.getFullYear(),month.getMonth(),Number(button.dataset.day));render();}
  };
  function finish(value){
    input.value=value;input.dispatchEvent(new Event("change",{bubbles:true}));input.dispatchEvent(new Event("input",{bubbles:true}));panel.close();
  }
  panel.querySelector("[data-clear]").onclick=()=>finish("");
  panel.querySelector("[data-apply]").onclick=()=>{
    const [hour,min]=panel.querySelectorAll("input");
    for(const n of [hour,min]){n.required=true;if(!n.reportValidity())return;}
    picked.setHours(+hour.value,+min.value,0,0);finish(localDate(picked.getTime()));
  };
}

