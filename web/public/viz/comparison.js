const NS = 'http://www.w3.org/2000/svg';
function element(name, text, parent) {
  const node = document.createElement(name);
  node.textContent = text;
  parent.append(node);
  return node;
}
function svgNode(parent, name, attributes) {
  const node = document.createElementNS(NS, name);
  for (const [key,value] of Object.entries(attributes)) node.setAttribute(key,value);
  parent.append(node);
  return node;
}

export function compareFork(host, data) {
  const {example} = data;
  const box = element('section','',host);
  box.className = 'comparison';
  element('h2','On a slippery surface, the robot finished the flat path more often',box);
  element('p','The course splits into two paths and then rejoins. We tested both paths under the same 20 simulated conditions and counted how often the robot made it to the junction.',box);
  const grid = element('div','',box);
  grid.className = 'comparison-routes';
  const clock = [];
  const samples = Object.values(example.routes).flatMap(run=>run.samples);
  const xs=samples.map(s=>s[1]), ys=samples.map(s=>s[2]);
  const minX=Math.min(...xs), maxX=Math.max(...xs), midY=(Math.max(...ys)+Math.min(...ys))/2;
  const scale=Math.min(276/(maxX-minX),70/Math.max(1,Math.max(...ys)-Math.min(...ys)));
  const project=([,x,y])=>[22+(x-minX)*scale,54-(y-midY)*scale];
  for (const [route,label] of [['fast','Tilted shortcut'],['safe','Flat path']]) {
    const row=data.routes[route].series.find(o=>o.mu===example.mu);
    const run=example.routes[route];
    const card=element('div','',grid);
    card.className='lane '+route;
    element('h3',label,card);
    element('strong',row.k+' of '+row.n+' finished',card);
    const graph=svgNode(card,'svg',{viewBox:'0 0 320 108',role:'img','aria-label':label+' recorded pelvis path, top view'});
    const pts=run.samples.map(project);
    svgNode(graph,'polyline',{points:pts.map(x=>x.join(',')).join(' '),fill:'none',stroke:'currentColor','stroke-opacity':'.45','stroke-width':3});
    const marker=svgNode(graph,'circle',{r:5,fill:'currentColor'});
    const status=element('small','',card);
    clock.push(t=>{
      const idx=run.samples.findIndex(s=>s[0]>t);
      const pt=pts[idx<0?pts.length-1:Math.max(0,idx-1)];
      marker.setAttribute('cx',pt[0]);marker.setAttribute('cy',pt[1]);
      status.textContent=t>=run.time_s?(run.outcome==='finish'?'Finished':'Fell')+' at '+run.time_s.toFixed(2)+' s':'Elapsed '+t.toFixed(1)+' s';
    });
  }
  const bar=element('div','',box);bar.className='comparison-bar';
  const button=element('button','Watch one trial on both paths',bar);
  element('small','Each dot follows the robot from above. Friction '+example.mu+' · trial seed '+example.seed,bar);
  let frame=0, elapsed=0;
  const end=Math.max(...Object.values(example.routes).map(r=>r.time_s));
  const draw=()=>clock.forEach(update=>update(elapsed));
  draw();
  button.onclick=()=>{
    if(frame){cancelAnimationFrame(frame);frame=0;button.textContent='Resume replay';return;}
    if(elapsed>=end)elapsed=0;
    const start=performance.now()-1000*elapsed;
    button.textContent='Pause replay';
    function tick(now){
      elapsed=Math.min(end,(now-start)/1000);draw();
      if(elapsed<end)frame=requestAnimationFrame(tick);
      else {frame=0;button.textContent='Replay both routes';}
    }
    frame=requestAnimationFrame(tick);
  };
  return ()=>cancelAnimationFrame(frame);
}
