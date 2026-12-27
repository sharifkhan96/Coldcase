"""Render investigations as one self-contained HTML file: no network, no build step."""

from __future__ import annotations

import html
import json

from . import __version__
from .diagnose import STAGE_INFO, STAGES
from .engine import Investigation


def build_data(results: list[Investigation], title: str) -> dict:
    modules = []
    for inv in results:
        d = inv.to_dict()
        d["path"] = d["path"].replace("\\", "/").rsplit("/", 1)[-1]   # no local folders
        d["lines"] = inv.source.splitlines()
        for case, c in zip(d["cases"], inv.cases):
            case["test_code"] = (c.witness.get("test") or {}).get("code") if c.solved else None
            case["evals"] = c.witness.get("evals")
            del case["witness"]
        modules.append(d)
    return {"title": title, "version": __version__, "stages": STAGES, "info": STAGE_INFO,
            "modules": modules}


def render_html(results: list[Investigation], title: str = "ColdCase report") -> str:
    payload = json.dumps(build_data(results, title)).replace("</", "<\\/")
    return _TEMPLATE.replace("__TITLE__", html.escape(title)).replace("/*__DATA__*/null", payload)


_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{color-scheme:light;--bg:#f3f5f4;--card:#fff;--line:#d5dbd8;--ink:#17211d;--soft:#56635d;
  --orig:#1c62b0;--orig-bg:#e3edf9;--mut:#b3361d;--mut-bg:#fbe6e0;--ok:#1b6e48;--ok-bg:#dff1e7;
  --same:#c8d0cc;--focus:#17211d;--code:#f8faf9}
:root[data-theme=dark]{color-scheme:dark;--bg:#121715;--card:#1a211e;--line:#323d38;--ink:#e6ece9;
  --soft:#9daba4;--orig:#8abbf2;--orig-bg:#1b2f45;--mut:#f59a80;--mut-bg:#47231a;--ok:#7fd0a5;
  --ok-bg:#1a3a2a;--same:#3e4b45;--focus:#e6ece9;--code:#151b18}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
code,pre,.mono{font-family:ui-monospace,"SF Mono","JetBrains Mono",Menlo,Consolas,monospace;font-size:13px}
button,select{font:inherit;color:inherit;background:var(--card);border:1px solid var(--line);border-radius:6px;padding:5px 11px}
button{cursor:pointer}button:hover{border-color:var(--soft)}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.page{max-width:1240px;margin:0 auto;padding:22px 20px 50px}
.top{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
h1{font-size:20px;margin:0;flex:1;min-width:200px}
h2{font-size:16px;margin:0 0 8px}
p{margin:0}
.lead{margin:14px 0 18px;font-size:17px;max-width:70ch}
.gates{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:18px}
.gate{text-align:left;padding:11px 13px;display:flex;flex-direction:column;justify-content:flex-start}
.gate b{display:block;font-size:24px;line-height:1.15;font-variant-numeric:tabular-nums}
.gate span{display:block;font-weight:600}
.gate small{color:var(--soft);font-size:13px;line-height:1.35;display:block}
.gate[aria-pressed=true]{border-color:var(--ink);box-shadow:inset 0 0 0 1px var(--ink)}
.cols{display:grid;grid-template-columns:320px minmax(0,1fr);gap:18px;align-items:start}
.list{display:flex;flex-direction:column;gap:6px;max-height:82vh;overflow:auto;position:sticky;top:12px;padding:2px}
.item{text-align:left;padding:8px 11px;width:100%}
.item[aria-current=true]{border-color:var(--ink);box-shadow:inset 0 0 0 1px var(--ink)}
.item code{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.item small{color:var(--soft)}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:16px 18px;margin-bottom:14px}
.verdict{font-size:18px;font-weight:600;max-width:65ch}
.muted{color:var(--soft)}
.diff{margin:12px 0 0;border-radius:6px;overflow:hidden}
.diff div{padding:5px 11px;white-space:pre-wrap;overflow-wrap:anywhere}
.o{background:var(--orig-bg);color:var(--orig)}.m{background:var(--mut-bg);color:var(--mut)}
.ladder{list-style:none;display:flex;gap:6px;padding:0;margin:14px 0 10px;flex-wrap:wrap}
.ladder li{border:1px solid var(--line);border-radius:6px;padding:3px 10px;font-size:14px;color:var(--soft)}
.ladder .yes{background:var(--ok-bg);color:var(--ok);border-color:transparent}
.ladder .no{background:var(--mut-bg);color:var(--mut);border-color:transparent;font-weight:600}
.trail{display:flex;gap:2px;margin:12px 0 4px}
.trail button{flex:1 1 0;min-width:3px;max-width:34px;height:30px;padding:0;border:0;border-radius:2px;background:var(--same)}
.trail .diffs{background:var(--mut)}.trail .only{background:repeating-linear-gradient(45deg,var(--mut) 0 3px,var(--mut-bg) 3px 6px)}
.trail button[aria-current=true]{outline:2px solid var(--focus);outline-offset:1px}
.key{display:flex;gap:16px;flex-wrap:wrap;font-size:13px;color:var(--soft);margin-bottom:12px}
.key i{display:inline-block;width:12px;height:12px;border-radius:2px;margin-right:5px;vertical-align:-1px}
.controls{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
.play{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);gap:14px}
pre{margin:0;background:var(--code);border:1px solid var(--line);border-radius:6px;padding:9px 0;overflow:auto}
.src{height:330px}.src div{padding:0 11px;white-space:pre;min-width:max-content}
.src .n{display:inline-block;width:30px;color:var(--soft);user-select:none}
.src .planted .n{color:var(--mut);font-weight:700}
.src .now{background:var(--same)}
.vars{height:330px;overflow:auto;border:1px solid var(--line);border-radius:6px}
table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:6px 10px;border-bottom:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}
th{font-size:13px;position:sticky;top:0;background:var(--card)}
tr.d td:nth-child(2){background:var(--orig-bg);color:var(--orig)}
tr.d td:nth-child(3){background:var(--mut-bg);color:var(--mut)}
.test pre{padding:11px 13px}
.head{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:8px}
.head h2{margin:0}
@media(max-width:900px){.cols,.play{grid-template-columns:minmax(0,1fr)}.gates{grid-template-columns:1fr 1fr}
  .list{position:static;max-height:260px}.src,.vars{height:auto;max-height:300px}}
</style>
</head>
<body>
<div class="page">
  <div class="top">
    <h1 id="title"></h1>
    <select id="module" aria-label="Module"></select>
    <button id="theme">Dark theme</button>
  </div>
  <p class="lead" id="lead"></p>
  <div class="gates" id="gates"></div>
  <div class="cols"><div class="list" id="list"></div><main id="main"></main></div>
</div>
<script>
const DATA=/*__DATA__*/null;
const $=id=>document.getElementById(id);
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const flat=s=>s.replace(/\s+/g," ").trim();
const changed=c=>c.op==="SDL"?"(line deleted)":c.after;
let mod,stage=null,current=null,step=0;

function survivors(){return mod.cases.filter(c=>c.status==="survived"&&(!stage||c.diagnosis.stage===stage))}

function pickModule(i){
  mod=DATA.modules[i];stage=null;
  const all=survivors(),killed=mod.cases.filter(c=>c.status==="killed").length;
  const n=mod.suite.length;
  $("lead").textContent=`ColdCase planted ${mod.cases.length} small bugs in ${mod.path}. The ${mod.tests} existing tests caught ${killed}. `
    +(all.length?`This report explains the ${all.length} that got away.`:"Nothing got away.")
    +(n?` ${n} new ${n===1?"test raises":"tests raise"} the mutation score from ${Math.round(mod.score)}% to ${Math.round(mod.score_after)}%.`:"");
  current=(all.find(c=>c.diagnosis.stage==="masked"&&c.diagnosis.cold_line!==c.line)||all[0]||null);
  step=firstStep();draw();
}
function firstStep(){
  const t=current?.diagnosis.timeline||[];
  const i=t.findIndex(r=>r.in!=="both"||r.vars.some(v=>v[3]));
  return i>=0?i:Math.max(0,t.findIndex(r=>r.line===current?.line));
}
function draw(){gates();list();detail()}

function gates(){
  $("gates").innerHTML=DATA.stages.map(s=>`<button class="gate" data-s="${s}" aria-pressed="${stage===s}">
    <b>${mod.stages[s]}</b><span>${DATA.info[s].title}</span><small>${DATA.info[s].what}</small></button>`).join("");
  document.querySelectorAll(".gate").forEach(b=>b.onclick=()=>{
    stage=stage===b.dataset.s?null:b.dataset.s;
    const s=survivors();if(!s.includes(current)){current=s[0]||null;step=firstStep()}draw()});
}
function list(){
  const s=survivors();
  $("list").innerHTML=s.map(c=>`<button class="item" data-id="${c.id}" aria-current="${c===current}">
    <code>${esc(flat(c.op==="SDL"?"delete: "+c.before:c.after))}</code>
    <small>line ${c.line}, ${c.solved?"solved":c.suspect?"possibly equivalent":"unsolved"}</small></button>`).join("");
  document.querySelectorAll(".item").forEach(b=>b.onclick=()=>{
    current=mod.cases.find(c=>c.id==b.dataset.id);step=firstStep();list();detail()});
}
function detail(){
  const c=current;
  if(!c){$("main").innerHTML=`<div class="card"><p class="verdict">${stage?"No survivors stopped at this gate.":"Every planted bug was caught."}</p></div>`;return}
  const d=c.diagnosis,at=DATA.stages.indexOf(d.stage),names=["Reached","Infected","Propagated","Revealed"];
  const ladder=names.map((n,i)=>`<li class="${i<at?"yes":i===at?"no":""}">${i<at?"✓ ":i===at?"✕ not ":""}${i===at?n.toLowerCase():n}</li>`).join("");
  $("main").innerHTML=`<div class="card">
    <p class="verdict">${esc(d.summary)}</p>
    <div class="diff mono"><div class="o">original  ${esc(c.before.trim())}</div><div class="m">mutant    ${esc(changed(c).trim())}</div></div>
    <ol class="ladder">${ladder}</ol>
    <p>${esc(DATA.info[d.stage].advice)}</p>
    ${d.test?`<p class="muted" style="margin-top:6px">Closest test: <code>${esc(d.test.split("::").slice(1).join("::")||d.test)}</code></p>`:""}
  </div>${d.timeline&&d.timeline.length?'<div class="card" id="player"></div>':""}${answer(c)}`;
  const copy=$("copy");
  if(copy)copy.onclick=async()=>{try{await navigator.clipboard.writeText(c.test_code);copy.textContent="Copied"}
    catch{const r=document.createRange();r.selectNodeContents($("code"));getSelection().removeAllRanges();getSelection().addRange(r);copy.textContent="Selected"}};
  player();
}
function answer(c){
  if(c.solved)return `<div class="card test"><div class="head"><h2>A test that catches it</h2><button id="copy">Copy test</button></div>
    <pre id="code">${esc(c.test_code)}</pre>
    <p class="muted" style="margin-top:8px">Checked with pytest: it passes on the original and fails on the mutant. The expected value is what the code does today, so check it against the specification.</p></div>`;
  if(c.suspect)return `<div class="card"><h2>Possibly equivalent</h2><p>${c.evals} inputs were tried and none told the two versions apart. That suggests no test can catch this mutant, but it is not a proof.</p></div>`;
  return "";
}
function player(){
  const box=$("player");if(!box)return;
  const t=current.diagnosis.timeline;
  box.innerHTML=`<h2>Both runs, step by step</h2>
    <div class="trail" id="trail">${t.map((r,i)=>{
      const k=r.in!=="both"?"only":r.vars.some(v=>v[3])?"diffs":"";
      return `<button class="${k}" data-i="${i}" title="Step ${i+1}, ${r.line?"line "+r.line:"generated code"}" aria-label="Step ${i+1}, line ${r.line}, ${k==="only"?"only in "+r.in:k?"state differs":"same state"}"></button>`}).join("")}</div>
    <div class="key"><span><i style="background:var(--same)"></i>same state</span><span><i style="background:var(--mut)"></i>state differs</span>
      <span><i style="background:repeating-linear-gradient(45deg,var(--mut) 0 3px,var(--mut-bg) 3px 6px)"></i>only one version ran this step</span></div>
    <div class="controls"><button id="prev">Previous</button><button id="next">Next</button><span id="where"></span></div>
    <div class="play"><pre class="src" id="src">${mod.lines.map((l,i)=>`<div data-l="${i+1}"${i+1>=current.line&&i+1<=current.end_line?' class="planted"':""}><span class="n">${i+1}</span>${esc(l)}</div>`).join("")}</pre>
      <div class="vars" id="vars"></div></div>
    ${current.diagnosis.trimmed?'<p class="muted" style="margin-top:8px">This is a long run. Only the steps around the difference are shown.</p>':""}`;
  const go=i=>{step=Math.max(0,Math.min(t.length-1,i));show()};
  $("prev").onclick=()=>go(step-1);$("next").onclick=()=>go(step+1);
  $("trail").onclick=e=>{if(e.target.dataset.i)go(+e.target.dataset.i)};
  function show(){
    const r=t[step],o=current.diagnosis.outcomes||[],last=step===t.length-1;
    document.querySelectorAll("#trail button").forEach((b,i)=>b.setAttribute("aria-current",i===step));
    const out=x=>x?`${x[0]==="raise"?"raises":"returns"} ${x[1]}`:"";
    $("where").innerHTML=`Step ${step+1} of ${t.length}: ${r.line?(r.exit?"leaving":"about to run")+" line "+r.line:"inside generated code ("+esc(r.fn)+")"}`
      +(r.in==="both"?"":` <b>(${r.in} only)</b>`)
      +(last&&o.length?(o[0][1]===o[1][1]&&o[0][0]===o[1][0]?`. Both ${esc(out(o[0]).replace(/^returns/,"return").replace(/^raises/,"raise"))}`:`. Original ${esc(out(o[0]))}, mutant ${esc(out(o[1]))}`):"");
    const src=$("src");src.querySelector(".now")?.classList.remove("now");
    const line=src.querySelector(`[data-l="${r.line}"]`);
    if(line){line.classList.add("now");src.scrollTop=line.offsetTop-src.offsetTop-130}
    $("vars").innerHTML=r.vars.length?`<table><thead><tr><th>Variable</th><th>Original</th><th>Mutant</th></tr></thead><tbody>${
      r.vars.map(v=>`<tr class="${v[3]?"d":""}"><td class="mono">${esc(v[0])}</td><td class="mono">${v[1]==null?"–":esc(v[1])}</td><td class="mono">${v[2]==null?"–":esc(v[2])}</td></tr>`).join("")
      }</tbody></table>`:'<p class="muted" style="padding:10px">No variables yet.</p>';
  }
  show();
}
$("title").textContent=DATA.title;
$("module").innerHTML=DATA.modules.map((m,i)=>`<option value="${i}">${esc(m.path)} (${Math.round(m.score)}%)</option>`).join("");
$("module").hidden=DATA.modules.length<2;
$("module").onchange=e=>pickModule(+e.target.value);
const theme=t=>{document.documentElement.dataset.theme=t;$("theme").textContent=t==="dark"?"Light theme":"Dark theme"};
theme(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light");
$("theme").onclick=()=>theme(document.documentElement.dataset.theme==="dark"?"light":"dark");
pickModule(0);
</script>
</body>
</html>
"""
