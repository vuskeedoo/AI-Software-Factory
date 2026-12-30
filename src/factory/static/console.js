"use strict";
const byId = id => document.getElementById(id);
const page = byId("page");
let person = null, epoch = 0;

function el(tag, text, cls) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (cls) item.className = cls;
  return item;
}
function box(cls, ...children) {
  const div = el("div", undefined, cls);
  div.append(...children);
  return div;
}
const heading = title => el("h1", title);
const title = value => el("h2", value);
const hint = text => el("p", text);
const badge = (text, warn=false) => el("span", text, warn ? "pill warn" : "pill");
const stat = (label, value) => box("stat", el("small", label), el("strong", value));
const pacific = "America/Los_Angeles";
function date(row,key) {
  if(row[key+"_display"])return row[key+"_display"];
  // The previous Python server may still be serving the updated static assets until restart.
  const value=row[key];
  const at=new Date(typeof value==="number" ? value*1000 : value);
  return at.toLocaleString("en-US",{timeZone:pacific,timeZoneName:"short"});
}
const eventLog = run => run.history.map(x=>date(x,"ts")+"  "+x.kind).join("\n");
function report(e) {
  byId("error").textContent = e.message;
  byId("error").hidden = false;
}
function button(label, action, cls="") {
  const b = el("button", label, cls);
  b.type = "button";
  b.onclick = async () => {
    b.disabled = true;
    byId("error").hidden = true;
    try { await action(); } catch (e) { report(e); }
    finally { b.disabled = false; }
  };
  return b;
}
function field(label, value="", type="text") {
  const wrap = el("label", label);
  const input = el(type==="textarea" ? "textarea" : "input");
  if (type!=="textarea") input.type=type;
  input.value=value;
  wrap.append(input);
  return [wrap, input];
}
function details(name, body, open=false) {
  const fold = el("details");
  fold.open=open;
  fold.append(el("summary", name), el("pre",body));
  return fold;
}
async function api(path, body) {
  const options = {headers:{"X-Factory":"local","Content-Type":"application/json"}};
  if (body !== undefined) Object.assign(options,{method:"POST",body:JSON.stringify(body)});
  const response = await fetch("/api/"+path, options);
  if (response.status===401) { login(); throw Error("Session expired. Sign in again."); }
  const data = await response.json();
  if (!response.ok) throw Error(typeof data.detail==="string" ? data.detail : "Check the submitted values.");
  return data;
}

function login() {
  person = null;
  epoch++;
  byId("nav").replaceChildren();
  byId("user").replaceChildren();
  const [a, name]=field("Account name","operator");
  const [b, code]=field("Single-use code","","password");
  const signIn=button("Sign in",async()=>{
    const entered=code.value.trim();
    code.value="";
    enter(await api("session",{name:name.value.trim(),code:entered}));
  });
  code.onkeydown=e=>{ if(e.key==="Enter") signIn.click(); };
  page.replaceChildren(box("login",heading("Welcome back"),
    hint("Use your private invitation to open the workspace."),
    box("card",a,b,signIn),
    box("card",title("Local operator"),hint("Run the following in the project terminal to get a fresh code."),el("code","factory login"))));
}
function enter(user){
  person=user;
  byId("error").hidden=true;
  const items=user.role==="operator"
    ? [["Operations",operations],["New request",newRun],["Budgets",budgets],["Guest access",guests],["Time zone",timeZoneSettings],["Demo replay",replay]]
    : [["Demo replay",replay]];
  if(user.delivery_enabled)items.splice(1,0,["Reviews",reviews]);
  byId("nav").replaceChildren(...items.map(([label,action])=>button(label,async()=>{
    for(const node of byId("nav").children) node.classList.toggle("current",node.textContent===label);
    await action();
  })));
  byId("user").replaceChildren(button("Sign out",async()=>{ await api("logout",{}); login(); }));
  byId("nav").firstChild.click();
}
async function timeZoneSettings(){
  const v=++epoch;
  if (!person.timezone) {
    page.replaceChildren(heading("Time zone"),hint("Restart the local console to enable saved time zone preferences."));
    return;
  }
  const data=await api("timezone");
  if(v!==epoch)return;
  const label=el("label","Display time zone");
  const select=el("select");
  for(const name of [pacific,"UTC",...data.choices.filter(x=>x!==pacific && x!=="UTC")]){
    const option=el("option",name===pacific ? "Pacific Time · America/Los_Angeles (PST / PDT)" : name);
    option.value=name;
    select.append(option);
  }
  select.value=data.timezone;
  label.append(select);
  const preview=hint(""),message=hint("");
  message.setAttribute("role","status");
  const save=button("Save time zone",async()=>{
    const nav=byId("nav");
    nav.inert=true;
    select.disabled=true;
    try {
      const result=await api("timezone",{timezone:select.value});
      if(v===epoch)message.textContent="Saved · "+result.timezone;
    } finally {
      nav.inert=false;
      select.disabled=false;
    }
  });
  select.onchange=async()=>{
    const zone=select.value;
    message.textContent="";
    save.disabled=true;
    try {
      const result=await api("timezone/preview",{timezone:zone});
      if(v!==epoch || zone!==select.value)return;
      preview.textContent="Local preview · "+result.display;
      save.disabled=false;
    } catch(e) {
      if(v===epoch && zone===select.value)report(e);
    }
  };
  select.onchange();
  page.replaceChildren(heading("Time zone"),
    hint("Applies to this factory’s console, CLI and new Grafana snapshots. Access deadlines and budget resets stay unchanged."),
    box("card",label,preview,save,message));
}
async function operations(){
  const v=++epoch, rows=await api("runs");
  if(v!==epoch)return;
  page.replaceChildren(box("row",heading("Factory operations"),button("New request  +",newRun)),
    hint("Local work queue · most recent 100 requests"),
    box("stats",stat("Runs",rows.length),stat("Decisions",rows.filter(r=>["spec","plan"].includes(r.phase)).length),
        stat("Review ready",rows.filter(r=>readyForReview(r.phase)).length)),title("Recent work"));
  page.append(runList(rows));
}
const readyForReview=phase=>["review_ready","fixture_verified"].includes(phase);
async function reviews(){
  const v=++epoch,rows=await api("runs");
  if(v!==epoch)return;
  const ready=rows.filter(r=>readyForReview(r.phase));
  const delivery=rows.filter(r=>["approved","pr_open","merged","dev_healthy","stage_healthy","prod_healthy","rolled_back","rejected"].includes(r.phase));
  page.replaceChildren(heading("Reviews"),hint("Review code, verify the destination and decide one step at a time. Showing the latest 100 requests."),
    title("Awaiting a decision · "+ready.length),runList(ready),title("Delivery history · "+delivery.length),runList(delivery));
}
function runList(rows){
  const list=box("list");
  if (!rows.length) list.append(box("row",hint("No requests yet. Start a synthetic document export or watch the demo.")));
  for (const r of rows){
    const b=button("",()=>detail(r.id),"row");
    b.append(box("",el("strong",r.project),el("span",r.id.slice(0,10)+"  ·  "+date(r,"updated"),"sub")),
      badge(r.phase.replaceAll("_"," "),r.phase==="paused"));
    list.append(b);
  }
  return list;
}
async function newRun(){
  const v=++epoch,catalog=await api("catalog");
  if(v!==epoch)return;
  const [projectBox,project]=field("Project","documents");
  const [requestBox,request]=field("What do you want to build?",
    "Export only completed document jobs for the signed-in tenant as CSV.","textarea");
  const model=el("select");
  for(const name of catalog.models) model.append(el("option",name));
  if(catalog.default_model)model.value=catalog.default_model;
  const label=el("label","Local model · fixture uses scripted responses");
  label.append(model);
  const start=button("Draft specification",async()=>{
    const r=await api("runs",{project:project.value,request:request.value,model:model.value});
    await work(r.id);
  });
  page.replaceChildren(heading("New request"),hint("The local build targets the synthetic document service. Other requests stop at planning."),
      box("card",projectBox,requestBox,label,start));
}
async function work(id){
  const v=++epoch;
  const pending=api("runs/"+id+"/work",{});
  const refresh=async()=>{
    const run=await api("runs/"+id);
    if(v!==epoch)return;
    page.replaceChildren(heading("Working locally"),hint("This can take a minute. Progress is checkpointed after each step."),
      box("card",title(run.project),badge(run.model),el("pre",eventLog(run))));
  };
  const timer=setInterval(()=>refresh().catch(report),2000);
  try {await refresh();await pending;}
  finally {clearInterval(timer);if(v===epoch)await detail(id);}
}
async function detail(id){
  const v=++epoch,path="runs/"+id,r=await api(path);
  if(v!==epoch)return;
  const state=r.phase;
  page.replaceChildren(box("row",heading(r.project),button("All runs",operations,"secondary")),
    hint(r.request),box("row",badge(state.replaceAll("_"," "),state==="paused"),el("code",r.model+"  /  "+id)),
    box("stats",stat("Agent calls",r.roles.length),stat("Tokens",r.tokens),stat("Repairs",r.repairs)));
  if(r.error)page.append(box("card",title(state==="waiting"?"Waiting for capacity":"Run paused"),hint(r.error)));
  page.append(details("Remaining allowance · "+r.allowance.scope, "Active time used "+(r.active_ms/1000).toFixed(2)+" s\n"+JSON.stringify(r.allowance.remaining,null,2)));
  const docs=box("card",title("Work item"));
  for(const [name,body] of Object.entries(r.documents))docs.append(details(name+".md",body,name===state));
  if (r.revision) docs.append(details("Decision revision",r.revision));
  if ((state==="spec" && r.mode!=="specify") || (state==="plan" && r.compatible && ["build","end-to-end"].includes(r.mode))){
    docs.append(hint("Approval applies to this local "+state+" revision. Changes require a new decision."),
      button(state==="spec"?"Approve spec and plan next":"Approve plan and build locally",async()=>{
        await api(path+"/approve",{revision:r.revision});
        await work(id);
      }));
  }
  if (state==="spec" || state==="plan"){
    const [label,answer]=field("Clarify your request","","textarea");
    const revision=el("details");
    revision.append(el("summary","Answer a question or revise scope"),hint(r.question),label,
      hint("A new draft replaces this one. You will review the specification again."),
      button("Create revised draft",async()=>{
        const row=await api(path+"/revise",{revision:r.revision,answer:answer.value});
        await work(row.id);
      },"secondary"));
    docs.append(revision);
  }
  if(r.replacement)docs.append(button("View replacement draft",()=>detail(r.replacement),"secondary"));
  if(r.resumable) docs.append(button("Resume run",()=>work(id)));
  if(state==="plan"&&!r.compatible)docs.append(hint("Outside the export sample. This request stops at planning."));
  page.append(docs);
  if (r.git){
    const scans=r.scans && {...r.scans};
    if (scans?.trivy_db) {
      scans.trivy_db=date(scans,"trivy_db");
      delete scans.trivy_db_display;
    }
    page.append(box("card",title("Review evidence"),details("Local change",r.git.patch,true),
      details("Verification",JSON.stringify({commit:r.git.head,negative:r.negative,candidate:r.proof,scans,policy:r.policy},null,2),true)));
  }
  if(person?.delivery_enabled && (r.delivery || readyForReview(state))){
    const panel=box("card delivery",title("Review and delivery"));
    page.append(panel);
    try {
      const view=await api(path+"/delivery");
      if(v!==epoch)return;
      if(view.review_snapshot!==r.review_snapshot)throw Error("This run changed. Refresh before deciding.");
      deliveryPanel(panel,r,view);
    } catch(e) {
      if(v!==epoch)return;
      if(r.delivery){
        panel.append(hint("Saved delivery record · live checks unavailable. Actions are disabled."));
        deliveryPanel(panel,r,{actions:{}});
      }
      panel.append(hint(e.message),button("Refresh review",()=>detail(id),"secondary"));
    }
  }
  const roles=box("card",title("Agent handoffs"));
  for(const item of r.roles) roles.append(details(item.role+" · "+item.ms+" ms",item.summary));
  page.append(roles);
  page.append(details("Run history",eventLog(r)));
  const memory=box("card",title("Project memory"),hint(r.boundary));
  if (r.approvals.spec && state!=="superseded") memory.append(button("Record approved rule",async()=>{
    await api(path+"/remember",{revision:r.approvals.spec});
    await detail(id);
  },"secondary"));
  const rules=await api("memory/"+encodeURIComponent(r.project));
  if(v!==epoch)return;
  for (const rule of rules) memory.append(box("row",box("",el("code","Source "+rule.source),hint(rule.rule),hint("Expires "+date(rule,"expires"))),
    button("Retire",async()=>{await api("retire/"+rule.id,{}); await detail(id);},"secondary")));
  page.append(memory);
}
function deliveryPanel(panel,r,view){
  const record=r.delivery || {},pr=record.pr;
  const labels={approve:"Approve",changes:"Request changes",reject:"Reject",merge:"Merge local PR",
    dev:"Deploy to dev",stage:"Promote to stage",prod:"Promote to prod",lesson:"Save lesson"};
  const latest=record.decisions?.at(-1);
  const source=view.source || latest?.source;
  const target=(Object.hasOwn(view,"github") ? view.github : latest?.github) || "Private local mirror";
  const destinations=view.destinations || latest?.destinations || {};
  if(source)panel.append(hint(target+" · "+source.path),el("code","Base "+source.base+"\nArtifact "+(view.artifact || latest.artifact)));
  if(pr)panel.append(details(pr.number?"GitHub PR #"+pr.number:"Application branch",pr.branch+"\nHead "+pr.head+(pr.merged?"\nMerged "+pr.merged:""),true));
  const stages=box("stats");
  for(const stage of ["dev","stage","prod"]){
    const dest=destinations[stage];
    if(!dest)continue;
    const receipt=record.receipts?.find(x=>x.stage===stage);
    stages.append(box("stat",el("small",stage+" · "+dest.provider),el("h3",dest.account),
      badge(receipt?.outcome.replaceAll("_"," ") || "Pending",receipt?.outcome==="rolled_back"),
      receipt ? hint(date(receipt,"ts")) : el("span")));
  }
  if(stages.children.length)panel.append(stages);
  if(record.decisions?.length)panel.append(details("Decision history",record.decisions.map(d=>
    date(d,"ts")+"  "+d.actor+" · "+d.action+"\n"+d.head+"\n"+(d.github || "Private local mirror")+" · "+d.source.path+
    "\n"+Object.entries(d.destinations).map(([k,v])=>k+" "+v.provider+"/"+v.account).join(" · ")+(d.reason?"\n"+d.reason:"")).join("\n\n")));
  if(record.proposal)panel.append(title("Project lesson"),hint(record.proposal));
  if(record.lesson)panel.append(hint("Lesson recorded. Manage active rules in Project memory."));
  if(r.phase==="rejected")panel.append(hint("Rejected. This run has ended."));
  if(r.phase==="rolled_back")panel.append(hint("Health check failed. Previous state restored. Promotion stopped."));
  if(record.pending?.observation){
    const subject=record.pending.failed ? "Restored release" : "Installation";
    panel.append(hint(subject+" reported healthy at "+date(record.pending.observation,"ts")+". Final verification is pending. Promotion is blocked."));
  }
  if(!Object.keys(view.actions).length)return;
  if(view.reconcile)panel.append(hint("An operation is pending. Check the target before authorizing a retry of the same operation."));
  if(view.actions.publish || view.actions.confirm){
    panel.append(hint("Use the owner CLI to "+(view.actions.publish?"open the GitHub PR after publishing the branch.":"verify the protected GitHub merge.")),
      el("code","factory delivery "+r.id));
    return;
  }
  const [noteBox,note]=field("Review note · required for changes or rejection","","textarea");
  note.maxLength=500;
  if(view.actions.changes)panel.append(hint((view.actions.approve?"Approval prepares the selector change in a private Git copy. ":"Scripted runs cannot publish to GitHub. ")+"Request changes to check "+
    (view.change_first==="complete"?"completion":"tenant")+" first and repeat verification. Start a new request for other changes."),noteBox);
  panel.append(hint("Decision expires "+date(view,"expires")));
  const actions=box("actions"),message=hint("");
  message.setAttribute("role","status");
  for(const [action,revision] of Object.entries(view.actions)){
    const dest=destinations[action],label=record.pending?.failed ? "Restore "+action : labels[action];
    if(!label)continue;
    const where=dest ? dest.provider+" / "+dest.account : action==="lesson" ? r.project : target;
    actions.append(button((view.reconcile?"Retry · ":"")+label,async()=>{
      const reason=note.value.trim();
      if(["changes","reject"].includes(action) && !reason){note.focus();message.textContent="Enter a review note first.";return;}
      if(!window.confirm(label+" · "+where+" · "+r.git.head.slice(0,12)+"?"))return;
      actions.inert=true;
      message.textContent=action==="changes"?"Rebuilding and checking the new revision…":"Verifying the decision…";
      try {
        await api("runs/"+r.id+"/delivery",{action,revision,reason});
        if(panel.isConnected)await detail(r.id);
      } catch(e) {
        if(!panel.isConnected)return;
        message.textContent=e.message;
        panel.replaceChildren(title("Review and delivery"),message,button("Refresh review",()=>detail(r.id),"secondary"));
        try {
          const saved=await api("runs/"+r.id);
          if(panel.isConnected && saved.delivery)deliveryPanel(panel,saved,{actions:{}});
        } catch(readError) {
          if(panel.isConnected)panel.append(hint(readError.message));
        }
      } finally {actions.inert=false;}
    },action==="reject"?"danger":action==="changes"?"secondary":""));
  }
  panel.append(actions,message);
}
async function budgets(scope=""){
  const query="?scope="+encodeURIComponent(scope);
  const v=++epoch,data=await api("limits"+query);
  const [scopeBox,profile]=field("Profile path · leave empty for all projects",scope);
  const [why,reason]=field("Reason for this change","Local operator change");
  if(v!==epoch)return;
  const inputs={}, fields=box("cols");
  for(const [key,value] of Object.entries(data.limits)){
    const [label,input]=field(key.replaceAll("_"," "),value,"number");
    input.disabled=key==="external_usd";
    inputs[key]=input; fields.append(label);
  }
  const confirm=box("actions");
  const preview=button("Preview limits",async()=>{
    const limits=Object.fromEntries(Object.entries(inputs).map(([k,node])=>[k,Number(node.value)]));
    const body={version:data.version,scope,limits,reason:reason.value};
    const overview=await api("limits/preview",body);
    confirm.replaceChildren(title("Effective limits and affected runs"),el("pre",JSON.stringify(overview,null,2)),
      button("Apply this revision",async()=>{await api("limits",body);await budgets(scope);}));
  });
  const actions=box("actions",preview);
  const [versionBox,version]=field("Restore version",data.version-1,"number");
  if(data.version>1)actions.append(versionBox,button("Preview saved version",async()=>{
    const last=await api("limits"+query+"&version="+Number(version.value));
    for(const [key,node] of Object.entries(inputs))node.value=last.limits[key];
    preview.click();
  },"secondary"));
  fields.oninput=reason.oninput=()=>confirm.replaceChildren();
  profile.oninput=()=>{confirm.replaceChildren();preview.disabled=profile.value.trim()!==scope;};
  page.replaceChildren(heading("Budgets"),hint("Local profile · version "+data.version+" · changes apply at the next reservation or checkpoint."),
    box("card",scopeBox,hint("Example paths include documents, documents/build and documents/build/qa."),
      button("Load profile",()=>budgets(profile.value.trim()),"secondary")),
    box("card",title(scope||"All local projects"),fields,why,actions,confirm));
}
async function guests(){
  const v=++epoch,rows=await api("guests");
  if(v!==epoch)return;
  const [n,name]=field("Visitor name"),[h,hours]=field("Viewing window in hours",24,"number");
  const result=box("");
  page.replaceChildren(heading("Guest access"),hint("Visitors can view only the synthetic replay. Send the one-time code privately."),
    box("card",box("cols",n,h),button("Create invitation",async()=>{
      const duration=Number(hours.value),visitor=name.value;
      const preview=person.timezone ? await api("timezone/preview",{hours:duration})
        : {at:Math.floor(Date.now()/1000)+3600*duration};
      if(v!==epoch || !window.confirm("Invite "+visitor+" to view the replay until "+(preview.display || date(preview,"at"))+"?"))return;
      const invite=await api("guests",{name:visitor,hours:duration,expires:preview.at});
      result.replaceChildren(el("pre",invite.name+"\n"+invite.code+"\nRedeem before "+date(invite,"redeem_until")+"\nAccess expires "+date(invite,"expires")),
         button("Hide code and refresh",guests,"secondary"));
    }),result));
  for(const r of rows){
    const info=box("",title(r.name));
    if(!r.enrolled && !r.revoked && r.redeem_until)info.append(hint("Redeem before "+date(r,"redeem_until")));
    info.append(hint("Access expires "+date(r,"expires")));
    page.append(box("card row",info,
      r.revoked?badge("Revoked",true):button("Revoke",async()=>{await api("guests/"+r.id+"/revoke",{});await guests();},"secondary")));
  }
}
async function replay(step=0){
  const v=++epoch,data=await api("replay");
  if(v!==epoch)return;
  const progress=el("progress");
  progress.max=data.steps.length;progress.value=step+1;
  const [label,body]=data.steps[step];
  page.replaceChildren(heading("Document export"),hint("Synthetic replay · no live agents or cloud services"),
    box("hero",el("small","Step "+(step+1)+" of "+data.steps.length),title(label),hint(body)),
    progress,box("actions",button("Start over",()=>replay(),"secondary"),
    button(step===data.steps.length-1?"Replay":"Next step",()=>replay((step+1)%data.steps.length))));
}
api("session").then(enter).catch(()=>login());
setInterval(async()=>{
  if(person){
    try{const now=await api("session");if(now.id!==person?.id)login();}
    catch{login();}
  }
},10000);
