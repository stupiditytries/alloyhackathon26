import {compareFork} from './comparison.js';
const colors = {fast:'#98563d', safe:'#315975'};
const svgNS = 'http://www.w3.org/2000/svg';
function shape(parent,tag,attrs={},label) {
  const el=document.createElementNS(svgNS,tag);
  for(const [k,v] of Object.entries(attrs)) el.setAttribute(k,v);
  if(label!==undefined) el.textContent=label;
  parent.append(el);
  return el;
}
function chart(container,title,xrange,yrange,xlabel,ylabel,percent=false) {
  const svg=document.createElementNS(svgNS,'svg');
  svg.setAttribute('viewBox','0 0 560 256');
  svg.setAttribute('role','img');
  svg.setAttribute('aria-label',title);
  container.append(svg);
  const x=v=>58+478*(v-xrange[0])/(xrange[1]-xrange[0]);
  const y=v=>205-176*(v-yrange[0])/(yrange[1]-yrange[0]);
  for(let i=0;i<=4;i++) {
    const vy=yrange[0]+i*(yrange[1]-yrange[0])/4;
    const vx=xrange[0]+i*(xrange[1]-xrange[0])/4;
    shape(svg,'line',{x1:58,x2:536,y1:y(vy),y2:y(vy),stroke:'#d7dde4'});
    shape(svg,'text',{x:51,y:y(vy)+4,'text-anchor':'end'},percent?Math.round(100*vy)+'%':Number(vy.toFixed(1)));
    shape(svg,'text',{x:x(vx),y:224,'text-anchor':'middle'},Number(vx.toFixed(2)));
  }
  shape(svg,'text',{x:58,y:16},ylabel);
  shape(svg,'text',{x:298,y:248,'text-anchor':'middle'},xlabel);
  return {svg,x,y};
}
const line=(s,points,color,extra={})=>shape(s,'polyline',{points:points.join(' '),fill:'none',stroke:color,'stroke-width':2,...extra});
function panel(root,title,note) {
  const box=document.createElement('section'),h=document.createElement('h2'),p=document.createElement('p');
  h.textContent=title;p.textContent=note;box.append(h,p);root.append(box);return box;
}
function rates(root,d) {
  const box=panel(root,'Finish rate by grip','Each dot represents '+d.seed_count+' matched draws. Shading shows the pointwise 95% seed-bootstrap range; the dashed line marks the 90% target.');
  const {svg,x,y}=chart(box,'Finish rate by friction',[d.levels[0],d.levels.at(-1)],[0,1],'Lane friction coefficient','Finished trials',true);
  line(svg,[x(d.levels[0])+','+y(.9),x(d.levels.at(-1))+','+y(.9)],'#586473',{'stroke-dasharray':'5 4'});
  for(const [name,r] of Object.entries(d.routes)){
    const pts=(arr,k)=>arr.map(o=>[x(o.mu),y(o[k])].join(','));
    shape(svg,'polygon',{points:[...pts(r.series,'lo'),...pts([...r.series].reverse(),'hi')].join(' '),fill:colors[name],opacity:.17});
    line(svg,pts(r.series,'rate'),colors[name]);
    for(const o of r.series) shape(shape(svg,'circle',{cx:x(o.mu),cy:y(o.rate),r:3,fill:colors[name]}),'title',{},name+' · μ '+o.mu+' · '+o.k+'/'+o.n);
  }
}
function scatter(root,d){
  const box=panel(root,'Time to finish','One point per successful fork traversal. Hover for the seed and recorded time. Overlapping trials are darker.');
  const times=Object.values(d.routes).flatMap(r=>r.times.map(t=>t[1]));
  const {svg,x,y}=chart(box,'Successful finish times',[d.levels[0],d.levels.at(-1)],[Math.floor(Math.min(...times)),Math.ceil(Math.max(...times))],'Lane friction coefficient','Elapsed seconds');
  for(const [name,r] of Object.entries(d.routes))for(const [mu,t,seed] of r.times)
    shape(shape(svg,'circle',{cx:x(mu),cy:y(t),r:3,fill:colors[name],opacity:.55}),'title',{},name+' · μ '+mu+' · '+t+' s · seed '+seed);
}
function falls(root,d){
  const box=panel(root,'Where the robot fell','Top view in course coordinates. Each shaded cell counts falls in a 0.5 m square. Lines trace one successful run on each route.');
  const points=Object.values(d.routes).flatMap(r=>r.falls.map(f=>f.slice(1)).concat(r.paths.flat()));
  const extent=i=>[Math.floor(Math.min(...points.map(p=>p[i]))),Math.ceil(Math.max(...points.map(p=>p[i])))+.5];
  const {svg,x,y}=chart(box,'Recorded fall locations',extent(0),extent(1),'Distance along course · m','Lateral position · m');
  const bins=new Map();
  for(const r of Object.values(d.routes)) for(const [,px,py] of r.falls){
    const key=[Math.floor(2*px)/2,Math.floor(2*py)/2].join(',');
    bins.set(key,(bins.get(key)||0)+1);
  }
  const peak=Math.max(...bins.values());
  for(const [key,n] of bins){
    const [a,b]=key.split(',').map(Number);
    shape(shape(svg,'rect',{x:x(a),y:y(b+.5),width:x(a+.5)-x(a),height:y(b)-y(b+.5),fill:'#315975',opacity:.18+.82*Math.sqrt(n/peak)}),'title',{},n+' falls');
  }
  for(const [name,r] of Object.entries(d.routes))for(const path of r.paths)line(svg,path.map(p=>[x(p[0]),y(p[1])].join(',')),colors[name],{'stroke-width':1.4});
  const foot=document.createElement('small');foot.textContent='Fall density · 1 to '+peak+' falls per occupied cell';box.append(foot);
}
function balls(root,d){
  const box=panel(root,'Last support in the ball replay','Rows show the last recorded contact before a fall, or a successful landing. Multiple contacts remain grouped. Counts come from one trained control sequence replayed at different ball frictions.');
  const rows=Object.keys(d.ball_counts).sort((a,b)=>Number(a)-Number(b));
  const names=[...new Set(Object.values(d.ball_counts).flatMap(Object.keys))].sort();
  const table=document.createElement('table'), head=table.createTHead().insertRow();
  for(const title of ['Last support / μ',...rows]){const th=document.createElement('th');th.textContent=title;head.append(th);}
  const body=table.createTBody();
  for(const name of names){
    const tr=body.insertRow(),label=document.createElement('th');label.textContent=name.replaceAll('_',' ');tr.append(label);
    for(const mu of rows){const n=d.ball_counts[mu][name]||0; const td=tr.insertCell();td.textContent=n;td.style.background='rgba(49,89,117,'+(n/Math.max(...Object.values(d.ball_counts[mu]))*.42)+')';}
  }
  const wrap=document.createElement('div');wrap.className='scroll';wrap.append(table);box.append(wrap);
}
function decision(root,d){
  const box=panel(root,'Which route clears the screening limit?','Uses the upper 95th percentile of fitted 90%-finish crossings, resampling matched seeds. The allowance is added to required grip. Independent full-route confirmation is pending.');
  const controls=document.createElement('div');controls.className='controls';box.append(controls);
  function slider(label,min,max,val){
    const l=document.createElement('label'),i=document.createElement('input'),v=document.createElement('output');
    i.type='range';i.min=min;i.max=max;i.step=.01;i.value=val;l.append(label,' ',v,i);controls.append(l);
    const sync=()=>v.textContent=Number(i.value).toFixed(2);sync();i.addEventListener('input',sync);return i;
  }
  const grip=slider('Estimated grip',d.levels[0],d.levels.at(-1),.60),margin=slider('Allowance',0,.20,.05);
  const out=document.createElement('div');out.className='result';out.setAttribute('aria-live','polite');box.append(out);
  function update(){
    const eligible=[];
    out.replaceChildren();
    for(const [name,r] of Object.entries(d.routes)){
      const limit=r.screening_limit;
      const p=document.createElement('p');
      p.textContent=name+' · '+(limit===null?'90% crossing unsupported in the tested range':'requires '+(limit+Number(margin.value)).toFixed(3)+' grip including allowance');
      out.append(p);
      if(limit!==null && limit+Number(margin.value)<=Number(grip.value))eligible.push(name);
    }
    const strong=document.createElement('strong');strong.textContent=eligible.length?'Passes screening: '+eligible.join(', '):'Neither route clears screening';out.prepend(strong);
  }
  grip.addEventListener('input',update);margin.addEventListener('input',update);update();
}
export async function mountGauntletViz(host,{dataURL=new URL('./three-ball.json',import.meta.url),views=['comparison','rates','falls','balls','scatter','decision']}={}){
  const response=await fetch(dataURL);if(!response.ok)throw new Error('Trial data unavailable: '+response.status);
  const d=await response.json();
  const root=host.shadowRoot||host.attachShadow({mode:'open'});
  root.replaceChildren();
  const css=document.createElement('link');css.rel='stylesheet';css.href=new URL('./viz.css',import.meta.url);root.append(css);
  const main=document.createElement('article');root.append(main);
  const title=document.createElement('h1');title.textContent=d.course.replaceAll('_',' ').replace(/^./,s=>s.toUpperCase());
  const meta=document.createElement('p');meta.textContent=d.fork_runs+' fork trials · '+d.ball_runs+' ball replays · MuJoCo simulation';
  const legend=document.createElement('div');legend.className='legend';legend.innerHTML='<span>Fast · banked lane</span><span>Safe · flat arc</span>';
  main.append(title,meta,legend);
  const grid=document.createElement('div');grid.className='grid';main.append(grid);
  const render={rates,falls,balls,scatter,decision};
  const stop=views.includes('comparison') && d.example ? compareFork(grid,d) : ()=>{};
  for(const key of views)if(key!=='comparison')render[key](grid,d);
  return ()=>{stop();root.replaceChildren();};
}
