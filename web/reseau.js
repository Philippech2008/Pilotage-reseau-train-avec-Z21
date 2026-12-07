// ===================== Onglet « Réseau » : centrales Z21, circuit d'étalonnage, inventaire cantons / aiguilles, export / import =====================
(function(){
const esc=t=>String(t==null?'':t).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const css=document.createElement('style');css.textContent=`
#res h3{margin:4px 0 8px;font-size:16px}#res .card{margin-bottom:10px}
#res label.f{display:inline-flex;gap:6px;align-items:center;margin:4px 12px 4px 0}
#res input,#res select{padding:5px;border:1px solid var(--bd);border-radius:6px;background:var(--card)}
#res table{border-collapse:collapse;width:100%;font-size:13px}#res th,#res td{border-bottom:1px solid var(--bd);padding:3px 5px;text-align:left;white-space:nowrap}
#res th{position:sticky;top:0;background:var(--card);cursor:pointer;user-select:none}#res td input[type=number]{width:70px}
#res tr.dup td{background:#fde8e8}#res tr.chg td{background:#fff6d8}#res .tw{max-height:420px;overflow:auto;border:1px solid var(--bd);border-radius:8px}
#res .st{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:4px}`;document.head.appendChild(css);
const nb=document.createElement('button');nb.dataset.t='res';nb.textContent='Réseau';
document.querySelector('nav').insertBefore(nb,document.querySelector('nav button[data-t="log"]'));
const sec=document.createElement('section');sec.id='res';
sec.innerHTML=`
<div class="card"><h3>Centrales Z21</h3>
 <div><b>Principale</b> <span class="mut">(aiguilles, rétrosignalisation LocoNet / R-Bus / CAN, signaux ; et les locos s’il n’y a pas de Z21 de traction)</span></div>
 <label class="f">Adresse IP <input id="rzip" style="width:130px"></label><label class="f">Port <input id="rzport" type="number" style="width:80px"></label>
 <label class="f" title="Décalage appliqué aux adresses d’aiguilles et de signaux (−1 chez vous)">Décalage d’adresse des accessoires <input id="rzoff" type="number" style="width:60px"></label>
 <span id="rzst1" class="mut"></span>
 <div style="margin-top:8px"><label class="f"><input type="checkbox" id="rztr"> <b>Z21 de traction</b></label><span class="mut">(reçoit toutes les commandes de locos : vitesse, sens, fonctions)</span></div>
 <div id="rztrf"><label class="f">Adresse IP <input id="rztip" style="width:130px"></label><label class="f">Port <input id="rztport" type="number" style="width:80px"></label><span id="rzst2" class="mut"></span></div>
 <div class="mut" style="margin:6px 0">« Voie ON / OFF » et l’arrêt d’urgence agissent sur les deux centrales. Une coupure de la voie de traction arrête aussi trajets, séquences et étalonnages.</div>
 <div class="row"><button id="rzsave" class="on">Enregistrer</button><span class="mut">Prise en compte au prochain lancement de l’application.</span></div></div>

<div class="card"><h3>Circuit d’étalonnage</h3>
 <div class="mut" style="margin-bottom:6px">Trois cantons qui se suivent en ligne droite : la loco part du canton de <b>départ</b>, mesure sa vitesse en traversant le canton de <b>mesure</b> (longueur connue) et s’arrête dans le canton de <b>sortie</b>, puis revient en marche arrière. Sens de départ et aiguilles à positionner sont déduits du TCO.</div>
 <label class="f">Départ <select id="red"></select></label><label class="f">Mesure <select id="rem"></select></label><label class="f">Sortie <select id="reo"></select></label>
 <label class="f">Longueur du canton de mesure <input id="rel" type="number" min="20" max="2000" step="0.5" style="width:80px"> cm</label>
 <button id="resave" class="on">Enregistrer</button><div id="reinfo" class="mut" style="margin-top:6px"></div>
 <div class="mut" style="margin-top:4px">Mesurez la longueur au mètre ruban, du début de la détection du canton de mesure à celui du canton de sortie : la précision des vitesses en dépend.</div></div>

<div class="card"><h3>Inventaire</h3>
 <div class="mut" style="margin-bottom:6px">Saisie rapide des détecteurs, vitesses et adresses. Les noms et le dessin se modifient dans l’onglet Éditeur. Lignes en rouge : détecteur ou adresse en double ; en jaune : modifié, pas encore enregistré.</div>
 <div class="row" style="margin-bottom:6px"><button id="rinvsave" class="on">Enregistrer l’inventaire</button><button id="rinvcsv">Exporter en CSV (tableur)</button><span id="rinvmsg" class="mut"></span></div>
 <b>Cantons et zones</b> <span id="rnb" class="mut"></span><div class="tw" style="margin:4px 0 10px"><table id="rtb"></table></div>
 <b>Aiguilles</b> <span id="rnt" class="mut"></span><div class="tw" style="margin-top:4px"><table id="rtt"></table></div></div>

<div class="card"><h3>Sauvegarde complète</h3>
 <div class="mut" style="margin-bottom:6px">Un seul fichier JSON avec toute la configuration : réseau (locos, cantons, aiguilles, centrales), TCO, marqueurs, gares, signaux, actions, trajets, séquences, vitesses, longueurs… (les images de fond du TCO ne sont pas incluses).</div>
 <div class="row"><a href="/api/export" download><button>Exporter tout (JSON)</button></a><button id="rimp">Importer…</button><span class="mut">L’import remplace la configuration actuelle (sauvegardée d’abord dans sauvegardes/), puis il faut relancer l’application.</span></div>
 <input type="file" id="rimpf" accept=".json,application/json" style="display:none"></div>`;
document.querySelector('main').insertBefore(sec,document.querySelector('#log'));
nb.onclick=()=>{document.querySelectorAll('nav button,section').forEach(e=>e.classList.remove('on'));nb.classList.add('on');sec.classList.add('on');fill()};

const num=v=>v===''||v==null?'':+v;
function fill(){const z=CFG.z21_fichier||CFG.z21||{},t=z.traction||{};
 $('#rzip').value=z.ip||'';$('#rzport').value=z.port||21105;$('#rzoff').value=z.turnout_offset??-1;
 $('#rztr').checked=!!t.actif;$('#rztip').value=t.ip||'192.168.0.112';$('#rztport').value=t.port||21105;$('#rztrf').style.opacity=t.actif?1:.5;
 const names=((TCO&&TCO.cantons)||[]).filter(q=>q.name&&!q.zone).map(q=>q.name).sort((a,b)=>a.localeCompare(b,'fr',{numeric:true}));
 const E=CFG.etalonnage||{},R=E.reglage||{},C=E.circuit||{};
 [['#red','depart'],['#rem','mesure'],['#reo','sortie']].forEach(([id,k])=>{const v=R[k]||C[k]||'';$(id).innerHTML='<option value="">—</option>'+names.map(n=>`<option ${n==v?'selected':''}>${esc(n)}</option>`).join('')+(v&&!names.includes(v)?`<option selected>${esc(v)}</option>`:'')});
 $('#rel').value=R.longueur_cm||C.longueur||'';showCircuit();inv();upd()}
function showCircuit(){const E=CFG.etalonnage||{},c=E.circuit;
 $('#reinfo').innerHTML=c?`✓ Départ de <b>${esc(c.depart)}</b> vers son extrémité ${c.face} · mesure sur <b>${esc(c.mesure)}</b> (${c.longueur?Math.round(c.longueur)+' cm':'longueur ?'}) · arrêt dans <b>${esc(c.sortie)}</b> · aiguilles : ${c.aiguilles.length?c.aiguilles.map(a=>esc(((CFG.turnouts.find(t=>t.id==a[0])||{}).name||a[0])+' '+(a[1]=='droit'?'droite':'déviée'))).join(', '):'aucune'}`:`<span style="color:var(--ko)">${esc(E.erreur||'')}</span>`}
// etat des centrales (rafraichi avec l'etat general)
function upd(){if(!sec.classList.contains('on'))return;const dot=(ok,txt)=>`<span class="st" style="background:${ok?'var(--ok)':'var(--ko)'}"></span>${txt}`;
 $('#rzst1').innerHTML=dot(S.link,(S.link?'connectée':'injoignable')+(S.power?' · voie '+S.power:'')+(S.sys&&S.sys.volt?' · '+S.sys.volt+' V':''));
 const T=S.traction;$('#rzst2').innerHTML=T?dot(T.link,(T.link?'connectée':'injoignable')+(T.power?' · voie '+T.power:'')+(T.sys&&T.sys.volt?' · '+T.sys.volt+' V':'')):($('#rztr').checked?'(sera utilisée au prochain lancement)':'')}
setInterval(upd,1000);
// ---------- au demarrage : trains poses, aiguilles derriere eux verrouillees par securite ----------
const qd=document.createElement('dialog');qd.id='qadlg';qd.style.maxWidth='560px';document.body.appendChild(qd);
setInterval(()=>{if(typeof S=='undefined'||!S||!S.q_aig||qd.open||window._qaDone)return;
 qd.innerHTML=`<h3 style="margin-top:0">Démarrage : aiguilles derrière les trains</h3>
 <p>Trains posés : <b>${S.q_aig.map(esc).join(', ')}</b>.</p>
 <p>L’application ne sait pas encore où se trouve la <b>queue</b> de ces trains dans leur canton. Par sécurité, l’aiguille située
 derrière chacun d’eux est <b>verrouillée</b> (elle ne sera pas commandée tant que le train n’a pas roulé).</p>
 <p><b>Tous ces trains sont-ils entièrement dégagés des aiguilles ?</b></p>
 <div class="row" style="justify-content:flex-end;gap:8px"><button id="qano">Non, garder le verrouillage</button><button id="qayes" class="on">Oui, déverrouiller les aiguilles</button></div>`;
 const ans=v=>{window._qaDone=true;qd.close();api('/api/demarrage/aiguilles',{degagees:v})};
 qd.querySelector('#qayes').onclick=()=>ans(true);qd.querySelector('#qano').onclick=()=>ans(false);qd.oncancel=e=>{e.preventDefault()};
 try{qd.showModal()}catch(e){}},1500);
$('#rztr').onchange=()=>{$('#rztrf').style.opacity=$('#rztr').checked?1:.5};
$('#rzsave').onclick=async()=>{const r=await (await api('/api/reseau/z21',{ip:$('#rzip').value,port:$('#rzport').value,turnout_offset:$('#rzoff').value,
  traction:{actif:$('#rztr').checked,ip:$('#rztip').value,port:$('#rztport').value}})).json();
 if(!r.ok)return alert(r.error||'Erreur');await reloadCfg();alert('Enregistré. Relancez l’application pour utiliser ces réglages.')};
$('#resave').onclick=async()=>{const r=await (await api('/api/reseau/etalonnage',{depart:$('#red').value,mesure:$('#rem').value,sortie:$('#reo').value,longueur_cm:$('#rel').value})).json();
 if(!r.ok)return alert(r.error||'Erreur');await reloadCfg();showCircuit()};

// ---------- inventaire ----------
let IB=[],IT=[],sortB={k:'name',d:1},sortT={k:'name',d:1};
const BUS=[['none','—'],['loconet','LocoNet'],['can','CAN'],['rbus','R-Bus']];
function inv(force){if(!force&&(IB.some(x=>x._chg)||IT.some(x=>x._chg)))return render();
 const drawn=new Set(((TCO&&TCO.cantons)||[]).map(q=>q.name)),page=n=>{const q=((TCO&&TCO.cantons)||[]).find(c=>c.name==n);return q&&TCO.pages?((TCO.pages.find(p=>p.id==q.p)||{}).name||''):''};
 IB=CFG.blocks.map(b=>({name:b.name,zone:!!b.zone,kind:(b.det||{}).kind||'none',sensor:(b.det||{}).sensor??'',module:(b.det||{}).module??'',port:(b.det||{}).port??'',vmax:b.vmax||'',page:page(b.name),drawn:drawn.has(b.name)}));
 IT=CFG.turnouts.map(t=>({id:t.id,name:t.name||t.id,addr:t.addr||'',invert:!!t.invert,normal:t.normal||'droit',tjd:t.geometry=='tjd'}));render()}
const detKey=x=>x.kind=='loconet'&&x.sensor!==''?'L'+x.sensor:(x.kind=='can'||x.kind=='rbus')&&x.module!==''&&x.port!==''?x.kind+x.module+'/'+x.port:null;
const cmp=(k,d)=>(a,b)=>{const x=a[k],y=b[k];return d*(typeof x=='number'&&typeof y=='number'?x-y:String(x).localeCompare(String(y),'fr',{numeric:true}))};
function render(){const dk={},da={};IB.forEach(x=>{const k=detKey(x);if(k)dk[k]=(dk[k]||0)+1});IT.forEach(x=>{if(x.addr)da[x.addr]=(da[x.addr]||0)+1});
 const B=[...IB].sort(cmp(sortB.k,sortB.d)),T=[...IT].sort(cmp(sortT.k,sortT.d));
 const th=(k,l,s)=>`<th data-s="${k}">${l}${s.k==k?(s.d>0?' ▲':' ▼'):''}</th>`;
 $('#rtb').innerHTML=`<tr>${th('name','Nom',sortB)}${th('zone','Type',sortB)}${th('page','Page',sortB)}${th('kind','Bus',sortB)}${th('sensor','N° LocoNet',sortB)}${th('module','Module',sortB)}${th('port','Entrée',sortB)}${th('vmax','V max',sortB)}</tr>`+
  B.map(x=>{const i=IB.indexOf(x),k=detKey(x),ln=x.kind=='loconet',cr=x.kind=='can'||x.kind=='rbus';
   return `<tr data-i="${i}" class="${k&&dk[k]>1?'dup':x._chg?'chg':''}"><td>${esc(x.name)}${x.drawn?'':' <span class="mut">(non dessiné)</span>'}</td><td>${x.zone?'zone':'canton'}</td><td>${esc(x.page)}</td>
   <td><select data-f="kind">${BUS.map(([v,l])=>`<option value="${v}" ${v==x.kind?'selected':''}>${l}</option>`).join('')}</select></td>
   <td><input type="number" data-f="sensor" min="1" value="${x.sensor}" ${ln?'':'disabled'}></td><td><input type="number" data-f="module" min="0" value="${x.module}" ${cr?'':'disabled'}></td><td><input type="number" data-f="port" min="0" value="${x.port}" ${cr?'':'disabled'}></td>
   <td>${x.zone?'':`<input type="number" data-f="vmax" min="0" value="${x.vmax}" placeholder="—">`}</td></tr>`}).join('');
 $('#rtt').innerHTML=`<tr>${th('name','Nom',sortT)}${th('id','Identifiant',sortT)}${th('addr','Adresse',sortT)}${th('invert','Inversée',sortT)}${th('normal','Position normale',sortT)}</tr>`+
  T.map(x=>{const i=IT.indexOf(x);return `<tr data-i="${i}" class="${x.addr&&da[x.addr]>1?'dup':x._chg?'chg':''}"><td>${esc(x.name)}${x.tjd?' <span class="mut">(TJD)</span>':''}${x.addr?'':' <span class="mut">(talonnable)</span>'}</td><td>${esc(x.id)}</td>
   <td><input type="number" data-f="addr" min="0" value="${x.addr}" placeholder="0 = talonnable"></td><td><input type="checkbox" data-f="invert" ${x.invert?'checked':''}></td>
   <td><select data-f="normal"><option value="droit" ${x.normal=='droit'?'selected':''}>droite</option><option value="devie" ${x.normal=='devie'?'selected':''}>déviée</option></select></td></tr>`}).join('');
 $('#rnb').textContent='('+IB.length+')';$('#rnt').textContent='('+IT.length+')';
 const nd=Object.values(dk).filter(n=>n>1).length+Object.values(da).filter(n=>n>1).length,nc=IB.filter(x=>x._chg).length+IT.filter(x=>x._chg).length;
 $('#rinvmsg').textContent=(nc?nc+' ligne(s) modifiée(s) non enregistrée(s). ':'')+(nd?nd+' doublon(s) à corriger.':'')}
function onEdit(tbl,L){$(tbl).addEventListener('change',e=>{const tr=e.target.closest('tr[data-i]');if(!tr)return;const x=L()[+tr.dataset.i],f=e.target.dataset.f;
  x[f]=e.target.type=='checkbox'?e.target.checked:e.target.tagName=='SELECT'?e.target.value:num(e.target.value);x._chg=true;
  if(f=='kind'){if(x.kind=='loconet'){x.module='';x.port=''}else if(x.kind=='none'){x.sensor='';x.module='';x.port=''}else x.sensor='';
   const ln=x.kind=='loconet',cr=x.kind=='can'||x.kind=='rbus';[['sensor',ln],['module',cr],['port',cr]].forEach(([k,on])=>{const el=tr.querySelector('[data-f='+k+']');el.disabled=!on;el.value=x[k]})}
  marks()})}
// sans redessiner le tableau (la saisie en cours et le champ suivant restent actifs) : couleurs des lignes et compteur
function marks(){const dk={},da={};IB.forEach(x=>{const k=detKey(x);if(k)dk[k]=(dk[k]||0)+1});IT.forEach(x=>{if(x.addr)da[x.addr]=(da[x.addr]||0)+1});
 document.querySelectorAll('#rtb tr[data-i]').forEach(tr=>{const x=IB[+tr.dataset.i],k=detKey(x);tr.className=k&&dk[k]>1?'dup':x._chg?'chg':''});
 document.querySelectorAll('#rtt tr[data-i]').forEach(tr=>{const x=IT[+tr.dataset.i];tr.className=x.addr&&da[x.addr]>1?'dup':x._chg?'chg':''});
 const nd=Object.values(dk).filter(n=>n>1).length+Object.values(da).filter(n=>n>1).length,nc=IB.filter(x=>x._chg).length+IT.filter(x=>x._chg).length;
 $('#rinvmsg').textContent=(nc?nc+' ligne(s) modifiée(s) non enregistrée(s). ':'')+(nd?nd+' doublon(s) à corriger.':'')}
onEdit('#rtb',()=>IB);onEdit('#rtt',()=>IT);
$('#rtb').addEventListener('click',e=>{const h=e.target.closest('th[data-s]');if(!h)return;sortB={k:h.dataset.s,d:sortB.k==h.dataset.s?-sortB.d:1};render()});
$('#rtt').addEventListener('click',e=>{const h=e.target.closest('th[data-s]');if(!h)return;sortT={k:h.dataset.s,d:sortT.k==h.dataset.s?-sortT.d:1};render()});
$('#rinvsave').onclick=async()=>{if(window.ED&&ED.dirty)return alert('L’éditeur a des modifications non enregistrées : enregistrez-les (ou abandonnez-les) d’abord, pour ne pas les mélanger.');
 const det=x=>x.kind=='loconet'?{kind:'loconet',sensor:x.sensor}:x.kind=='none'?{kind:'none'}:{kind:x.kind,module:x.module,port:x.port};
 const r=await (await api('/api/inventaire/save',{blocks:IB.filter(x=>x._chg).map(x=>({name:x.name,det:det(x),vmax:x.vmax})),turnouts:IT.filter(x=>x._chg).map(x=>({id:x.id,addr:x.addr,invert:x.invert,normal:x.normal}))})).json();
 if(!r.ok)return alert(r.error||'Erreur');await reloadCfg();try{buildTurn();buildBlk()}catch(e){}if(window.ED)ED.m=null;inv(true);$('#rinvmsg').textContent='Inventaire enregistré.'};
$('#rinvcsv').onclick=()=>{const q=v=>'"'+String(v==null?'':v).replace(/"/g,'""')+'"',R=[['Type','Nom','Page','Bus','N° LocoNet','Module','Entrée','V max (km/h)'].map(q).join(';')];
 IB.forEach(x=>R.push([x.zone?'zone':'canton',x.name,x.page,(BUS.find(b=>b[0]==x.kind)||[])[1],x.sensor,x.module,x.port,x.vmax].map(q).join(';')));
 R.push('');R.push(['Type','Nom','Identifiant','Adresse','Inversée','Position normale'].map(q).join(';'));
 IT.forEach(x=>R.push([x.tjd?'TJD':'aiguille',x.name,x.id,x.addr,x.invert?'oui':'non',x.normal=='droit'?'droite':'déviée'].map(q).join(';')));
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['﻿'+R.join('\r\n')],{type:'text/csv'}));a.download='inventaire_reseau.csv';a.click()};
// ---------- import ----------
$('#rimp').onclick=()=>$('#rimpf').click();
$('#rimpf').onchange=async e=>{const f=e.target.files[0];e.target.value='';if(!f)return;let d;try{d=JSON.parse(await f.text())}catch(x){return alert('Fichier JSON illisible.')}
 if(d.format!='pilotage_z21')return alert('Ce fichier n’est pas un export de Pilotage Z21.');
 if(!confirm('Remplacer TOUTE la configuration actuelle par celle de cet export du '+(d.date||'?')+' ('+Object.keys(d.fichiers||{}).length+' fichiers) ?\nL’actuelle est d’abord sauvegardée dans le dossier sauvegardes/.'))return;
 const r=await (await api('/api/import',{data:d})).json();if(!r.ok)return alert(r.error||'Erreur');alert(r.ok.n+' fichier(s) importé(s). Relancez maintenant l’application.')};
window.resFill=()=>{if(sec.classList.contains('on'))fill()};
})();
