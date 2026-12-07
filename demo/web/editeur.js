// ===================== Onglet « Éditeur » : dessin du TCO et déclaration des cantons / aiguilles =====================
// Le modele edite (ED.m) contient le dessin (tco.json) et, attachees a chaque element, ses proprietes de reseau.json
// (detecteur et vitesse des cantons, adresse des aiguilles). « Enregistrer » envoie le tout au serveur, qui controle,
// sauvegarde l'ancienne version (dossier sauvegardes/) et recharge le plan sans redemarrer.
(function(){
const {DIRS,OPP,QD,mk,rot,mir,dirTo,step,qCells,qEnds,tjdRoutes,pt,seg,half,sous}=TD;
const KINDS=['tracks','cantons','turnouts','tjd','renvois','butoirs','textes'];
const ED={m:null,pg:null,tool:'sel',sel:null,undo:[],redo:[],last:null,dirty:false,z:+localStorage.getItem('edz')||1,cell:new Map(),drag:null,msg:''};
window.ED=ED;
const clone=o=>JSON.parse(JSON.stringify(o));
const esc=t=>String(t==null?'':t).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

// ---------- interface (creee ici pour laisser index.html presque intact) ----------
const css=document.createElement('style');css.textContent=`
#ed .edbar{display:flex;gap:4px;flex-wrap:wrap;align-items:center;margin-bottom:6px}
#ed .edbar button{padding:6px 9px;min-height:34px;font-size:13px}
#ed .edlay{display:flex;gap:8px;align-items:flex-start}
#edw{flex:1;overflow:auto;max-height:calc(100vh - 215px);border:1px solid var(--bd);border-radius:8px;background:#fff;touch-action:none}
#edsvg{display:block;user-select:none}
#edp{width:310px;flex:none;max-height:calc(100vh - 215px);overflow:auto}
#edp label{display:flex;gap:6px;align-items:center;margin:5px 0;font-size:13px}#edp label>span{width:108px;flex:none;color:var(--mut)}
#edp input,#edp select{padding:5px;border:1px solid var(--bd);border-radius:6px;background:var(--card);min-width:0;flex:1}
#edp input[type=checkbox]{flex:none}#edp h4{margin:4px 0 8px}#edp .err{color:var(--ko);font-size:13px}
#edp .chk div{font-size:12px;padding:2px 0;cursor:pointer}#edp .chk div:hover{text-decoration:underline}
#edpages button.on{background:var(--ac);color:#fff}#edst{font-size:13px;color:var(--mut)}#edst.dirty{color:var(--wn);font-weight:600}
`;document.head.appendChild(css);
const nb=document.createElement('button');nb.dataset.t='ed';nb.textContent='Éditeur';
document.querySelector('nav').insertBefore(nb,document.querySelector('nav button[data-t="log"]'));
const sec=document.createElement('section');sec.id='ed';
const TOOLS=[['sel','Sélection','Échap'],['voie','Voie','1'],['pont','Pont','2'],['canton','Canton','3'],['zone','Zone','4'],['aig','Aiguille','5'],['tjd','TJD','6'],['butoir','Heurtoir','7'],['renvoi','Renvoi','8'],['texte','Texte','9'],['gomme','Gomme','0']];
sec.innerHTML=`<div class="edbar" id="edpages"></div>
<div class="edbar">${TOOLS.map(t=>`<button data-tool="${t[0]}" title="Raccourci : ${t[2]}">${t[1]}</button>`).join('')}
 <span style="width:8px"></span><button id="edrl45" title="Tourner de 45° vers la gauche (Maj+L)">↺ 45°</button><button id="edrot45" title="Tourner de 45° vers la droite (Maj+R)">↻ 45°</button><button id="edrot" title="Tourner de 90° (R)">↻ 90°</button><button id="edmir" title="Retourner l’aiguille ou la TJD (M)">⇋ Retourner</button><button id="eddel" title="Supprimer (Suppr)">✕</button>
 <span style="width:8px"></span><button id="edun" title="Ctrl+Z">↶</button><button id="edre" title="Ctrl+Y">↷</button><button id="edzm">−</button><button id="edzp">+</button>
 <span class="sp"></span><span id="edst"></span><button id="edrl" title="Abandonner les modifications et relire le TCO enregistré">Recharger</button><button id="edsv" class="on">Enregistrer</button></div>
<div class="edlay"><div id="edw"><svg id="edsvg" xmlns="http://www.w3.org/2000/svg"></svg></div><div id="edp" class="card"></div></div>
<div class="mut" id="edh" style="margin-top:6px"></div>
<input type="file" id="edfile" accept="image/*" style="display:none">`;
document.querySelector('main').insertBefore(sec,document.querySelector('#log'));
nb.onclick=()=>{document.querySelectorAll('nav button,section').forEach(e=>e.classList.remove('on'));nb.classList.add('on');sec.classList.add('on');if(!ED.m)edLoad()};
addEventListener('beforeunload',e=>{if(ED.dirty){e.preventDefault();e.returnValue=''}});

const HELP={sel:'Cliquez un élément pour le sélectionner et voir ses propriétés ; faites-le glisser pour le déplacer. Clic dans le vide : propriétés de la page.',
 voie:'Glissez du point de départ au point d’arrivée : la voie part en diagonale puis continue droit (Maj enfoncée : droit puis diagonale ; Alt : tracé libre case par case). Commencez sur l’extrémité d’un élément pour vous y raccorder. Croiser une voie crée un croisement à niveau.',
 pont:'Tracez la voie qui passe DESSOUS : là où elle croise une voie ou un canton, elle passe sous le pont sans s’y raccorder (Maj / Alt comme pour la voie). Cliquer un croisement à niveau le transforme en pont ; cliquer un pont inverse dessus et dessous.',
 canton:'Glissez horizontalement, verticalement ou en diagonale (45°) pour tracer un canton (longueur en cases). Les voies recouvertes sont remplacées ; une voie passant dessous (pont) est conservée.',
 zone:'Cliquez (ou glissez) sur une voie entre aiguilles : petite zone de détection sans canton.',
 aig:'Cliquez sur une case de voie : l’aiguille prend la direction de la voie. R = tourner, M = retourner (branche déviée de l’autre côté).',
 tjd:'Cliquez sur une case de voie droite : TJD (croisement de cette voie avec une diagonale). M = diagonale dans l’autre sens.',
 butoir:'Cliquez au bout d’une voie en impasse : heurtoir (l’extrémité n’est alors plus signalée comme non raccordée).',
 renvoi:'Renvoi vers une autre page : deux renvois portant la même étiquette sont reliés (la voie continue sur l’autre page).',
 texte:'Cliquez pour poser un texte (nom de gare, niveau…).',gomme:'Cliquez ou glissez sur les éléments à effacer.'};

// ---------- chargement depuis le serveur (TCO + CFG) ----------
function nextNum(prefix,names){let n=0;names.forEach(x=>{const m=new RegExp('^'+prefix+'\\s*(\\d+)$').exec(x||'');if(m)n=Math.max(n,+m[1])});return n+1}
function allIds(m){const L=[];KINDS.forEach(k=>(m[k]||[]).forEach(o=>L.push(o.id)));return L}
function newId(prefix){return prefix+nextNum(prefix,allIds(ED.m))}
function edLoad(){
 const T=clone(TCO||{}),m={version:2,grid:T.grid||{x0:0,y0:0,s:20},pages:T.pages,links:T.links||{},links_manuels:T.links_manuels||{}};
 m.links_manuels.ajouts=m.links_manuels.ajouts||[];m.links_manuels.suppr=m.links_manuels.suppr||[];
 KINDS.forEach(k=>m[k]=T[k]||[]);
 if(!m.pages||!m.pages.length){                       // ancien format (une seule image) ou TCO vide
  const empty=!m.cantons.length&&!m.turnouts.length;if(empty)m.grid={x0:0,y0:0,s:20};const s=m.grid.s,im=T.image||{w:2000,h:1000};
  m.pages=[{id:'P1',name:'Page 1',cols:empty?100:Math.ceil((im.w-m.grid.x0)/s),rows:empty?50:Math.ceil((im.h-m.grid.y0)/s),bg:null}]}
 KINDS.forEach(k=>m[k].forEach(o=>{if(!o.p)o.p=m.pages[0].id}));
 const B=Object.fromEntries((CFG.blocks||[]).map(b=>[b.name,b])),Tn=Object.fromEntries((CFG.turnouts||[]).map(t=>[t.id,t]));
 m.cantons.forEach(q=>{if(!q.name)q.name=(q.zone?'Zone ':'Canton ')+q.id;const b=B[q.name]||{};q._o=B[q.name]?q.name:null;q.vmax=b.vmax||'';q.det=b.det||{kind:'none'};if(b.zone)q.zone=true;delete q.check});
 m.turnouts.forEach(t=>{const c=Tn[t.id]||{};t.name=c.name||t.id;t.addr=c.addr||0;t.invert=!!c.invert;t.normal=c.normal||'droit';t.row=t.row??t.r;t.col=t.col??t.c});
 m.tjd.forEach(j=>{const a=Tn[j.t1]||{},b=Tn[j.t2]||{};j.name=j.name||j.id;j.a1=a.addr||0;j.a2=j.t2?(b.addr||0):'';j.inv1=!!a.invert;j.inv2=!!b.invert;j.deux=!!j.t2});
 const drawnB=new Set(m.cantons.map(q=>q.name)),drawnT=new Set([...m.turnouts.map(t=>t.id),...m.tjd.flatMap(j=>[j.t1,j.t2])]);
 m.orphB=(CFG.blocks||[]).filter(b=>!drawnB.has(b.name));m.orphT=(CFG.turnouts||[]).filter(t=>!drawnT.has(t.id));
 ED.m=m;ED.pg=m.pages.some(p=>p.id==ED.pg)?ED.pg:m.pages[0].id;ED.sel=null;ED.undo=[];ED.redo=[];ED.last=JSON.stringify(m);ED.dirty=false;
 reindex();edPages();setTool(ED.tool);draw();props();genLinks()}
window.edLoad=edLoad;

// ---------- index des cases et des ports ----------
const key=(p,r,c)=>p+'|'+r+'|'+c;
function cellsOf(k,o){if(k=='cantons')return qCells(o);if(k=='turnouts')return [[o.row,o.col]];return [[o.r!=null?o.r:o.row,o.c!=null?o.c:o.col]]}
function rc(k,o){return k=='turnouts'||k=='tjd'?[o.row,o.col]:[o.r,o.c]}
function portsOf(k,o){const[r,c]=rc(k,o);
 if(k=='cantons')return qEnds(o);if(k=='turnouts')return [o.stem,o.straight,o.diverge].map(d=>[r,c,d]);
 if(k=='tjd')return o.ports.map(d=>[r,c,d]);if(k=='tracks')return o.d.map(d=>[r,c,d]);
 if(k=='renvois'||k=='butoirs')return [[r,c,o.dir]];return []}
function reindex(){ED.cell=new Map();ED.under=new Map();ED.ports=new Set();const m=ED.m;
 KINDS.forEach(k=>m[k].forEach(o=>{cellsOf(k,o).forEach(([r,c])=>(k=='tracks'&&o.sous?ED.under:ED.cell).set(key(o.p,r,c),{k,o}));portsOf(k,o).forEach(([r,c,d])=>ED.ports.add(key(o.p,r,c)+'|'+d))}))}
const at=(r,c,p)=>ED.cell.get(key(p||ED.pg,r,c));
const under=(r,c,p)=>ED.under.get(key(p||ED.pg,r,c));
// directions occupees par un element du dessus dans sa case (une voie du dessous ne doit pas les reprendre)
function topDirs(k,o){if(k=='tracks')return o.d;if(k=='cantons')return QD[o.o];if(k=='textes')return [];return DIRS}
// controle de place : null si l'element o peut etre pose tel quel dans le modele M (o lui-meme ignore) ; sinon le motif du refus
function conflict(k,o,M,replaceTracks){M=M||ED.m;const top=new Map(),und=new Map();
 KINDS.forEach(kk=>M[kk].forEach(x=>{if(x.id===o.id||x.p!==o.p)return;if(replaceTracks&&kk=='tracks'&&!x.sous)return;
  cellsOf(kk,x).forEach(([r,c])=>(kk=='tracks'&&x.sous?und:top).set(r+'|'+c,{k:kk,o:x}))}));
 const cells=cellsOf(k,o);if(!inPage(cells))return 'Hors de la page.';
 for(const[r,c]of cells){const K=r+'|'+c,t=top.get(K),u=und.get(K);
  if(k=='tracks'&&o.sous){if(u)return 'Une voie passe déjà dessous.';if(t&&topDirs(t.k,t.o).some(d=>o.d.includes(d)))return 'La voie du dessous croise mal l’élément du dessus.'}
  else{if(t)return 'Emplacement occupé.';if(u&&topDirs(k,o).some(d=>u.o.d.includes(d)))return 'Une voie passe dessous dans cette direction.'}}
 return null}
const hasPort=(p,r,c,d)=>ED.ports.has(key(p,r,c)+'|'+d);
function facing(r,c,excl){return DIRS.filter(d=>d!==excl&&(([r2,c2])=>hasPort(ED.pg,r2,c2,OPP[d]))(step(r,c,d)))}
function dangling(){const L=[];KINDS.forEach(k=>{if(k=='textes')return;ED.m[k].forEach(o=>portsOf(k,o).forEach(([r,c,d])=>{const[r2,c2]=step(r,c,d);if(!hasPort(o.p,r2,c2,OPP[d]))L.push({k,o,r,c,d})}))});return L}
const page=()=>ED.m.pages.find(p=>p.id==ED.pg);

// ---------- historique ----------
function commit(msg){const s=JSON.stringify(ED.m);if(s===ED.last)return;genLinksSoon();ED.undo.push(ED.last);if(ED.undo.length>200)ED.undo.shift();ED.redo=[];ED.last=s;ED.dirty=true;if(msg)ED.msg=msg;reindex();draw();props()}
function revert(msg){genLinksSoon();ED.m=JSON.parse(ED.last);ED.sel=selFix(ED.sel);reindex();draw();props();if(msg)hint(msg,true)}
function selFix(s){return s&&ED.m[s.k].find(o=>o.id==s.id)?s:null}
function undo(){if(!ED.undo.length)return;genLinksSoon();ED.redo.push(ED.last);ED.last=ED.undo.pop();ED.m=JSON.parse(ED.last);ED.dirty=true;ED.sel=selFix(ED.sel);if(!ED.m.pages.some(p=>p.id==ED.pg))ED.pg=ED.m.pages[0].id;reindex();edPages();draw();props()}
function redo(){if(!ED.redo.length)return;genLinksSoon();ED.undo.push(ED.last);ED.last=ED.redo.pop();ED.m=JSON.parse(ED.last);ED.dirty=true;ED.sel=selFix(ED.sel);if(!ED.m.pages.some(p=>p.id==ED.pg))ED.pg=ED.m.pages[0].id;reindex();edPages();draw();props()}
function hint(t,err){const h=$('#edh');h.textContent=t;h.style.color=err?'var(--ko)':''}
const selObj=()=>ED.sel&&ED.m[ED.sel.k].find(o=>o.id==ED.sel.id);

// ---------- dessin ----------
const TRK='#404040';
function draw(){const m=ED.m,pg=page(),s=m.grid.s,W=pg.cols*s,H=pg.rows*s,svg=$('#edsvg');
 svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.setAttribute('width',W*ED.z);svg.setAttribute('height',H*ED.z);svg.innerHTML='';
 const defs=mk('defs',{},svg),pat=mk('pattern',{id:'edgr',width:s,height:s,patternUnits:'userSpaceOnUse'},defs);
 mk('path',{d:`M${s} 0L0 0 0 ${s}`,fill:'none',stroke:'#d5dae3','stroke-width':.6},pat);
 mk('rect',{width:W,height:H,fill:'#fff'},svg);
 if(pg.bg&&pg.bg.file)mk('image',{href:'/fonds/'+pg.bg.file,x:pg.bg.x||0,y:pg.bg.y||0,width:pg.bg.w,height:pg.bg.h,opacity:pg.bg.op==null?.5:pg.bg.op,preserveAspectRatio:'none'},svg);
 mk('rect',{width:W,height:H,fill:'url(#edgr)'},svg);
 const G=mk('g',{},svg),on=o=>o.p==ED.pg,X=c=>c*s,Y=r=>r*s;
 const line=(d,w,col,p)=>mk('path',{d,stroke:col||TRK,'stroke-width':w||5,fill:'none','stroke-linecap':'round'},p||G);
 m.tracks.filter(t=>on(t)&&t.sous).forEach(t=>{const x=X(t.c),y=Y(t.r),b=sous(x,y,s,t.d[0],t.d[1]);
  if(b){line(b.rail,5,'#6b6b6b');line(b.culees,2,'#222')}else mk('path',{d:seg(x,y,s,t.d[0],t.d[1]),stroke:'#6b6b6b','stroke-width':4,fill:'none','stroke-dasharray':'3 3'},G)});
 m.tracks.filter(t=>on(t)&&!t.sous).forEach(t=>{const g=mk('g',{},G);if(t.d.length==4){line(seg(X(t.c),Y(t.r),s,t.d[0],t.d[1]),5,0,g);line(seg(X(t.c),Y(t.r),s,t.d[2],t.d[3]),5,0,g)}else line(seg(X(t.c),Y(t.r),s,t.d[0],t.d[1]),5,0,g)});
 m.cantons.filter(on).forEach(q=>{if(q.o=='dd'||q.o=='dm')return drawDiag(G,q,s,line);const x=X(q.c),y=Y(q.r),w=q.o=='h'?s*q.len:s,h=q.o=='h'?s:s*q.len,cx=x+w/2,cy=y+h/2;
  if(q.zone){line(q.o=='h'?`M${x} ${cy}L${x+w} ${cy}`:`M${cx} ${y}L${cx} ${y+h}`);mk('circle',{cx:x+s/2,cy:y+s/2,r:s*.3,fill:'#c9c9c9',stroke:'#4a0000','stroke-width':1.5},G);
   const t=mk('text',{x:x+s/2,y:y-2,'text-anchor':'middle','font-size':s*.42,fill:'#7a2a2a'},G);t.textContent=q.name}
  else{line(q.o=='h'?`M${x} ${cy}L${x+4} ${cy}M${x+w-4} ${cy}L${x+w} ${cy}`:`M${cx} ${y}L${cx} ${y+4}M${cx} ${y+h-4}L${cx} ${y+h}`);
   mk('rect',{x:x+1,y:y+2,width:w-2,height:h-4,rx:3,fill:'#dce6fa',stroke:'#2557c9','stroke-width':1.2},G);
   const t=mk('text',{x:cx,y:cy+s*.17,'text-anchor':'middle','font-size':s*.46,'font-weight':600,fill:'#122d6b',stroke:'#fff','stroke-width':2.5,'paint-order':'stroke',transform:q.o=='v'?`rotate(-90 ${cx} ${cy})`:null},G);t.textContent=q.name}});
 m.turnouts.filter(on).forEach(t=>{const x=X(t.col),y=Y(t.row);['stem','straight','diverge'].forEach(k=>line(half(x,y,s,t[k])));
  line(half(x,y,s,t.straight),2.5,'#72a0da');mk('circle',{cx:x+s/2,cy:y+s/2,r:2,fill:'#72a0da'},G);
  const n=mk('text',{x:x+s/2,y:y-1,'text-anchor':'middle','font-size':s*.38,fill:'#222',stroke:'#fff','stroke-width':2,'paint-order':'stroke'},G);n.textContent=t.addr?t.addr:t.id});
 m.tjd.filter(on).forEach(j=>{const x=X(j.col),y=Y(j.row),P=j.ports;[[0,1],[2,3],[0,3],[2,1]].forEach(([a,b])=>line(seg(x,y,s,P[a],P[b]),4));
  mk('circle',{cx:x+s/2,cy:y+s/2,r:s*.16,fill:'#fff',stroke:TRK,'stroke-width':1.5},G);
  const n=mk('text',{x:x+s/2,y:y-1,'text-anchor':'middle','font-size':s*.38,fill:'#222',stroke:'#fff','stroke-width':2,'paint-order':'stroke'},G);n.textContent=j.a1?(j.a1+(j.deux&&j.a2?'/'+j.a2:'')):j.id});
 m.butoirs.filter(on).forEach(b=>{const x=X(b.c),y=Y(b.r);line(half(x,y,s,b.dir));const[cx,cy]=[x+s/2,y+s/2],v=TD.V[b.dir],n=[-v[1],v[0]],L=Math.hypot(n[0],n[1]);
  mk('line',{x1:cx+n[0]/L*s*.35,y1:cy+n[1]/L*s*.35,x2:cx-n[0]/L*s*.35,y2:cy-n[1]/L*s*.35,stroke:'#a33','stroke-width':4,'stroke-linecap':'round'},G)});
 m.renvois.filter(on).forEach(r=>{const x=X(r.c),y=Y(r.r);line(half(x,y,s,r.dir));mk('circle',{cx:x+s/2,cy:y+s/2,r:s*.42,fill:'#fff6d8',stroke:'#c58a00','stroke-width':1.5},G);
  const t=mk('text',{x:x+s/2,y:y+s/2+s*.15,'text-anchor':'middle','font-size':s*.4,'font-weight':700,fill:'#7a5200'},G);t.textContent=r.label||'?'});
 m.textes.filter(on).forEach(t=>{const e=mk('text',{x:X(t.c),y:Y(t.r)+s*.75,'font-size':s*(t.size||1)*.7,'font-weight':600,fill:'#333'},G);e.textContent=t.text});
 // extremites non raccordees
 dangling().filter(d=>d.o.p==ED.pg).forEach(d=>{const p=pt(X(d.c),Y(d.r),s,d.d);mk('circle',{cx:p[0],cy:p[1],r:s*.17,fill:'#e02424',stroke:'#fff','stroke-width':1},G)});
 // selection
 const o=selObj();if(o&&o.p==ED.pg){cellsOf(ED.sel.k,o).forEach(([r,c])=>mk('rect',{x:X(c),y:Y(r),width:s,height:s,fill:'#ff9800','fill-opacity':.15,stroke:'#ff9800','stroke-width':2},G))}
 ED.lkG=mk('g',{'pointer-events':'none'},svg);drawLinks();
 ED.prevG=mk('g',{'pointer-events':'none'},svg);upStatus()}
function drawDiag(G,q,s,line){const E=qEnds(q),a=pt(E[0][1]*s,E[0][0]*s,s,E[0][2]),b=pt(E[1][1]*s,E[1][0]*s,s,E[1][2]),cx=(a[0]+b[0])/2,cy=(a[1]+b[1])/2,L=Math.hypot(b[0]-a[0],b[1]-a[1]),ang=q.o=='dd'?45:-45;
 line(`M${a[0]} ${a[1]}L${b[0]} ${b[1]}`);
 if(q.zone){const c0=qCells(q)[0];mk('circle',{cx:c0[1]*s+s/2,cy:c0[0]*s+s/2,r:s*.3,fill:'#c9c9c9',stroke:'#4a0000','stroke-width':1.5},G);
  const t=mk('text',{x:c0[1]*s+s/2,y:c0[0]*s-2,'text-anchor':'middle','font-size':s*.42,fill:'#7a2a2a'},G);t.textContent=q.name;return}
 const g=mk('g',{transform:`rotate(${ang} ${cx} ${cy})`},G);mk('rect',{x:cx-L/2+5,y:cy-s*.4,width:L-10,height:s*.8,rx:3,fill:'#dce6fa',stroke:'#2557c9','stroke-width':1.2},g);
 const t=mk('text',{x:cx,y:cy+s*.17,'text-anchor':'middle','font-size':s*.46,'font-weight':600,fill:'#122d6b'},g);t.textContent=q.name}
function upStatus(){const e=$('#edst');e.textContent=ED.dirty?'● Modifications non enregistrées':'Enregistré';e.classList.toggle('dirty',ED.dirty)}

// ---------- pages ----------
function edPages(){const b=$('#edpages');b.innerHTML='';
 ED.m.pages.forEach(p=>{const x=document.createElement('button');x.textContent=p.name;x.classList.toggle('on',p.id==ED.pg);x.onclick=()=>{ED.pg=p.id;ED.sel=null;edPages();draw();props()};b.appendChild(x)});
 const a=document.createElement('button');a.textContent='+ Page';a.title='Ajouter une page (autre niveau du réseau)';
 a.onclick=()=>{const n=nextNum('P',ED.m.pages.map(p=>p.id)),pg=page();ED.m.pages.push({id:'P'+n,name:'Page '+(ED.m.pages.length+1),cols:pg.cols,rows:pg.rows,bg:null});ED.pg='P'+n;ED.sel=null;edPages();commit()};b.appendChild(a);
 const sp=document.createElement('span');sp.className='mut';sp.style.marginLeft='8px';sp.textContent='Pages du TCO (un niveau par page si besoin ; les renvois relient les pages).';b.appendChild(sp)}

// ---------- outils ----------
function setTool(t){ED.tool=t;document.querySelectorAll('#ed [data-tool]').forEach(b=>b.classList.toggle('on',b.dataset.tool==t));hint(HELP[t]||'')}
document.querySelectorAll('#ed [data-tool]').forEach(b=>b.onclick=()=>setTool(b.dataset.tool));
function toCell(ev){const svg=$('#edsvg'),p=svg.createSVGPoint();p.x=ev.clientX;p.y=ev.clientY;const q=p.matrixTransform(svg.getScreenCTM().inverse()),s=ED.m.grid.s,pg=page();
 return [Math.max(0,Math.min(pg.rows-1,Math.floor(q.y/s))),Math.max(0,Math.min(pg.cols-1,Math.floor(q.x/s)))]}
function inPage(cells){const pg=page();return cells.every(([r,c])=>r>=0&&c>=0&&r<pg.rows&&c<pg.cols)}
function removeTracks(cells){const S=new Set(cells.map(([r,c])=>r+'|'+c));ED.m.tracks=ED.m.tracks.filter(t=>t.sous||t.p!=ED.pg||!S.has(t.r+'|'+t.c))}
// extremites libres d'une case (ports sans vis-a-vis) et celle qui va le mieux dans le sens du trace
function freePortsAt(r,c){const L=[];[at(r,c),under(r,c)].forEach(h=>{if(!h)return;portsOf(h.k,h.o).forEach(([rr,cc,d])=>{if(rr!=r||cc!=c)return;const[r2,c2]=step(r,c,d);if(!hasPort(ED.pg,r2,c2,OPP[d]))L.push(d)})});return L}
function bestDir(L,dr,dc){let b=null,bs=0;L.forEach(d=>{const v=TD.V[d],sc=(v[0]*dc+v[1]*dr)/Math.hypot(v[0],v[1]);if(sc>bs){bs=sc;b=d}});return b}
// trace a la regle, qui sort d'une extremite libre dans sa direction et y arrive de meme
function smartRoute(r0,c0,r1,c1,sf){if(r0==r1&&c0==c1)return [[r0,c0]];let a=[r0,c0],z=[r1,c1],pre=[],post=[];
 const d0=bestDir(freePortsAt(r0,c0),r1-r0,c1-c0);if(d0){pre=[[r0,c0]];a=step(r0,c0,d0)}
 const d1=bestDir(freePortsAt(r1,c1),r0-r1,c0-c1);if(d1){const zz=step(r1,c1,d1);if(zz[0]!=r0||zz[1]!=c0){post=[[r1,c1]];z=zz}}
 const P=pre.concat(route(a[0],a[1],z[0],z[1],sf),post);return P.filter((x,i)=>!i||x[0]!=P[i-1][0]||x[1]!=P[i-1][1])}
// trajet le plus direct entre deux cases, a 45° : diagonale puis droit (ou droit puis diagonale)
function route(r0,c0,r1,c1,straightFirst){const P=[[r0,c0]],dr=r1-r0,dc=c1-c0,n=Math.min(Math.abs(dr),Math.abs(dc)),m=Math.max(Math.abs(dr),Math.abs(dc))-n;
 const vd=[Math.sign(dr),Math.sign(dc)],vs=Math.abs(dr)>Math.abs(dc)?[Math.sign(dr),0]:[0,Math.sign(dc)];let r=r0,c=c0;
 (straightFirst?[[vs,m],[vd,n]]:[[vd,n],[vs,m]]).forEach(([v,k])=>{for(let i=0;i<k;i++){r+=v[0];c+=v[1];P.push([r,c])}});return P}
function remove(k,o){ED.m[k]=ED.m[k].filter(x=>x!==o);if(ED.sel&&ED.sel.id==o.id)ED.sel=null}
function defName(zone){const pre=zone?'Zone':'Canton';return pre+' '+nextNum(pre,[...ED.m.cantons.map(q=>q.name),...ED.m.orphB.map(b=>b.name)])}
function trackLine(r,c){const h=at(r,c);if(h&&h.k=='tracks'&&h.o.d.length==2)return h.o.d;return null}
function preview(fn){const g=ED.prevG;g.innerHTML='';fn(g,ED.m.grid.s)}

$('#edw').addEventListener('pointerdown',ev=>{if(!ED.m||ev.button!==0||!ev.target.closest('#edsvg'))return;ev.preventDefault();
 const[r,c]=toCell(ev),h=at(r,c),t=ED.tool;ED.drag={r0:r,c0:c,r,c,moved:false,path:[[r,c]]};
 if(t=='sel'){const u=under(r,c);let pk=h;if(u&&(!h||(ED.sel&&ED.sel.id==h.o.id)))pk=u;   // 2e clic sur la meme case : la voie du dessous
  if(pk){ED.sel={k:pk.k,id:pk.o.id};ED.drag.obj=pk;draw();props()}else{ED.sel=null;draw();props()}}
 else if(t=='gomme'){erase(r,c)}
 else if(['aig','tjd','butoir','renvoi','texte'].includes(t)){place(t,r,c);ED.drag=null}
 try{$('#edw').setPointerCapture(ev.pointerId)}catch(e){}});
$('#edw').addEventListener('pointermove',ev=>{const d=ED.drag;if(!d)return;const[r,c]=toCell(ev);if(r==d.r&&c==d.c)return;d.r=r;d.c=c;d.moved=true;const t=ED.tool;
 if(t=='sel'&&d.obj){moveSel(d,r-d.r0,c-d.c0)}
 else if(t=='gomme')erase(r,c);
 else if(t=='voie'||t=='pont'){if(!ev.altKey)d.path=smartRoute(d.r0,d.c0,r,c,ev.shiftKey);else{const P=d.path;let[lr,lc]=P[P.length-1];
  while(lr!=r||lc!=c){const nr=lr+Math.sign(r-lr),nc=lc+Math.sign(c-lc);
   if(P.length>=2&&P[P.length-2][0]==nr&&P[P.length-2][1]==nc)P.pop();else P.push([nr,nc]);[lr,lc]=[nr,nc]}}
  const P=d.path;preview((g,s)=>mk('polyline',{points:P.map(([r,c])=>(c*s+s/2)+','+(r*s+s/2)).join(' '),fill:'none',stroke:'#ff9800','stroke-width':4,'stroke-linejoin':'round','stroke-dasharray':t=='pont'?'6 4':null},g))}
 else if(t=='canton'||t=='zone'){const q=rectOf(d);preview((g,s)=>qCells(q).forEach(([r,c])=>mk('rect',{x:c*s,y:r*s,width:s,height:s,fill:'#ff9800','fill-opacity':.3,stroke:'#ff9800','stroke-width':1},g)))}});
$('#edw').addEventListener('pointerup',ev=>{const d=ED.drag;ED.drag=null;if(!d)return;const t=ED.tool;
 if(t=='sel'&&d.obj&&d.moved){if(d.bad)revert('Emplacement occupé : déplacement annulé.');else commit()}
 else if(t=='gomme')commit();
 else if(t=='voie'||t=='pont')buildTrack(d.path,t=='pont');
 else if(t=='canton'||t=='zone')makeCanton(rectOf(d),t=='zone')});
function rectOf(d){const dr=d.r-d.r0,dc=d.c-d.c0,ar=Math.abs(dr),ac=Math.abs(dc),h=ac>=ar;
 if(ar&&ac&&Math.min(ar,ac)/Math.max(ar,ac)>=.5){const n=Math.max(ar,ac),r1=d.r0+Math.sign(dr)*n,c1=d.c0+Math.sign(dc)*n;   // diagonale
  const L=c1<d.c0?[r1,c1]:[d.r0,d.c0];return {r:L[0],c:L[1],len:n+1,o:Math.sign(dr)==Math.sign(dc)?'dd':'dm'}}
 return h?{r:d.r0,c:Math.min(d.c,d.c0),len:Math.abs(d.c-d.c0)+1,o:'h'}:{r:Math.min(d.r,d.r0),c:d.c0,len:Math.abs(d.r-d.r0)+1,o:'v'}}

function moveSel(d,dr,dc){const k=d.obj.k,o=d.obj.o,M=JSON.parse(ED.last),orig=M[k].find(x=>x.id==o.id);if(!orig)return;
 if(k=='turnouts'||k=='tjd'){o.row=orig.row+dr;o.col=orig.col+dc}else{o.r=orig.r+dr;o.c=orig.c+dc}
 const why=conflict(k,o,M);d.bad=!!why;reindex();draw();hint(why||HELP.sel,!!why)}

function erase(r,c){const h=under(r,c)||at(r,c);if(!h)return;remove(h.k,h.o);reindex();draw();props()}

function buildTrack(P,pont){const m=ED.m,n=P.length;let made=0;ED.prevG.innerHTML='';
 if(n==1){const[r,c]=P[0],h=at(r,c),u=under(r,c);
  if(pont){                                   // clic : croisement a niveau -> pont -> inverser dessus/dessous
   if(h&&h.k=='tracks'&&h.o.d.length==4){m.tracks.push({id:newId('V'),p:ED.pg,r,c,d:h.o.d.slice(2),sous:true});h.o.d=h.o.d.slice(0,2);return commit()}
   if(h&&h.k=='tracks'&&u){const x=h.o.d;h.o.d=u.o.d;u.o.d=x;return commit()}
   return hint('Cliquez un croisement de voies pour en faire un pont, ou glissez pour tracer la voie du dessous.',true)}
  if(h)return;const f=facing(r,c);const d=f.length>=2?[f[0],f.find(x=>x==OPP[f[0]])||f[1]]:f.length==1?[f[0],OPP[f[0]]]:['W','E'];
  m.tracks.push({id:newId('V'),p:ED.pg,r,c,d});commit();return}
 let skipped=0;
 for(let i=0;i<n;i++){const[r,c]=P[i],h=at(r,c);
  let a=i>0?dirTo(r,c,P[i-1][0],P[i-1][1]):null,b=i<n-1?dirTo(r,c,P[i+1][0],P[i+1][1]):null;
  if(!a){const f=facing(r,c,b);a=f.find(x=>x==OPP[b])||f[0]||OPP[b]}
  if(!b){const f=facing(r,c,a);b=f.find(x=>x==OPP[a])||f[0]||OPP[a]}
  if(pont&&h&&i>0&&i<n-1&&(h.k=='tracks'||h.k=='cantons')&&!topDirs(h.k,h.o).some(x=>x==a||x==b)){   // passage dessous
   if(under(r,c)){skipped++;continue}
   m.tracks.push({id:newId('V'),p:ED.pg,r,c,d:[a,b],sous:true});reindex();made++;continue}
  if(h&&h.k!='tracks'){if(i>0&&i<n-1)skipped++;continue}
  const u=under(r,c);if(u&&u.o.d.some(x=>x==a||x==b)){skipped++;continue}
  if(h){const e=h.o.d;if(e.length==2&&(e.includes(a)&&e.includes(b)))continue;
   if(e.length==2&&!e.includes(a)&&!e.includes(b)){if(u){skipped++;continue}h.o.d=[e[0],e[1],a,b];made++;continue}
   h.o.d=[a,b];made++;continue}
  m.tracks.push({id:newId('V'),p:ED.pg,r,c,d:[a,b]});reindex();made++}
 if(made)commit();else draw();
 if(skipped)hint(pont?'Certaines cases n’ont pas pu recevoir la voie du dessous (aiguille, renvoi ou pont déjà présent).':'La voie traverse un canton ou une aiguille : ces cases sont sautées. Pour passer dessous, utilisez l’outil Pont.',true)}

function makeCanton(q,zone){ED.prevG.innerHTML='';const cells=qCells(q);
 const why=conflict('cantons',{...q,id:'?',p:ED.pg},null,true);if(why)return hint(why+' Le canton n’a pas été posé.',true);
 removeTracks(cells);const o={id:newId(zone?'Z':'C'),p:ED.pg,r:q.r,c:q.c,len:q.len,o:q.o,name:defName(zone),_o:null,vmax:'',det:{kind:'none'}};if(zone)o.zone=true;
 ED.m.cantons.push(o);ED.sel={k:'cantons',id:o.id};commit();setTimeout(()=>{const i=$('#edp [data-f=name]');if(i){i.focus();i.select()}},30)}

function place(t,r,c){const h=at(r,c),m=ED.m;
 if(h&&h.k!='tracks'){ED.sel={k:h.k,id:h.o.id};draw();props();return}
 if(under(r,c)&&t!='texte')return hint('Une voie passe dessous (pont) : posez cet élément ailleurs.',true);
 const L=h?h.o.d:null;let o;
 if(t=='aig'){let stem='W',straight='E',div='NE';
  if(L&&L.length==2){const[a,b]=L;if(OPP[a]==b){stem=a;straight=b;div=[rot(b,-1),rot(b,1)].find(x=>facing(r,c).includes(x))||rot(b,-1)}
   else{stem=a;straight=OPP[a];div=b}}
  else{const f=facing(r,c),p=f.find(x=>f.includes(OPP[x]));if(p){stem=p;straight=OPP[p];div=rot(straight,-1)}}
  o={id:newId('A'),p:ED.pg,row:r,col:c,stem,straight,diverge:div,name:'',addr:0,invert:false,normal:'droit'};o.name='Aiguille '+o.id.slice(1);m.turnouts.push(o)}
 else if(t=='tjd'){let a='W',b='E';if(L&&L.length==2&&OPP[L[0]]==L[1]){a=L[0];b=L[1]}
  o={id:newId('J'),p:ED.pg,row:r,col:c,ports:[a,b,rot(a,-1),rot(b,-1)],name:'',a1:0,a2:'',deux:false,inv1:false,inv2:false};o.name='TJD '+o.id.slice(1);m.tjd.push(o)}
 else if(t=='butoir'||t=='renvoi'){const f=L?L:facing(r,c);const dir=f[0]||'W';
  o={id:newId(t=='butoir'?'H':'R'),p:ED.pg,r,c,dir};if(t=='renvoi')o.label=String(nextNum('',m.renvois.map(x=>x.label)));m[t=='butoir'?'butoirs':'renvois'].push(o)}
 else if(t=='texte'){if(h)return hint('Posez le texte sur une case vide.',true);o={id:newId('T'),p:ED.pg,r,c,text:'Texte',size:1};m.textes.push(o)}
 if(h&&t!='texte')removeTracks([[r,c]]);
 ED.sel={k:{aig:'turnouts',tjd:'tjd',butoir:'butoirs',renvoi:'renvois',texte:'textes'}[t],id:o.id};commit();
 if(t=='texte'||t=='renvoi')setTimeout(()=>{const i=$('#edp [data-f=text],#edp [data-f=label]');if(i){i.focus();i.select()}},30)}

function rotateSel(k8){const o=selObj();if(!o)return;const k=ED.sel.k;
 if(k=='cantons'){const C=['h','dd','v','dm'],n={...o,o:C[(C.indexOf(o.o)+k8)%4]};const why=conflict(k,n,null,true);if(why)return hint('Pas la place pour tourner ce canton : '+why,true);removeTracks(qCells(n));o.o=n.o}
 else if(k=='turnouts'){o.stem=rot(o.stem,k8);o.straight=rot(o.straight,k8);o.diverge=rot(o.diverge,k8)}
 else if(k=='tjd')o.ports=o.ports.map(d=>rot(d,k8));
 else if(k=='tracks')o.d=o.d.map(d=>rot(d,k8));
 else if(k=='butoirs'||k=='renvois')o.dir=rot(o.dir,k8);else return;
 const why=conflict(k,o);if(why)return revert('Rotation impossible : '+why);commit()}
function mirrorSel(){const o=selObj();if(!o)return;const k=ED.sel.k;
 if(k=='turnouts')o.diverge=mir(o.diverge,o.straight);
 else if(k=='tjd'){const[a,b,c,d]=o.ports;o.ports=[a,b,mir(c,b),mir(d,b)]}
 else return hint('Retourner : aiguilles et TJD seulement.',true);
 const why=conflict(k,o);if(why)return revert('Impossible : '+why);commit()}
function deleteSel(){const o=selObj();if(!o)return;remove(ED.sel.k,o);commit()}
$('#edrot').onclick=()=>rotateSel(2);$('#edrot45').onclick=()=>rotateSel(1);$('#edrl45').onclick=()=>rotateSel(7);$('#edmir').onclick=mirrorSel;$('#eddel').onclick=deleteSel;$('#edun').onclick=undo;$('#edre').onclick=redo;
const zoom=z=>{ED.z=Math.max(.3,Math.min(4,z));localStorage.setItem('edz',ED.z);draw()};
$('#edzm').onclick=()=>zoom(ED.z/1.2);$('#edzp').onclick=()=>zoom(ED.z*1.2);
$('#edw').addEventListener('wheel',e=>{if(!e.ctrlKey)return;e.preventDefault();zoom(ED.z*(e.deltaY<0?1.1:1/1.1))},{passive:false});
addEventListener('keydown',e=>{if(!sec.classList.contains('on')||!ED.m)return;const tg=e.target.tagName;if(tg=='INPUT'||tg=='SELECT'||tg=='TEXTAREA')return;
 const k=e.key;if((e.ctrlKey||e.metaKey)&&k.toLowerCase()=='z'){e.preventDefault();return e.shiftKey?redo():undo()}
 if((e.ctrlKey||e.metaKey)&&k.toLowerCase()=='y'){e.preventDefault();return redo()}
 if((e.ctrlKey||e.metaKey)&&k.toLowerCase()=='s'){e.preventDefault();return save()}
 if(k=='Escape')return setTool('sel');if(k=='Delete'||k=='Backspace'){e.preventDefault();return deleteSel()}
 if(k=='r'||k=='R')return rotateSel(e.shiftKey?1:2);if(k=='L')return rotateSel(7);if(k=='m'||k=='M')return mirrorSel();
 if(/^[0-9]$/.test(k))setTool(TOOLS[k=='0'?10:+k][0])});

// ---------- panneau de proprietes ----------
const fld=(lab,html)=>`<label><span>${lab}</span>${html}</label>`;
const inp=(f,v,a)=>`<input data-f="${f}" value="${esc(v)}" ${a||''}>`;
const chk=(f,v)=>`<input type="checkbox" data-f="${f}" ${v?'checked':''}>`;
const sel=(f,v,opts)=>`<select data-f="${f}">${opts.map(([k,l])=>`<option value="${k}" ${k==v?'selected':''}>${l}</option>`).join('')}</select>`;
const DN={N:'haut',S:'bas',E:'droite',W:'gauche',NE:'haut-droite',NW:'haut-gauche',SE:'bas-droite',SW:'bas-gauche'};
function props(){const P=$('#edp'),o=selObj();let h='';
 if(!o){const pg=page(),bg=pg.bg;
  h=`<h4>Page « ${esc(pg.name)} »</h4>${fld('Nom',inp('pname',pg.name))}${fld('Colonnes',inp('cols',pg.cols,'type=number min=10 max=600'))}${fld('Lignes',inp('rows',pg.rows,'type=number min=5 max=400'))}
  ${fld('Taille case',inp('s',ED.m.grid.s,'type=number min=10 max=60 title="Commun à toutes les pages (pixels)"'))}
  <div style="margin:10px 0 4px"><b>Image de fond</b> <span class="mut">(calque pour dessiner)</span></div>
  ${bg?`${fld('Opacité',`<input type="range" data-f="bgop" min="0" max="1" step="0.05" value="${bg.op==null?.5:bg.op}">`)}${fld('Largeur (px)',inp('bgw',Math.round(bg.w),'type=number min=50'))}${fld('Décalage x',inp('bgx',bg.x||0,'type=number'))}${fld('Décalage y',inp('bgy',bg.y||0,'type=number'))}${fld('En pilotage',chk('bgshow',bg.show)+'<span class="mut">afficher aussi dans l’onglet TCO</span>')}
   <div class="row"><button id="edbgc">Changer l’image</button><button id="edbgx">Retirer</button></div>`:`<button id="edbgc">Importer une image…</button>`}
  <div class="row" style="margin-top:12px"><button id="edpgdel" ${ED.m.pages.length<2?'disabled':''}>Supprimer cette page</button></div>`}
 else{const k=ED.sel.k;
  if(k=='cantons'){const d=o.det||{kind:'none'};
   h=`<h4>${o.zone?'Zone de détection':'Canton'} <span class="mut">${o.id}</span></h4>${fld('Nom',inp('name',o.name))}<div class="err" id="ederr"></div>
   ${o.zone?'':fld('Vitesse max',inp('vmax',o.vmax||'','type=number min=0 placeholder="km/h, vide = aucune"'))}
   ${fld('Longueur',inp('len',o.len,'type=number min=1')+' cases')}${fld('Orientation',sel('o',o.o,[['h','horizontal'],['v','vertical'],['dd','diagonale ↘'],['dm','diagonale ↗']]))}${fld('Zone sans canton',chk('zone',o.zone))}
   <div style="margin:10px 0 4px"><b>Détecteur</b></div>${fld('Bus',sel('dk',d.kind,[['none','(pas encore câblé)'],['loconet','LocoNet'],['can','CAN'],['rbus','R-Bus']]))}
   ${d.kind=='loconet'?fld('N° capteur',inp('dsensor',d.sensor||'','type=number min=1'))+fld('ou module / entrée',`<input data-f="lnm" type="number" min="1" placeholder="module" style="width:60px">/<input data-f="lne" type="number" min="1" max="16" placeholder="entrée" style="width:60px">`)+'<div class="mut">n° = (module − 1) × 16 + entrée</div>':''}
   ${d.kind=='can'||d.kind=='rbus'?fld('Module',inp('dmodule',d.module||'','type=number min=0'))+fld('Entrée',inp('dport',d.port||'','type=number min=0')):''}
   ${o._o&&o._o!=o.name?`<div class="mut" style="margin-top:8px">Sera renommé de « ${esc(o._o)} » en « ${esc(o.name)} » dans tous les fichiers (marqueurs, gares, trajets…) à l’enregistrement.</div>`:''}`}
  else if(k=='turnouts'){h=`<h4>Aiguille <span class="mut">${o.id}</span></h4>${fld('Nom',inp('name',o.name))}${fld('Adresse',inp('addr',o.addr||'','type=number min=0 placeholder="0 = talonnable"'))}${o.addr?'':'<div class="mut" style="font-size:12px">Adresse 0 : aiguille <b>talonnable</b> (non motorisée). Franchie en talon quelle que soit sa position ; abordée en pointe, le train suit sa <b>position normale</b> (position de repos).</div>'}
   ${fld('Position normale',sel('normal',o.normal,[['droit','droite'],['devie','déviée']]))}${fld('Inversée',chk('invert',o.invert)+'<span class="mut">droit/dévié permutés à la commande</span>')}
   ${fld('Talon vers',sel('stem',o.stem,DIRS.map(d=>[d,DN[d]])))}${fld('Déviée',sel('side',o.diverge==rot(o.straight,-1)?'g':'d',[['g','à gauche'],['d','à droite']]))}
   <div class="mut">Voie directe vers ${DN[o.straight]}, déviée vers ${DN[o.diverge]} (vu depuis le talon).</div>`}
  else if(k=='tjd'){h=`<h4>TJD <span class="mut">${o.id}</span></h4>${fld('Nom',inp('name',o.name))}${fld('Moteurs',sel('deux',o.deux?1:0,[[0,'1 adresse (2 positions)'],[1,'2 adresses (4 itinéraires)']]))}
   ${fld(o.deux?'Adresse côté 1':'Adresse',inp('a1',o.a1||'','type=number min=0'))}${fld('Inversée',chk('inv1',o.inv1))}
   ${o.deux?fld('Adresse côté 2',inp('a2',o.a2||'','type=number min=0'))+fld('Inversée',chk('inv2',o.inv2)):''}
   <div class="mut">${o.deux?'Côté 1 = extrémités '+DN[o.ports[0]]+' et '+DN[o.ports[2]]+'. Droit/droit : voie '+DN[o.ports[0]]+'–'+DN[o.ports[1]]+' ; dévié/dévié : '+DN[o.ports[2]]+'–'+DN[o.ports[3]]+' ; les combinaisons mixtes donnent les courbes.':'Droit = les deux voies droites, dévié = les deux courbes.'}</div>`}
  else if(k=='renvois'){const tw=ED.m.renvois.filter(r=>r!==o&&r.label==o.label);
   h=`<h4>Renvoi <span class="mut">${o.id}</span></h4>${fld('Étiquette',inp('label',o.label))}<div class="mut">${tw.length==1?'Relié au renvoi de la page « '+esc((ED.m.pages.find(p=>p.id==tw[0].p)||{}).name)+' ».':tw.length?'<span class="err">Plus de deux renvois portent cette étiquette.</span>':'Posez un renvoi de même étiquette sur une autre page.'}</div>`}
  else if(k=='textes')h=`<h4>Texte</h4>${fld('Texte',inp('text',o.text))}${fld('Taille',inp('size',o.size||1,'type=number min=0.5 max=5 step=0.25'))}`;
  else if(k=='butoirs')h=`<h4>Heurtoir</h4><div class="mut">Fin de voie : l’extrémité n’est plus signalée comme non raccordée. R pour le tourner.</div>`;
  else if(k=='tracks')h=`<h4>${o.sous?'Voie passant dessous (pont)':o.d.length==4?'Croisement à niveau':'Voie'}</h4><div class="mut">${o.sous?'Elle passe sous l’élément de la case sans s’y raccorder. Outil Pont + clic sur la case : inverser dessus et dessous.':o.d.length==4?'Les deux voies se croisent au même niveau, sans aiguille. Outil Pont + clic : en faire un pont.':'Voie simple, sans détection.'} R pour la tourner, Suppr pour l’effacer.${under(o.r,o.c,o.p)&&!o.sous?' Un 2e clic sur la case (outil Sélection) choisit la voie du dessous.':''}</div>`}
 if(o&&ED.sel.k!='textes')h+=`<div class="row" style="margin-top:10px;gap:4px"><button data-rot="7">↺ 45°</button><button data-rot="1">↻ 45°</button><button data-rot="2">↻ 90°</button>${ED.sel.k=='turnouts'||ED.sel.k=='tjd'?'<button data-mir="1">⇋ Retourner</button>':''}</div>`;
 h+=checks()+'<div id="edlk" style="margin-top:12px;border-top:1px solid var(--bd);padding-top:8px"></div>';P.innerHTML=h;wireProps();showLinks()}
function checks(){const D=dangling(),m=ED.m,L=[];
 D.forEach(d=>L.push([`Extrémité non raccordée : ${elName(d.k,d.o)} (vers ${DN[d.d]})`,d]));
 m.cantons.filter(q=>!q.zone&&(!q.det||q.det.kind=='none')).forEach(q=>L.push([`${q.name} : pas de détecteur`,{k:'cantons',o:q}]));
 m.turnouts.filter(t=>!t.addr).forEach(t=>L.push([`${t.name} : adresse 0 = aiguille talonnable (non motorisée)`,{k:'turnouts',o:t}]));
 m.tjd.filter(j=>!j.a1||(j.deux&&!j.a2)).forEach(j=>L.push([`${j.name} : adresse manquante`,{k:'tjd',o:j}]));
 const ns={};m.cantons.forEach(q=>{(ns[q.name]=ns[q.name]||[]).push(q)});Object.entries(ns).filter(([n,a])=>a.length>1).forEach(([n,a])=>L.push([`Nom en double : ${n}`,{k:'cantons',o:a[1]}]));
 const ds={};m.cantons.forEach(q=>{const d=q.det||{};const kk=d.kind=='loconet'?'LocoNet '+d.sensor:d.kind=='can'||d.kind=='rbus'?d.kind.toUpperCase()+' '+d.module+'/'+d.port:null;if(kk){if(ds[kk])L.push([`Détecteur ${kk} : ${ds[kk]} et ${q.name}`,{k:'cantons',o:q}]);else ds[kk]=q.name}});
 const as={};[...m.turnouts.map(t=>[t.addr,t.name,'turnouts',t]),...m.tjd.flatMap(j=>[[j.a1,j.name,'tjd',j]].concat(j.deux?[[j.a2,j.name+' (côté 2)','tjd',j]]:[]))].forEach(([a,n,k,o])=>{if(!a)return;if(as[a])L.push([`Adresse ${a} : ${as[a]} et ${n}`,{k,o}]);else as[a]=n});
 ED.chk=L;const nb=m.orphB.length,nt=m.orphT.length;
 const orph=nb||nt?`<div style="margin:6px 0;padding:6px;border:1px dashed var(--wn);border-radius:6px;font-size:12px">${nb?nb+' canton(s)':''}${nb&&nt?' et ':''}${nt?nt+' aiguille(s)':''} de reseau.json ne figurent pas sur le dessin (ancienne configuration ?) : ${esc([...m.orphB.map(b=>b.name),...m.orphT.map(t=>t.name||t.id)].slice(0,12).join(', '))}${nb+nt>12?'…':''}
  <div style="margin-top:4px"><button id="edorph">Les retirer</button> <span class="mut">(effectif à l’enregistrement)</span></div></div>`:'';
 return `<div class="chk" style="margin-top:14px;border-top:1px solid var(--bd);padding-top:8px"><b>Contrôles</b> <span class="mut">(${L.length?L.length+' point(s)':'rien à signaler'})</span>${orph}${L.slice(0,60).map((x,i)=>`<div data-ci="${i}">• ${esc(x[0])}</div>`).join('')}${L.length>60?'<div class="mut">…</div>':''}
  <div class="mut" style="margin-top:6px">Points rouges sur le dessin = extrémités non raccordées. Les liaisons entre cantons sont recalculées à chaque modification (ci-dessous).</div></div>`}
function elName(k,o){return k=='cantons'?o.name:k=='turnouts'||k=='tjd'?o.name:k=='tracks'?(o.sous?'voie du dessous':'voie')+' ligne '+o.r+' col. '+o.c:k=='renvois'?'renvoi '+o.label:k=='butoirs'?'heurtoir':o.id}
function wireProps(){const P=$('#edp'),o=selObj();
 P.querySelectorAll('[data-rot]').forEach(b=>b.onclick=()=>rotateSel(+b.dataset.rot));P.querySelectorAll('[data-mir]').forEach(b=>b.onclick=mirrorSel);
 P.querySelectorAll('[data-ci]').forEach(e=>e.onclick=()=>{const x=ED.chk[+e.dataset.ci][1];ED.pg=x.o.p;ED.sel={k:x.k,id:x.o.id};edPages();draw();props();scrollTo(x.k,x.o)});
 P.querySelectorAll('input[data-f]').forEach(e=>e.addEventListener('keydown',ev=>{if(ev.key=='Enter'){e.blur()}}));
 P.querySelectorAll('[data-f]').forEach(e=>e.addEventListener('change',()=>applyProp(e.dataset.f,e.type=='checkbox'?e.checked:e.value,o)));
 const bc=$('#edbgc');if(bc)bc.onclick=()=>$('#edfile').click();
 const eo=$('#edorph');if(eo)eo.onclick=()=>{if(!confirm('Retirer de reseau.json les cantons et aiguilles qui ne sont pas sur le dessin ?'))return;ED.m.orphB=[];ED.m.orphT=[];commit()};
 const bx=$('#edbgx');if(bx)bx.onclick=()=>{page().bg=null;commit()};
 const pd=$('#edpgdel');if(pd)pd.onclick=()=>{const pg=page();if(KINDS.some(k=>ED.m[k].some(x=>x.p==pg.id)))return alert('Videz d’abord la page (gomme) avant de la supprimer.');
  if(!confirm('Supprimer la page « '+pg.name+' » ?'))return;ED.m.pages=ED.m.pages.filter(p=>p!==pg);ED.pg=ED.m.pages[0].id;edPages();commit()}}
function scrollTo(k,o){const[r,c]=cellsOf(k,o)[0],s=ED.m.grid.s*ED.z,w=$('#edw');w.scrollLeft=c*s-w.clientWidth/2;w.scrollTop=r*s-w.clientHeight/2}
function applyProp(f,v,o){const m=ED.m,num=x=>x===''?'':+x;
 if(!o){const pg=page();
  if(f=='pname'){pg.name=v.trim()||pg.name;edPages()}
  else if(f=='cols'||f=='rows'){const n=Math.round(+v);if(!(n>=(f=='cols'?10:5)))return props();
   const out=KINDS.some(k=>m[k].some(x=>x.p==pg.id&&cellsOf(k,x).some(([r,c])=>(f=='cols'?c:r)>=n)));if(out){alert('Des éléments dépassent : déplacez-les avant de réduire la page.');return props()}pg[f]=n}
  else if(f=='s'){const n=Math.round(+v);if(n>=10&&n<=60)m.grid.s=n}
  else if(f.startsWith('bg')&&pg.bg){const b=pg.bg;if(f=='bgop')b.op=+v;else if(f=='bgshow')b.show=v;else if(f=='bgx')b.x=+v||0;else if(f=='bgy')b.y=+v||0;else if(f=='bgw'&&+v>=50){b.h=b.h*(+v)/b.w;b.w=+v}}
  return commit()}
 const k=ED.sel.k;
 if(k=='cantons'){
  if(f=='name'){const n=v.trim();if(!n)return props();if(m.cantons.some(q=>q!==o&&q.name==n)||m.orphB.some(b=>b.name==n&&b.name!==o._o)){$('#ederr').textContent='Ce nom est déjà utilisé.';return}const M=m.links_manuels;['ajouts','suppr'].forEach(k=>M[k].forEach(x=>{if(x.de==o.name)x.de=n;if(x.vers==o.name)x.vers=n}));o.name=n}
  else if(f=='vmax')o.vmax=num(v);
  else if(f=='zone'){o.zone=!!v;if(!o.zone)delete o.zone}
  else if(f=='len'||f=='o'){const n={...o,[f]:f=='len'?Math.max(1,Math.round(+v)):v};const why=conflict('cantons',n,null,true);if(why){hint('Pas la place : '+why,true);return props()}removeTracks(qCells(n));o[f]=n[f]}
  else if(f=='dk')o.det=v=='none'?{kind:'none'}:v=='loconet'?{kind:'loconet',sensor:''}:{kind:v,module:'',port:''};
  else if(f=='dsensor')o.det.sensor=num(v);
  else if(f=='lnm'||f=='lne'){const a=+$('#edp [data-f=lnm]').value,b=+$('#edp [data-f=lne]').value;if(a>=1&&b>=1&&b<=16)o.det.sensor=(a-1)*16+b;else return}
  else if(f=='dmodule')o.det.module=num(v);else if(f=='dport')o.det.port=num(v)}
 else if(k=='turnouts'){
  if(f=='stem'||f=='side'){const g=o.diverge==rot(o.straight,-1),stem=f=='stem'?v:o.stem,left=f=='side'?v=='g':g;o.stem=stem;o.straight=OPP[stem];o.diverge=rot(o.straight,left?-1:1);
   const why=conflict(k,o);if(why)return revert('Impossible : '+why)}
  else if(f=='name')o.name=v.trim()||o.id;else if(f=='addr')o.addr=+v||0;else if(f=='normal')o.normal=v;else if(f=='invert')o.invert=v}
 else if(k=='tjd'){if(f=='name')o.name=v.trim()||o.id;else if(f=='deux')o.deux=v=='1';else if(f=='a1')o.a1=+v||0;else if(f=='a2')o.a2=+v||0;else if(f=='inv1')o.inv1=v;else if(f=='inv2')o.inv2=v}
 else if(k=='renvois')o.label=v.trim();else if(k=='textes'){if(f=='text')o.text=v;else o.size=+v||1}
 commit()}
$('#edfile').onchange=async e=>{const f=e.target.files[0];e.target.value='';if(!f)return;
 const data=await new Promise(ok=>{const r=new FileReader();r.onload=()=>ok(r.result);r.readAsDataURL(f)});
 const img=await new Promise((ok,ko)=>{const i=new Image();i.onload=()=>ok(i);i.onerror=ko;i.src=data}).catch(()=>null);if(!img)return alert('Image illisible.');
 hint('Envoi de l’image…');const r=await (await api('/api/editeur/fond',{page:ED.pg,data})).json();if(!r.ok)return alert(r.error||'Erreur');
 const pg=page(),W=pg.cols*ED.m.grid.s,w=Math.min(img.naturalWidth,W);pg.bg={file:r.ok.file,x:0,y:0,w,h:w*img.naturalHeight/img.naturalWidth,op:.5,show:false};commit();hint('Image importée. Réglez sa largeur et son décalage pour la caler sur la grille.')};

// ---------- liaisons entre cantons (calculees par le serveur a partir du dessin) ----------
let lkTimer=null,lkSeq=0;
function genLinksSoon(){clearTimeout(lkTimer);lkTimer=setTimeout(genLinks,350)}
async function genLinks(){const n=++lkSeq;let r;try{r=await (await api('/api/editeur/liens',payload())).json()}catch(e){return}
 if(n!==lkSeq||!r.ok)return;ED.L=r.ok;drawLinks();showLinks()}
window.edGenLinks=genLinks;
const CT=(c)=>c&&c.length?c.map(([t,p])=>tName(t)+' '+(p=='droit'?'droite':'déviée')).join(', '):'';
function tName(id){const t=ED.m.turnouts.find(x=>x.id==id);if(t)return t.name;const j=ED.m.tjd.find(x=>id==(x.deux?x.id+'a':x.id)||id==x.id+'b');return j?(j.deux?j.name+(id.endsWith('b')?' (2)':' (1)'):j.name):id}
const ENDC={1:'#16a34a',2:'#9333ea'};
// chemins du canton selectionne : vert = depuis l'extremite 1, violet = depuis l'extremite 2 ; survol d'une ligne = orange
function drawLinks(){const g=ED.lkG;if(!g)return;g.innerHTML='';const o=selObj();if(!ED.L||!o||ED.sel.k!='cantons')return;const s=ED.m.grid.s,E=(ED.L.links||{})[o.name];if(!E)return;
 ['1','2'].forEach(e=>(E[e]||[]).forEach((lk,i)=>{const hot=ED.hot==e+'|'+i;(lk._cells||[]).forEach(([p,r,c])=>{if(p!=ED.pg)return;
  mk('rect',{x:c*s+3,y:r*s+3,width:s-6,height:s-6,rx:4,fill:hot?'#ff9800':ENDC[e],'fill-opacity':hot?.75:.3},g)})}));
 qEnds(o).forEach(([r,c,d],i)=>{const p=pt(c*s,r*s,s,d),v=TD.V[d];const t=mk('text',{x:p[0]+v[0]*s*.45,y:p[1]+v[1]*s*.45+s*.18,'text-anchor':'middle','font-size':s*.55,'font-weight':800,fill:ENDC[i+1],stroke:'#fff','stroke-width':3,'paint-order':'stroke'},g);t.textContent=i+1})}
const isMan=(e,lk,o)=>!!lk.manuel;
function showLinks(){const P=$('#edlk');if(!P)return;const o=selObj(),L=ED.L;
 if(!L){P.innerHTML='<div class="mut">Calcul des liaisons…</div>';return}
 const iss=L.issues||[],err=iss.filter(i=>i.niv=='erreur'),info=iss.filter(i=>i.niv!='erreur');let h='';
 if(o&&ED.sel.k=='cantons'){const E=L.links[o.name]||{'1':[],'2':[]},ends=qEnds(o);
  h+=`<b>Liaisons de ${esc(o.name)}</b>`;
  ['1','2'].forEach((e,i)=>{h+=`<div style="margin:6px 0 2px;color:${ENDC[e]};font-weight:700">Extrémité ${e} (${DN[ends[i][2]]})</div>`;
   if(!E[e].length)h+='<div class="mut" style="font-size:12px">— aucune (heurtoir ou voie non raccordée)</div>';
   E[e].forEach((lk,j)=>h+=`<div class="lk" data-hot="${e}|${j}" style="font-size:12px;display:flex;gap:4px;align-items:center;padding:2px 0;cursor:default"><span style="flex:1">→ <b>${esc(lk.to)}</b> (extr. ${lk.end})${lk.cond.length?' · '+esc(CT(lk.cond)):''}${lk.xing?' · <span title="Croisement à niveau : un seul train à la fois">croisement</span>':''}${lk.manuel?' · <i>manuelle</i>':''}</span><button data-ldel="${e}|${j}" title="${lk.manuel?'Retirer cette liaison manuelle':'Supprimer cette liaison (correction manuelle)'}" style="padding:1px 6px;min-height:0">✕</button></div>`)});
  const names=ED.m.cantons.map(q=>q.name).filter(n=>n!=o.name).sort((a,b)=>a.localeCompare(b,'fr',{numeric:true})),tops=[...ED.m.turnouts.map(t=>t.id),...ED.m.tjd.flatMap(j=>j.deux?[j.id+'a',j.id+'b']:[j.id])];
  h+=`<details style="margin-top:6px"><summary style="font-size:12px;cursor:pointer">+ Ajouter une liaison manuelle</summary>
   <div style="font-size:12px">${fld('De l’extrémité',sel('la_e','2',[['1','1'],['2','2']]))}${fld('Vers',sel('la_to','',names.map(n=>[n,n])))}${fld('Entrée par',sel('la_te','1',[['1','extrémité 1'],['2','extrémité 2']]))}
   ${[1,2].map(k=>fld('Condition '+k,sel('la_t'+k,'',[['','(aucune)'],...tops.map(t=>[t,tName(t)])])+sel('la_p'+k,'droit',[['droit','droite'],['devie','déviée']]))).join('')}
   <button id="edladd">Ajouter</button></div></details>`}
 else{let n=0;Object.values(L.links||{}).forEach(E=>Object.values(E).forEach(a=>n+=a.length));
  h+=`<b>Liaisons</b> <span class="mut">${n/2|0} liaison(s) entre ${Object.keys(L.links||{}).length} cantons/zones</span>
   <div class="mut" style="font-size:12px">Sélectionnez un canton pour voir et corriger ses liaisons.</div>`}
 if(err.length||info.length)h+=`<div class="chk" style="margin-top:6px">${err.map((x,i)=>`<div data-li="e${i}" style="color:var(--ko)">• ${esc(x.msg)}</div>`).join('')}${info.map((x,i)=>`<div data-li="i${i}">• ${esc(x.msg)}</div>`).join('')}</div>`;
 else h+='<div class="mut" style="font-size:12px;margin-top:4px">Aucune incohérence de liaison.</div>';
 const M=ED.m.links_manuels,nm=(M.ajouts||[]).length+(M.suppr||[]).length;
 if(nm){h+=`<div style="margin-top:6px"><b>Corrections manuelles</b> (${nm})</div>`;
  (M.suppr||[]).forEach((x,i)=>h+=`<div style="font-size:12px">• supprimée : ${esc(x.de)} (${x.ext}) → ${esc(x.vers)} (${x.ext2})${x.cond&&x.cond.length?' · '+esc(CT(x.cond)):''} <a href="#" data-mrm="suppr|${i}">annuler</a></div>`);
  (M.ajouts||[]).forEach((x,i)=>h+=`<div style="font-size:12px">• ajoutée : ${esc(x.de)} (${x.ext}) → ${esc(x.vers)} (${x.ext2})${x.cond&&x.cond.length?' · '+esc(CT(x.cond)):''} <a href="#" data-mrm="ajouts|${i}">retirer</a></div>`)}
 P.innerHTML=h;
 P.querySelectorAll('.lk').forEach(e=>{e.onmouseenter=()=>{ED.hot=e.dataset.hot;drawLinks()};e.onmouseleave=()=>{ED.hot=null;drawLinks()}});
 P.querySelectorAll('[data-ldel]').forEach(b=>b.onclick=()=>{const[e,j]=b.dataset.ldel.split('|'),lk=L.links[o.name][e][+j],M=ED.m.links_manuels;
  if(lk.manuel){M.ajouts=M.ajouts.filter(x=>!((x.de==o.name&&String(x.ext)==e&&x.vers==lk.to&&+x.ext2==lk.end)||(x.vers==o.name&&String(x.ext2)==e&&x.de==lk.to&&+x.ext==lk.end)))}
  else M.suppr.push({de:o.name,ext:+e,vers:lk.to,ext2:lk.end,cond:lk.cond});ED.hot=null;commit()});
 P.querySelectorAll('[data-mrm]').forEach(a=>a.onclick=ev=>{ev.preventDefault();const[k,i]=a.dataset.mrm.split('|');ED.m.links_manuels[k].splice(+i,1);commit()});
 P.querySelectorAll('[data-li]').forEach(d=>d.onclick=()=>{const x=(d.dataset.li[0]=='e'?err:info)[+d.dataset.li.slice(1)];goIssue(x)});
 const ad=$('#edladd');if(ad)ad.onclick=()=>{const v=f=>P.querySelector('[data-f='+f+']').value,cond=[];
  [1,2].forEach(k=>{if(v('la_t'+k))cond.push([v('la_t'+k),v('la_p'+k)])});if(!v('la_to'))return;
  ED.m.links_manuels.ajouts.push({de:o.name,ext:+v('la_e'),vers:v('la_to'),ext2:+v('la_te'),cond});commit()}}
function goIssue(x){let el=null;
 if(x.ref){const q=ED.m.cantons.find(c=>c.name==x.ref);if(q)el={k:'cantons',o:q};const t=ED.m.turnouts.find(c=>c.id==x.ref);if(t)el={k:'turnouts',o:t};const j=ED.m.tjd.find(c=>c.id==x.ref);if(j)el={k:'tjd',o:j}}
 if(!el&&x.p!=null){const h=at(x.r,x.c,x.p)||under(x.r,x.c,x.p);if(h)el=h}
 if(el){ED.pg=el.o.p;ED.sel={k:el.k,id:el.o.id};edPages();draw();props();scrollTo(el.k,el.o)}
 else if(x.p!=null){ED.pg=x.p;ED.sel=null;edPages();draw();props();const s=ED.m.grid.s*ED.z,w=$('#edw');w.scrollLeft=x.c*s-w.clientWidth/2;w.scrollTop=x.r*s-w.clientHeight/2}}

// ---------- enregistrement ----------
function payload(){const m=ED.m,tco={version:2,grid:{x0:0,y0:0,s:m.grid.s},pages:m.pages,links:m.links,links_manuels:m.links_manuels},blocks=[],turnouts=[],ren={};
 tco.cantons=m.cantons.map(q=>{const o={id:q.id,p:q.p,r:q.r,c:q.c,len:q.len,o:q.o,name:q.name};if(q.zone)o.zone=true;
  blocks.push({name:q.name,vmax:q.zone?null:(q.vmax||null),det:q.det,zone:!!q.zone});if(q._o&&q._o!=q.name)ren[q._o]=q.name;return o});
 m.orphB.forEach(b=>{if(!(b.name in ren)&&!blocks.some(x=>x.name==b.name))blocks.push(b)});
 tco.turnouts=m.turnouts.map(t=>{turnouts.push({id:t.id,name:t.name,addr:t.addr,normal:t.normal,invert:t.invert,geometry:'simple',row:t.row,col:t.col});
  return {id:t.id,p:t.p,row:t.row,col:t.col,stem:t.stem,straight:t.straight,diverge:t.diverge}});
 tco.tjd=m.tjd.map(j=>{const t1=j.deux?j.id+'a':j.id,t2=j.deux?j.id+'b':null;
  turnouts.push({id:t1,name:j.deux?j.name+' côté 1':j.name,addr:j.a1,invert:j.inv1,normal:'droit',geometry:'tjd',row:j.row,col:j.col});
  if(t2)turnouts.push({id:t2,name:j.name+' côté 2',addr:j.a2,invert:j.inv2,normal:'droit',geometry:'tjd',row:j.row,col:j.col});
  return {id:j.id,p:j.p,row:j.row,col:j.col,ports:j.ports,name:j.name,t1,t2}});
 m.orphT.forEach(t=>{if(!turnouts.some(x=>x.id==t.id))turnouts.push(t)});
 ['tracks','renvois','butoirs','textes'].forEach(k=>tco[k]=m[k]);
 return {tco,blocks,turnouts,renames:ren}}
async function save(){$('#edsv').disabled=true;hint('Enregistrement…');
 try{const r=await (await api('/api/editeur/save',payload())).json();
  if(!r.ok){hint(r.error||'Erreur',true);alert(r.error||'Erreur');return}
  await reloadCfg();await loadTco();try{buildTurn();buildBlk()}catch(e){}
  const keep=ED.pg;edLoad();ED.pg=keep;edPages();draw();props();
  const ne=(r.ok.issues||[]).filter(i=>i.niv=='erreur').length;
  hint('Enregistré, liaisons recalculées'+(ne?' — '+ne+' incohérence(s) de liaison, voir le panneau':'')+(ED.chk&&ED.chk.length?' — reste à compléter : voir « Contrôles »':'')+(r.ok.restart&&r.ok.restart.length?'. Relancez l’application pour que '+r.ok.restart.join(', ')+' prenne(nt) en compte les nouveaux noms.':'.'))}
 finally{$('#edsv').disabled=false}}
$('#edsv').onclick=save;
$('#edrl').onclick=()=>{if(ED.dirty&&!confirm('Abandonner les modifications non enregistrées ?'))return;loadTco().then(()=>edLoad())};
})();
