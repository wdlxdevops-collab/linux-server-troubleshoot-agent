"""
export_graph_explorer.py
Writes graph_explorer.html: pick a problem from a list and see its map
(symptoms -> problem -> causes, checks, fixes). No internet or libraries needed.

    python3 export_graph_explorer.py
"""
import json
from pathlib import Path

from troubleshoot_graph import GRAPH

CATEGORIES = {
    "Resources": ["high_cpu", "high_memory", "disk_full", "inode_full", "large_logs"],
    "Services": ["service_failed_to_start", "nginx_down", "mysql_down"],
    "Network": ["port_in_use", "firewall_blocking", "dns_failure", "network_unreachable"],
    "SSH": ["ssh_connection_refused", "ssh_timeout", "ssh_permission_denied", "ssh_host_key_changed"],
    "Permissions": ["permission_denied", "sudo_not_allowed"],
}

TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Linux troubleshooting explorer</title>
<style>
  :root{--bg:#ffffff;--fg:#1a1a1a;--muted:#6b6b6b;--border:#d4d4d4;--card:#f6f6f6;--hover:#ececec;
        --problem:#E24B4A;--symptom:#BA7517;--cause:#7F77DD;--diag:#1D9E75;--fix:#378ADD}
  @media (prefers-color-scheme: dark){:root{--bg:#1b1b1b;--fg:#eaeaea;--muted:#a0a0a0;--border:#3f3f3f;--card:#262626;--hover:#313131}}
  *{box-sizing:border-box}
  html,body{margin:0;height:100%}
  body{background:var(--bg);color:var(--fg);font-family:system-ui,-apple-system,"Segoe UI",sans-serif;display:flex;flex-direction:column}
  header{padding:12px 16px;border-bottom:1px solid var(--border);display:flex;align-items:center;gap:16px;flex-wrap:wrap}
  h1{font-size:18px;font-weight:500;margin:0}
  #q{flex:1;min-width:160px;max-width:360px;padding:7px 10px;border:1px solid var(--border);border-radius:8px;background:var(--card);color:var(--fg);font-size:14px;font-family:inherit}
  #wrap{flex:1;display:flex;min-height:0}
  aside{width:250px;flex:none;border-right:1px solid var(--border);overflow:auto;padding:8px}
  .cat{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em;margin:12px 8px 4px}
  .item{display:block;width:100%;text-align:left;padding:6px 8px;border:0;border-radius:6px;background:none;color:var(--fg);font-size:14px;cursor:pointer;font-family:inherit}
  .item:hover{background:var(--hover)}
  .item.on{background:var(--problem);color:#fff}
  .none{color:var(--muted);font-size:14px;padding:8px}
  main{flex:1;overflow:auto;padding:20px 24px}
  #stage{position:relative;display:grid;grid-template-columns:minmax(150px,1fr) minmax(220px,1.1fr) minmax(240px,1.5fr);gap:56px;align-items:center;max-width:1100px;margin:0 auto}
  #wires{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible}
  .col{display:flex;flex-direction:column;gap:8px;position:relative}
  h2{font-size:12px;font-weight:500;color:var(--muted);text-transform:uppercase;letter-spacing:.04em;margin:14px 0 2px}
  h2:first-child{margin-top:0}
  h2 span{text-transform:none;letter-spacing:0;opacity:.8}
  .card{background:var(--card);border:1px solid var(--border);border-left:4px solid var(--c);border-radius:8px;padding:8px 10px;font-size:14px;line-height:1.4;text-align:left;color:var(--fg);font-family:inherit;width:100%}
  button.card{cursor:pointer}
  button.card:hover{background:var(--hover)}
  .mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13px;word-break:break-word}
  .sym{--c:var(--symptom)} .cause{--c:var(--cause)} .diag{--c:var(--diag)} .fix{--c:var(--fix)}
  .prob{background:var(--problem);border:0;color:#fff;border-radius:12px;padding:16px;text-align:left}
  .prob h3{margin:0 0 4px;font-size:18px;font-weight:500;word-break:break-word}
  .prob p{margin:0;font-size:14px;opacity:.92}
  .tag{font-size:11px;color:var(--muted);margin-left:6px}
  .chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
  .chip{padding:3px 9px;border-radius:999px;border:1px solid var(--border);background:var(--card);color:var(--fg);font-size:13px;cursor:pointer;font-family:inherit}
  .chip:hover{background:var(--hover)}
  .probbox{display:flex;flex-direction:column;gap:12px}
  .note{font-size:12px;color:var(--muted);margin:2px 0 0}
  @media (max-width:900px){
    #wrap{flex-direction:column}
    aside{width:auto;border-right:0;border-bottom:1px solid var(--border);max-height:30vh}
    #stage{grid-template-columns:1fr;gap:20px}
    #wires{display:none}
  }
</style>
</head>
<body>
<header>
  <h1>Linux troubleshooting explorer</h1>
  <input id="q" type="search" placeholder="Search a problem or symptom" aria-label="Search">
</header>
<div id="wrap">
  <aside id="list" aria-label="Problems"></aside>
  <main><div id="stage"><svg id="wires" aria-hidden="true"></svg><div class="col" id="c1"></div><div class="probbox" id="c2"></div><div class="col" id="c3"></div></div></main>
</div>
<script>
const G=__GRAPH__, CATS=__CATS__;
const $=s=>document.querySelector(s);
let current=null;
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function impact(n){const seen=[],q=[...G[n].affects];while(q.length){const x=q.shift();if(seen.includes(x))continue;seen.push(x);q.push(...(G[x]?G[x].affects:[]));}return seen;}
function upstream(n){return Object.keys(G).filter(k=>G[k].affects.includes(n));}

function renderList(){
  const list=$('#list'),q=$('#q').value.toLowerCase().trim();
  list.textContent='';
  for(const [cat,names] of Object.entries(CATS)){
    const shown=names.filter(n=>!q||n.includes(q)||G[n].description.toLowerCase().includes(q)||G[n].symptoms.some(s=>s.toLowerCase().includes(q)));
    if(!shown.length)continue;
    list.appendChild(el('div','cat',cat));
    shown.forEach(n=>{const b=el('button','item'+(n===current?' on':''),n);b.onclick=()=>select(n);list.appendChild(b);});
  }
  if(!list.children.length)list.appendChild(el('div','none','No match'));
}

function cmdCard(text,cls){
  const b=el('button','card mono '+cls,text);
  b.title='Click to copy';
  b.onclick=async()=>{try{await navigator.clipboard.writeText(text);const old=b.textContent;b.textContent='Copied';setTimeout(()=>b.textContent=old,900);}catch(e){}};
  return b;
}
function chipRow(title,names){
  if(!names.length)return null;
  const box=el('div');box.appendChild(el('h2',null,title));
  const row=el('div','chips');
  names.forEach(n=>{const c=el('button','chip',n);c.onclick=()=>select(n);row.appendChild(c);});
  box.appendChild(row);return box;
}

function select(name){
  if(!G[name])name=Object.keys(G)[0];
  current=name;
  if(location.hash!=='#'+name)history.replaceState(null,'','#'+name);
  const p=G[name],c1=$('#c1'),c2=$('#c2'),c3=$('#c3');
  [c1,c2,c3].forEach(c=>c.textContent='');

  const h1=el('h2',null,'Symptoms ');h1.appendChild(el('span',null,'INDICATES'));c1.appendChild(h1);
  p.symptoms.forEach(s=>{const d=el('div','card sym',s);d.dataset.wire='l';c1.appendChild(d);});

  const prob=el('div','prob');prob.id='prob';
  prob.appendChild(el('h3',null,name));prob.appendChild(el('p',null,p.description));
  c2.appendChild(prob);
  const a=chipRow('Can also break',impact(name));if(a)c2.appendChild(a);
  const b=chipRow('Can be triggered by',upstream(name));if(b)c2.appendChild(b);

  const hc=el('h2',null,'Causes ');hc.appendChild(el('span',null,'CAUSED_BY'));c3.appendChild(hc);
  p.causes.forEach(x=>{
    if(G[x]){const k=el('button','card cause',x);k.appendChild(el('span','tag','problem, click to open'));k.onclick=()=>select(x);k.dataset.wire='r';c3.appendChild(k);}
    else{const d=el('div','card cause',x);d.dataset.wire='r';c3.appendChild(d);}
  });
  const hd=el('h2',null,'Check first ');hd.appendChild(el('span',null,'DIAGNOSED_BY'));c3.appendChild(hd);
  p.diagnose.forEach(x=>{const k=cmdCard(x,'diag');k.dataset.wire='r';c3.appendChild(k);});
  const hf=el('h2',null,'Possible fixes ');hf.appendChild(el('span',null,'FIXED_BY'));c3.appendChild(hf);
  p.fix.forEach(x=>{const k=cmdCard(x,'fix');k.dataset.wire='r';c3.appendChild(k);});
  c3.appendChild(el('p','note','Text only. Nothing is run here. Review every command before you run it.'));

  renderList();
  requestAnimationFrame(drawWires);
}

function drawWires(){
  const svg=$('#wires');svg.textContent='';
  if(innerWidth<=900)return;
  const st=$('#stage').getBoundingClientRect(),pr=$('#prob').getBoundingClientRect();
  const colors={sym:'--symptom',cause:'--cause',diag:'--diag',fix:'--fix'};
  document.querySelectorAll('[data-wire]').forEach(n=>{
    const r=n.getBoundingClientRect(),left=n.dataset.wire==='l';
    const x1=left?r.right-st.left:pr.right-st.left, y1=left?r.top+r.height/2-st.top:pr.top+pr.height/2-st.top;
    const x2=left?pr.left-st.left:r.left-st.left,  y2=left?pr.top+pr.height/2-st.top:r.top+r.height/2-st.top;
    const mx=(x1+x2)/2,cls=[...n.classList].find(c=>colors[c]);
    const path=document.createElementNS('http://www.w3.org/2000/svg','path');
    path.setAttribute('d',`M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`);
    path.setAttribute('fill','none');path.setAttribute('stroke-width','1.5');path.setAttribute('opacity','.7');
    path.style.stroke=`var(${colors[cls]})`;
    svg.appendChild(path);
  });
}

$('#q').addEventListener('input',renderList);
addEventListener('resize',()=>requestAnimationFrame(drawWires));
addEventListener('hashchange',()=>{const n=location.hash.slice(1);if(G[n]&&n!==current)select(n);});
select(location.hash.slice(1)||'disk_full');
</script>
</body>
</html>
"""


def main():
    html = TEMPLATE.replace("__GRAPH__", json.dumps(GRAPH, separators=(",", ":"))).replace(
        "__CATS__", json.dumps(CATEGORIES, separators=(",", ":"))
    )
    out = Path(__file__).resolve().parent / "graph_explorer.html"
    out.write_text(html, encoding="utf-8")
    uncategorised = set(GRAPH) - {n for names in CATEGORIES.values() for n in names}
    print(f"Wrote {out}")
    if uncategorised:
        print("Not in any category (add them to CATEGORIES):", sorted(uncategorised))


if __name__ == "__main__":
    main()
