const D=JSON.parse(document.getElementById('data').textContent);
const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const NOW=new Date(D.updated),TZ='America/Los_Angeles';
const md=iso=>new Date(iso).toLocaleDateString('en-US',{month:'short',day:'numeric',timeZone:TZ});
const ago=iso=>{const h=(NOW-new Date(iso))/36e5;return h<1?'just now':h<48?Math.floor(h)+'h ago':Math.floor(h/24)+'d ago'};
const REPO=Object.fromEntries(D.repos.map(r=>[r.full,r]));
const CI={pass:'CI passing',fail:'CI failing',running:'CI running',gated:'CI waits for run-ci',none:'no CI'};
const RECENT=NOW-D.merged_days*864e5, MONTHS=D.chart.length;
const CHART_START=new Date(Date.UTC(+D.chart[0].year,+D.chart[0].month-1,1));
// focus: 'all' shows every group per repo; a tile narrows every repo to one group
const FOCUS=[
 {id:'review',label:'In review',key:'1',items:r=>D.open.filter(p=>p.repo===r)},
 {id:'attn',label:'Needs action',key:'2',items:r=>D.open.filter(p=>p.repo===r&&p.attn)},
 {id:'merged',label:'Merged',key:'3',items:r=>D.merged.filter(p=>p.repo===r&&new Date(p.merged)>=CHART_START)}];
const F=Object.fromEntries(FOCUS.map(f=>[f.id,f]));
const GROUPS_ALL=['review','merged'];
const KINDS=['bug','perf','feature','other'].filter(k=>D.open.some(p=>p.kind===k)||D.merged.some(p=>p.kind===k));
let S={f:'all',t:'all',q:'',off:new Set()};
const openState=new Map();  // "repo|group" -> open, remembered across re-renders

function readHash(){const p=new URLSearchParams(location.hash.slice(1));
 S={f:F[p.get('f')]?p.get('f'):'all',t:KINDS.includes(p.get('t'))?p.get('t'):'all',q:p.get('q')||'',
  off:new Set((p.get('off')||'').split(',').filter(id=>D.repos.some(r=>r.id===id)))};$('#q').value=S.q}
function writeHash(push){const p=new URLSearchParams();if(S.f!=='all')p.set('f',S.f);if(S.t!=='all')p.set('t',S.t);
 if(S.q)p.set('q',S.q);if(S.off.size)p.set('off',[...S.off].join(','));
 const h=p.toString(),u=h?'#'+h:location.pathname+location.search;push?history.pushState(null,'',u):history.replaceState(null,'',u)}
const match=p=>(S.t==='all'||p.kind===S.t)&&(!S.q||`${p.title} #${p.num} ${p.comp} ${p.repo} ${p.base}`.toLowerCase()
 .includes(S.q.toLowerCase()));
const lit=r=>!S.off.has(r.id);

function tiles(){
 const n=id=>D.repos.reduce((a,r)=>a+F[id].items(r.full).length,0),attn=n('attn');
 const t=(id,lbl,val)=>`<button class="tile${id==='attn'&&attn?' hot':''}" role="tab" data-f="${id}" aria-selected="${S.f===id}"
  title="${S.f===id?'Show everything':'Focus on '+lbl.toLowerCase()}"><span class="lbl">${lbl}</span><span class="val">${val}</span></button>`;
 const ch=D.chart,mx=Math.max(1,...ch.map(c=>c.n)),W=300,H=80,st=W/ch.length,bw=30;
 const bars=ch.map((c,i)=>{const h=c.n?Math.max(4,Math.round((H-34)*c.n/mx)):2,x=Math.round(i*st+(st-bw)/2),y=H-18;
  return `<g class="b${i===ch.length-1?' cur':''}" data-tip="<b>${c.full}</b><br>${c.n} merged"><rect class="hit" x="${x-6}" y="0"
   width="${bw+12}" height="${H}"/><path d="M${x},${y} v-${Math.max(0,h-4)} q0,-4 4,-4 h${bw-8} q4,0 4,4 v${Math.max(0,h-4)} z"/>
   <text x="${x+bw/2}" y="${H-3}">${c.label}</text></g>`}).join('');
 $('#tiles').innerHTML=t('review','In review',n('review'))+t('attn','Needs action',attn)
  +t('merged',`Merged, last ${D.merged_days} days`,D.merged_recent)
  +`<button class="tile chart" data-f="merged" aria-label="Merged per month: open the merged history" title="Open the merged history (last 12 months)"><span class="lbl">Merged per month</span>
   <svg class="mini" viewBox="0 0 ${W} ${H}">${bars}</svg></button>`}

function controls(){
 const cnt=id=>D.repos.filter(lit).reduce((a,r)=>a+F[id].items(r.full).filter(match).length,0);
 $('#views').innerHTML=`<button class="pill${S.f==='all'?' on':''}" data-f="all">All</button>`+FOCUS.map(f=>
  `<button class="pill${S.f===f.id?' on':''}" data-f="${f.id}">${f.label}<span class="n">${cnt(f.id)}</span></button>`).join('');
 $('#types').innerHTML=['all',...KINDS].map(k=>`<button class="pill${S.t===k?' on':''}" data-t="${k}">${k==='all'?'All':
  `<span class="d" style="background:var(--${k})"></span>${k[0].toUpperCase()+k.slice(1)}`}</button>`).join('');
 const all=S.off.size===0,none=S.off.size===D.repos.length;
 $('#repos').innerHTML=D.repos.map(r=>`<button class="rchip${lit(r)?'':' off'}" data-r="${r.id}" aria-pressed="${lit(r)}"
  title="Click to toggle · Alt-click to show only this repo">${r.name}</button>`).join('')
  +`<span class="rdiv" aria-hidden="true"></span><button class="rq" data-ra="all" aria-disabled="${all}"
   title="Show all repositories">All</button><button class="rq" data-ra="none" aria-disabled="${none}"
   title="Hide all repositories">None</button>`}

function chips(p){const c=[],ch=(s,i,t)=>c.push(`<span class="chip s-${s}"><i>${i}</i>${t}</span>`);
 if(p.reply)ch('info','↩','reply due');
 if(p.review==='APPROVED')ch('ok','✓','approved');else if(p.review==='CHANGES_REQUESTED')ch('warn','!','changes requested');
 if(p.ci==='fail')ch('crit','✕','CI failing');if(p.conflict)ch('warn','!','conflicts');
 if(!c.length&&p.quiet>=D.quiet_days)ch('mute','·',`quiet ${p.quiet}d`);return c.join('')}
let I=0;
function card(p){return `<a class="pr k-${p.kind}" href="${esc(p.url)}" target="_blank" rel="noopener" style="--i:${I++}">
 <div class="pr-top"><span class="num">#${p.num}</span>${p.comp?`<span class="comp">${esc(p.comp)}</span>`:''}${p.base?
 `<span class="base" title="base branch">${esc(p.base)}</span>`:''}<span class="tag k-${p.kind}"><b></b>${p.kind}</span></div>
 <div class="pr-title">${esc(p.title)}</div>
 <div class="pr-foot"><span class="chips">${chips(p)}</span><span class="date">opened ${md(p.opened)}</span>
 <span class="ci c-${p.ci}" title="${CI[p.ci]}"></span></div>
 <div class="pr-more"><span><span class="add">+${p.add}</span> <span class="del">−${p.dele}</span></span><span>${CI[p.ci]}</span>
 <span>updated ${ago(p.updated)}</span><span>${p.who?`last reply: ${esc(p.who)}, ${ago(p.when)}`:'no review activity yet'}</span></div></a>`}
function mrow(p,showRepo){const d=new Date(p.merged);return `<a class="mrow${showRepo?'':' norepo'}" href="${esc(p.url)}" target="_blank"
 rel="noopener" style="--i:${I++}"><span class="mdate${+d>=RECENT?' new':''}">${md(p.merged)}</span>${showRepo?
 `<span class="mrepo">${esc(REPO[p.repo].name)}</span>`:''}<span class="tag k-${p.kind}"><b></b>${p.kind}</span>
 <span class="mtitle">${esc(p.title)}${p.base?` <span class="base">${esc(p.base)}</span>`:''}</span><span class="num">#${p.num}</span></a>`}
const body=(gid,items)=>gid==='merged'?`<div class="mlist">${items.map(p=>mrow(p,false)).join('')}</div>`
 :`<div class="grid">${items.map(card).join('')}</div>`;

function repoSection(r){
 const perf=D.open.filter(p=>p.repo===r.full&&p.kind==='perf').length;
 const meter=(S.f==='all'||S.f==='review')&&perf?`<span class="slots" title="perf PRs in review: ${perf} of ${D.perf_cap}">${
  Array.from({length:D.perf_cap},(_,k)=>`<i class="${k<perf?'on':''}"></i>`).join('')}<em>perf ${perf}/${D.perf_cap}</em></span>`:'';
 const head=`<div class="repo-h"><h2><span class="org">${r.org} /</span> ${r.name}</h2>${meter}</div>`;
 const gids=S.f==='all'?GROUPS_ALL:[S.f];
 let html='',total=0;
 for(const gid of gids){const items=F[gid].items(r.full).filter(match);total+=items.length;if(!items.length)continue;
  const label=gid==='merged'?`Merged, last ${MONTHS} months`:F[gid].label,key=r.id+'|'+gid;
  const open=S.f!=='all'?true:openState.has(key)?openState.get(key):gid==='review';
  html+=`<details class="grp" data-k="${key}"${open?' open':''}><summary><span class="chev"></span>${label}<span class="cnt">${items.length}</span></summary>${body(gid,items)}</details>`}
 if(!total&&S.f!=='all')return '';
 if(!total)return `<section class="repo empty" id="r-${r.id}"><div class="repo-h"><h2><span class="org">${r.org} /</span> ${r.name}</h2>
  <span class="emptynote">${S.q||S.t!=='all'?'No matches':`No open PRs, nothing merged in the last ${MONTHS} months`}</span></div></section>`;
 return `<section class="repo" id="r-${r.id}">${head}${html}</section>`}

function timeline(){
 const all=D.merged.filter(p=>lit(REPO[p.repo])),lanes=D.repos.filter(r=>lit(r)&&all.some(p=>p.repo===r.full));
 if(!all.length)return '';
 const h0=D.history[0],start=new Date(Date.UTC(+h0.year,+h0.month-1,1)),end=new Date(+NOW+3*864e5);
 const PM=118,W=Math.round(PM*(end-start)/(30.44*864e5))+24,LH=40,top=26,H=top+lanes.length*LH+8,X=d=>12+(W-24)*(d-start)/(end-start);
 let svg=`<rect class="band" x="${X(RECENT)}" y="${top-6}" width="${X(NOW)-X(RECENT)}" height="${lanes.length*LH+6}" rx="6"/>
  <text class="bandl" x="${(X(RECENT)+X(NOW))/2}" y="${top-11}">last ${D.merged_days} days</text>`,labs='';
 for(let m=new Date(start);m<end;m=new Date(Date.UTC(m.getUTCFullYear(),m.getUTCMonth()+1,1))){const x=X(m),
  nx=Math.min(X(new Date(Date.UTC(m.getUTCFullYear(),m.getUTCMonth()+1,1))),X(end)),jan=m.getUTCMonth()===0;
  svg+=`<line class="gl" x1="${x}" x2="${x}" y1="${top-4}" y2="${H-6}"/><text class="tick" x="${(x+nx)/2}" y="${H+10}">${
   m.toLocaleDateString('en-US',{month:'short',timeZone:'UTC'})}${jan?` ${m.getUTCFullYear()}`:''}</text>`}
 lanes.forEach((r,li)=>{const y=top+li*LH+LH/2;svg+=`<line class="ln" x1="0" x2="${W}" y1="${y}" y2="${y}"/>`;
  labs+=`<text class="lab" x="0" y="${y+4}">${r.name}</text>`;let last=-99,flip=0;
  all.filter(p=>p.repo===r.full).sort((a,b)=>new Date(a.merged)-new Date(b.merged)).forEach(p=>{const x=X(new Date(p.merged));
   let dy=0;if(x-last<12){flip=(flip+1)%3;dy=[0,-9,9][flip]}else flip=0;last=x;
   svg+=`<a href="${esc(p.url)}" target="_blank" rel="noopener"><circle class="dot k-${p.kind}${match(p)?'':' dim'}" cx="${x}" cy="${y+dy}" r="6"
    data-tip="<b>${esc(r.name)} #${p.num}</b> · ${md(p.merged)}<br>${esc(p.title)}"/></a>`})});
 const n=all.length;
 return `<section class="tl"><div class="tl-h"><h2>Merged history</h2><span class="tl-sub">${n} merged in the last ${D.history.length} months · drag to scroll</span><div class="legend">${
  KINDS.map(k=>`<span><i style="background:var(--${k})"></i>${k}</span>`).join('')}</div></div>
  <div class="tl-row"><svg class="tl-labels" viewBox="0 -4 120 ${H+18}" style="height:${H+22}px" aria-hidden="true">${labs}</svg>
  <div class="tl-scroll" id="tlscroll"><svg class="lanes" viewBox="0 -4 ${W} ${H+18}" style="width:${W}px;height:${H+22}px" role="img"
   aria-label="Merged PRs by repository over the last ${D.history.length} months">${svg}</svg></div></div></section>`}

function wireTimeline(){const sc=$('#tlscroll');if(!sc)return;sc.scrollLeft=sc.scrollWidth;
 let down=false,moved=false,x0=0,l0=0;
 sc.addEventListener('pointerdown',e=>{if(e.button!==0)return;down=true;moved=false;x0=e.clientX;l0=sc.scrollLeft});
 sc.addEventListener('pointermove',e=>{if(!down)return;const dx=e.clientX-x0;if(!moved&&Math.abs(dx)>5){moved=true;sc.classList.add('drag')}
  if(moved){sc.scrollLeft=l0-dx;tip.classList.remove('on')}});
 const up=()=>{down=false;setTimeout(()=>sc.classList.remove('drag'),0)};
 sc.addEventListener('pointerup',up);sc.addEventListener('pointerleave',up);
 sc.addEventListener('click',e=>{if(moved){e.preventDefault();e.stopPropagation();moved=false}},true)}

function render(push){
 I=0;tiles();controls();
 let html=S.f==='merged'?timeline():'';
 const secs=D.repos.filter(lit).map(repoSection).join('');
 html+=secs||(S.off.size===D.repos.length?`<div class="none one">No repos selected · <a class="lnk" href="#" data-ra="all">Show all</a></div>`
  :`<div class="none"><b>${S.f==='attn'&&!S.q&&S.t==='all'?'Nothing needs action':'Nothing to show'}</b>${
  S.f==='attn'&&!S.q&&S.t==='all'?'No replies due, no failing CI, no conflicts.':'Try another filter or clear the search.'}</div>`);
 $('#main').innerHTML=html;wireTimeline();writeHash(push)}

function setFocus(f){S.f=(S.f===f&&f!=='all')?'all':f;render(true);
 const top=$('#sentinel').offsetTop;if(window.scrollY>top)window.scrollTo({top,behavior:'smooth'})}
document.addEventListener('click',e=>{
 const f=e.target.closest('[data-f]');if(f){setFocus(f.dataset.f);return}
 const t=e.target.closest('[data-t]');if(t){S.t=t.dataset.t;render();return}
 const r=e.target.closest('[data-r]');if(r){const id=r.dataset.r;
  if(e.altKey||e.detail>1){solo(id);return}
  if(!S.off.has(id)&&S.off.size===D.repos.length-1){S.off.clear();render();return}
  S.off.has(id)?S.off.delete(id):S.off.add(id);render();return}
 const a=e.target.closest('[data-ra]');if(a){e.preventDefault();if(a.getAttribute('aria-disabled')==='true')return;
  S.off=a.dataset.ra==='all'?new Set():new Set(D.repos.map(r=>r.id));render();return}});
function solo(id){S.off=new Set(D.repos.filter(r=>r.id!==id).map(r=>r.id));render()}
document.addEventListener('dblclick',e=>{const r=e.target.closest('[data-r]');if(r){e.preventDefault();solo(r.dataset.r)}});
document.addEventListener('toggle',e=>{const k=e.target.dataset&&e.target.dataset.k;if(k&&S.f==='all')openState.set(k,e.target.open)},true);
let qt;$('#q').addEventListener('input',e=>{clearTimeout(qt);qt=setTimeout(()=>{S.q=e.target.value.trim();render()},120)});
document.addEventListener('keydown',e=>{const typing=/INPUT|TEXTAREA/.test(document.activeElement.tagName);
 if(e.key==='/'&&!typing){e.preventDefault();$('#q').focus();return}
 if(e.key==='Escape'){if(typing){$('#q').value='';S.q='';$('#q').blur()}else S.f='all';render();return}
 if(typing||e.metaKey||e.ctrlKey||e.altKey)return;
 if(e.key==='0')setFocus('all');const f=FOCUS.find(x=>x.key===e.key);if(f)setFocus(f.id)});
const tip=$('#tip');
document.addEventListener('mouseover',e=>{const el=e.target.closest('[data-tip]');if(!el){tip.classList.remove('on');return}
 tip.innerHTML=el.dataset.tip;tip.classList.add('on')});
document.addEventListener('mousemove',e=>{if(!tip.classList.contains('on'))return;
 const w=tip.offsetWidth;tip.style.left=Math.min(e.clientX+14,innerWidth-w-8)+'px';tip.style.top=(e.clientY+16)+'px'});
document.addEventListener('scroll',()=>tip.classList.remove('on'),{passive:true});
new IntersectionObserver(([en])=>$('#bar').classList.toggle('stuck',!en.isIntersecting)).observe($('#sentinel'));
window.addEventListener('popstate',()=>{readHash();render()});
$('#sub').innerHTML=`by <b>${D.me}</b> · updated ${D.updated_pt}`;
readHash();render();
