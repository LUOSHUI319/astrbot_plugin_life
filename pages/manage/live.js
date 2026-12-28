const Live=(()=>{
const all=s=>Array.from(document.querySelectorAll(s));let theme='light',paused=false,group='全部',query='',viewing='';
const paths={note:'M4 4h16v12H9l-5 4zM8 8h8M8 12h5',news:'M5 4h10l4 4v12H5zM9 11h6M9 15h6M9 7h3',today:'M3 10 12 3l9 7v10H3zM9 20v-6h6v6',plan:'M4 5h16v16H4zM8 3v4m8-4v4M4 10h16M8 14h2m4 0h2m-8 3h2',memory:'M3 4q5-2 9 1 4-3 9-1v16q-5-2-9 1-4-3-9-1zM12 5v16',gallery:'M3 4h18v16H3zM3 17l5-5 4 4 4-6 5 6M8 8h.1',tools:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM17 14v6m-3-3h6',rules:'M3 6h5m4 0h9M3 12h11m4 0h3M3 18h3m4 0h11M8 4v4h4V4zM14 10v4h4v-4zM6 16v4h4v-4z',light:'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5',dark:'M20 14a9 9 0 0 1-10-11A9.4 9.4 0 1 0 20 14Z M18 3v6m-3-3h6',right:'M9 5l7 7-7 7',left:'M15 5l-7 7 7 7',cross:'M6 6l12 12M6 18 18 6',plus:'M12 4v16M4 12h16',pause:'M8 5v14m8-14v14',play:'M6 4v16l13-8Z',expand:'M9 4H4v5m11-5h5v5M9 20H4v-5m11 5h5v-5',pen:'M4 20l1-5L17 3l4 4-12 12zM14 6l4 4M4 21h16',clock:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2',star:'M12 1Q12 11 22 12 12 13 12 23 11 13 2 12 11 11 12 1Z',bell:'M5 16l1-7a6 6 0 0 1 12 0l1 7 2 2H3zM10 21h4',check:'M4 12l5 5L20 6',heart:'M12 21 4 13C-3 5 7 0 12 7 17 0 27 5 20 13Z',search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',music:'M9 17V6l11-3v12M9 17a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0m11-2a3 3 0 1 1-6 0 3 3 0 0 1 6 0',cloud:'M7 18a5 5 0 1 1 0-10 6 6 0 0 1 11 2 4 4 0 0 1 0 8Z',arrow:'M4 12h16m-6-6 6 6-6 6'};
const icon=n=>`<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[n]}"/></svg>`;
const art=id=>`./media/${id}.webp`, photo=id=>images.find(x=>x.id===id), img=(id,cls='',lazy=false)=>`<img ${lazy?'loading="lazy"':''} class="${cls}" alt="${photo(id).caption}" src="${art(id)}">`;
const pill=(s,cls='')=>`<span class="pill ${cls}">${s}</span>`,link=(k,s)=>`<button class="link" data-view="${k}">${s}${icon('right')}</button>`,head=(i,s,a='')=>`<div class="between section-head"><h2 class="section-title">${icon(i)}${s}</h2>${a}</div>`,title=(s,sub,a='')=>`<div class="between title"><div><h1>${s}</h1><p>${sub}</p></div>${a}</div>`,line=(s,v,sub='')=>`<div class="switchline"><div>${s}${sub?`<small>${sub}</small>`:''}</div>${v}</div>`;
const store=(k,v)=>{try{localStorage.setItem('luoshui.'+k,JSON.stringify(v))}catch{}},load=(k,v)=>{try{return JSON.parse(localStorage.getItem('luoshui.'+k))??v}catch{return v}};
const selected={light:load('light','02'),dark:load('dark','01')};
const sets={light:['02','11','56','83','62'],dark:['01','03','18','92','96']};
for(const t in selected)if(!photo(selected[t]))selected[t]=sets[t][0];
const favourites=new Set(load('favourites',[]));
const modal=$('#pop');
function openPanel(s,cls=''){modal.className=cls;$('#panel').innerHTML=`<button class="ico close" aria-label="关闭" data-act="close">${icon('cross')}</button>${s}`;if(!modal.open)modal.showModal();modal.scrollTop=0}
function setTheme(t){theme=t;store('theme',t);document.documentElement.dataset.theme=t;all('.themes button').forEach(b=>b.setAttribute('aria-pressed',b.id===t));$('#profile').innerHTML=img(t==='light'?'04':'10');if($('.hero'))updateCover()}
function status(){document.body.classList.toggle('paused',paused);all('[data-live=pause]').forEach(b=>b.innerHTML=icon(paused?'play':'pause')+(paused?'恢复唤醒':'暂停唤醒'));all('.status').forEach(el=>el.innerHTML='<i class="dot"></i>'+(paused?'唤醒已暂停':'自主唤醒中'))}
function updateCover(){const id=selected[theme],set=sets[theme],idx=set.indexOf(id),hero=$('.hero');hero.querySelector('img').src=art(id);hero.querySelector('img').alt=photo(id).caption;hero.style.setProperty('--y',({'02':13,'01':19,'03':16,'11':19,'56':16,'83':20,'62':18,'18':13,'92':23,'96':18}[id]??(photo(id).ratio<1?11:22))+'%');$('.cover-count').textContent=idx<0?'自选':`0${idx+1} / 05`;$('.expand').dataset.art=id}
function cover(){return `<section class="hero">${img(selected[theme],'heroimg')}<div class="hero-copy"><svg class="stars" viewBox="0 0 600 330" aria-hidden="true"><g fill="currentColor" stroke="none">${[[30,72,6],[348,53,7],[459,120,12],[415,253,5],[18,240,4],[472,281,5],[510,87,4],[155,33,3],[332,171,4]].map(([x,y,r])=>`<path transform="translate(${x} ${y}) scale(${r/10})" d="M0-12Q1-1 9 0 1 1 0 12-1 1-9 0-1-1 0-12"/>`).join('')}</g></svg><div class="date">${esc(state.today)} ${icon('star')} ${weekdayName(state.today)}</div><h1>${esc(displayName)}的日常</h1><p>今天醒来 ${state.today_count||0} 次，留下 ${todayNotes()} 则手札。</p><div class="flex hero-actions">${addBtn}<button class="btn outline" data-note-new="1">${icon('note')}写留言</button><button class="btn outline" data-live="pause"></button><button class="btn outline" data-view="settings" data-tab="rules">${icon('rules')}唤醒设置</button></div></div><button class="expand" aria-label="查看完整封面">${icon('expand')}</button><div class="flex cover-controls"><button data-cover="-1" aria-label="上一张封面">${icon('left')}</button><span class="cover-count"></span><button data-cover="1" aria-label="下一张封面">${icon('right')}</button></div></section>`}
function scene(id,home=false){const a=photo(id);const name=home?a.caption.split('·')[0]:a.caption.replace(/^(横幅封面|不同心情肖像|个人肖像|头像|个人空间)·/,'');return `<button class="scene ${a.ratio<1?'portrait':''}" data-art="${id}">${img(id,'',true)}<span>${name}</span>${icon(favourites.has(id)?'heart':'expand')}</button>`}
const groups=['全部','收藏',...new Set(images.map(x=>x.group))];
const filtered=()=>images.filter(a=>(group==='全部'||group==='收藏'&&favourites.has(a.id)||a.group===group)&&(a.id+a.caption+a.group).includes(query.trim()));
function gallery(){return title('场景图册',`${images.length} 张生活插画　·　打开图片，收藏或设为当前主题的封面`,`<label class="search">${icon('search')}<input id="art-query" type="search" value="${esc(query)}" placeholder="搜索场景或编号" aria-label="搜索场景"></label>`)+`<div class="filters">${groups.map((g,i)=>`<button data-group="${i}" aria-pressed="${group===g}">${g.replace('首页身份与个人空间','个人空间').replace('活动后细节断点','活动片段')}</button>`).join('')}</div><div class="gallery"></div>`}
function gridArt(){const items=filtered();$('.gallery').innerHTML=items.length?items.map(a=>scene(a.id)).join(''):`<div class="card empty">${group==='收藏'&&!query?'还没有收藏。打开一张插画，点一下爱心。':'没找到符合条件的场景。'} <button class="link" data-act="all">查看全部</button></div>`}
let artSet=[];
function viewer(id,init=true){if(init)artSet=(view==='gallery'?filtered():images).map(a=>a.id);viewing=id;const a=photo(id);openPanel(`<div class="viewer"><button class="prev" aria-label="上一张" data-step="-1">${icon('left')}</button>${img(id)}<button class="next" aria-label="下一张" data-step="1">${icon('right')}</button></div><div class="between art-actions"><div><h3>${a.caption}</h3><small>${artSet.indexOf(id)+1} / ${artSet.length}　·　${a.group}</small></div><div class="flex"><button class="ico" id="fav" data-act="fav" aria-label="收藏" aria-pressed="${favourites.has(id)}">${icon('heart')}</button><button class="btn" data-act="set">设为${theme==='light'?'晨光':'星海'}封面</button></div></div>`,'lightbox')}
function step(d){viewer(artSet[(artSet.indexOf(viewing)+d+artSet.length)%artSet.length],false)}
const navKeys={today:'今天',schedule:'日程',journal:'生活记忆',guestbook:'留言板',works:'作品架',wakeLog:'唤醒日志',gallery:'图册',capabilities:'工具',settings:'唤醒设置',changelog:'更新'};
const todayNotes=()=>records('journal').filter(r=>r.payload.day===state.today&&r.payload.source!=='system_fact').length;
const addBtn=`<button class="btn" data-action="new-schedule">${icon('plus')}留个安排</button>`;
const toast=notify;
const profile=()=>state.profile;
/* 2026-12-25：今天页的素材包展示。不另做卡片，沿用原来那条「生活剪影」的四格带，
   只是标题换成包名。assetPacks 有几个包就出几段。 */
function packShowcase(){
 const packs=(typeof assetPacks!=='undefined'&&Array.isArray(assetPacks))?assetPacks:[];
 if(!packs.length)return '';
 return packs.map(p=>{
  const items=(p.items||[]);
  const preview=((p.preview&&p.preview.length?p.preview:items.map(x=>x.id)).slice(0,4)).filter(id=>photo(id));
  return `<section class="gallery-section">${head('gallery',esc(p.name),link('gallery',`全部 ${items.length} 张`))}<div class="strip">${preview.map(id=>scene(id,true)).join('')}</div></section>`;
 }).join('');
}
function today(){
 const rows=state.records.filter(r=>r.kind==='schedule'&&r.payload.day===state.today&&(!r.archived||r.payload.status==='done')&&r.payload.status!=='cancelled').sort((a,b)=>(a.payload.at||'99').localeCompare(b.payload.at||'99'));
 const note=records('journal').filter(r=>r.payload.source!=='system_fact').sort((a,b)=>b.written_at-a.written_at)[0];
 const next=state.next_wake,rt=state.runtime;
 const clock=t=>new Date(t).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',timeZone:profile().timezone});
 const row=r=>`<button class="entry" data-action="detail" data-id="${esc(r.id)}"><time>${esc(r.payload.at||'未定')}</time><span class="point ${r.payload.status==='done'?'done':'next'}"><i></i></span>${img(topicArtwork(r)?.id||'28','thumb')}<span class="grow"><strong>${esc(r.payload.title)}</strong><small>${esc(topicName(r.payload.topic_id))} · ${esc(planTool(r.payload))}</small></span>${pill(planStatus(r.payload.status))}</button>`;
 return cover()+packShowcase()+`<div class="grid home"><section class="card">${head('clock','今日时间线',link('schedule','全部日程'))}<div class="rows">${rows.slice(0,5).map(row).join('')||'<p class="quiet">今天还没有安排，留一点时间让她自己决定。</p>'}</div><div class="live-links">${link('focus','牵挂')}${link('activities','持续活动')}<button class="link" data-view="settings" data-tab="wake">唤醒记录 ›</button></div></section>
 <div class="stack"><button class="card wake" data-view="settings" data-tab="rules"><div><small>${profile().enabled?'下个定时任务':'自主唤醒已暂停'}</small><strong>${next?esc(clock(next.due_at)):'—'}</strong></div><div class="grow"><p>${esc(next?.reason||'暂无定时任务')}</p><small>${next?esc(wakeTime(next.due_at))+' · ':''}${({fixed:'固定时刻',interval:'固定间隔',random:'窗口随机',off:'仅自主'})[profile().wake_mode]||''}</small></div>${icon('right')}</button>
 <button class="card journal" data-view="journal"><div class="journal-art">${img('92')}<span class="label">${icon('pen')} 最新手札</span></div><div class="journal-copy"><p>${note?esc(note.payload.text.slice(0,100)):'写下第一则手札后，就能在这里读到。'}</p><div class="between"><span>${note?esc(wakeTime(note.written_at))+' · '+source(note):''}</span><span class="link">生活记忆 ${icon('arrow')}</span></div></div></button></div></div>
`;
}
let selectedNote='',bookPage=0;
function resetSelection(id=''){selectedNote=id||'';bookPage=0}
const shortText=(v,n=23)=>{const text=String(v||'').trim().replace(/\s+/g,' ');return text.length>n?text.slice(0,n)+'…':text};
const clockText=ms=>ms?new Date(ms).toLocaleTimeString('zh-CN',{timeZone:state.profile.timezone,hour:'2-digit',minute:'2-digit'}):'';
function picture(r){
 const p=r.payload,subject=[p.title,p.text,p.topic_id,p.topic,p.tool,p.action_id,topicName(p.topic_id||p.topic)].join(' ');
 const options=[[/星空|观星|猎户|宇宙|space/i,'01'],[/雪天|下雪/,'92'],[/围棋|\bgo\b/,'43'],[/钢琴/,'58'],[/唱歌|sing/i,'35'],[/音乐|唱片|歌单|music|listen/i,'34'],[/小说|阅读|一本书|书签|novel/i,'11'],[/运动|羽毛球|badminton/i,'46'],[/散步|城市|city/i,'53'],[/游戏|game/i,'37'],[/视频|video/i,'24'],[/绘画|画画|draw/i,'56'],[/搜索|search/i,'28'],[/料理|cooking/i,'88'],[/咖啡/,'83']];
 return options.find(([re])=>re.test(subject))?.[1]||['02','11','62','79','83','95','03','30'][Array.from(r.id).reduce((s,ch)=>s+ch.charCodeAt(0),0)%8];
}
const filterTabs=items=>`<div class="lj-filter">${Object.entries(items).map(([key,label])=>`<button type="button" data-filter="${key}" aria-pressed="${activeFilter===key}">${label}</button>`).join('')}</div>`;
const findBox=label=>`<label class="lj-find">${icon('search')}<input id="search" type="search" aria-label="${label}" value="${esc(search)}" placeholder="${label}"></label>`;
function schedule(){
 const day=state.today,allPlans=state.records.filter(r=>r.kind==='schedule');
 const filters={all:'全部',planned:'待开始',deferred:'已搁置',done:'已完成',cancelled:'已取消',archived:'已归档'};
 const filtered=allPlans.filter(r=>{
  if(activeFilter==='archived'? !r.archived:activeFilter==='done'? r.payload.status!=='done':r.archived||(activeFilter!=='all'&&activeFilter!==r.payload.status))return false;
  const p=r.payload;return [p.title,p.note,p.how,topicName(p.topic_id),planTool(p)].join(' ').toLowerCase().includes(search.trim().toLowerCase());
 });
 const days=new Map();for(const r of filtered){const d=r.payload.day;if(!days.has(d))days.set(d,[]);days.get(d).push(r)}
 const visible=Array.from(days.keys()).filter(d=>!scheduleDay||d===scheduleDay).sort((a,b)=>a<day&&b<day?b.localeCompare(a):a<day?1:b<day?-1:a.localeCompare(b));
 const list=visible.map(d=>{
  const rows=days.get(d).sort((a,b)=>(a.payload.at||'99').localeCompare(b.payload.at||'99'));
  return `<section class="card lj-day">${head('clock',d===day?'今日时间线':d===addDays(day,1)?'明天的安排':dateText(d),`<small>${weekdayName(d)} · ${rows.length} 件</small>`)}<div class="rows">${rows.map(r=>{
    const p=r.payload,done=p.status==='done',next=p.status==='planned'&&p.at&&d>=day;
    return `<button class="entry" data-action="detail" data-id="${esc(r.id)}"><time>${esc(p.at||'未定')}</time><span class="point ${done?'done':next?'next':''}"><i></i></span>${img(picture(r),'thumb',true)}<span class="grow" data-status="${esc(planStatus(p.status))}"><strong>${esc(p.title)}</strong><small>${esc(topicName(p.topic_id))} · ${esc(planTool(p))} · ${p.minutes} 分钟</small></span>${pill(esc(planStatus(p.status)),done?'green':next?'gold':'gray')}</button>`;
  }).join('')}</div></section>`;
 }).join('');
 const focusList=focusRows().filter(r=>r.kind==='journal'&&['open','waiting'].includes(focusOf(r).mode));
 const pending=allPlans.filter(r=>!r.archived&&r.payload.status==='planned'&&r.payload.day===day).length;
 return `<div class="lj-page">${title('日程与牵挂',`${dateText(day)}　·　${weekdayName(day)}　·　今天还有 ${pending} 件待办`,addBtn)}
 <div class="grid sched-grid"><div class="stack sched-pane"><div class="lj-filters">${filterTabs(filters)}${findBox('搜索日程或主题')}</div>
 ${scheduleDay?`<div class="between"><b>${dateText(scheduleDay)}</b><button class="link" data-action="sched-day" data-day="">查看全部日期</button></div>`:''}
 <div class="sched-scroll">${list||`<section class="card lj-empty">${img('02','inset')}<h2>${search||activeFilter!=='all'?'没有匹配的日程':'这段时间还空着'}</h2><p class="muted">${scheduleDay?'可以换个日期，或给这一天留个安排。':'换个筛选条件，或留点时间让她自己决定。'}</p>${addBtn}</section>`}</div></div>
 <aside class="stack"><section class="card lj-care">${head('heart','还惦记着',link('focus','查看牵挂'))}${img(focusList.length?picture(focusList[0]):'58','inset')}
 ${focusList.slice(0,3).map(r=>`<button class="lj-wish" data-action="focus" data-id="${esc(r.id)}"><strong>${esc(shortText(focusText(r),54))}</strong><small>${focusOf(r).resume_ms?esc(wakeTime(focusOf(r).resume_ms))+' 后再看':'来自 '+dateText(r.payload.day)+' 的手札'}</small></button>`).join('')||'<p class="muted">手札里想继续的事会留在这里。</p>'}<div class="between lj-tail">${link('activities','持续活动')}${link('journal','翻看手札')}</div></section>
 <section class="card lj-calendar">${calendarPane(calMonth||monthKey(scheduleDay||day),day,scheduleDay,d=>days.get(d)?.length||0)}</section></aside></div></div>`;
}
/* 2026-12-25：手札的附件。位置由写手札的人自己定：
   {{1}} 单独占一行＝整段的大图；跟在句子后面＝贴在一侧、文字绕着走的小图；
   {{1,2}} 写在同一处＝两张并排。不写标记就按顺序排在正文最后。 */
function noteSrc(m){
 /* 手札附件现在在插件数据目录里，不走页面相对路径：
    bootstrap 会给一个 journal_media 前缀（面板模式是 …/extensions/<插件>/api/journal-media/，
    独立预览是 /api/journal-media/），拿不到才退回旧路径。 */
 const name=String((m&&m.src)||'').split('/').pop();
 const base=(typeof boot!=='undefined'&&boot&&boot.journal_media)||'/api/journal-media/';
 return base+encodeURIComponent(name);
}
/* 图片怎么进页面
   独立预览：直接 <img src="/api/journal-media/名字"> 就行。
   面板：插件页被塞在 sandbox iframe 里（只有 allow-scripts，没有 allow-same-origin），
   页面是不透明源，<img> 直连插件接口带不上登录态 —— 401 回来再被浏览器按 ORB 一挡，
   图上就是一块黑。所以面板模式下内容走 bridge 的 apiGet（父窗口有登录态），
   拿回 data: URL 存进缓存，再塞给 <img data-media="…">。 */
const mediaCache=new Map(),mediaPending=new Map();
const inPanel=()=>typeof getBridge==='function'&&!!getBridge();
function mediaSrc(src){           /* 能立刻写进 src 的值；面板模式下先是空，等 hydrateMedia 填 */
 const key=String(src||'');
 if(!key)return '';
 return mediaCache.get(key)||(inPanel()?'':noteSrc({src:key}));
}
function loadMedia(src){
 const key=String(src||'');
 if(!key)return Promise.resolve('');
 if(mediaCache.has(key))return Promise.resolve(mediaCache.get(key));
 if(mediaPending.has(key))return mediaPending.get(key);
 const p=api('/media-data',{src:key})
  .then(r=>{const d=(r&&r.data)||'';if(d)mediaCache.set(key,d);mediaPending.delete(key);return d})
  .catch(()=>{mediaPending.delete(key);return ''});
 mediaPending.set(key,p);
 return p;
}
function hydrateMedia(root){
 const scope=root&&root.querySelectorAll?root:document;
 scope.querySelectorAll('img[data-media]').forEach(img=>{
  const key=img.dataset.media;if(!key)return;
  const ready=u=>{if(u&&img.getAttribute('src')!==u){img.src=u;const a=img.closest('a[data-media-link]');if(a)a.href=u}};
  const hit=mediaCache.get(key);
  if(hit)return ready(hit);
  if(!inPanel())return ready(noteSrc({src:key}));
  loadMedia(key).then(ready);
 });
}
function noteGrow(m){return (m&&m.w&&m.h)?(m.w/m.h).toFixed(3):'1'}
function noteItem(m,mode){
 if(!m)return '';
 if(m.type==='image'){
  const key=String(m.src||''),src=mediaSrc(key)||noteSrc(m),cap=m.caption?`<span class="note-cap">${esc(m.caption)}</span>`:'';
  const pic=`<a href="${esc(src)}" data-media-link="${esc(key)}" target="_blank" rel="noopener"><img loading="lazy" data-media="${esc(key)}" src="${esc(src)}" alt="${esc(m.caption||'手札配图')}"></a>`;
  return mode==='float'?`<span class="note-float-item">${pic}${cap}</span>`
   :`<figure class="note-fig-item" style="flex-grow:${noteGrow(m)}">${pic}${cap}</figure>`;
 }
 if(m.type==='video'){
  const src=noteSrc(m),cap=m.caption?`<span class="note-cap">${esc(m.caption)}</span>`:'';
  return `<figure class="note-fig-item note-fig-video"><video controls preload="metadata" playsinline src="${esc(src)}"></video>${cap}</figure>`;
 }
 if(m.type==='link'){
  let host='';try{host=new URL(m.url).host}catch{}
  const label=esc(m.title||String(m.url||'').replace(/^https?:\/\//,'').slice(0,60));
  return `<a class="note-link" href="${esc(m.url||'#')}" target="_blank" rel="noopener noreferrer"><span>${label}</span><small>${esc(host)}</small></a>`;
 }
 return '';
}
/* 标记是不是单独占一行（前面到行首、后面到行尾都是空白） */
function noteAlone(text,i,len){
 const before=text.slice(0,i),after=text.slice(i+len);
 const lb=before.slice(before.lastIndexOf('\n')+1),nl=after.indexOf('\n');
 const la=nl<0?after:after.slice(0,nl);
 return !lb.trim()&&!la.trim();
}
function noteSplit(text,items){
 const re=/\{\{\s*([0-9]+(?:\s*[,，]\s*[0-9]+)*)\s*\}\}/g;
 const parts=[],used=new Set();let last=0,m;
 while((m=re.exec(text))){
  const idxs=[...new Set(String(m[1]).split(/[,，]/).map(s=>Number(s.trim())-1))]
   .filter(i=>i>=0&&i<items.length&&!used.has(i));
  const before=text.slice(last,m.index);
  if(!idxs.length){if(before)parts.push({text:before});last=m.index+m[0].length;continue}
  if(before)parts.push({text:before});
  const block=noteAlone(text,m.index,m[0].length)||idxs.some(i=>items[i].type!=='image');
  parts.push({group:idxs.map(i=>items[i]),block});
  idxs.forEach(i=>used.add(i));last=m.index+m[0].length;
 }
 if(last<text.length)parts.push({text:text.slice(last)});
 const rest=items.map((_,i)=>i).filter(i=>!used.has(i));
 if(rest.length)parts.push({group:rest.map(i=>items[i]),block:true});
 return parts;
}
function noteBody(p,cls='prose'){
 const items=Array.isArray(p.media)?p.media:[],text=String(p.text||'');
 let out='',buffer='',floated=false;
 const flush=()=>{const t=buffer.replace(/^\n+|\n+$/g,'');if(t)out+=`<p class="${cls}">${t}</p>`;buffer=''};
 const blocks=items.length?noteSplit(text,items):[{text}];
 for(const part of blocks){
  if(!part.group){buffer+=esc(String(part.text||''));continue}
  if(part.block){
   flush();
   out+=part.group.length===1
    ?`<div class="note-fig">${noteItem(part.group[0],'block')}</div>`
    :`<div class="note-fig-row">${part.group.map(x=>noteItem(x,'block')).join('')}</div>`;
  }else{
   buffer+=`<span class="note-float">${part.group.map(x=>noteItem(x,'float')).join('')}</span>`;
   floated=true;
  }
 }
 flush();
 if(floated)out+='<span class="note-clear"></span>';
 return out;
}
function journal(){
 const pool=state.records.filter(r=>r.kind==='journal'&&(activeFilter==='archived'?!!r.archived:!r.archived)&&(activeFilter==='all'||activeFilter==='archived'||activeFilter===r.payload.level));
 const needle=search.trim().toLowerCase();
 const notes=pool.filter(r=>{const p=r.payload;return (!journalDate||journalDate===p.day)&&[p.text,p.unfinished,p.tool,topicName(p.topic)].join(' ').toLowerCase().includes(needle)})
  .sort((a,b)=>b.payload.day.localeCompare(a.payload.day)||b.written_at-a.written_at);
 let index=notes.findIndex(r=>r.id===selectedNote);if(index<0)index=0;
 const r=notes[index];selectedNote=r?.id||'';bookPage=Math.floor(index/8);
 const jump=(i,label)=>`<button class="link" data-read="${esc(notes[i]?.id||'')}" ${notes[i]?'':'disabled'}>${label}</button>`;
 const book=notes.slice(bookPage*8,bookPage*8+8).map(n=>`<button class="note-btn ${r===n?'active':''}" aria-pressed="${n===r}" data-read="${esc(n.id)}">${img(picture(n),'',true)}<span class="grow"><strong>${esc(shortText(n.payload.text,26))}</strong><small>${dateText(n.payload.day)} · ${clockText(n.written_at)} · ${esc(labels[n.payload.level])}${(n.payload.media||[]).length?' · 附件'+n.payload.media.length:''}</small></span>${icon('right')}</button>`).join('');
 let pane=`<article class="card lj-empty">${img('11','inset')}<h2>${needle||journalDate||activeFilter!=='all'?'没有匹配的手札':'还没有手札'}</h2><p class="muted">${needle||journalDate||activeFilter!=='all'?'换个日期、分类或关键词试试。':'生活中想记住的事，会出现在这里。'}</p><button class="btn outline" data-view="journal">查看全部</button></article>`;
 if(r){
  const p=r.payload,id=picture(r),topic=p.topic?topicName(p.topic):'',stamp=dateText(p.day);
  const chips=[topic?labels[p.level]:'',p.importance?'重要度 '+p.importance+' / 5':'',p.tool?String(p.tool).split(',').map(t=>state.catalog.find(c=>c.id===t.trim())?.name||t).join('、'):'',r.archived?'已归档':''].filter(Boolean);
  pane=`<article class="card reading lj-reader"><button class="reader-cover" data-art="${id}" aria-label="放大场景插画">${img(id)}${icon('expand')}</button>
   <div class="inner"><div class="between"><h2>${esc(topic||labels[p.level])}</h2><small>${index+1} / ${notes.length}</small></div>
   <p class="byline">${esc(source(r))}　·　${stamp} ${clockText(r.written_at)}　·　第 ${r.revision} 版</p>
   <div class="lj-tags">${chips.map(c=>pill(esc(c))).join('')}</div>${noteBody(p,'prose')}
   ${p.unfinished?`<div class="hint"><b>还想继续</b><p>${esc(p.unfinished)}</p>${!r.archived?button('focus','调整牵挂',r.id):''}</div>`:''}
   <div class="lj-ops">${r.archived?button('restore','恢复',r.id):button('edit','修改',r.id)}${button('history','修订记录',r.id)}${!r.archived&&p.source==='bot_note'&&state.runtime.peer_enabled?button('diary-grant',state.diary_grants.includes(r.id)?'撤回日记授权':'授权从绫日记',r.id):''}${!r.archived?button('archive','归档',r.id):''}</div>
   <div class="between bottom">${jump(index-1,'‹ 上一则')}${jump(index+1,'下一则 ›')}</div></div></article>`;
 }
 const sync=state.collab||{},connected=!!sync.connected,grant=r&&state.diary_grants.includes(r.id);
 return `<div class="lj-page">${title('生活记忆',`${journalDate?dateText(journalDate):'全部日期'}　·　${notes.length} 则手札`,`<button class="btn" data-action="new-journal">${icon('pen')}写一则记忆</button>`)}
 <div class="lj-filters">${filterTabs({all:'全部',note:'随记',event:'一件事',day:'一天',archived:'已归档'})}<div class="flex">${findBox('搜索正文、主题或工具')}<input aria-label="按日期筛选" id="journal-date" type="date" value="${esc(journalDate)}">${journalDate?'<button class="link" data-action="journal-day" data-day="">清除日期</button>':''}</div></div>
 <div class="grid lj-books">${pane}<aside class="stack"><section class="card lj-book">${head('memory','手札目录',`<small>${notes.length} 则</small>`)}${book||'<p class="muted">暂无记录</p>'}
 ${notes.length>8?`<div class="between lj-tail">${jump(bookPage*8-8,'上一页')}<small>${bookPage+1} / ${Math.ceil(notes.length/8)}</small>${jump(bookPage*8+8,'下一页')}</div>`:''}</section>
 <section class="card lj-peer">${head('star','记忆与对话',`<button class="link" data-view="settings" data-tab="peer">协作设置 ›</button>`)}${line('从绫同步',pill(!state.runtime.peer_enabled?'未开启':!connected?'未连接':!sync.persona_match?'人格不一致':sync.error?'同步异常':sync.enabled?'已开启':'已关闭'))}${line('聊天召回',connected?(sync.inject?'已开启':'已关闭'):'未知')}${line('本版日记授权',grant?'已授权':'未授权')}${sync.last_sync?`<p class="muted">最近同步 ${esc(wakeTime(sync.last_sync*1000))}</p>`:''}</section></aside></div></div>`;
}
let focusPage=0,activityFilter='all',activityPage=0,decisionPage=0;
const batchSize=8;
function pager(kind,page,count,size=batchSize){
 const total=Math.ceil(count/size);if(total<2)return '';
 return `<div class="between lj-tail"><button class="link" data-turn="${kind}" data-page-index="${page-1}" ${page===0?'disabled':''}>‹ 上一页</button><small>第 ${page+1} / ${total} 页</small><button class="link" data-turn="${kind}" data-page-index="${page+1}" ${page+1>=total?'disabled':''}>下一页 ›</button></div>`;
}
function focus(){
 const items=focusRows(),needle=search.trim().toLowerCase();
 const categories={all:'全部',...focusNames};
 const filters=Object.fromEntries(Object.entries(categories).map(([k,v])=>[k,`${v} · ${items.filter(r=>k==='all'||focusOf(r).mode===k).length}`]));
 const rows=items.filter(r=>(activeFilter==='all'||focusOf(r).mode===activeFilter)&&(!focusDayPick||focusDayOf(r)===focusDayPick)&&focusText(r).toLowerCase().includes(needle));
 focusPage=Math.min(focusPage,Math.max(0,Math.ceil(rows.length/batchSize)-1));
 const list=rows.slice(focusPage*batchSize,(focusPage+1)*batchSize).map(r=>{
  const f=focusOf(r),date=f.resume_ms?`${wakeTime(f.resume_ms)} 后再看`:dateText(r.payload.day);
  return `<button class="lp-row" data-action="focus" data-id="${esc(r.id)}">${img(picture(r),'',true)}<span><strong>${esc(focusText(r))}</strong><small>${r.kind==='journal'?'生活记忆':'日程'} · ${esc(date)}</small></span>${pill(focusNames[f.mode],f.mode==='waiting'?'gold':f.mode==='open'?'':'gray')}${icon('right')}</button>`;
 }).join('');
 const interests=state.interests||[],drafts=state.drafts||[];
 return `<div class="lj-page lp-page">${title('牵挂','决定下次醒来时要想起什么，已有的闹钟和日程保持不变。',`<button class="btn" data-action="new-journal">${icon('pen')}写一则记忆</button>`)}
 <div class="grid"><section class="card lp-focus">${filterTabs(filters)}<div class="lp-search">${findBox('搜索牵挂')}<input id="lp-date" type="date" aria-label="按日期查看牵挂" value="${esc(focusDayPick)}">${focusDayPick?'<button class="link" data-action="focus-day" data-day="">全部日期</button>':''}</div>
 ${list||'<p class="quiet">没有符合条件的牵挂。</p>'}${pager('focus',focusPage,rows.length)}</section>
 <aside class="stack"><section class="card">${head('heart','自己选择的兴趣')}${img('58','inset')}${interests.map(i=>line(esc(i.title),pill(({like:'喜欢',curious:'好奇',pause:'暂时放下'})[i.affinity]||'关注'),esc(i.reason))).join('')||'<p class="muted">记录兴趣后，这里会显示她想继续探索的主题。</p>'}</section>
 <section class="card">${head('pen','作品架',pill(`${drafts.length} 份`))}${drafts.map(d=>`<div class="lp-draft"><h3>${esc(d.title)}</h3><p>${esc(d.preview)}</p><div class="between"><small>第 ${d.version} 版</small>${button('draft-history','全文与版本',d.title)}</div></div>`).join('')||'<p class="muted">还没有保存的草稿。</p>'}</section></aside></div></div>`;
}
function checkpoint(raw){
 let info;try{info=typeof raw==='string'?JSON.parse(raw):raw}catch{info=raw}
 if(!info||typeof info==='object'&&!Object.keys(info).length)return '';
 const cp=info.checkpoint||info,stats=cp.result,days=stats?.journal_day_range;
 const summary=[cp.progress,cp.summary,cp.note,cp.reason].find(t=>typeof t==='string'&&t.trim());
 const text=summary||(stats?.journal_entries!=null?`已整理 ${stats.journal_entries} 条手札${days?.[0]?'，覆盖 '+days[0]+' 至 '+days[1]:''}。`:cp.plan?.adapter==='journal_index'?'已准备整理手札索引。':'已保存活动断点。');
 return `<div class="lp-check"><p>${esc(text)}</p><details><summary>查看断点数据</summary><pre>${esc(JSON.stringify(info,null,2))}</pre></details></div>`;
}
async function activities(){
 const [one,two]=await Promise.allSettled([api('/activities'),api('/activity-decisions')]);
 const rows=one.value||[],decisions=two.value||[];
 const labels={ready:'待开始',running:'进行中',paused:'已暂停',review:'待复核',completed:'已完成',abandoned:'已放弃'};
 const actions={ready:[['start','开始']],running:[['checkpoint','保存断点'],['pause','暂停'],['complete','完成']],paused:[['resume','恢复至复核'],['abandon','放弃']],review:[['continue','确认继续'],['complete','确认完成'],['abandon','放弃']]};
 const selectedRows=rows.filter(a=>activityFilter==='all'||a.state===activityFilter);
 activityPage=Math.min(activityPage,Math.max(0,Math.ceil(selectedRows.length/batchSize)-1));
 decisionPage=Math.min(decisionPage,Math.max(0,Math.ceil(decisions.length/4)-1));
 const cards=selectedRows.slice(activityPage*batchSize,(activityPage+1)*batchSize).map(a=>`<article class="card lp-activity"><div class="between">${pill(labels[a.state]||esc(a.state),a.state==='completed'?'green':a.state==='review'?'gold':'')}${button('activity-history','查看记录',a.id)}</div><h2>${esc(a.title)}</h2><small>第 ${a.revision} 版 · 更新于 ${esc(wakeTime(a.updated_ms))}</small>${checkpoint(a.checkpoint)}<div class="lp-actions">${(actions[a.state]||[]).map(([key,name])=>`<button class="button secondary small" data-action="activity-${key}" data-id="${esc(a.id)}" data-revision="${a.revision}">${name}</button>`).join('')}</div></article>`).join('');
 const decisionsList=decisions.slice(decisionPage*4,decisionPage*4+4).map(d=>`<article class="lp-draft"><small>${esc(wakeTime(d.created_ms))} · ${d.choice==='skip'?'跳过':d.choice==='create'?'新建':'继续'}</small><h3>${d.choice==='skip'?'这次先休息':esc(rows.find(a=>a.id===d.activity_id)?.title||'历史活动')}</h3>${d.reason?`<p>${esc(d.reason)}</p>`:''}</article>`).join('');
 const error=r=>r.status==='rejected'?`<p role="alert">${esc(r.reason?.message||'读取失败，请刷新重试')}</p>`:'';
 return `<div class="lj-page lp-page">${title('持续活动','把需要分几次做完的事留在这里，随时查看进度和断点。')}
 <div class="grid"><div class="stack"><section class="card lp-create">${head('plus','新建一件事')}<form id="activity-create-form"><input name="title" aria-label="活动名称" maxlength="100" required placeholder="例如，整理一份阅读清单"><button class="btn" type="submit">登记活动</button><p id="activity-error" role="alert"></p></form><p class="muted">登记只保存活动，不会立即调用模型或工具。</p></section>
 <div class="lj-filter">${Object.entries({all:'全部',...labels}).map(([k,v])=>`<button type="button" data-progress="${k}" aria-pressed="${activityFilter===k}">${v}</button>`).join('')}</div>
 ${error(one)||cards||'<section class="card">暂无符合条件的活动。</section>'}${pager('activity',activityPage,selectedRows.length)}</div>
 <aside class="card lp-choices">${head('star','最近的自主选择')}${img('32','inset')}${error(two)||decisionsList||'<p class="muted">还没有自主选择记录。</p>'}${pager('decisions',decisionPage,decisions.length,4)}</aside></div>
 <dialog id="activity-history-dialog" class="activity-history-dialog"><div class="dialog-head"><h2>变更记录</h2><button class="icon-button" data-close="activity-history-dialog" aria-label="关闭">×</button></div><ol id="activity-history-items"></ol></dialog></div>`;
}
function peer(){
 const a=state.collab||{}, rt=state.runtime;
 return `<section class="setting-panel">${head('memory','从绫协作')}${line('当前独处人格',esc(state.persona||'暂未解析'))}${line('生活导出',rt.peer_enabled?'已开启':'已关闭')}${line('从绫连接',a.connected?(a.persona_match?'人格匹配':'人格不一致'):'未连接')}${line('从绫自动同步',a.connected?(a.enabled?'已开启':'已关闭'):'未知')}${line('聊天召回',a.connected?(a.inject?'已开启':'已关闭'):'未知')}${line('私人日记',a.connected?(a.diary?'按条授权':'已关闭'):'未知')}${line('睡眠状态',esc(a.rest?.mode||'未接入'))}${line('最近同步',a.last_sync?esc(wakeTime(a.last_sync*1000)):'暂无')}${a.error?`<p>${esc(a.error)}</p>`:''}
 <p>生活保存手札原文，从绫保存副本。聊天召回和私人日记引用由从绫单独设置。</p>
 ${state.unassigned?`<p>有 ${state.unassigned} 条旧手札没有人格记录。只在确认它们属于当前人格时认领。</p><button data-live="assign" class="btn outline">将旧手札归给当前人格</button>`:''}</section>`;
}
const input=(label,k,value,type='number',more='')=>`<label>${label}<input name="${k}" type="${type}" value="${esc(value)}" ${more}></label>`;
function rules(){
 const p=profile(),s=p.wake_spec,r=state.runtime,opts=(r.admins||[]).map(a=>[a.umo,a.umo]);
 // 2026-12-25：独处引导并进来了，在唤醒设置里切成两个小板块
 const bar=`<div class="subtabs rulestabs" role="tablist" aria-label="唤醒设置分区">${[['base','基础唤醒'],['guidance','独处引导'],['files','文件修改']].map(([k,label])=>`<button type="button" role="tab" class="subtab ${rulesTab===k?'is-active':''}" aria-selected="${rulesTab===k}" data-action="rule-tab" data-rule-tab="${k}">${label}</button>`).join('')}</div>`;
 if(rulesTab==='guidance')return bar+`<div class="subtab-panel">${guidancePanel(p)}</div>`;
 if(rulesTab==='files')return bar+`<div class="subtab-panel">${filesPanel(p)}</div>`;
 return bar+`<div class="grid"><form class="card" id="life-rules">${head('clock','基础唤醒',`<span class="status pill"></span>`)}
 <div class="tabs">${[['fixed','固定时刻'],['interval','固定间隔'],['random','窗口随机'],['off','仅自主']].map(([k,v])=>`<button type="button" data-rule="${k}" aria-pressed="${p.wake_mode===k}">${v}</button>`).join('')}</div>
 <div data-for="fixed">${input('固定时刻（逗号分隔）','times',(s.times||['09:00','15:00','21:00']).join(', '),'text')}</div>
 <div class="fields" data-for="interval random">${input('窗口开始','start',s.start||'00:00','time')}${input('窗口结束（不含）','end',s.end||'00:00','time')}</div>
 <div data-for="interval">${input('间隔（分钟）','minutes',s.minutes||90)}</div>
 <div class="fields" data-for="random">${input('窗口内醒来次数','count',s.count||3)}${input('最短间隔（分钟）','gap',s.gap||5)}</div>
 <p class="muted" data-for="interval random">结束时间不晚于开始时，窗口延续到次日。起止相同表示全天。</p>
 <p class="muted" data-for="off">关闭普通自主唤醒。日程、自建闹钟和管理员提醒照常保留。</p>
 <div class="fields">${input('安静时段开始','quiet_start',p.quiet_start,'time')}${input('安静时段结束','quiet_end',p.quiet_end,'time')}</div>
 ${r.mode==='host'?`${select('管理员唤醒会话','owner', [['','保留当前会话'],...opts],r.owner_umo)}<small>当前 ${esc(r.owner_umo||'未设置')} · ${esc(state.persona||'默认人格')}</small>
 ${line('独处外部工具',`<input type="checkbox" class="switch" name="solo_tools" aria-label="独处外部工具" ${r.solo_tools?'checked':''}>`)}
 <small>关闭后仍可安排日程、写手札、保存作品。以下设置仅在开启时生效。</small>
 ${line('内置网页搜索',`<input type="checkbox" class="switch" name="solo_search" aria-label="内置网页搜索" ${r.search?'checked':''}>`)}
 ${input('允许打开的工具编号','solo_tool_allow',r.tool_allow||'','text','maxlength="1024" placeholder="例如 p:draw,p:vision"')}
 <small>用逗号分隔。留空 = 已接入的全部授权；填了才只开放这些。搜索包 t:search 还需打开上面的内置搜索。保存后此处优先于插件配置。</small>
 ${line('与从绫协作',`<input type="checkbox" class="switch" name="peer" aria-label="与从绫协作" ${r.peer_enabled?'checked':''}>`)}`:''}
 <div class="fields">${input('单轮最长分钟（0 为办完就收）','awake_minutes',p.awake_minutes)}${input('每日调用上限','max_calls',p.max_calls)}</div><p class="muted">模型与工具分别计次。更多预算和时区见「一天的边界」。</p>
 <div class="live-links"><button class="btn" type="submit">保存规则</button><button type="button" class="btn outline" data-live="pause"></button></div></form>
 <div class="stack"><section class="card">${img('63','inset')}${head('plan','排程预览')}<div id="forecast" aria-live="polite"></div></section><section class="card">${head('star','完全自主')}${line('今日调用',`${state.budget.used_calls||0} / ${p.max_calls}`)}${line('额外唤醒',`${state.budget.extra_wakes||0} / ${p.max_wakes}`)}${line('生活时区',esc(p.timezone))}<div class="live-links">${button('wake','设个闹钟')}<button class="btn outline" data-live="now" type="button">管理员现在叫醒</button></div></section></div></div>`;
}
function hookRules(){
 const form=$('#life-rules');if(!form)return;let seq=0,timer;
 function body(){const v=Object.fromEntries(new FormData(form)),m=form.querySelector('[aria-pressed=true][data-rule]').dataset.rule;
 const wake_spec=m==='fixed'?{times:v.times.split(/[,，]/).map(t=>t.trim()).filter(Boolean)}:m==='off'?{}:{start:v.start,end:v.end,...(m==='random'?{count:+v.count,gap:+v.gap}:{minutes:+v.minutes})};
 const patch={wake_mode:m,wake_spec,quiet_start:v.quiet_start,quiet_end:v.quiet_end,awake_minutes:+v.awake_minutes,min_online_minutes:0,max_calls:+v.max_calls};
 if(state.runtime.mode==='host')patch.runtime={solo_tools:!!v.solo_tools,solo_search:!!v.solo_search,solo_tool_allow:(v.solo_tool_allow||'').trim(),use_congling:!!v.peer,...(v.owner?{owner_umo:v.owner}:{})};
 return {patch,expected_revision:state.profile.revision,op_id:op()}}
 function update(){const id=++seq,data=body(),out=$('#forecast');form.querySelectorAll('[data-for]').forEach(el=>el.hidden=!el.dataset.for.split(' ').includes(data.patch.wake_mode));clearTimeout(timer);timer=setTimeout(async()=>{try{const result=await api('/forecast',data);if(seq!==id)return;const n=(result.windows[0]&&result.windows[0].times||[]).length;out.innerHTML=result.windows.map(w=>`<b>${esc(w.day)} · ${w.times.length} 次</b><div class="times">${w.times.map(t=>`<span>${esc(wakeTime(t))}</span>`).join('')}</div>`).join('')+(n>20?`<p class="muted" role="alert">⚠ 今日预计自主唤醒 ${n} 次，频率较高，可能产生较多 Token 消耗。</p>`:`<p class="muted">今日预计自主唤醒 ${n} 次。</p>`)+'<p class="muted">以上为完整时间窗口，包含今天已过去的时间。日程和自建闹钟另计。</p>'}catch(e){if(id===seq)out.textContent=e.message}},170)}
 form.onclick=e=>{const b=e.target.closest('[data-rule]');if(b){form.querySelectorAll('[data-rule]').forEach(x=>x.setAttribute('aria-pressed',x===b));update()}};form.oninput=update;
 form.onsubmit=async e=>{e.preventDefault();const b=form.querySelector('[type=submit]');b.disabled=true;try{await api('/config',body());await reload();notify('唤醒规则已保存')}catch(e){notify(e.message)}finally{b.disabled=false}};update();
}
function stash(){if(!bindState)return;const b=bindState;if($('#bind-flow'))b.flow=$('#bind-flow').value;if($('#bind-provider'))b.api.provider_id=$('#bind-provider').value;if($('#bind-url'))Object.assign(b.api,{base_url:$('#bind-url').value,model:$('#bind-model').value});if($('[data-bind-tool]'))b.picked=all('[data-bind-tool]:checked').map(x=>x.dataset.bindTool)}
function themeChange(t){setTheme(t);document.body.dataset.theme=t==='dark'?'night':'dusk';document.body.dataset.skin=t;try{localStorage.setItem('life-theme',document.body.dataset.theme)}catch{}}
function beforeRender(){paused=!profile().enabled;const page=['focus','activities'].includes(view)?'schedule':view;all('nav button').forEach(b=>b.setAttribute('aria-current',b.dataset.view===page?'page':'false'));if(['focus','activities'].includes(view)&&$('.lp-page'))$('#main').insertAdjacentHTML('afterbegin',`<div class="lp-nav">${[['schedule','日程'],['focus','牵挂'],['activities','持续活动']].map(([k,v])=>`<button data-view="${k}" aria-pressed="${view===k}">${v}</button>`).join('')}</div>`)}
function afterRender(){status();hydrateMedia();if(view==='today')updateCover();if(view==='gallery')gridArt();if(view==='settings')hookRules();
 if(view==='today'&&$('.journal'))$('.journal').dataset.noteId=records('journal').filter(r=>r.payload.source!=='system_fact').sort((a,b)=>b.written_at-a.written_at)[0]?.id||'';
 if(view==='focus')$('#lp-date').onchange=e=>{focusDayPick=e.target.value;focusPage=0;render()};
 if(view==='capabilities'){
 const box=$('.cap-grid');const cards=Array.from(box.children);const filters=document.createElement('div');filters.className='live-links';box.before(filters);
 for(const k of ['all','bound','pending','broken','unbound']){const b=document.createElement('button');b.className='cap-filter-live';b.textContent=(k==='all'?'全部':capTag({state:k}).text)+' '+state.catalog.filter(c=>k==='all'||c.state===k).length;b.onclick=()=>{cards.forEach(c=>c.hidden=k!=='all'&&!c.classList.contains('is-'+k));Array.from(filters.children).forEach(el=>el.setAttribute('aria-pressed',el===b))};filters.append(b)}filters.firstChild.click();
 const foot=$('#bind-dialog .dialog-actions');if(!$('#live-unbind'))foot.insertAdjacentHTML('afterbegin','<button type="button" id="live-unbind" data-live="unbind" class="text-button">取消接入</button>');
 }}
function start(){
 document.addEventListener('click',e=>{
  const b=e.target.closest('button');if(!b)return;
  if(b.dataset.view||b.dataset.filter||b.dataset.action==='focus-day')focusPage=0;
  if(b.dataset.view==='activities'){activityPage=decisionPage=0;activityFilter='all'}
  if(b.dataset.progress){activityFilter=b.dataset.progress;activityPage=0;render()}
  if(b.dataset.turn){const page=Number(b.dataset.pageIndex);if(b.dataset.turn==='focus')focusPage=page;else if(b.dataset.turn==='activity')activityPage=page;else decisionPage=page;render();window.scrollTo(0,0)}
 },true);
 document.addEventListener('input',e=>{if(view==='focus'&&e.target.id==='search')focusPage=0},true);
 document.addEventListener('submit',e=>{if(e.target.id==='activity-create-form'){activityFilter='all';activityPage=0}},true);
 document.addEventListener('change',e=>{if(e.target.id==='gb-index')gbGo(+e.target.value)});
 document.addEventListener('submit',e=>{if(e.target.id==='note-form'){e.preventDefault();sendNote()}});
 const icons=['today','plan','memory','note','pen','clock','gallery','tools','rules','news'];$('nav').innerHTML=Object.entries(navKeys).map(([k,n],i)=>`<button data-view="${k}">${icon(icons[i])}<span>${n}</span></button>`).join('');for(const t of ['light','dark'])$('#'+t).innerHTML=icon(t);
 document.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;const d=b.dataset;
 try{if(d.theme)return themeChange(d.theme);if(!state)return;
 if(d.read){selectedNote=d.read;render();const el=$('.lj-reader');if(el&&el.getBoundingClientRect().top<80)el.scrollIntoView({block:'start'});return}
 /* 面板在 sandbox iframe 里，confirm() 会被静默拦掉 —— 用页面自己的确认框 */
 if(d.gbdel!==undefined){gbDropAsk(d.gbdel);return}
 if(d.dropYes!==undefined){await gbDropDo();return}
 if(d.gbi!==undefined){gbGo(+d.gbi);return}
 if(d.gbp!==undefined){gbPaper=+d.gbp;try{localStorage.setItem('life-paper',gbPaper)}catch{}gbGo($('#gb-index').value);return}
 if(d.noteNew){openNoteDialog();return}
 if(d.book){openBook(d.book,b);return}
 if(d.wlsrc!==undefined){if(wlSource!==d.wlsrc){wlSource=d.wlsrc;wlItems=[];wlTotal=0;repaintWakeLog();wlReload()}return}
 if(d.wlmore!==undefined){wlMore();return}
 if(b.id==='profile'){view='settings';settingsTab='appearance';return render()}
 if(d.live==='pause')return $('#wake-toggle').click();
 if(d.live==='now'){if(!profile().enabled)return notify('请先开启唤醒');const reason=prompt('这次为什么叫醒她？','管理员手动唤醒');if(!reason?.trim())return;await api('/wake-now',{reason,op_id:op()});await reload();notify('已排入管理员唤醒，稍后可在唤醒记录中查看');return}
 if(d.live==='assign'&&confirm('确认全部未分配手札属于 '+state.persona+'？')){await api('/assign-legacy',{persona:state.persona});await reload();return}
 if(d.live==='unbind'&&bindState&&confirm('取消该能力的手动指向？')){await api(`/capabilities/${encodeURIComponent(bindState.action)}/unbind`,{});$('#bind-dialog').close();await reload();return}
 if(d.cover){const list=sets[theme];selected[theme]=list[(list.indexOf(selected[theme])+Number(d.cover)+list.length)%list.length];store(theme,selected[theme]);updateCover()}
 if(d.art)viewer(d.art);if(d.step)step(+d.step);if(d.group!==undefined){group=groups[+d.group];render()}
 if(d.act==='close')modal.close();if(d.act==='all'){group='全部';query='';render()}
 if(d.act==='fav'){if(favourites.has(viewing))favourites.delete(viewing);else favourites.add(viewing);store('favourites',[...favourites]);b.setAttribute('aria-pressed',favourites.has(viewing));if(view==='gallery')gridArt()}
 if(d.act==='set'){selected[theme]=viewing;store(theme,viewing);modal.close();view='today';render();window.scrollTo(0,0)}
 }catch(e){notify(e.message)}});
 document.addEventListener('input',e=>{if(e.target.id==='art-query'){query=e.target.value;gridArt()}});
 document.addEventListener('keydown',e=>{if(modal.open&&['ArrowLeft','ArrowRight'].includes(e.key))step(e.key==='ArrowLeft'?-1:1)});
 
 setInterval(()=>{if(view==='today'&&!document.hidden&&!$('dialog[open]')&&state)reload().catch(()=>{})},30000);
}
/* ---- 作品架（书架） -------------------------------------------------------
   一本「书」= collections 里的一条；书里的「一篇」= drafts 里同一个 title 的各版本。
   /api/state 给 collections + 每篇最新一版（带 collection 字段），
   点开某本某篇才去 /api/draft-history 拉那一篇的全部版本。 */

const workLoaded=new Map();
/* 字数 / 版本数是后加的字段：插件还没重载时 state 里没有，就先不显示，别摆个假的「0 字」。 */
const workChars=n=>n==null?'':(n>=10000?(n/10000).toFixed(1)+' 万字':n+' 字');
const workWhen=ms=>{const d=new Date(Number(ms));return String(d.getMonth()+1).padStart(2,'0')+'.'+String(d.getDate()).padStart(2,'0')+' '+String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0')};
const shelfBooks=()=>state.collections||[];
const bookOf=id=>shelfBooks().find(b=>b.id===id)||null;
const bookChapters=id=>(state.drafts||[]).filter(d=>(d.collection||'')===id).sort((a,b)=>(a.written_at||0)-(b.written_at||0));

/* 书的封面：她自己画的图（collections.cover，跟手札配图同目录），书架与书页都用它 */
const coverSrc=b=>(b&&b.cover)?noteSrc({src:b.cover}):'';
const hasCover=b=>!!(b&&b.cover);
function bookCard(b){
 const chs=bookChapters(b.id);
 const fresh=(b.updated_at||0)>(b.seen_at||0);
 const last=chs.reduce((m,d)=>Math.max(m,d.written_at||0),0);
 const art=hasCover(b);
 return `<button type="button" class="bk${art?' has-art':''}" data-book="${esc(b.id)}" aria-label="翻开《${esc(b.title)}》">
  ${art?`<img class="bk-art" data-media="${esc(b.cover)}" src="${esc(mediaSrc(b.cover))}" alt="" loading="lazy" decoding="async">`:''}
  <span class="bk-cap">
   <span class="bk-name">${esc(b.title)}</span>
   ${(!art&&b.brief)?`<span class="bk-brief">${esc(b.brief)}</span>`:''}
   <span class="bk-meta"><i>${chs.length} 篇</i><i>${last?workWhen(last):''}</i></span>
  </span>
  ${fresh?'<i class="bk-new" title="这本新添了内容">新</i>':''}
 </button>`;
}
function works(){
 const all=state.drafts||[];
 let books=shelfBooks().filter(b=>b.id!=='unsorted'||bookChapters(b.id).length>0);
 /* 空着的「散页」不占位；有新稿落进去它自己会回来 */
 /* 插件还没重载时 state 里没有 collections：把现有的稿子先合成一册显示，别看着像空的 */
 if(!books.length&&all.length) books=[{id:'',title:'全部稿子',brief:'还没分集',updated_at:0,seen_at:0}];
 if(!books.length&&!all.length) return title('作品架','书架上还空着。')+empty('架上还没书','写过的东西会一本一本立到这里来。');
 const chars=all.reduce((n,d)=>n+(d.chars||0),0);
 const bits=[`<b>${books.length}</b> 本`,`<b>${all.length}</b> 篇`];
 if(chars) bits.push(`<b>${workChars(chars)}</b>`);
 return title('作品架','书架上立着一本一本——点开哪本，翻哪本。',`<p class="ws-tally">${bits.join(' · ')}</p>`)
  +`<div class="shelf">${books.map(bookCard).join('')}</div>`;
}

let mountId=0;
function edition(v){const text=String(v.body||''),day_label=workWhen(v.written_at);return {text,chars:Array.from(text).length,day_label,created_text:'v'+v.version+' · '+day_label}}
/* 从书架上那本小书开始：被翻开 → 放大到屏幕中间 → 淡出，交给真正的书页 */
function flyIn(from,dlg){
 if(!from||!dlg||typeof from.getBoundingClientRect!=='function')return null;
 const r=from.getBoundingClientRect();
 if(!r.width||!r.height)return null;
 const fly=document.createElement('div');fly.className='bk-fly';fly.setAttribute('aria-hidden','true');
 fly.style.left=r.left+'px';fly.style.top=r.top+'px';fly.style.width=r.width+'px';fly.style.height=r.height+'px';
 const nameEl=from.querySelector('.bk-name');
 fly.innerHTML='<div class="fly-page"></div><div class="fly-cover"><b>'+esc(nameEl?nameEl.textContent:'')+'</b></div>';
 dlg.appendChild(fly);
 const k=Math.min(2.4,Math.max(1.8,innerHeight*.72/r.height));
 const dx=(innerWidth/2)-(r.left+r.width/2),dy=(innerHeight/2)-(r.top+r.height/2);
 requestAnimationFrame(()=>requestAnimationFrame(()=>{
  fly.style.transform='translate('+dx.toFixed(1)+'px,'+dy.toFixed(1)+'px) scale('+k.toFixed(3)+')';
  setTimeout(()=>fly.classList.add('is-open'),340);
 }));
 return fly;
}
function flyOut(fly){
 if(!fly)return;
 fly.classList.add('is-done');
 setTimeout(()=>fly.remove(),300);
}
async function openBook(id,from){
 const b=bookOf(id),dlg=$('#book-dialog'),host=$('#book-host');if(!b||!dlg||!host)return;
 const token=++mountId,valid=()=>token===mountId&&dlg.open;
 dlg.onclose=()=>{if(!dlg.open){mountId++;dlg.classList.remove('bk-wait');dlg.querySelector('.bk-fly')?.remove();window.ConglingDiaryBook?.dispose();host.replaceChildren()}};
 if(!dlg.open)dlg.showModal();
 dlg.classList.add('bk-wait');
 const t0=performance.now();
 const fly=flyIn(from,dlg);
 host.textContent='正在装订《'+b.title+'》…';
 try{
 const chs=bookChapters(id),items=[];let cursor=0;
 async function worker(){while(valid()&&cursor<chs.length){const i=cursor++,c=chs[i];let rows=workLoaded.get(c.title);
 if(!rows||rows[0]?.version!==c.version){rows=await api('/draft-history',{title:c.title});if(!Array.isArray(rows)||!rows.length)throw Error('篇目载入失败');workLoaded.set(c.title,rows)}
 items[i]={title:c.title,tags:[b.title],versions:rows,selected:0,...edition(rows[0])};}}
 await Promise.all(Array.from({length:4},worker));if(!valid())return;
 const cover=hasCover(b)?{src:mediaSrc(b.cover),media:b.cover,mode:b.cover_mode==='baked'?'baked':'typeset'}:null;
 await window.ConglingDiaryBook.mount(host,{title:b.title,brief:b.brief,version:edition,cover,hydrate:root=>hydrateMedia(root),get:async()=>({items,signature:displayName,enabled:false}),post:async()=>false});
 hydrateMedia(host);
 if(!valid())return;
 /* 等开场动画翻到差不多（至少 760ms），再把真正的书页放出来 */
 const rest=Math.max(0,760-(performance.now()-t0));
 if(rest)await new Promise(r=>setTimeout(r,rest));
 if(!valid())return;
 dlg.classList.remove('bk-wait');dlg.classList.add('bk-show');flyOut(fly);
 if(!host.querySelector('[data-ready="true"]')||!items.length||b.updated_at<=b.seen_at)return;
 await api('/collection/seen',{id});b.seen_at=b.updated_at;
 for(const card of document.querySelectorAll('.bk[data-book]'))if(card.dataset.book===id)card.querySelector('.bk-new')?.remove();
 }catch(e){
  dlg.classList.remove('bk-wait');dlg.classList.add('bk-show');flyOut(fly);
  if(valid()){if(host.querySelector('[data-ready="true"]'))notify('已读标记未保存');else host.textContent='打开失败，请合上后重试：'+e.message}
 }
}

/* 往来手账：按留言 id 定位，不因刷新换页 */
let gbPick='',gbPaper=0;
try{gbPaper=Number(localStorage.getItem('life-paper'))||0}catch{}
const gbSkins=['青山','花笺','星夜'];
function gbWhen(ms){return new Date(+ms).toLocaleString('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})}
function guestbook(){
 const list=state.guestbook||[],n=list.length,i=Math.max(0,list.findIndex(x=>x.id===gbPick)),m=list[i];
 const who=esc(displayName),write=`<button class="btn" data-note-new="1">${icon('pen')}写留言</button>`;
 /* 她还没看到的那条可以撤下（看过/回过就是已经发生过的事了，不给删） */
 const canDrop=!!m&&!m.reply&&!m.shown_at;
 const dropBtn=canDrop?`<button type="button" class="gb-del" data-gbdel="${esc(m.id)}" title="她还没看到过，可以撤下">撤下</button>`:'';
 const motif=`<svg viewBox="0 0 450 90" preserveAspectRatio="none" class="gb-motif" aria-hidden="true">${gbPaper===1?`<g fill="none" stroke="currentColor"><path d="M480 84Q335 78 245 14M390 71Q327 32 315 0M342 54Q275 47 211 63"/>${[[245,14],[289,39],[325,18],[368,59],[213,63],[265,52]].map(([x,y])=>`<g transform="translate(${x} ${y})" fill="currentColor">${[0,72,144,216,288].map(a=>`<ellipse cy="-7" rx="4" ry="7" transform="rotate(${a})"/>`).join('')}</g>`).join('')}</g>`:`<circle cx="317" cy="30" r="18" fill="#d69761"/><path fill="currentColor" opacity=".55" d="M0 86L100 56 128 63 187 35 210 45 234 38 335 67 400 26 450 45V90H0Z"/><path fill="currentColor" d="M0 61Q60 37 110 64T240 65L272 49 313 65 348 59 450 87V90H0Z"/>${gbPaper===2?'<path stroke="currentColor" d="M180 11v16m-8-8h16m60-16v10m-5-5h10M99 24v8m-4-4h8"/>':''}`}</svg>`;
 return `<section id="gb" data-paper="${gbPaper}"><div class="gb-top"><div><h1>留言板</h1><span>共 ${n} 条留言，${list.filter(x=>x.reply).length} 封回信</span></div><div class="gb-papers">${gbSkins.map((t,j)=>`<button data-gbp="${j}" aria-pressed="${gbPaper===j}">${t}</button>`).join('')}</div>${write}</div>
 <div class="gb-binding"><div class="gb-leaf"><div class="gb-date">我的留言 <time>${m?gbWhen(m.created_at):''}</time></div><div class="gb-lines">${m?esc(m.body):'想说的话，就从这一页开始。'}</div><div class="gb-sign">${m?'望山':write}</div>${motif}</div>
 <div class="gb-rings" aria-hidden="true">${'<i></i>'.repeat(6)}</div>
 <div class="gb-leaf"><div class="gb-date">${who}的回信 <time>${m?.reply?gbWhen(m.replied_at):''}</time></div><div class="gb-lines">${m?.reply?esc(m.reply):''}</div><div class="gb-sign">${m?.reply?who:''}</div>${motif}</div></div>
 <div class="gb-turn"><button data-gbi="${i+1}" ${i+1>=n?'disabled':''}>‹ 较早</button><select aria-label="跳转留言" id="gb-index" ${n?'':'disabled'}>${list.map((r,j)=>`<option value="${j}" ${j===i?'selected':''}>${n-j} / ${n}　${esc(Array.from(r.body).slice(0,12).join(''))}${r.reply?' · 有回信':''}</option>`).join('')||'<option>未写</option>'}</select><button data-gbi="${i-1}" ${i===0?'disabled':''}>较新 ›</button>${dropBtn}</div></section>`;
}
let gbDropId='';
function gbDropAsk(id){
 const dlg=$('#drop-dialog'),m=(state.guestbook||[]).find(x=>x.id===id),txt=$('#drop-text');
 if(!dlg)return;
 gbDropId=id;
 if(txt)txt.textContent=m?('「'+Array.from(String(m.body)).slice(0,24).join('')+(String(m.body).length>24?'…':'')+'」　她还没看到过这条，撤下就没了。'):'她还没看到过这条，撤下就没了。';
 dlg.showModal();
 const ok=$('#drop-yes'); if(ok) ok.focus();
}
async function gbDropDo(){
 const dlg=$('#drop-dialog'),btn=$('#drop-yes');
 if(btn)btn.disabled=true;
 try{
  await api('/guestbook/delete',{id:gbDropId});
  dlg&&dlg.close(); gbDropId=''; gbPick=''; await reload(); notify('已撤下。');
 }catch(e){ notify(e.message||'没撤下来。'); }
 finally{ if(btn)btn.disabled=false; }
}
function gbGo(i){gbPick=state.guestbook?.[i]?.id||'';const book=$('#gb');if(book)book.outerHTML=guestbook()}
function openNoteDialog(){
 const d=$('#note-dialog'); if(!d) return;
 const f=$('#note-form'); if(f) f.reset();
 const err=$('#note-error'); if(err) err.textContent='';
 d.showModal();
 const ta=$('#note-body'); if(ta) ta.focus();
}
async function sendNote(){
 const ta=$('#note-body'), d=$('#note-dialog'), err=$('#note-error'), btn=$('#note-save');
 const body=(ta?ta.value:'').trim();
 if(!body){ if(err)err.textContent='还没写呢。'; return; }
 if(btn)btn.disabled=true; if(err)err.textContent='';
 try{
  await api('/guestbook',{body});gbPick='';
  d.close(); await reload(); notify('留言留下了，她下一次醒来会看到。');
 }catch(e){ if(err)err.textContent=e.message||'没留下，再试一次。'; }
 finally{ if(btn)btn.disabled=false; }
}

/* ---- 唤醒日志 ----------------------------------------------------------
   每一次醒来都留着记录：wakes（什么时候、为什么、什么状态）→ sessions →
   messages 里那条 thought（当时想的全文 + 用了哪些工具）。/api/wake-log 一次给一页。 */
const WL_SRC={base:'自己的时间',plan:'日程到点',bot:'自己留下的提醒',manual:'管理员唤醒',tick:'在线',day_close:'日终入库'};
const WL_STATE={done:'做完了',failed:'没跑成'};
let wlItems=[], wlTotal=0, wlSource='', wlError='', wlBusy=false;
const wlWhen=ms=>{const d=new Date(Number(ms));return String(d.getMonth()+1).padStart(2,'0')+'.'+String(d.getDate()).padStart(2,'0')+' '+String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0')};
function wlRow(it){
 const bits=[];
 if(it.steps) bits.push(it.steps+' 步');
 if(it.elapsed_ms) bits.push((it.elapsed_ms/1000).toFixed(1)+' 秒');
 if(it.reads) bits.push('翻了 '+it.reads+' 页');
 if(it.provider) bits.push(String(it.provider).split('/').pop());
 const trace=(it.trace||[]).filter(t=>t.tool);
 const tools=trace.length?`<div class="wl-tools">${trace.map(t=>`<span class="wl-tool${t.status&&t.status!=='returned'?' is-bad':''}">${esc(t.tool)}</span>`).join('')}</div>`:'';
 return `<article class="wl-item">
  <div class="wl-head">
   <time>${wlWhen(it.due_at)}</time>
   <span class="wl-src">${esc(WL_SRC[it.source]||it.source)}</span>
   <span class="wl-state" data-state="${esc(it.status)}">${esc(WL_STATE[it.status]||it.status)}</span>
   <span class="wl-meta">${esc(bits.join(' · '))}</span>
  </div>
  ${it.reason?`<p class="wl-reason">${esc(it.reason)}</p>`:''}
  ${it.thought?`<div class="wl-thought">${esc(it.thought)}</div>`:`<p class="wl-none">这一趟没留下思考。</p>`}
  ${tools}
 </article>`;
}
function wakeLogHtml(){
 const tabs=[['','全部'],['plan','日程'],['bot','自己'],['manual','管理员'],['base','自己的时间'],['tick','在线']];
 const chips=`<div class="wl-tabs">${tabs.map(([k,n])=>`<button type="button" data-wlsrc="${k}" aria-pressed="${wlSource===k}">${n}</button>`).join('')}</div>`;
 const body=wlError?`<p class="wl-err" role="alert">${esc(wlError)}</p>`
  :(wlItems.length?wlItems.map(wlRow).join(''):`<p class="wl-empty">${wlBusy?'正在翻日志…':'这里还没有唤醒记录。'}</p>`);
 const more=wlItems.length<wlTotal?`<button type="button" class="wl-more" data-wlmore="1">再看 ${Math.min(30,wlTotal-wlItems.length)} 条<small>共 ${wlTotal} 次</small></button>`:'';
 return title('唤醒日志','每一次醒来都记着：什么时候、为什么醒、想了多久、想了什么。',`<p class="ws-tally"><b>${wlTotal}</b> 次</p>`)
  +chips+`<div class="wl-list">${body}</div>`+more;
}
async function wlFetch(offset){
 wlBusy=true;wlError='';
 try{
  const r=await api('/wake-log',{limit:30,offset,source:wlSource});
  wlTotal=r.total||0;
  wlItems=offset?wlItems.concat(r.items||[]):(r.items||[]);
 }catch(e){wlError=e.message||'读不到唤醒日志';}
 wlBusy=false;
}
function repaintWakeLog(){const box=$('#main');if(view==='wakeLog'&&box)box.innerHTML=wakeLogHtml()}
async function wakeLog(){wlItems=[];wlTotal=0;await wlFetch(0);return wakeLogHtml()}
async function wlReload(){await wlFetch(0);repaintWakeLog()}
async function wlMore(){if(wlBusy)return;await wlFetch(wlItems.length);repaintWakeLog()}

return {start,today,theme:themeChange,afterRender,beforeRender,gallery,stash,rules,peer,schedule,journal,guestbook,works,wakeLog,resetSelection,focus,activities,checkpoint};

})();
Live.start();init();
