"use strict";
const $=id=>document.getElementById(id), form=$("shot-form");
let shots=[], editing=null, start=null, timer=null;
const el=(tag,txt,cls)=>{const n=document.createElement(tag);if(txt!==undefined)n.textContent=txt;if(cls)n.className=cls;return n};
function ratio(s){return (Number(s.yield_g)/Number(s.dose)).toFixed(2)}
function updateRatio(){const d=Number(form.elements.dose.value),y=Number(form.elements.yield_g.value);
 $("ratio").textContent=d>0&&y>0?"1:"+ratio({dose:d,yield_g:y}):"—";
 $("target").textContent=d>0?"1:2 reference: "+(d*2).toFixed(1)+" g out. Adjust to taste.":"A 1:2 shot is a useful starting point."}
form.addEventListener("input",updateRatio);
// Equipment settings are persisted with the journal, not with an individual
// shot. Gross values are scratch inputs and are never sent to the shot API.
const tareFields = {dose: "dose_tare", yield: "yield_tare"};
const tareInputs = {dose: $("dose-tare"), yield: $("yield-tare")};
function tareNotice(id, message, error=false) {
 const status=$(id);
 status.textContent=message;
 status.className="tare-status"+(error?" error":"");
}
function gramsInput(value, max=5000) {
 const text=String(value).trim();
 if(!text)return null;
 if(!/^(?:\d+(?:[.,]\d*)?|[.,]\d+)$/.test(text))throw Error("Enter a valid weight in grams.");
 const n=Number(text.replace(",","."));
 if(!Number.isFinite(n)||n<=0||n>max)throw Error("Weight must be above 0 and at most "+max+" g.");
 return n;
}
function netWeight(tare, gross, isDose) {
 if(tare===null||gross===null)throw Error("Enter the empty equipment and total weights first.");
 const net=Math.round((gross-tare)*10)/10;
 if(net<1||net>(isDose?50:300))throw Error("Calculated "+(isDose?"dose":"yield")+" is outside the valid range; check that total weight includes the same empty equipment.");
 return net;
}
function clearGross() {
 $("dose-gross").value="";
 $("yield-gross").value="";
 tareNotice("tare-calc-status","");
}
function useNet(kind) {
 const isDose=kind==="dose", label=isDose?"dose":"yield";
 try {
  const tare=gramsInput(tareInputs[kind].value);
  const gross=gramsInput($(kind+"-gross").value,5300);
  const net=netWeight(tare,gross,isDose);
  form.elements[isDose?"dose":"yield_g"].value=net.toFixed(1);
  updateRatio();
  tareNotice("tare-calc-status",gross+" − "+tare+" = "+net.toFixed(1)+" g net "+label+". Applied to this shot.");
 }catch(error){tareNotice("tare-calc-status",error.message,true)}
}
async function loadTares(){
 const weights=await req("/api/tares");
 for(const [kind,key] of Object.entries(tareFields)){
  tareInputs[kind].value=weights[key]??"";
  tareInputs[kind].disabled=false;
  $("use-"+kind).disabled=false;
 }
 $("save-tares").disabled=false;
}
$("save-tares").addEventListener("click",async()=>{
 const button=$("save-tares"); button.disabled=true;
 try {
  const weights=Object.fromEntries(Object.entries(tareFields).map(([kind,key])=>[key,gramsInput(tareInputs[kind].value)]));
  await req("/api/tares","PUT",weights);
  tareNotice("tare-settings-status","Equipment weights saved. Use them again on your next shot.");
 }catch(error){tareNotice("tare-settings-status",error.message,true)}finally{button.disabled=false}
});
$("use-dose").addEventListener("click",()=>useNet("dose"));
$("use-yield").addEventListener("click",()=>useNet("yield"));
// Enter in a scratch input must never submit the entire shot by accident.
$("tare-helper").addEventListener("keydown",event=>{
 if(event.key==="Enter"&&event.target.tagName==="INPUT")event.preventDefault();
});

function recommend(s,history=[]){
 if(!s)return {action:"Log your next shot.",why:"Record dose, yield and elapsed time. Taste and body are optional.",context:""};
 const d=Number(s.dose),y=Number(s.yield_g),r=y/d,t=s.seconds==null?null:Number(s.seconds),g=Number(s.grind);
 const fmt=n=>Number(n).toFixed(1).replace(/\.0$/,""), grams=n=>fmt(n)+" g", setting=n=>fmt(n);
 const normalize=v=>String(v??"").trim().toLowerCase(), prior=history.filter(p=>p.id<s.id&&normalize(p.beans)===normalize(s.beans)&&normalize(p.person)===normalize(s.person)&&normalize(p.roast_date)===normalize(s.roast_date)).sort((a,b)=>b.id-a.id);
 const previous=prior[0], comparable=prior.find(p=>p.method===s.method&&p.inner_grind===s.inner_grind&&Math.abs(Number(p.dose)-d)<=0.35);
 let context=prior.length?prior.length+" earlier shot"+(prior.length===1?"":"s")+" from this bean/barista"+(s.roast_date?" and roast date":" (bag date not recorded)")+".":"First recorded shot for this bean/barista"+(s.roast_date?" and roast date": "")+".";
 if(previous){
   const diffs=[];
   if(previous.method!==s.method)diffs.push("method");
   if(previous.inner_grind!==s.inner_grind)diffs.push("inner burr");
   if(Math.abs(Number(previous.dose)-d)>0.35)diffs.push("dose");
   if(previous.grind!==s.grind)diffs.push("outer grind");
   context+=" Previous: grind "+previous.grind+", "+grams(previous.dose)+" → "+grams(previous.yield_g)+(previous.seconds==null?"":" in "+previous.seconds+" s")+".";
   if(diffs.length>1)context+=" "+diffs.join(", ")+" changed, so don't attribute the result to grind alone.";
   else if(diffs.length===1&&diffs[0]==="outer grind"&&previous.method==="Auto double"&&y>previous.yield_g&&g>previous.grind)context+=" Coarser grind coincided with more output.";
   if(comparable&&comparable.id!==previous.id)context+=" Closest same-method/dose shot: grind "+comparable.grind+", "+grams(comparable.yield_g)+(comparable.seconds==null?"":" in "+comparable.seconds+" s")+".";
 }
 const out=(action,why)=>({action,why,context});
 const manual=s.method==="Manual", auto=s.method==="Auto double"||s.method==="Auto single";
 const hold=manual?"Keep manual mode, dose "+grams(d)+" and yield target "+grams(y)+".": "Keep "+(auto?s.method.toLowerCase():"the same method")+" and dose "+grams(d)+". Record the resulting yield instead of changing the preset too.";
 const grind=(delta,why)=>{
   const target=g+delta;
   if(target<0||target>100)return out("Recheck grinder range and puck prep.",why+" The next outer setting is outside the recorded adjustment range.");
   return out("Grind "+setting(target)+" ("+(delta>0?"one step coarser":"one step finer")+").",why+" "+hold+" Make this comparison with your next normal drink.");
 };
 const yieldChange=(target,why)=>out("Aim for "+grams(target)+" out.",why+" Keep grind "+setting(g)+" and dose "+grams(d)+". "+(manual?"Stop manually at the target.": "Watch the scale and stop the preset at that weight; if it stops early, use manual yield control for this comparison.")+" Record elapsed time for the next drink.");
 const slow=t!==null&&t>=38, fast=t!==null&&t<=20;
 const short=r<1.65, long=r>2.75;
 // A near-choke is actionable regardless of taste. Recent dose increase may explain why
 // flow worsened even with a coarser grind; standardize dose before moving the burr again.
 if(r<0.45){
   const smaller=prior.find(p=>p.method===s.method&&p.inner_grind===s.inner_grind&&Number(p.dose)<=d-.5&&Number(p.yield_g)/Number(p.dose)>=.8);
   if(smaller&&g>=Number(smaller.grind))return out("Reduce dose to "+grams(smaller.dose)+".","Only "+grams(y)+" came through. A previous lower-dose shot flowed better, even though it used grind "+smaller.grind+". Hold grind "+setting(g)+", inner burr and "+s.method.toLowerCase()+" steady; use even distribution and a level tamp. Don't prolong a choked shot.");
   return grind(1,"Only "+grams(y)+" came through; the shot is effectively choked. Don't try to force extra water through it. Use even distribution and a level tamp.");
 }
 // Preserve a recent successful recipe before chasing a one-off flow discrepancy.
 const previousGood=previous&&previous.method===s.method&&previous.inner_grind===s.inner_grind&&Number(previous.grind)===g&&Math.abs(Number(previous.dose)-d)<=.35&&previous.taste==="Balanced"&&previous.body==="Just right"&&Number(previous.rating)>=4;
 if(previousGood&&(s.taste==="Bitter"||s.taste==="Sour"||s.taste==="Both sour and bitter"||s.body==="Too heavy"||s.body==="Thin"||Number(s.rating)>0&&Number(s.rating)<=3||y<=Number(previous.yield_g)*.8)&&r>=.45){
   return out("Repeat your last good recipe.","The previous shot scored "+previous.rating+"/5 with the same grind, burr and method; output changed from "+grams(previous.yield_g)+" to "+grams(y)+". Before changing the grinder, use grind "+setting(g)+", "+grams(previous.dose)+" dose and "+s.method.toLowerCase()+" again. Check even distribution, a level tamp and consistent puck prep; compare the resulting yield and taste when convenient.");
 }
 if(s.taste==="Both sour and bitter")return out("Check puck prep, then repeat.","Mixed flavors can signal uneven extraction. Distribute evenly, tamp level, and hold grind "+setting(g)+", dose "+grams(d)+", and method steady. Aim for "+grams(y)+" out if using manual control.");
 // Long total time at a modest/short ratio and short auto output together
 // indicate restricted flow; no claim about taste when a shot wasn't tasted.
 if(slow&&r<=2.35&&!(s.taste==="Balanced"&&s.body==="Just right"&&Number(s.rating)>=4)){
   if(s.taste==="Sour")return out("Check puck prep, then repeat.","A sour shot that is already running slowly can indicate uneven extraction. A finer grind could choke it; keep dose, grind and yield target steady and compare the next evenly prepared puck.");
   return grind(1,t+" s for "+grams(y)+" out (1:"+r.toFixed(2)+") is slow for this starting recipe."+(s.taste==="Not tasted"?" This is a flow adjustment, not a prediction of flavor.":""));
 }
 if(short&&auto&&t!==null&&t>=28&&!(s.taste==="Balanced"&&s.body==="Just right"&&Number(s.rating)>=4)){
   if(s.taste==="Sour" )return yieldChange(d*2,"The preset stopped at a short ratio; compare a longer beverage before making the grind finer.");
   return grind(1,"The auto shot delivered only 1:"+r.toFixed(2)+" in "+t+" s."+(s.body==="Too heavy"?" Restricted output fits the heavy body you recorded.":" The output is short for a 1:2 starting point.")+" Let the preset run unchanged so you can see the effect on flow.");
 }
 if(fast&&r>=1.5&&!(s.taste==="Balanced"&&s.body==="Just right"&&Number(s.rating)>=4)){
   if(s.taste==="Bitter" )return out("Repeat with careful puck prep.","This is fast despite reported bitterness; don't make a directional grind change on conflicting evidence. Hold the recipe and check for uneven flow.");
   return grind(-1,"The shot reached 1:"+r.toFixed(2)+" in only "+t+" s."+(s.taste==="Not tasted"?" The flow is fast; flavor remains unknown.":""));
 }
 if(s.taste==="Sour"){
   if(short)return yieldChange(Math.min(d*2, y+d*.4),"Short ratio plus reported sourness: compare a little more extraction via yield before changing grind.");
   return grind(-1,"You recorded sourness. One finer setting may increase extraction; don't also change dose or method.");
 }
 if(s.taste==="Bitter"){
   if(long||r>2.3)return yieldChange(Math.max(d*1.8,y-d*.25),"You recorded bitterness with a longer ratio; compare a slightly shorter yield.");
   return grind(1,"You recorded bitterness; a coarser setting is the next comparison.");
 }
 if(s.taste==="Balanced"){
   if(s.body==="Thin")return yieldChange(Math.max(d,y-d*.25),"Flavor was balanced but body was thin; a shorter output may add body.");
   if(s.body==="Too heavy")return yieldChange(Math.min(d*2.5,y+d*.25),"Flavor was balanced but body was too heavy; increase yield by roughly a quarter of the dose, not added water.");
   if(Number(s.rating)>=4||s.body==="Just right")return out("Save this as your baseline.","Balanced flavor"+(s.body==="Just right"?" and body":"")+" at grind "+setting(g)+", "+grams(d)+" → "+grams(y)+". Replicate the recipe on your next drink rather than chasing a fixed ratio.");
   return out("Repeat the recipe once.","Flavor was balanced; no specific improvement was recorded. Keep grind "+setting(g)+", dose "+grams(d)+" and method steady; note body or any change next time.");
 }
 if(short)return yieldChange(d*2,"The untasted shot is short of a 1:2 starting ratio. Compare yield first; the taste is unknown.");
 if(long)return yieldChange(Math.max(d*2,y-d*.25),"The untasted shot is a long ratio. Compare a shorter beverage; the taste is unknown.");
 return out("Keep this setup for your next drink.","The measurements alone don't show a clear problem. Keep grind "+setting(g)+", dose "+grams(d)+" and method steady; aim for "+grams(y)+" out. Taste when convenient, not as a requirement for another test today.");
}
function advice(s){
 const wrap=$("advice");wrap.replaceChildren();
 const a=recommend(s,shots);
 if(!s){wrap.append(el("p",a.action+" "+a.why,"muted"));return}
 const timing=s.seconds==null?"":" · "+s.seconds+" s";
 wrap.append(el("p",s.beans+" · "+s.dose+"g → "+s.yield_g+"g · 1:"+ratio(s)+timing,"muted"),el("strong",a.action),el("p",a.why),el("p",a.context,"muted"));
}
// AI is a separately requested second opinion; no provider call during load,
// render, save, or editing. Ignore answers that refer to an earlier view.
let aiEnabled=false, aiBusy=false, aiVersion=0, aiProviders=[];
const aiProvider=$("ai-provider"), aiComments=$("ai-comments"), aiUnlock=$("ai-unlock");
function aiNotice(message,error=false){
 $("ai-status").textContent=message;
 $("ai-status").className="ai-status"+(error?" error":"");
}
function updateAIButton(){
 $("ask-ai").disabled=!aiEnabled||!shots.length||aiBusy;
 aiProvider.disabled=!aiEnabled||aiBusy;
 $("save-ai-default").disabled=!aiEnabled||aiBusy;
}
function updateAIProvider(){
 const selected=aiProviders.find(p=>p.id===aiProvider.value);
 $("ai-cloud-warning").hidden=aiProvider.value!=="openai";
 $("ai-unlock-wrap").hidden=!selected?.unlock_required;
 aiUnlock.value="";
 resetAIAdvice();
}
function resetAIAdvice(){
 aiVersion++;
 aiComments.checked=false;
 $("ai-result").textContent="";
 $("ai-result").hidden=true;
 aiNotice(!aiEnabled?"AI advice is not configured.":shots.length?"Ask about your latest saved shot.":"Log a shot before asking AI.");
 updateAIButton();
}
async function loadAIStatus(){
 try{
  const status=await req("/api/ai/status");
  aiProviders=status.providers;
  aiProvider.replaceChildren(...aiProviders.map(p=>new Option(p.label,p.id)));
  aiEnabled=status.enabled===true;
  aiProvider.value=status.provider??"";
  $("ai-settings").hidden=!aiEnabled;
  updateAIProvider();
 }catch(error){
  aiEnabled=false;
  aiNotice("AI availability could not be checked.",true);
  updateAIButton();
 }
}
aiProvider.addEventListener("change",updateAIProvider);
$("save-ai-default").addEventListener("click",async()=>{
 try{
  await req("/api/ai/settings","PUT",{provider:aiProvider.value});
  aiNotice("Default AI provider saved for this journal.");
 }catch(error){aiNotice(error.message,true)}
});
$("ask-ai").addEventListener("click",async()=>{
 if(!aiEnabled||!shots.length||aiBusy)return;
 const version=aiVersion, shotId=shots[0].id;
 const ruleAction=recommend(shots[0],shots).action;
 const provider=aiProvider.value;
 const includeComments=aiComments.checked;
 // Consent applies to exactly this request, not the next shot or click.
 aiComments.checked=false;
 const payload={shot_id:shotId,rule_action:ruleAction,provider,include_comments:includeComments};
 if(provider==="openai"&&!$("ai-unlock-wrap").hidden)payload.unlock_code=aiUnlock.value;
 aiBusy=true;
 $("ai-result").textContent="";
 $("ai-result").hidden=true;
 aiNotice("Asking for a second opinion…");
 updateAIButton();
 try{
  const reply=await req("/api/ai/advice","POST",payload);
  if(version!==aiVersion)return;
  $("ai-result").textContent=reply.advice;
  $("ai-result").hidden=false;
  aiNotice("AI advice only. Nothing was changed.");
 }catch(error){
  if(version===aiVersion)aiNotice(error.message+" Use the regular suggestion above.",true);
 }finally{
  aiBusy=false;
  updateAIButton();
 }
});
function notice(msg,error=false){$("message").textContent=msg;$("message").className=error?"error":""}
async function req(url,method="GET",body){let o={method};if(method!=="GET"){o.headers={"Content-Type":"application/json"};o.body=JSON.stringify(body||{})}const r=await fetch(url,o);const j=await r.json();if(!r.ok)throw Error(j.error||"Request failed");return j}
function updateLists(){
 let persons=[...new Set(shots.map(s=>s.person))],beans=[...new Set(shots.map(s=>s.beans))];
 $("people").replaceChildren(...persons.map(v=>{let o=el("option");o.value=v;return o}));
 $("beans").replaceChildren(...beans.map(v=>{let o=el("option");o.value=v;return o}));
 let sel=$("filter-person"), old=sel.value;sel.replaceChildren(new Option("Everyone",""),...persons.map(v=>new Option(v,v)));sel.value=persons.includes(old)?old:"";
}
function render(){
 $("count").textContent=shots.length;$("last-ratio").textContent=shots.length?"1:"+ratio(shots[0]):"—";
 let best=shots.filter(s=>s.rating!=null).sort((a,b)=>b.rating-a.rating||b.id-a.id)[0];
 $("best").textContent=best?best.grind+" · "+best.dose+"g":"—";$("best").title=best?best.beans+" · "+best.rating+"/5":"";
 $("repeat").disabled=!shots.length;advice(shots[0]);resetAIAdvice();updateLists();renderHistory();
}
function renderHistory(){
 let list=$("history"),q=$("filter-beans").value.toLowerCase().trim(),p=$("filter-person").value;
 list.replaceChildren();
 let filtered=shots.filter(s=>s.beans.toLowerCase().includes(q)&&(!p||s.person===p));
 if(!filtered.length){list.append(el("p",shots.length?"No matching shots.":"No shots yet. Your first pour awaits.","muted"));return}
 for(let s of filtered){
  let card=el("article",undefined,"shot"),head=el("div",undefined,"shothead"),name=el("div");
  name.append(el("h3",s.beans),el("small",s.person+" · "+new Date(s.created).toLocaleString(undefined,{dateStyle:"medium",timeStyle:"short"})));
  head.append(name,el("strong",s.rating?String(s.rating)+"/5":""));card.append(head);
  card.append(el("p",s.dose+"g → "+s.yield_g+"g · 1:"+ratio(s)+(s.seconds?" · "+s.seconds+" sec":""),"shotmeta"));
  card.append(el("span","Grind "+s.grind+(s.inner_grind?" / "+s.inner_grind:""),"chip"),el("span",s.method,"chip"),el("span",s.taste,"chip"));
  if(s.body!=="Not recorded")card.append(el("span",s.body,"chip"));
  if(s.roast_date)card.append(el("small"," Roasted "+s.roast_date));
  if(s.notes)card.append(el("p",s.notes,"shotnotes"));
  let actions=el("div",undefined,"rowactions");
  for(let [label,fn] of [["Repeat",()=>populate(s,false)],["Edit",()=>populate(s,true)],["Delete",async()=>{if(!confirm("Delete this shot from the journal?"))return;try{await req("/api/shots/"+s.id,"DELETE");if(editing===s.id)resetEdit();await load();notice("Shot deleted.");}catch(e){notice(e.message,true)}}]]){
    let b=el("button",label);b.type="button";b.addEventListener("click",fn);actions.append(b)
  }
  card.append(actions);list.append(card)
 }
}
function resetTimer(){clearInterval(timer);timer=null;start=null;$("timer-display").textContent="0.0s";$("timer-toggle").textContent="Start"}
function resetEdit(){editing=null;$("form-title").textContent="Log a shot";$("save").textContent="Save shot →";$("cancel").hidden=true}
function populate(s,edit){
 resetTimer();resetEdit();clearGross();
 for(let key of Object.keys(s)){if(form.elements.namedItem(key))form.elements[key].value=s[key]??""}
 if(edit){editing=s.id;$("form-title").textContent="Edit shot";$("save").textContent="Save changes →";$("cancel").hidden=false}
 else{for(let k of ["yield_g","seconds","notes","rating"])form.elements[k].value="";form.elements.taste.value="Not tasted";form.elements.body.value="Not recorded"}
 updateRatio();notice("");$("entry").scrollIntoView({behavior:"smooth",block:"start"});form.elements.beans.focus({preventScroll:true})
}
async function load(){shots=await req("/api/shots");render()}
$("repeat").addEventListener("click",()=>{if(shots.length)populate(shots[0],false)});
$("cancel").addEventListener("click",()=>{if(shots.length)populate(shots[0],false);else{const weights=Object.values(tareInputs).map(input=>input.value);form.reset();Object.values(tareInputs).forEach((input,i)=>input.value=weights[i]);resetEdit();clearGross();updateRatio()}});
$("refresh").addEventListener("click",()=>load().catch(e=>notice(e.message,true)));
$("filter-beans").addEventListener("input",renderHistory);$("filter-person").addEventListener("change",renderHistory);
$("timer-toggle").addEventListener("click",()=>{
 if(start===null){start=performance.now();$("timer-toggle").textContent="Stop";timer=setInterval(()=>$("timer-display").textContent=((performance.now()-start)/1000).toFixed(1)+"s",100)}
 else{let n=((performance.now()-start)/1000).toFixed(1);clearInterval(timer);timer=null;start=null;$("timer-display").textContent=n+"s";form.elements.seconds.value=n;$("timer-toggle").textContent="Start"}
});
$("timer-reset").addEventListener("click",()=>{resetTimer();form.elements.seconds.value=""});
form.addEventListener("submit",async e=>{
 e.preventDefault();let btn=$("save");btn.disabled=true;notice("Saving…");
 try{
  const data=Object.fromEntries(new FormData(form));let saved=await req(editing?"/api/shots/"+editing:"/api/shots",editing?"PUT":"POST",data);
  await load();populate(saved,false);notice("Saved. Next recipe is ready to log.");
 }catch(err){notice(err.message,true)}finally{btn.disabled=false}
});
updateRatio();load().catch(e=>notice("Couldn't load journal: "+e.message,true));
loadTares().catch(e=>tareNotice("tare-settings-status","Couldn't load equipment weights: "+e.message,true));

loadAIStatus();
