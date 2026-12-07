// ---- Dessin du TCO : geometrie de la grille et primitives SVG, partagees par l'editeur et le TCO de pilotage ----
// Une case (r,c) a son coin haut-gauche en (x0+c*s, y0+r*s). Chaque element relie le centre de sa case a des "ports" :
// N,S,E,W = milieux des cotes ; NE,NW,SE,SW = coins. Deux cases voisines sont reliees si leurs ports se font face.
const TD=(()=>{
 const DIRS=['N','NE','E','SE','S','SW','W','NW'];
 const V={N:[0,-1],NE:[1,-1],E:[1,0],SE:[1,1],S:[0,1],SW:[-1,1],W:[-1,0],NW:[-1,-1]};
 const OPP={N:'S',S:'N',E:'W',W:'E',NE:'SW',SW:'NE',NW:'SE',SE:'NW'};
 const NS='http://www.w3.org/2000/svg';
 const mk=(t,a,p)=>{const e=document.createElementNS(NS,t);for(const k in a)if(a[k]!=null)e.setAttribute(k,a[k]);if(p)p.appendChild(e);return e};
 const rot=(d,k)=>DIRS[((DIRS.indexOf(d)+k)%8+8)%8];
 const mir=(d,axis)=>DIRS[((2*DIRS.indexOf(axis)-DIRS.indexOf(d))%8+8)%8];     // symetrique de d par rapport a l'axe
 const dirTo=(r0,c0,r1,c1)=>{const dx=Math.sign(c1-c0),dy=Math.sign(r1-r0);return DIRS.find(d=>V[d][0]==dx&&V[d][1]==dy)};
 const step=(r,c,d)=>[r+V[d][1],c+V[d][0]];
 // ports d'un canton/zone : extremite 1 (gauche/haut) et 2 (droite/bas)
 // orientations : h, v, dd (diagonale descendante ↘, depart en haut a gauche), dm (diagonale montante ↗, depart en bas a gauche)
 const QD={h:['W','E'],v:['N','S'],dd:['NW','SE'],dm:['SW','NE']},QS={h:[0,1],v:[1,0],dd:[1,1],dm:[-1,1]};
 const qCells=q=>{const L=[],v=QS[q.o]||QS.h;for(let i=0;i<q.len;i++)L.push([q.r+v[0]*i,q.c+v[1]*i]);return L};
 const qEnds=q=>{const C=qCells(q),D=QD[q.o]||QD.h,z=C[C.length-1];return [[C[0][0],C[0][1],D[0]],[z[0],z[1],D[1]]]};
 // aiguille de TJD : ports [a,b,c,d] -> lignes a-b et c-d ; courbes a-d et c-b. t1 = cote a/c, t2 = cote b/d.
 function tjdRoutes(j){
  if(j.routes)return j.routes;const P=j.ports,k=(x,y)=>x+'-'+y,o={};
  if(j.t2){o[k(P[0],P[1])]=[[j.t1,'droit'],[j.t2,'droit']];o[k(P[2],P[3])]=[[j.t1,'devie'],[j.t2,'devie']];
   o[k(P[0],P[3])]=[[j.t1,'droit'],[j.t2,'devie']];o[k(P[2],P[1])]=[[j.t1,'devie'],[j.t2,'droit']]}
  else{o[k(P[0],P[1])]=[[j.t1,'droit']];o[k(P[2],P[3])]=[[j.t1,'droit']];o[k(P[0],P[3])]=[[j.t1,'devie']];o[k(P[2],P[1])]=[[j.t1,'devie']]}
  return o}
 // chemins SVG
 const pt=(x,y,s,d)=>[x+s/2+V[d][0]*s/2,y+s/2+V[d][1]*s/2];
 const half=(x,y,s,d)=>{const p=pt(x,y,s,d);return `M${x+s/2} ${y+s/2}L${p[0]} ${p[1]}`};
 // voie passant sous un pont : interrompue au centre, avec les deux culees
 const sous=(x,y,s,a,b)=>{if(OPP[a]!=b)return null;const p=pt(x,y,s,a),q=pt(x,y,s,b),cx=x+s/2,cy=y+s/2,ux=(q[0]-p[0]),uy=(q[1]-p[1]),L=Math.hypot(ux,uy),u=[ux/L,uy/L],n=[-u[1],u[0]],g=s*.3,t=s*.28;
  const i1=[cx-u[0]*g,cy-u[1]*g],i2=[cx+u[0]*g,cy+u[1]*g];
  return {rail:`M${p[0]} ${p[1]}L${i1[0]} ${i1[1]}M${i2[0]} ${i2[1]}L${q[0]} ${q[1]}`,
   culees:`M${i1[0]-n[0]*t} ${i1[1]-n[1]*t}L${i1[0]+n[0]*t} ${i1[1]+n[1]*t}M${i2[0]-n[0]*t} ${i2[1]-n[1]*t}L${i2[0]+n[0]*t} ${i2[1]+n[1]*t}`}};
 const seg=(x,y,s,a,b)=>{const p=pt(x,y,s,a),q=pt(x,y,s,b);
  if(OPP[a]==b)return `M${p[0]} ${p[1]}L${q[0]} ${q[1]}`;
  return `M${p[0]} ${p[1]}Q${x+s/2} ${y+s/2} ${q[0]} ${q[1]}`};       // courbe douce par le centre
 return {DIRS,V,OPP,QD,mk,rot,mir,dirTo,step,qCells,qEnds,tjdRoutes,pt,half,seg,sous};
})();
