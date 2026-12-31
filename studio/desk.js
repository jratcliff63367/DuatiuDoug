"use strict";
const $ = id => document.getElementById(id);
const show = (id, yes) => $(id).hidden = !yes;
const token = location.hash.slice(1) || sessionStorage.studio;
if (token) sessionStorage.studio = token;
history.replaceState(null, "", "/");
const names = ["origin","partner","players","provider","model","port","threads","endpoint","format",
               "profile","persona","robot","chatter","limit","tokens","output"];
let setups = JSON.parse(localStorage.dougSetups || "[]"), config, cloud, embedded, running=false;

function problem(message="") {
  $("error").textContent=message;
  show("error",message);
}

async function api(action,data={}) {
  const r=await fetch("/"+action,{method:"POST",keepalive:action==="autosave",headers:{"X-Studio":token,"Content-Type":"application/json"},body:JSON.stringify(data)});
  const state=await r.json();
  if(!r.ok) throw Error(state.error || "Studio request failed");
  return state;
}

function bind(id,fn) {
  $(id).onclick=async event=>{
    event.preventDefault();
    problem();
    $(id).disabled=true;
    try { await fn(); } catch(e){problem(e.message);}
    finally {$(id).disabled=false;}
  };
}

function fill(id,items) {
  const sel=$(id), value=sel.value, key=JSON.stringify(items);
  if(sel.dataset.items===key) return;
  sel.dataset.items=key;
  sel.replaceChildren(...items.map(([v,t])=>new Option(t,v)));
  if(items.some(([v])=>String(v)===value)) sel.value=value;
}

function selection() {
  return Object.fromEntries(names.map(id=>[id,$(id).value]));
}

// Coalesce typing and serialize writes so an earlier edit cannot finish last.
let saveTimer, pendingSave=Promise.resolve(), lastSelection;
function saveCurrent() {
  clearTimeout(saveTimer);
  const values=selection(), encoded=JSON.stringify(values);
  if(encoded===lastSelection) return pendingSave;
  lastSelection=encoded;
  $("autosave").textContent="Saving settings…";
  pendingSave=pendingSave.then(async()=>{
    try {
      await api("autosave",values);
      if(lastSelection===encoded) $("autosave").textContent="Settings saved on this computer.";
    } catch {
      if(lastSelection===encoded) {
        lastSelection=null;
        $("autosave").textContent="Could not save settings. Check local file permissions.";
      }
    }
  });
  return pendingSave;
}

function restore(values) {
  for(const id of names) {
    if(typeof values[id]!=="string") continue;
    const field=$(id);
    if(field.options && !Array.from(field.options).some(o=>o.value===values[id])) continue;
    field.value=values[id];
  }
  forget();
  provider(false);
}

function settings() {
  const s=selection();
  s.profiles=config.profiles[s.profile] || [{style:"Custom",persona:s.persona,robot:s.robot,chatter:s.chatter}];
  s.key=cloud ? $("key").value : "";
  s.invite=$("invite").value;
  s.remember=$("remember").checked;
  s.consent=$("consent").checked;
  if(s.provider!=="remote") delete s.format;
  return s;
}

function forget() {
  $("invite").value=$("key").value="";
  $("consent").checked=$("remember").checked=false;
}

function provider(reset) {
  const kind=$("provider").value;
  cloud=Object.hasOwn(config.cloud,kind);
  embedded=kind==="embedded";
  const local=Object.hasOwn(config.local,kind);
  if(reset){
    $("model").value=$("key").value=$("endpoint").value="";
    $("port").value=config.local[kind] || "";
  }
  $("consent").checked=false;
  $("found").textContent="";
  fill("models",[]);
  show("cloud",cloud);show("budget",cloud);show("other",kind==="remote");
  show("local",local);show("embedded",embedded);show("modelRow",kind!=="offline");show("list",local||cloud);
  $("modelTitle").textContent=embedded?"GGUF file path · leave blank for Qwen":"Model ID";
  $("explain").textContent=cloud?"Only DMs and messages addressed to each pilot can trigger a cloud request.":
    embedded?"Share one local model across the lineup. First setup installs the CPU package and downloads verified Qwen weights.":
    local?"Start the model service on this computer, then find models or enter a model ID.":
    "Test rooms, teams, readiness and votes without an LLM. No model download or API key needed.";
  consent();
  lineup();
}

function consent() {
  $("consent").checked=false;
  $("permission").textContent="I agree to send partner messages, recent context and pilot status to "+
    (config.cloud[$("provider").value] || $("endpoint").value || "the selected provider")+". Charges may apply.";
}

function lineup() {
  const count=Number($("players").value), profiles=config.profiles[$("profile").value];
  show("custom",!profiles);show("preview",!!profiles);show("persist",count===1&&$("provider").value!=="offline");
  $("preview").replaceChildren(...(profiles||[]).map(p=>{
    const line=document.createElement("p");
    line.textContent=[p.style,p.robot,p.chatter].join(" · ");
    return line;
  }));
  $("repeat").textContent=profiles?"Profiles repeat in order until every seat is filled.":
    "The server assigns Doug or the next available name.";
  const pilots=count===1?"1 pilot":count+" pilots";
  $("summary").textContent=pilots+" · "+(cloud?"Cloud billing enabled on launch":"No cloud charges");
  $("start").textContent="Launch "+pilots;
}

function refreshSaved() {
  fill("saved",[["","Load a setup…"],...setups.map((s,i)=>[String(i),s.name])]);
  $("saved").value="";
}

function display(data) {
  const seats=data.seats;
  running=!!seats.length;
  $("state").textContent=running?seats.filter(s=>!["connecting","reconnecting"].includes(s.scene)).length+" / "+seats.length+" online":"Standby";
  show("live",running);show("setup",!running);
  $("install").textContent=data.install || (data.downloaded&&data.embedded?"Local Qwen is ready.":"");
  $("download").disabled=data.install==="Downloading";
  show("download",!(data.downloaded&&data.embedded));
  if(!running) return;
  $("server").textContent=data.origin+" · "+data.partner;
  $("stats").textContent=[data.provider,data.model,data.calls+" model calls",data.seconds+" s last reply",
    Object.hasOwn(config.cloud,data.provider)?data.remaining+" tokens left (estimate)":"",data.problem].filter(Boolean).join("  ·  ");
  fill("seat",[["*","All pilots"],...seats.map(s=>[s.name,s.name])]);
  const rooms=new Map(seats.flatMap(s=>s.rooms.map(r=>[r[0],r[1]+" · "+r[2]+" ("+r[3]+"/"+r[4]+")"])));
  fill("room",Array.from(rooms));
  $("roster").replaceChildren(...seats.map(s=>{
    const card=document.createElement("article"),title=document.createElement("h2"),body=document.createElement("p");
    title.textContent=s.name+" · "+s.style;
    body.textContent=[s.scene,s.room && s.room!=="0"?"Room "+s.room:"",s.robot,s.team,s.ready?"Ready":"",
      s.thinking?"Thinking…":"",s.error].filter(Boolean).join(" · ");
    card.append(title,body);
    return card;
  }));
}

// Show the server address when leaving the field. Python validates saved setups and CLI input too.
$("origin").onchange=event=>{
  const field=event.target;
  field.value=field.value.trim().replace(/^(https?:\/\/[\w.-]+(?::\d+)?)\/play\/?$/i,"$1");
};
$("provider").onchange=()=>provider(true);
$("endpoint").oninput=()=>{$("key").value="";consent();};
$("profile").onchange=$("players").oninput=lineup;
$("saved").onchange=()=>{
  if(!$("saved").value) return;
  const selected=setups[Number($("saved").value)];
  restore(selected.values);
  saveCurrent();
};
bind("save",()=>$("saveDialog").showModal());
bind("cancel",()=>$("saveDialog").close());
$("naming").onsubmit=e=>{
  e.preventDefault();
  const name=$("title").value.trim();
  if(!name) return;
  setups=[{name,values:selection()},...setups.filter(s=>s.name!==name)];
  localStorage.dougSetups=JSON.stringify(setups);
  refreshSaved();$("saved").value="0";$("saveDialog").close();
};
bind("download",async()=>display(await api("download")));
bind("list",async()=>{
  const {models}=await api("models",settings());
  fill("models",models.map(m=>[m,m]));
  $("found").textContent=models.length+" IDs found. Choose a chat model in the field above.";
  if(models.length===1) { $("model").value=models[0]; saveCurrent(); }
  $("model").focus();
});
$("action").onchange=()=>{
  show("room",$("action").value==="Join room");
  show("arena",$("action").value==="Create room");
};
bind("send",async()=>{
  let text=$("action").value;
  if(text==="Join room") {
    if(!$("room").value) throw Error("No visible room selected");
    text="join "+$("room").value;
  }
  if(text==="Create room") text="create "+$("arena").value;
  await api("command",{seat:$("seat").value,text});
  $("notice").textContent="Queued · "+text+" · "+$("seat").selectedOptions[0].text;
});
bind("stop",async()=>{display(await api("stop"));$("notice").textContent="";});
$("form").onsubmit=async event=>{
  event.preventDefault();
  problem();
  $("start").disabled=true;
  try {
    const s=settings();
    if(s.provider==="remote"&&!s.endpoint) throw Error("Enter a trusted provider URL");
    await saveCurrent();
    display(await api("start",s));
    forget();
  } catch(e) {problem(e.message);}
  finally {$("start").disabled=false;}
};

async function poll() {
  try {display(await api("status"));}
  catch(e){$("state").textContent="Disconnected";problem(e.message);}
  setTimeout(poll,1000);
}

api("init").then(data=>{
  config=data;
  fill("arena",data.maps.map(m=>[m,m]));
  refreshSaved();
  restore(data.last);
  lastSelection=JSON.stringify(selection());
  if(Object.keys(data.last).length) $("autosave").textContent="Last settings restored. Changes save automatically.";
  $("form").addEventListener("input",e=>{
    if(!names.includes(e.target.id)) return;
    clearTimeout(saveTimer);
    saveTimer=setTimeout(saveCurrent,250);
  });
  $("form").addEventListener("change",e=>{
    if(names.includes(e.target.id)) saveCurrent();
  });
  window.addEventListener("pagehide",saveCurrent);
  poll();
}).catch(e=>problem(e.message));
