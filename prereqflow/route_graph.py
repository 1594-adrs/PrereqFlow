"""Grafo de una ruta: una columna por semestre, con sus requisitos en SVG.

El documento es autocontenido. Python ordena las materias para que las
líneas se crucen poco y el navegador traza las líneas según el tamaño real
de cada tarjeta, por los huecos que dejan las demás.
"""

import json
from html import escape
from typing import Dict, Iterable, List, Optional, Tuple

from .graph import PrereqGraph
from .routes import Route, unit_label

PREREQUISITE, ASSUMED, CO_REQUISITE, REPEATED = range(4)
SWEEPS = 6

PALETTES = {
    False: {
        "bg": "#ffffff", "card": "#eef5f8", "edge": "#c9dbe3", "text": "#023047", "muted": "#4a6b7a",
        "line": "#5f7f8d", "strong": "#126782", "chain": "#d5e8f0", "on-strong": "#ffffff",
    },
    True: {
        "bg": "#0e1a22", "card": "#172832", "edge": "#2b4250", "text": "#e6eef2", "muted": "#9db4c0",
        "line": "#7f9aa8", "strong": "#8ecae6", "chain": "#1d3a49", "on-strong": "#0e1a22",
    },
}

Node = Tuple[int, str]
Edge = Tuple[Node, Node, int]

_HINT = "Toca una materia para ver todo lo que exige y todo lo que abre."
_KEYBOARD_HINT = "Con el teclado, entra con Tab, muévete con las flechas y fíjala con Enter."
_LEGEND = (
    (PREREQUISITE, "Prerrequisito: se aprueba antes"),
    (ASSUMED, "Requisito supuesto: sin fuente oficial"),
    (CO_REQUISITE, "Correquisito: mismo semestre"),
)

_STYLE = """
*{box-sizing:border-box;margin:0}
body{background:var(--bg);color:var(--text);font:.875rem/1.4 "Atkinson Hyperlegible Next",system-ui,sans-serif;overflow-wrap:anywhere}
ul{list-style:none;padding:0}
.legend{display:flex;flex-wrap:wrap;gap:.25rem 1.25rem;margin-bottom:.5rem}
.legend li{display:flex;align-items:center;gap:.5rem}
.legend svg{width:36px;height:10px}
#info,.more{min-height:6.2em}
#info b,.more b{display:block}
.hint,.more{display:none}
#box{overflow-x:auto;padding:4px}
#board{position:relative;display:flex;gap:40px;width:max-content;min-width:100%;padding:0 4px 26px}
#lines{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
section{flex:1 0 136px;width:136px;position:relative}
h2{font-size:.875rem;margin-bottom:.75rem}
section ul{display:grid;gap:16px}
.c{display:block;width:100%;min-height:48px;padding:6px 8px;border:1px solid var(--edge);border-radius:6px;
background:var(--card);color:var(--text);font:inherit;text-align:left;cursor:pointer;hyphens:auto}
.c small{font-size:.75rem;color:var(--muted)}
.c b{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:4;overflow:hidden;font-size:.8125rem;line-height:1.25}
.c i,.tag{padding:0 6px;border-radius:9px;background:var(--text);color:var(--bg);font-size:.75rem;font-weight:700;font-style:normal}
.c i{float:right;margin-left:4px}
.k{border-left:6px solid var(--text)}
.c:focus-visible{outline:3px solid var(--text);outline-offset:2px}
.sel .c:not(.on){background:none;border-color:transparent;color:var(--muted)}
.sel .c:not(.on) i{background:none;color:var(--muted)}
.c.on{background:var(--chain);border-color:var(--strong)}
.c.on small{color:inherit}
.c.me{background:var(--strong);color:var(--on-strong)}
.c.me i{background:var(--on-strong);color:var(--strong)}
.empty{color:var(--muted)}
path{fill:none;stroke:var(--line);stroke-width:1.5}
.t1 .p{stroke-dasharray:7 5}
.t2 .p{stroke-width:3;stroke-linecap:round;stroke-dasharray:0 6}
.sel g:not(.on){opacity:.2}
g.on path{stroke:var(--strong);stroke-width:2.5}
g.on.t2 .p{stroke-width:4}
@media(prefers-reduced-motion:no-preference){.c,g{transition:background-color .15s,opacity .15s}}
@media(max-width:639px){
.hint{display:block;margin-bottom:.75rem}
#info{position:absolute;width:1px;height:1px;min-height:0;overflow:hidden;clip-path:inset(50%)}
#board{display:block;width:auto;padding-left:38px}
section{width:auto;margin-bottom:1.25rem}
h2{margin-bottom:.5rem}
section ul{gap:8px}
.c b{font-size:.875rem}
.more{display:block;min-height:0;padding:.5rem 0}
#lines g:not(.on){display:none}
}
"""

_SCRIPT = r"""
(()=>{
const byId=id=>document.getElementById(id),all=s=>[...document.querySelectorAll(s)];
const data=JSON.parse(byId("data").textContent),box=byId("box"),board=byId("board"),lines=byId("lines"),info=byId("info");
const cards=all(".c"),lists=all("section ul"),cols=lists.map(u=>[...u.querySelectorAll(".c")]),col=[];
cols.forEach((c,k)=>c.forEach(()=>col.push(k)));
const hint=info.textContent,narrow=matchMedia("(max-width:639px)"),name=i=>cards[i].querySelector("b").textContent;
const up=cards.map(()=>[]),down=cards.map(()=>[]),mate=cards.map(()=>[]);
data.edges.forEach(([a,b,t])=>{if(t===2){mate[a].push(b);mate[b].push(a)}else{down[a].push([b,t]);up[b].push([a,t])}});
const make=(tag,parent,cls)=>{const e=document.createElementNS("http://www.w3.org/2000/svg",tag);e.setAttribute("class",cls);parent.append(e);return e};
const drawn=data.edges.map(e=>{const g=make("g",lines,"t"+e[2]);return[g,make("path",g,"p"),make("path",g,"h")]});
const more=document.createElement("div");more.className="more";more.setAttribute("aria-hidden","true");
let pinned=-1,pointer=false,placed=false;

function reach(i,next){
  const seen=new Set([i]),todo=[i];
  while(todo.length)for(const[j]of next[todo.pop()])if(!seen.has(j)){seen.add(j);todo.push(j)}
  return seen;
}
function draw(){
  const o=board.getBoundingClientRect(),at=e=>{const q=e.getBoundingClientRect();return{l:q.left-o.left,r:q.right-o.left,t:q.top-o.top,b:q.bottom-o.top,y:(q.top+q.bottom)/2-o.top}};
  const pos=cards.map(at),columns=lists.map(at);let first=0;
  const gaps=cols.map((c,k)=>{
    const own=pos.slice(first,first+c.length);first+=c.length;
    return[...own.map(p=>({y:p.t-8,n:0})),{y:own.length?own[own.length-1].b+8:columns[k].t,n:0,open:true}];
  });
  data.edges.forEach(([a,b,t],n)=>{
    if(t===3)return;
    const A=pos[a],B=pos[b];let d;
    if(narrow.matches||t===2){
      const w=narrow.matches?Math.min(30,12+Math.abs(B.y-A.y)/12):18;
      d=`M${A.l} ${A.y}C${A.l-w} ${A.y} ${B.l-w} ${B.y} ${B.l} ${B.y}`;
    }else{
      let x=A.r,y=A.y;d=`M${x} ${y}`;
      const to=(l,v)=>{const h=(l-x)/2;d+=`C${x+h} ${y} ${l-h} ${v} ${l} ${v}`};
      for(let k=col[a]+1;k<col[b];k++){
        const want=y+(B.y-y)/(col[b]-k+1),far=g=>g.open?Math.max(0,g.y-want):Math.abs(g.y-want);
        const g=gaps[k].reduce((p,q)=>far(q)<far(p)?q:p),v=(g.open?Math.max(g.y,want):g.y)+[0,4,-4][g.n++%3];
        to(columns[k].l,v);d+=`H${columns[k].r}`;x=columns[k].r;y=v;
      }
      to(B.l,B.y);
    }
    drawn[n][1].setAttribute("d",d);
    if(t<2)drawn[n][2].setAttribute("d",`M${B.l-7} ${B.y-4}L${B.l-1} ${B.y}L${B.l-7} ${B.y+4}`);
  });
}
function describe(i){
  const join=links=>links.map(([j,t])=>name(j)+(t===1?" (requisito supuesto)":"")).join(", ")+".";
  const total=reach(i,down).size-1,needs=up[i].filter(e=>e[1]<3),opens=down[i].filter(e=>e[1]<3),out=[];
  if(needs.length)out.push("Exige antes: "+join(needs));
  if(data.approved[i])out.push("Ya aprobaste lo que exigía: "+data.approved[i].join(", ")+".");
  if(mate[i].length)out.push("Va en el mismo semestre que: "+mate[i].map(name).join(", ")+".");
  if(opens.length)out.push("Abre: "+join(opens)+(total>opens.length?` En total, ${total} materias de tu ruta dependen de ella.`:""));
  if(!out.length)out.push("No exige ni abre otras materias de tu ruta.");
  up[i].forEach(([j,t])=>{if(t===3)out.push("La repites: ya la cursaste en el semestre "+(col[j]+1)+".")});
  down[i].forEach(([j,t])=>{if(t===3)out.push("En este ejemplo no la apruebas aquí y la repites en el semestre "+(col[j]+1)+".")});
  if(data.reasons[i])out.push(["Materia clave en este semestre.",...data.reasons[i]].join(" "));
  return[name(i)+", semestre "+(col[i]+1)+". ",...out];
}
function fill(target,text){
  target.replaceChildren(...text.map((line,n)=>{const e=document.createElement(n?"span":"b");e.textContent=line+(n?" ":"");return e}));
}
function show(i){
  const before=i<0?new Set:reach(i,up),after=i<0?new Set:reach(i,down);
  board.classList.toggle("sel",i>=0);
  cards.forEach((c,j)=>{
    c.classList.toggle("on",before.has(j)||after.has(j)||i>=0&&mate[i].includes(j));
    c.classList.toggle("me",j===i);
    c.setAttribute("aria-pressed",j===pinned);
  });
  data.edges.forEach(([a,b,t],n)=>drawn[n][0].classList.toggle("on",
    t===2?a===i||b===i:before.has(a)&&before.has(b)||after.has(a)&&after.has(b)));
  if(i<0){info.textContent=hint;more.remove();return}
  const text=describe(i);fill(info,text);fill(more,text);cards[i].after(more);
}
function enter(i){cards.forEach((c,j)=>c.tabIndex=j===i?0:-1)}
addEventListener("pointerdown",()=>pointer=true,true);
addEventListener("keydown",()=>pointer=false,true);
box.addEventListener("focusin",e=>{const i=cards.indexOf(e.target);if(i>=0){enter(i);if(!pointer)show(i)}});
box.addEventListener("focusout",e=>{if(!box.contains(e.relatedTarget)&&!pointer)show(pinned)});
box.addEventListener("click",e=>{
  const i=cards.indexOf(e.target.closest(".c"));if(i<0)return;
  pinned=pinned===i?-1:i;enter(i);show(pinned);
  if(narrow.matches)cards[i].scrollIntoView({block:"nearest"});
});
box.addEventListener("keydown",e=>{
  const i=cards.indexOf(e.target);if(i<0)return;
  if(e.key==="Escape"){pinned=-1;show(-1);return}
  const step={ArrowDown:1,ArrowUp:-1}[e.key],side={ArrowRight:1,ArrowLeft:-1}[e.key];let next;
  if(step)next=cards[i+step];
  else if(side){
    const row=cols[col[i]].indexOf(cards[i]);let k=col[i]+side;
    while(cols[k]&&!cols[k].length)k+=side;
    if(cols[k])next=cols[k][Math.min(row,cols[k].length-1)];
  }else if(e.key==="Home")next=cards[0];
  else if(e.key==="End")next=cards[cards.length-1];
  else return;
  e.preventDefault();if(next)next.focus();
});
pinned=data.selected;enter(Math.max(0,pinned));show(pinned);
// Streamlit's own measurement never shrinks the frame, so a rotated phone would keep the tall one.
const fit=()=>parent.postMessage({type:"streamlit:iframe:setSize",width:innerWidth,height:Math.ceil(document.body.getBoundingClientRect().height)},"*");
new ResizeObserver(()=>{
  draw();fit();
  if(placed||pinned<0||narrow.matches)return;
  placed=true;box.scrollLeft=cards[pinned].getBoundingClientRect().left-box.getBoundingClientRect().left-box.clientWidth/2;
}).observe(board);
})();
"""


def _edges(graph: PrereqGraph, columns: List[List[str]]) -> List[Edge]:
    """Relaciones entre las materias de la ruta.

    Una materia repetida ocupa dos semestres: lo que abre sale de la última
    vez y lo que exige llega a la primera.
    """
    seen: Dict[str, List[int]] = {}
    for number, codes in enumerate(columns):
        for code in codes:
            seen.setdefault(code, []).append(number)
    edges: List[Edge] = []
    for code, semesters in seen.items():
        for prereq in sorted(graph.get_prerequisites(code)):
            if prereq in seen:
                kind = ASSUMED if (code, prereq) in graph.assumed_prerequisites else PREREQUISITE
                edges.append(((seen[prereq][-1], prereq), (semesters[0], code), kind))
        for partner in sorted(graph.get_co_requisites(code)):
            if code < partner:
                shared = [n for n in semesters if n in seen.get(partner, ())]
                edges.extend(((n, code), (n, partner), CO_REQUISITE) for n in shared)
        edges.extend(((a, code), (b, code), REPEATED) for a, b in zip(semesters, semesters[1:]))
    return edges


def _order(columns: List[List[str]], edges: List[Edge]) -> List[List[str]]:
    """Reordena cada semestre por baricentro para que las líneas se crucen poco.

    Cada materia se acerca a la altura media de las que exige y, en la
    pasada de vuelta, de las que abre. Los correquisitos quedan juntos.
    """
    near: Dict[bool, Dict[Node, List[Node]]] = {True: {}, False: {}}
    block = {(n, code): (n, code) for n, codes in enumerate(columns) for code in codes}
    for a, b, kind in edges:
        if kind == CO_REQUISITE:
            joined, kept = block[b], block[a]
            for code in columns[a[0]]:
                if block[a[0], code] == joined:
                    block[a[0], code] = kept
        else:
            near[True].setdefault(b, []).append(a)
            near[False].setdefault(a, []).append(b)
    result = [list(codes) for codes in columns]
    height: Dict[Node, float] = {}

    def place(number: int) -> None:
        for index, code in enumerate(result[number]):
            height[number, code] = (index + 0.5) / len(result[number])

    for number in range(len(result)):
        place(number)
    for sweep in range(SWEEPS):
        forward = sweep % 2 == 0
        for number in range(len(result)) if forward else reversed(range(len(result))):
            wanted: Dict[str, float] = {}
            blocks: Dict[Node, List[float]] = {}
            for code in result[number]:
                node = (number, code)
                linked = near[forward].get(node)
                wanted[code] = sum(height[n] for n in linked) / len(linked) if linked else height[node]
                blocks.setdefault(block[node], []).append(wanted[code])
            mean = {key: sum(values) / len(values) for key, values in blocks.items()}
            result[number].sort(
                key=lambda code: (mean[block[number, code]], block[number, code], wanted[code], code)
            )
            place(number)
    return result


def _card(graph: PrereqGraph, code: str, is_key: bool, repeats: bool) -> str:
    tag = "<i>La repites</i>" if repeats else "<i>Clave</i>" if is_key else ""
    label = escape(code) if code in graph.courses else "Electiva"
    return (
        f'<li><button type="button" class="c{" k" if is_key else ""}">{tag}<small>{label}</small> '
        f"<b>{escape(unit_label(graph, code))}</b></button></li>"
    )


def _legend(kinds: Iterable[int], has_key: bool) -> str:
    arrow = '<path d="M28 1L34 5L28 9"/>'
    items = [
        f'<li><svg class="t{kind}" aria-hidden="true"><path class="p" d="M2 5H34"/>'
        f"{'' if kind == CO_REQUISITE else arrow}</svg>{text}</li>"
        for kind, text in _LEGEND if kind in kinds
    ]
    if has_key:
        items.append('<li><span class="tag">Clave</span>Conviene cuidarla más en ese semestre</li>')
    return f'<ul class="legend">{"".join(items)}</ul>' if items else ""


def route_graph_html(
    graph: PrereqGraph,
    route: Route,
    completed: Iterable[str] = (),
    selected: Optional[str] = None,
    dark: bool = False,
) -> str:
    """Documento HTML con la ruta como grafo, para ``st.iframe(..., height="content")``.

    Args:
        graph: Plan de estudios de la ruta.
        route: Ruta por dibujar; usa las materias y las claves de cada semestre.
        completed: Materias aprobadas. No se dibujan: se nombran en el
            detalle de las materias que las exigían.
        selected: Materia resaltada al abrir.
        dark: Paleta oscura.
    """
    columns = [list(semester.courses) for semester in route.semesters]
    edges = _edges(graph, columns)
    columns = _order(columns, edges)
    index: Dict[Node, int] = {}
    for number, codes in enumerate(columns):
        for code in codes:
            index[number, code] = len(index)
    # The detail already lists what a course opens, with more precision than the reason.
    reasons = {
        index[number, key.code]: [reason for reason in key.reasons if not reason.startswith("Abre ")]
        for number, semester in enumerate(route.semesters)
        for key in semester.key_courses
    }
    done = {code.strip().upper() for code in completed}
    approved = {
        i: [unit_label(graph, prereq) for prereq in sorted(graph.get_prerequisites(code) & done)]
        for (_, code), i in index.items()
    }
    data = {
        "edges": [(index[a], index[b], kind) for a, b, kind in edges],
        "reasons": reasons,
        "approved": {i: names for i, names in approved.items() if names},
        "selected": min((i for (_, code), i in index.items() if code == selected), default=-1),
    }
    repeated = {index[b] for _, b, kind in edges if kind == REPEATED}
    sections = "".join(
        f'<section><h2>Semestre {number}</h2><ul aria-label="Semestre {number}">'
        + "".join(
            _card(graph, code, index[number - 1, code] in reasons, index[number - 1, code] in repeated)
            for code in codes
        )
        + ("" if codes else '<li class="empty">Sin materias</li>')
        + "</ul></section>"
        for number, codes in enumerate(columns, start=1)
    )
    colors = "".join(f"--{name}:{value};" for name, value in PALETTES[dark].items())
    # A plan file can carry any text: "<" never reaches the script block.
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return "".join((
        '<!doctype html><html lang="es"><head><meta charset="utf-8">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'; script-src 'unsafe-inline'\">",
        '<meta name="viewport" content="width=device-width"><title>Grafo de tu ruta</title><style>:root{',
        f"color-scheme:{'dark' if dark else 'light'};{colors}}}{_STYLE}</style></head><body>",
        _legend({kind for _, _, kind in edges}, bool(reasons)),
        f'<p class="hint" aria-hidden="true">{_HINT}</p><p id="info" role="status">{_HINT} {_KEYBOARD_HINT}</p>',
        f'<div id="box"><div id="board"><svg id="lines" aria-hidden="true"></svg>{sections}</div></div>',
        f'<script type="application/json" id="data">{payload}</script><script>{_SCRIPT}</script></body></html>',
    ))
