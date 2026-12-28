'use strict';
const $ = s => document.querySelector(s);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const names = ['事实记录','自由随记','自选日程','自订规则','自主唤醒','例外提议'];
const titles = {activities:'活动',conversations:'会话观察',today:'今天',focus:'牵挂',schedule:'日程',journal:'生活记忆',guestbook:'留言板',works:'作品架',wakeLog:'唤醒日志',gallery:'星海图册',capabilities:'能力',settings:'生活设置',changelog:'更新'};
const labels = {created:'已登记',started:'已开始',checkpoint:'更新断点',resumed:'等待复核',recovered:'中断待复核',abandoned:'已放弃',executed:'本地索引已完成',planned:'待开始',deferred:'暂时搁置',cancelled:'已取消',curious:'有点好奇',like:'最近喜欢',pause:'先放一放',day:'一天',event:'一件事',note:'一则随记',pending:'待投递',parked:'等待从绫接入',acked:'已送达',retry:'稍后重试',sending:'投递中',leased:'已领取',done:'已触发',expired:'已过期',failed:'失败',ready:'已登记',running:'执行中',paused:'已暂停',completed:'已完成',partial:'部分完成',unknown:'结果待核对',reserved:'预算已预留',dispatched:'已派发',not_connected:'能力未接入',unbound:'尚未接入',unavailable:'当前不可用',disabled:'已停用',waiting:'等待模型接入',open:'进行中',finished:'已结束'};
let state, boot, mediaItems=[], view = 'today', activeFilter = 'all', journalDate = '', search = '', editing = null, toastTimer, undoTimer, lastUndo=null, carouselTimer=null, carouselIndex=0, carouselMotion='dissolve', carouselPlaying=false, ambientIndex=0, galleryIndex=0, galleryFilter='全部素材';
const imageUrls = new Map();
const DEFAULT_NAME = '洛水';
let displayName = DEFAULT_NAME;
const motions = {dissolve:'柔光渐隐',slide:'海潮滑动',zoom:'星雾推近',flip:'玻璃翻页',rise:'晨光浮起',blur:'雾气散开',reveal:'帷幕展开',drift:'微风轻转',none:'静态切换'};
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
const validMotion = value => Object.hasOwn(motions,value) ? value : 'dissolve';
const themes = {dusk:'晨光',night:'星海'};
const cardEffects = {plain:'素净 · 无装饰',prism:'晶彩 · 渐变边框',aurora:'流光 · 动态边框'};
const appearanceChoices = () => `<div class="visual-preferences"><label class="field">界面主题<select id="theme-select" aria-label="界面主题">${Object.entries(themes).map(([id,label])=>`<option value="${id}" ${document.body.dataset.theme===id?'selected':''}>${label}</option>`).join('')}</select></label><label class="field">卡片视效<select id="card-effect-select" aria-label="卡片视效">${Object.entries(cardEffects).map(([id,label])=>`<option value="${id}" ${document.body.dataset.cardEffect===id?'selected':''}>${label}</option>`).join('')}</select></label><p class="label">边框效果独立于主题，可随时关闭。减少动态效果模式下，流光保持静止。</p></div>`;
const motionSelect = () => `<label class="motion-select">轮播过渡<select id="motion-select" aria-label="选择封面轮播动画">${Object.entries(motions).map(([id,label])=>`<option value="${id}" ${carouselMotion===id?'selected':''}>${label}</option>`).join('')}</select></label>`;
const op = () => crypto.randomUUID?.() || Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
// 日程状态单独一张表：labels 里的 done 是唤醒状态（已触发），两边含义不一样，别混
const planStatus = s => ({planned:'待开始',deferred:'暂时搁置',cancelled:'已取消',done:'已完成'})[s] || labels[s] || s;
const byDay = rows => [...rows].sort((a,b) => (b.payload.day || '').localeCompare(a.payload.day || '') || a.created_at-b.created_at);
const records = kind => state.records.filter(r => r.kind === kind && !r.archived);
const getRecord = id => state.records.find(r => r.id === id);
const topicName = id => state.topics.find(t => t.id === id)?.name || '未命名主题';
const actionName = id => state.catalog.find(t => t.id === id)?.name || '未知动作';
/* 日程上那一行：打算用什么。老数据只有 action_id 就回退给它。 */
const planTool = p => {
  const raw = String(p.tool||'').trim();
  if (raw === 'auto') return '让 bot 自己挑';
  const parts = raw.split(',').map(x=>x.trim()).filter(Boolean);
  if (!parts.length) return actionName(p.action_id);
  return parts.map(x => state.catalog.find(c=>c.id===x)?.name || x).join('、');
};
const button = (action, label, id='', cls='secondary small') => `<button class="button ${cls}" data-action="${action}" data-id="${esc(id)}">${label}</button>`;
const jump = (target, text='查看全部 ↗') => `<button class="text-button" data-view="${target}">${text}</button>`;
const EMPTY_ART = '<svg aria-hidden="true" width="48" height="40" viewBox="0 0 48 40" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="9" y="4" width="30" height="32" rx="5"/><path d="M16 4v32m5-21h12m-12 6h8"/></svg>';
const empty = (heading, hint) => `<div class="empty"><span aria-hidden="true">${EMPTY_ART}</span><b>${heading}</b><p>${hint}</p></div>`;
const source = r => boot.demo ? '管理员示例 · 非真实经历' : ({admin:'管理员记录',bot:'Bot 自述',system:'系统事实'}[r.author] || '记录');
function notify(message) { $('#toast').textContent = message; $('#toast').classList.add('show'); clearTimeout(toastTimer); toastTimer=setTimeout(()=>$('#toast').classList.remove('show'),4200); }
/* ---- 数据通道 ----------------------------------------------------------
   两套运行环境共用一份前端：
   1) AstrBot 面板 iframe：必须走 bridge（window.AstrBotPluginView）。
      asset_token 只对 view 静态资源有效，拿它直连接口一律 401，
      所以这里只认 bridge.apiGet / apiPost。
   2) 独立预览（server.py 的 127.0.0.1:8765）：没有 bridge，退回直连 fetch。
   ------------------------------------------------------------------------ */
/* endpoint 只写 "api/..."：面板自己会拼成
   /api/v1/plugins/extensions/{插件名}/{endpoint}，再带一次插件名就会重复。 */
const PLUGIN_API_PREFIX = 'api';
let bridgePromise = null;
function getBridge() {
  const api = window.AstrBotPluginView || window.AstrBotPluginPage;
  return api && typeof api.apiGet === 'function' ? api : null;
}
function waitBridge(timeout = 5000) {
  if (bridgePromise) return bridgePromise;
  bridgePromise = (async () => {
    // 顶层窗口一定不是面板 iframe（独立预览 8765），别白等 5 秒。
    if (window.top === window.self && !getBridge()) return null;
    const started = Date.now();
    while (!getBridge() && Date.now() - started < timeout) {
      await new Promise(r => setTimeout(r, 50));
    }
    const api = getBridge();
    if (!api) throw Error('面板连接超时，请重新打开插件页面。');
    try {
      if (typeof api.ready === 'function') {
        // ready() 等的是父窗口推 context，面板自己也在初始化，别无限等。
        await Promise.race([api.ready(), new Promise(r => setTimeout(r, 800))]);
      }
    } catch {}
    return api;
  })();
  return bridgePromise;
}
function unwrapBridge(resp) {
  if (resp == null) return {};
  if (resp.status === 'error') throw new Error(resp.message || resp.error || '请求失败');
  if (resp.ok === false) throw new Error(resp.error || '请求失败');
  if (resp.status === 'ok') return resp.data;
  if (resp.ok === true) return resp.data;
  return resp;
}
async function standaloneApi(path, body) {
  const response = await fetch('/api' + path, body === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json','x-life-token':(boot && boot.token) || ''},body:JSON.stringify(body)});
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || (Array.isArray(data.detail) ? data.detail.map(x=>x.msg).join('；') : data.detail) || '暂时无法保存，请稍后重试');
  return data;
}
async function api(path, body) {
  const bridge = await waitBridge();
  if (!bridge) return standaloneApi(path, body);
  const endpoint = PLUGIN_API_PREFIX + path;
  const resp = body === undefined
    ? await bridge.apiGet(endpoint, {})
    : await bridge.apiPost(endpoint, body);
  return unwrapBridge(resp);
}
/* 图片不走接口：view 是 path-token URL，相对路径会自动继承 token。 */
const mediaUrl = (id,src) => './media/'+String(id).replace(/[^0-9a-z]/gi,'')+(src?.endsWith('.webp')?'.webp':'.png');

async function reload() { state = await api('/state'); render(); syncWakeToggle(); }
function dateText(day) { return day.replaceAll('-','.'); }
// 手札要看到"什么时候写的"，只到分钟就够
const timeText = ms => { if(!ms) return ''; const d=new Date(Number(ms)); return String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0'); };
function pageHead(title, subtitle, action='') { return `<div class="page-head"><div><div class="eyebrow">A LITTLE ROOM FOR LIFE</div><h1>${title}</h1><p>${subtitle}</p></div>${action}</div>`; }
function imageSlot(slot, label, cls='') {
  const temporary=imageUrls.get(slot), art=slotArtwork(slot), url=temporary||art?.src;
  return `<div class="image-placeholder ${cls} ${url?'has-art':''}" data-slot-wrap="${esc(slot)}">${url?`<img src="${esc(url)}" alt="${esc(label)} · ${temporary?'临时图片预览':'装饰插画，非真实经历'}">`:'<span class="placeholder-icon" aria-hidden="true">✧</span>'}<span class="slot-label">${temporary?'本页临时图片':art?'装饰插画 · 非真实经历':'图片预留 · '+esc(label)}</span><button type="button" data-image-slot="${esc(slot)}" aria-label="为${esc(label)}试放图片">${url?'更换图片':'试放图片'}</button></div>`;
}
function mediaById(id){return mediaItems.find(m=>m.id===id)}
function firstArtwork(ids){return ids.map(mediaById).find(Boolean)||mediaItems[0]}
function slotArtwork(slot){
  if(slot==='avatar')return firstArtwork(['04','09','10']);
  if(slot==='portrait')return firstArtwork(['08','07']);
  if(slot==='cover')return firstArtwork(['01','02','03']);
  if(slot.startsWith('journal:'))return firstArtwork(['32','79','18']);
}
function renderIdentity(){
  const art=slotArtwork('avatar'), url=imageUrls.get('avatar')||art?.src;
  $('.brandmark').innerHTML=url?`<img src="${esc(url)}" alt="角色头像插画">`:'<span aria-hidden="true">✧</span>';
  $('.identity').innerHTML=url?`<img src="${esc(url)}" alt="">`:esc(Array.from(displayName)[0]);
  $('.identity').setAttribute('aria-label','查看角色头像');
  $('.identity').title=displayName+'的头像 · 插画';
}
const coverSlides=()=>mediaItems.filter(m=>['01','02','03'].includes(m.id));
const ambientScenes=()=>['79','80','81','82'].map(mediaById).filter(Boolean);
function syncCarousel(){
  clearInterval(carouselTimer);carouselTimer=null;
  if(view!=='today'||!carouselPlaying||document.hidden||reducedMotion.matches||coverSlides().length<2)return;
  carouselTimer=setInterval(()=>{if(document.querySelector('dialog[open]')||document.hidden)return;carouselIndex=(carouselIndex+1)%coverSlides().length;const img=$('.horizon-art'),slide=coverSlides()[carouselIndex];if(img){img.src=slide.src;img.alt=slide.alt}document.querySelectorAll('.folio button').forEach((b,i)=>b.setAttribute('aria-pressed',String(i===carouselIndex)))},7200);
}
function motionLabel(value){return motions[validMotion(value)]}
function topicArtwork(record){
  const text=(record.payload.title+' '+topicName(record.payload.topic_id)).toLowerCase();
  const match=text.match(/羽毛球|运动|散步|步行/)?['46','47','48','49','50','53','54','55']:
    text.match(/围棋|棋/)?['43']:
    text.match(/游戏/)?['37','38','39','40','41','45']:
    text.match(/视频|影视|短视频/)?['19','21','22','23','24','25','27']:
    text.match(/画|音乐|唱|钢琴|吉他/)?['31','34','35','56','57','58','59']:
    text.match(/书|阅读|小说|文章|财报|展讯/)?['11','12','15','17','18']:null;
  return firstArtwork([...(match||[]),'69','60','28']);
}
function row(r, i) {
  const p=r.payload;
  return `<div class="schedule-row" data-detail="${r.id}" tabindex="0" aria-label="查看安排：${esc(p.title)}"><span class="row-number">${String(i+1).padStart(2,'0')}</span><div><div class="row-title">${esc(p.title)}</div><div class="row-meta"><span>${esc(planTool(p))} × ${esc(topicName(p.topic_id))}</span><span>·</span><span>约 ${p.minutes} 分钟</span></div></div><div class="row-end"><span class="row-status ${esc(p.status)}">${planStatus(p.status)}</span><button class="row-arrow" data-action="detail" data-id="${r.id}" aria-label="打开${esc(p.title)}详情">↗</button></div></div>`;
}
const focusNames={open:'想继续',waiting:'等一等',parked:'先搁置',closed:'已放下'};
const focusOf=r=>state.focus?.[r.id]||{mode:'open',version:0};
const focusRows=()=>state.records.filter(r=>!r.archived&&(
  r.kind==='journal'&&r.payload.unfinished || r.kind==='schedule'&&r.payload.status==='planned'
)).sort((a,b)=>b.written_at-a.written_at);
const focusText=r=>r.payload.unfinished||r.payload.title;
function focusButton(r){
 const f=focusOf(r);
 return `<button class="thread-line" data-action="focus" data-id="${esc(r.id)}"><span><b>${esc(focusText(r))}</b><small>${r.kind==='journal'?'生活记忆':'日程'} · ${esc(f.resume_ms?wakeTime(f.resume_ms)+' 后再看':r.payload.day)}</small></span><em data-mode="${f.mode}">${focusNames[f.mode]}</em><span>›</span></button>`;
}
/* 牵挂的日历日：有「什么时候再想起」就按那个日子排，否则退回它来源的那天 */
const dayOfMs = ms => new Date(Number(ms)).toLocaleDateString('sv-SE',{timeZone:state.profile.timezone});
const focusDayOf = r => { const f = focusOf(r); return f.resume_ms ? dayOfMs(f.resume_ms) : (r.payload.day || ''); };

function focusCal(today, picked, dayCounts, total) {
  const dated = Object.keys(dayCounts).sort();
  let start = addDays(dated.length && dated[0] < today ? dated[0] : today, -14);
  const floor = addDays(today, -400);
  if (start < floor) start = floor;
  const latest = dated.length ? dated[dated.length - 1] : today;
  const end = addDays(latest > today ? latest : today, 24);
  const rows = [];
  let lastMonth = '';
  for (let day = start; day <= end; day = addDays(day, 1)) {
    const month = monthKey(day);
    if (month !== lastMonth) { rows.push(`<p class="cal-month">${monthTitle(month)}</p>`); lastMonth = month; }
    const n = dayCounts[day] || 0;
    const cls = ['cal-day', day === today ? 'is-today' : '', day === picked ? 'is-picked' : '', n ? 'has-note' : ''].filter(Boolean).join(' ');
    const label = dateText(day) + ' ' + weekdayName(day) + (n ? '，' + n + ' 件牵挂' : '，没有牵挂');
    rows.push(`<button type="button" class="${cls}" data-action="focus-day" data-day="${day}" aria-pressed="${day === picked}" aria-label="${label}"><span class="cal-dom">${Number(day.slice(8))}</span><span class="cal-dow">${day === today ? '今天' : weekdayName(day)}</span>${n ? `<span class="cal-n">${n}</span>` : ''}</button>`);
  }
  return `<aside class="fx-cal" aria-label="日历，按天看牵挂">
    <button type="button" class="cal-all ${picked ? '' : 'is-active'}" data-action="focus-day" data-day=""><b>全部牵挂</b><span>${total}</span></button>
    <div class="fx-cal-scroll">${rows.join('')}</div>
  </aside>`;
}

function focus(){
 const all=focusRows(), filtered=all.filter(r=>activeFilter==='all'||focusOf(r).mode===activeFilter);
 const dayCounts={};
 filtered.forEach(r=>{ const d=focusDayOf(r); if(d) dayCounts[d]=(dayCounts[d]||0)+1; });
 const shown=focusDayPick?filtered.filter(r=>focusDayOf(r)===focusDayPick):filtered;
 return pageHead('牵挂','等到合适的时间，再让它浮上来。调整牵挂不会取消日程提醒。',button('new-journal','＋ 写记忆','','primary'))+
 `<div class="toolbar">${Object.entries({all:'全部',...focusNames}).map(([id,label])=>`<button class="filter ${activeFilter===id?'selected':''}" data-filter="${id}">${label} · ${id==='all'?all.length:all.filter(r=>focusOf(r).mode===id).length}</button>`).join('')}</div>`+
 `<div class="fx-body">${focusCal(state.today, focusDayPick, dayCounts, filtered.length)}<div class="fx-list">${shown.map(focusButton).join('')||empty(focusDayPick?'这一天没有牵挂':'这里还没有牵挂', focusDayPick?'换一天看看，或者点「全部牵挂」。':'生活记忆里写下的未尽之事，以及未完成的日程会在这里出现。')}</div></div>`+
 `<section class="sheet fx-drafts"><header><h2>作品架</h2><small>${state.drafts.length} 份草稿</small></header>${state.drafts.map(d=>`<article class="draft"><strong>${esc(d.title)} · v${d.version}</strong><p>${esc(d.preview)}</p><small>${esc(wakeTime(d.written_at))} · 最近版本节选</small>${button('draft-history','全文与版本',d.title)}</article>`).join('')||empty('还没有作品','独处时保存的草稿会按版本留在这里。')}</section>`;
}

function editFocus(record){
 const f=focusOf(record);
 editing={kind:'focus',record,op_id:op(),version:f.version};
 $('#dialog-title').textContent='调整牵挂';$('#form-error').textContent='';
 $('#save-record').hidden=false;$('#save-record').disabled=false;
 $('#form-fields').innerHTML=`<p class="focus-quote">${esc(focusText(record))}</p>`+
 select('下次什么时候想起','mode',Object.entries(focusNames),f.mode)+
 `<div id="wait-time">${field('经过多久再想起（小时）','hours',f.resume_ms?Math.max(1,Math.ceil((f.resume_ms-state.now)/3600000)):24,'number','required min="1" max="8760"')}</div><p class="label">只调整自然唤醒时的展示。不会新增闹钟，也不会取消日程。</p>`;
 const mode=$('#editor-form [name=mode]');
 mode.onchange=()=>{$('#wait-time').hidden=mode.value!=='waiting';$('#wait-time input').disabled=mode.value!=='waiting'};
 mode.onchange();$('#editor').showModal();
}
/* 指标卡上的迷你折线：照从绫 night.js 的 njSpark
   —— 先归到 ≤9 段取均值，再平滑两遍（线只做趋势提示，不是锯齿），零数据时给个极小值防除零 */
function spark(values){
  const raw=(values||[]).map(v=>Number(v)||0);
  if(!raw.length) return '';
  const n=Math.min(9,raw.length), step=raw.length/n, arr=[];
  for(let i=0;i<n;i+=1){
    const a=Math.floor(i*step), b=Math.max(a+1,Math.floor((i+1)*step));
    let sum=0; for(let j=a;j<b;j+=1) sum+=raw[j]||0;
    arr.push(sum/(b-a));
  }
  for(let pass=0;pass<2;pass+=1)
    for(let i=1;i<arr.length-1;i+=1) arr[i]=(arr[i-1]+arr[i]*2+arr[i+1])/4;
  if(arr.every(v=>v===0)) arr[arr.length-1]=0.001;
  const w=66,h=24,max=Math.max(1,...arr),gap=w/(arr.length-1||1);
  const pts=arr.map((v,i)=>`${(i*gap).toFixed(1)},${(h-(v/max)*(h-5)-2.5).toFixed(1)}`);
  return `<svg class="ov-spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true"><polygon class="fill" points="0,${h} ${pts.join(' ')} ${w},${h}"></polygon><polyline class="line" points="${pts.join(' ')}"></polyline></svg>`;
}

function today(){return Live.today()}
let settingsTab='rules';
let rulesTab='base';   // 唤醒设置里的小板块：base 基础唤醒 / guidance 独处引导
let ovSlide=0, ovTimer=null;
/* 今天页右下「四块」轮播：一次只显示一块，7 秒轮转 */
function ovShow(n){
  ovSlide=((n%4)+4)%4;
  document.querySelectorAll('.ov-tab').forEach((el,i)=>{ el.classList.toggle('is-active',i===ovSlide); el.setAttribute('aria-selected',String(i===ovSlide)); });
  document.querySelectorAll('.ov-slide').forEach((el,i)=>{ el.hidden=i!==ovSlide; });
  document.querySelectorAll('.ov-dot').forEach((el,i)=>{ el.classList.toggle('is-active',i===ovSlide); });
}
function syncOvSlide(){return;
  if(ovTimer){ clearInterval(ovTimer); ovTimer=null; }
  if(view!=='today') return;
  if(reducedMotion && reducedMotion.matches) return;
  ovTimer=setInterval(()=>{ if(!document.querySelector('.ov-slide')) return; ovShow(ovSlide+1); }, 7000);
}
let scheduleDay = '';
let jzScroll = '';                    // 日历要滚到的那一天（选完就清掉，免得每次重绘都拉回去）
let focusDayPick = '', fxScroll = '';   // 牵挂页：选中的日历日 / 待滚动到的那一天
const addDays = (day, n) => { const d = new Date(day + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const weekdayName = day => ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][new Date(day + 'T00:00:00Z').getUTCDay()];

/* 卡片只留「时间 · 标题 · 状态」，其余一律进详情抽屉 */
function scheduleCard(r) {
  const p = r.payload;
  return `<article class="detail-card sched-card is-compact" data-detail="${r.id}" tabindex="0" role="group" aria-label="${esc(p.title)}，${planStatus(p.status)}">
    <div class="sched-time"><b>${p.at ? esc(p.at) : '未定'}</b></div>
    <div class="sched-body"><h3>${esc(p.title)}</h3></div>
    <span class="row-status ${esc(p.status)}">${planStatus(p.status)}</span>
    ${button('detail', '详情', r.id, 'secondary small sched-more')}
  </article>`;
}

/* ---- 日程：左边一天的单子（自己滚），右边月历选日子 ------------------------ */
let calMonth = '';                                  // 'YYYY-MM'；空着就跟着今天走
const monthKey = day => String(day || '').slice(0, 7);
function shiftMonth(key, delta) {
  const [y, m] = key.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1 + delta, 1)).toISOString().slice(0, 7);
}
const monthTitle = key => { const [y, m] = key.split('-').map(Number); return y + ' 年 ' + m + ' 月'; };

function calendarPane(month, today, picked, countDay) {
  const first = month + '-01';
  const lead = new Date(first + 'T00:00:00Z').getUTCDay();          // 周日打头
  const start = addDays(first, -lead);
  const grid = [...Array(42)].map((_, i) => {
    const day = addDays(start, i);
    const n = countDay(day);
    const cls = ['sc-day', monthKey(day) === month ? '' : 'is-outside', day === today ? 'is-today' : '',
      day === picked ? 'is-picked' : '', n ? 'has-plan' : ''].filter(Boolean).join(' ');
    const label = dateText(day) + ' ' + weekdayName(day) + (day === today ? '，今天' : '') + (n ? '，' + n + ' 件安排' : '，没有安排');
    return `<button type="button" class="${cls}" data-action="sched-day" data-day="${day}" aria-pressed="${day === picked}" aria-label="${label}"><span class="sc-num">${Number(day.slice(8))}</span>${n ? '<span class="sc-dot" aria-hidden="true"></span>' : ''}</button>`;
  }).join('');
  return `<aside class="sc-cal" aria-label="日历，选一天看当天安排">
    <header class="sc-cal-head">
      <button type="button" class="sc-step" data-action="cal-month" data-delta="-1" aria-label="上一个月">‹</button>
      <h2>${monthTitle(month)}</h2>
      <button type="button" class="sc-step" data-action="cal-month" data-delta="1" aria-label="下一个月">›</button>
    </header>
    <div class="sc-week" aria-hidden="true"><span>日</span><span>一</span><span>二</span><span>三</span><span>四</span><span>五</span><span>六</span></div>
    <div class="sc-grid">${grid}</div>
    <footer class="sc-foot"><span class="sc-legend"><i aria-hidden="true"></i>那天有安排</span><button type="button" class="text-button" data-action="cal-today">回到今天</button></footer>
  </aside>`;
}

function schedule() {
  const all = state.records.filter(r => r.kind === 'schedule');
  const plans = all.filter(r => !r.archived && r.payload.status === 'planned');
  const today = state.today, tomorrow = addDays(today, 1);
  const week = [...Array(7)].map((_, i) => addDays(today, i));
  const countDay = d => plans.filter(r => r.payload.day === d).length;
  const weekCount = plans.filter(r => week.includes(r.payload.day)).length;
  const deferredCount = all.filter(r => !r.archived && r.payload.status === 'deferred').length;
  const doneCount = all.filter(r => r.payload.status === 'done').length;

  const archived = activeFilter === 'archived';
  const list = byDay(all
    .filter(r => {
      if (archived) return r.archived;
      if (activeFilter === 'done') return r.payload.status === 'done';
      if (activeFilter === 'all') return !r.archived;
      return !r.archived && r.payload.status === activeFilter;
    })
    .filter(r => !scheduleDay || r.payload.day === scheduleDay)
    .filter(r => !search || (r.payload.title + topicName(r.payload.topic_id)).includes(search)));

  const days = [...new Set(list.map(r => r.payload.day))];
  const groups = days.map(day => {
    const rows = list.filter(r => r.payload.day === day);
    const lead = day === today ? '今天 · ' : day === tomorrow ? '明天 · ' : weekdayName(day) + ' · ';
    return `<section class="sched-group">
      <h3 class="sched-group-head"><span>${dateText(day)}</span><small>${lead}${rows.length} 件</small></h3>
      ${rows.map(scheduleCard).join('')}</section>`;
  }).join('');

  const month = calMonth || monthKey(scheduleDay || today);
  const filterName = { all: '全部安排', planned: '待开始', deferred: '暂时搁置', done: '已完成', cancelled: '已取消', archived: '已归档' }[activeFilter] || '全部安排';
  const dayLabel = scheduleDay
    ? `<h2>${dateText(scheduleDay)}<small>${scheduleDay === today ? '今天' : weekdayName(scheduleDay)}</small></h2>`
    : `<h2>${filterName}<small>所有日期</small></h2>`;

  return pageHead('日程', '看一眼已有安排，再决定继续、修改，或留到以后。', button('new-schedule', '＋ 记一个安排', '', 'primary'))
    + `<div class="sched-overview">
        <div class="sched-stat"><b>${countDay(today)}</b><span>今天待办</span></div>
        <div class="sched-stat"><b>${countDay(tomorrow)}</b><span>明天</span></div>
        <div class="sched-stat"><b>${weekCount}</b><span>七天内</span></div>
        <div class="sched-stat"><b>${deferredCount}</b><span>搁置中</span></div>
        <div class="sched-stat"><b>${doneCount}</b><span>已完成</span></div>
      </div>
      <div class="sc-layout">
        <section class="sc-pane" aria-label="日程单">
          <header class="sc-pane-head">
            <div class="sc-pane-title">${dayLabel}<small>${list.length} 件</small>${scheduleDay ? '<button class="text-button" data-action="sched-day" data-day="">看全部</button>' : ''}</div>
            <div class="sc-pane-tools">
              <div class="sc-filters">${[['all','全部安排'],['planned','待开始'],['deferred','暂时搁置'],['done','已完成'],['cancelled','已取消'],['archived','已归档']].map(([k,v])=>`<button class="filter ${activeFilter===k?'selected':''}" data-filter="${k}">${v}</button>`).join('')}</div>
              <input class="search" id="search" aria-label="搜索日程" placeholder="找一个安排…" value="${esc(search)}">
            </div>
          </header>
          <div class="sc-pane-scroll">${groups || empty(archived ? '没有归档的安排' : '这里还有很多空白', archived ? '归档只是收起来，随时能恢复。' : (scheduleDay ? '这一天还空着，从右上角记一个。' : '想好了再安排，不需要把每一格填满。'))}</div>
        </section>
        ${calendarPane(month, today, scheduleDay, countDay)}
      </div>`;
}

function gallery(){return Live.gallery()}
/* 四态：已接入 / 待检测 / 异常接入 / 未接入。
   指向改过之后，比它旧的检测结果由后端作废，这里只管显示。 */
const capTag = c => ({
  bound:{cls:'ok',text:'已接入'},
  pending:{cls:'wait',text:'待检测'},
  broken:{cls:'bad',text:'异常接入'},
  unbound:{cls:'off',text:'未接入'}
}[c.state]||{cls:'off',text:'未接入'});
function capabilities() {
  const total=state.catalog.length;
  const count=s=>state.catalog.filter(c=>c.state===s).length;
  const bound=count('bound'),pending=count('pending'),broken=count('broken');
  const roots=[capToolsDir||'插件内 tools/',...capRoots.filter(Boolean)];
  return pageHead('能力管理','先给出目录，洛水选择后再展开用法。')+
    `<div class="callout">${total} 项展示能力 · <strong>${bound} 项已接入</strong>${pending?` · ${pending} 项待检测`:''}${broken?` · <b class="bad-text">${broken} 项异常</b>`:''}。检测结果只认现场，AI 只负责说原因。${total?`<label class="bind-meter-wrap">接入进度 ${bound}/${total}<progress class="bind-meter" value="${bound}" max="${total}"></progress></label>`:''}</div>`+
    `<div class="cap-roots"><span class="cap-roots-label">工具允许范围</span>${roots.map(r=>`<code>${esc(r)}</code>`).join('')}${button('roots','改范围','','secondary small')}${button('scan','AI 扫一遍','','secondary small')}${button('tool-new','新建工具','','secondary small')}${button('del-mode',delMode?'退出删除':'删除工具','','secondary small')}${button('fix-all','修复记录','','secondary small')}</div>`+
    (delMode?delBar():'')+
    `<div class="cap-grid">${state.catalog.map((c,i)=>{
      const tag=capTag(c),icon=['◇','◈','✧','⌕'][i%4],probe=c.probe,busy=!!c.probing;
      return `<article class="cap-card is-${esc(c.state)}">
        <div class="cap-header"><span class="cap-icon">${icon}</span><span class="state-tag ${tag.cls}">${tag.text}</span>${delMode?`<button class="text-button cap-pick ${delPicked.has(c.id)?'picked':''}" data-action="del-pick" data-id="${esc(c.id)}" ${c.builtin?'disabled title="内置的删不掉，要停用请用「取消接入」"':''}>${c.builtin?'内置':(delPicked.has(c.id)?'✓ 已选':'○ 选中')}</button>`:''}</div>
        <h3>${esc(c.name)}</h3>
        <code>${esc(c.tool_ref)}</code>
        ${c.pointer?`<p class="cap-pointer" title="${esc(c.pointer)}">${esc(c.pointer)}${c.binding?.api?.model?' · '+esc(c.binding.api.model):''}</p>`:''}
        ${c.detail?`<p class="cap-detail line-${esc(c.state)}">${esc(c.detail)}</p>`:''}
        ${busy?`<p class="cap-probing"><i></i>${esc(c.probing)}</p>`:''}
        ${c.probe_error?`<p class="cap-error">检测没跑起来：${esc(c.probe_error)}</p>`:''}
        ${c.state==='broken'&&probe?`<div class="cap-verdict"><p>${esc(probe.verdict||'没有给出原因')}</p>${probe.advice?`<p class="cap-advice">${esc(probe.advice)}</p>`:''}<small>AI 生成，请注意甄别 · 建议前往「从绫开始」插件官方群聊咨询</small></div>`:''}
        <p>${c.risk?'外部影响级别 '+c.risk+' · 受宿主硬授权限制':({
          bound:'仅读取或创作，不改变他人数据',
          pending:'还没检测，不知道它现在能不能用',
          broken:'接线有问题，实际调用多半会失败',
          unbound:'能力还没有接线，实际调用会停在未接入'
        }[c.state]||'能力还没有接线，实际调用会停在未接入')}</p>
        <div class="row-meta">预计 ${Math.round(c.seconds/60)} 分钟 · ${c.points} 日程点</div>
        <div class="cap-actions">
          <button class="button secondary small" data-action="bind" data-id="${esc(c.id)}">选择指向</button>
          <button class="button secondary small" data-action="probe" data-id="${esc(c.id)}" ${busy?'disabled':''}>AI 检测</button>
          ${c.binding?`<button class="text-button" data-action="probe-log" data-id="${esc(c.id)}">检测详情</button>`:''}
          ${c.state==='broken'&&['toolkit','plugin'].includes(c.binding?.mode)?`<button class="text-button" data-action="scan-up" data-id="${esc(c.id)}">往上找找</button>`:''}
          ${c.state!=='bound'?`<button class="text-button" data-action="scan-one" data-id="${esc(c.id)}">自动找</button>`:''}
          ${(c.state==='broken'||c.state==='pending'||(c.probe_status==='empty'))&&c.binding?`<button class="text-button" data-action="fix" data-id="${esc(c.id)}">AI 修一下</button>`:''}
        </div>
      </article>`;
    }).join('')}</div>`;
}
/* ---- 删除注册的工具：批量选 → 列清单确认 → 真删 ---- */
let delMode = false;
const delPicked = new Set();

function delBar() {
  const n = delPicked.size;
  const can = state.catalog.filter(c => !c.builtin).length;
  return `<div class="cap-roots del-bar"><span class="cap-roots-label">已选 ${n} 项 · 可删 ${can} 项（内置 15 项不能删）</span>`
    + `<button class="button secondary small" data-action="del-all">全选可删的</button>`
    + `<button class="button secondary small" data-action="del-clear" ${n?'':'disabled'}>清空</button>`
    + `<button class="button primary small" data-action="del-go" ${n?'':'disabled'}>删除选中的 ${n} 项…</button>`
    + `<button class="button secondary small" data-action="del-mode">退出</button></div>`;
}

function deleteConfirm() {
  const rows = state.catalog.filter(c => delPicked.has(c.id));
  if (!rows.length) { notify('先选要删的工具'); return; }
  const can = rows.filter(c => !c.builtin).length;
  $('#dialog-title').textContent = '确认删除这 ' + rows.length + ' 个？';
  $('#form-error').textContent = '';
  $('#save-record').hidden = true;
  $('#form-fields').innerHTML =
    '<p class="label">下面这些会被删掉，删完不能恢复：</p>'
    + rows.map(c=>`<p class="del-row"><strong>${esc(c.name)}</strong> <code>${esc(c.id)}</code>${c.builtin?' <small>内置，不能删</small>':''}</p>`).join('')
    + '<p class="label">删的是登记：指向、检测记录、修复记录一起清掉。目录里的文件一个字节都不动。'
    + (can < rows.length ? ' 内置那 15 项会被跳过。' : '') + '</p>'
    + '<div class="detail-actions">'
    + `<button type="button" class="button primary small" data-action="del-do" ${can?'':'disabled'}>确定删除</button>`
    + '<button type="button" class="button secondary small" data-close="editor">再想想</button></div>';
  $('#editor').showModal();
}

async function deleteDo() {
  const ids = state.catalog.filter(c => delPicked.has(c.id) && !c.builtin).map(c => c.id);
  if (!ids.length) { $('#form-error').textContent = '没有可删的（内置项不能删）'; return; }
  try {
    const res = await api('/capabilities/delete', {ids});
    $('#editor').close();
    delMode = false; delPicked.clear();
    await reload();
    const gone = (res.deleted || []).length, skip = res.skipped || [];
    notify(skip.length
      ? `删了 ${gone} 个；${skip.length} 个没删：` + skip.map(x=>x.id + '（' + x.why + '）').join('、')
      : `已删除 ${gone} 个工具`);
  } catch (e) { $('#form-error').textContent = String(e.message || e).slice(0, 200); }
}

const micros=value=>`${(Number(value||0)/1000000).toFixed(6).replace(/0+$/,'').replace(/\.$/,'')} 元`;
const activityTitle=id=>state.records.find(r=>r.id===id)?.payload?.title||'临时事项';
const wakeTime=ms=>new Date(ms).toLocaleString('zh-CN',{timeZone:state.profile.timezone,month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});
function guidancePanel(p){
  const r=state.runtime||{};
  const choices=[['A','轻度引导','显示当天待办数。空闲时偶尔带入一条牵挂或旧文，不补固定范文。'],
    ['B','高度自由','只补充当天待办数，不推荐旧文或兴趣。'],
    ['C','最大限度自主','不推送待办数、旧文或兴趣。按需翻阅，可自选休息 1–240 分钟。']];
  const current=choices.find(([id])=>id===p.solo_guidance);
  if(!current)return `<section class="setting-panel"><h2>独处引导</h2><p>当前后端未返回引导设置，请核对插件版本。</p></section>`;
  return `<section class="setting-panel"><form id="guidance-form" data-revision="${Number(p.revision)}">
    <fieldset><legend>独处引导</legend><p>决定空闲时主动提供哪些材料。明确提醒照常保留，不改变权限、预算或安静时段。</p>
    ${choices.map(([id,title,detail])=>`<label class="guidance-option"><input type="radio" name="mode" value="${id}" ${current[0]===id?'checked':''}><span><strong>${id} · ${title}${id==='C'?'（默认）':''}</strong><small>${detail}</small></span></label>`).join('')}
    </fieldset>
    <fieldset><legend>独处时的提示词</legend>
      <p>写进每次独处的上下文。留空使用内置默认；「计划 / 想象 / 实际经历要分清」那几条执行约束由系统固定附加，不会被这里的自定义覆盖。</p>
      <label class="field" for="solo-prompt">补充提示词<textarea id="solo-prompt" name="solo_prompt" rows="6" maxlength="4000" placeholder="留空：使用内置的独处提示词">${esc(r.solo_prompt||'')}</textarea></label>
      <label class="guidance-option"><input type="checkbox" name="solo_show_activity_hints" ${r.solo_show_activity_hints!==false?'checked':''}><span><strong>带上「可以做的事情」</strong><small>只是参考，不是任务清单。</small></span></label>
      <label class="field" for="solo-hints">可以做的事情<textarea id="solo-hints" name="solo_activity_hints" rows="6" maxlength="4000" placeholder="留空：使用内置的参考清单">${esc(r.solo_activity_hints||'')}</textarea></label>
    </fieldset>
    <div class="detail-actions"><button type="submit" class="button primary" disabled>保存</button><span role="status">当前：${current[0]} · ${current[1]}</span></div>
    <p role="alert"></p></form></section>`;
}
/* 2026-12-25：文件规则单独一块，跟独处引导分开 */
function fsChipHtml(raw,target){
  const lines=String(raw||'').split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
  if(!lines.length)return '<p class="muted">还没有选。</p>';
  return lines.map(x=>`<span class="fs-chip"><span>${esc(x)}</span><button type="button" class="fs-chip-x" data-action="fs-remove" data-target="${target}" data-path="${esc(x)}" aria-label="移除这个文件夹">×</button></span>`).join('');
}
function filesPanel(p){
  const r=state.runtime||{};
  const on = r.fs_block_c!==false;
  const hasAllow = (r.fs_allow||'').trim();
  const hasDeny  = (r.fs_deny||'').trim();
  return `<section class="setting-panel"><form id="files-guard-form" data-revision="${Number(p.revision)}">
    <fieldset><legend>文件与路径</legend>
      <p>独处时怎么对待磁盘上的文件。黑名单里的路径一律不许碰；白名单里的可以直接用；两个名单都不在的，由她自己判断。C 盘默认不动——除非白名单里明确写了那个位置。</p>
      <label class="guidance-option"><input type="checkbox" name="fs_block_c" ${on?'checked':''}><span><strong>默认不动 C 盘的文件</strong><small>关掉之后 C 盘就跟其他盘一样，只剩白名单 / 黑名单两道线。</small></span></label>
      <div class="field fs-field"><span class="fs-label">白名单 <small>可以直接用</small></span>
        <input type="hidden" name="fs_allow" value="${esc(r.fs_allow||'')}">
        <div class="fs-chips" id="fs-chips-fs_allow">${fsChipHtml(r.fs_allow,'fs_allow')}</div>
        <button type="button" class="button secondary small" data-action="fs-browse" data-target="fs_allow">＋ 选择文件夹加入白名单</button>
      </div>
      <div class="field fs-field"><span class="fs-label">黑名单 <small>一律不许碰</small></span>
        <input type="hidden" name="fs_deny" value="${esc(r.fs_deny||'')}">
        <div class="fs-chips" id="fs-chips-fs_deny">${fsChipHtml(r.fs_deny,'fs_deny')}</div>
        <button type="button" class="button secondary small" data-action="fs-browse" data-target="fs_deny">＋ 选择文件夹加入黑名单</button>
      </div>
      <label class="field" for="fs-rules">自定义规则（写给她看的补充说明，纯文本）<textarea id="fs-rules" name="fs_rules" rows="4" maxlength="2000" placeholder="比如：只读不改；碰别人的文件夹前先说一声">${esc(r.fs_rules||'')}</textarea></label>
    </fieldset>
    <div class="detail-actions"><button type="submit" class="button primary" disabled>保存</button><span role="status">当前：C 盘${on?'默认不动':'默认可用'} · 白名单${hasAllow?'已设':'未设'} · 黑名单${hasDeny?'已设':'未设'}</span></div>
    <p role="alert"></p></form></section>`;
}

/* 2026-12-25：文件夹浏览器（页内下钻，选了就往名单里加一条） */
let fsBrowseState=null;
function renderFsBrowser(){
  const s=fsBrowseState;if(!s)return;
  $('#fs-browser-title').textContent='选择文件夹 → '+(s.target==='fs_deny'?'黑名单':'白名单');
  $('#fs-browser-bar').innerHTML=`<button type="button" class="button secondary small" data-fs-nav="up" ${s.parent?'':'disabled'}>上一级</button><span class="fs-browser-cur">${esc(s.path||'这台电脑')}</span>`;
  $('#fs-browser-list').innerHTML=s.dirs.length
    ? s.dirs.map(d=>`<button type="button" class="dir-row" data-fs-nav="dir" data-path="${esc(d.path)}">${esc(d.name)}</button>`).join('')
    : '<p class="muted">这一层没有子文件夹。</p>';
  $('#fs-browser-take').disabled=!s.path;
}
async function fsBrowseTo(path){
  const err=$('#fs-browser-error'); if(err) err.textContent='';
  try{
    const data=await api('/fs/browse',{path:path||''});
    if(!fsBrowseState)return;
    fsBrowseState.path=data.path||''; fsBrowseState.parent=data.parent||''; fsBrowseState.dirs=data.dirs||[];
    renderFsBrowser();
  }catch(e){ if(err) err.textContent=e.message||'读不了这个文件夹'; }
}
function openFsBrowser(target){
  fsBrowseState={target:target||'fs_allow',path:'',parent:'',dirs:[]};
  renderFsBrowser();
  $('#fs-browser').showModal();
  fsBrowseTo('');
}
function fsSetList(target,lines){
  const form=$('#files-guard-form'); if(!form)return;
  const box=form.querySelector(`[name=${target}]`); if(!box)return;
  box.value=lines.join('\n');
  const wrap=$('#fs-chips-'+target); if(wrap) wrap.innerHTML=fsChipHtml(box.value,target);
  box.dispatchEvent(new Event('input',{bubbles:true}));
}
function takeFsPath(){
  const s=fsBrowseState; if(!s||!s.path)return;
  const form=$('#files-guard-form'); if(!form)return;
  const box=form.querySelector(`[name=${s.target}]`); if(!box)return;
  const lines=box.value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
  if(!lines.includes(s.path)) lines.push(s.path);
  fsSetList(s.target,lines);
  $('#fs-browser').close();
}
function fsRemovePath(target,path){
  const form=$('#files-guard-form'); if(!form)return;
  const box=form.querySelector(`[name=${target}]`); if(!box)return;
  const lines=box.value.split(/\r?\n/).map(x=>x.trim()).filter(x=>x&&x!==path);
  fsSetList(target,lines);
}

function bindFilesPanel(){
  const form=$('#files-guard-form');if(!form)return;
  const save=form.querySelector('button[type=submit]'),error=form.querySelector('[role=alert]');
  const fields=()=>[...form.querySelectorAll('fieldset,textarea,input,button')];
  const r=state.runtime||{};
  const values=()=>({blockC:form.querySelector('[name=fs_block_c]').checked,
    allow:(form.querySelector('[name=fs_allow]').value||'').trim(),
    deny:(form.querySelector('[name=fs_deny]').value||'').trim(),
    rules:(form.querySelector('[name=fs_rules]').value||'').trim()});
  const dirty=()=>{const v=values();return v.blockC!==(r.fs_block_c!==false)||v.allow!==(r.fs_allow||'')||v.deny!==(r.fs_deny||'')||v.rules!==(r.fs_rules||'');};
  form.onchange=form.oninput=()=>{save.disabled=!dirty();error.textContent='';};
  form.onsubmit=async event=>{
    event.preventDefault();if(save.disabled)return;
    const v=values();save.disabled=true;fields().forEach(x=>x.disabled=true);
    let written=false;
    try{
      await api('/config',{patch:{runtime:{fs_block_c:v.blockC,fs_allow:v.allow,fs_deny:v.deny,fs_rules:v.rules}},
        expected_revision:Number(form.dataset.revision),op_id:op()});
      written=true;
      if(!form.isConnected)return;
      const next=await api('/state');
      if(!form.isConnected)return;
      state=next;render();notify('文件规则已保存，下次唤醒生效。');
    }catch(e){
      if(!form.isConnected)return;
      fields().forEach(x=>x.disabled=false);save.disabled=false;
      error.textContent=written?'已提交，未能核实当前设置。请刷新后确认。':(e.message||'未能保存，请刷新后重试。');
    }
  };
  const dlg=$('#fs-browser');
  if(dlg){
    dlg.onclick=event=>{
      const b=event.target.closest('[data-fs-nav]'); if(!b)return;
      const how=b.dataset.fsNav;
      if(how==='up'){ if(fsBrowseState&&fsBrowseState.parent) fsBrowseTo(fsBrowseState.parent); }
      else if(how==='dir'){ fsBrowseTo(b.dataset.path||''); }
    };
    dlg.onkeydown=null;
    const take=$('#fs-browser-take'); if(take) take.onclick=takeFsPath;
  }
}
function bindGuidance(){
  const form=$('#guidance-form');if(!form)return;
  const save=form.querySelector('button[type=submit]'),error=form.querySelector('[role=alert]');
  const fields=()=>[...form.querySelectorAll('fieldset,textarea,input,button')];
  const r=state.runtime||{};
  const values=()=>({mode:(form.querySelector('input[name=mode]:checked')||{}).value,
    prompt:(form.querySelector('[name=solo_prompt]').value||'').trim(),
    hints:(form.querySelector('[name=solo_activity_hints]').value||'').trim(),
    show:form.querySelector('[name=solo_show_activity_hints]').checked});
  const dirty=()=>{const v=values();return v.mode!==state.profile.solo_guidance||v.prompt!==(r.solo_prompt||'')||v.hints!==(r.solo_activity_hints||'')||v.show!==(r.solo_show_activity_hints!==false);};
  form.onchange=form.oninput=()=>{save.disabled=!dirty();error.textContent='';};
  form.onsubmit=async event=>{
    event.preventDefault();if(save.disabled)return;
    const v=values();save.disabled=true;fields().forEach(x=>x.disabled=true);
    let written=false;
    try{
      await api('/config',{patch:{solo_guidance:v.mode,runtime:{solo_prompt:v.prompt,solo_activity_hints:v.hints,solo_show_activity_hints:v.show}},expected_revision:Number(form.dataset.revision),op_id:op()});
      written=true;
      if(!form.isConnected)return;
      const next=await api('/state');
      if(!form.isConnected)return;
      if(next?.profile?.solo_guidance!==v.mode)throw Error('引导设置尚未核实');
      state=next;render();notify('独处设置已保存，下次唤醒生效。');
    }catch(e){
      if(!form.isConnected)return;
      fields().forEach(x=>x.disabled=false);save.disabled=false;
      error.textContent=written?'已提交，未能核实当前设置。请刷新后确认。':(e.message||'未能保存，请刷新后重试。');
    }
  };
}
function settings() {
  const p=state.profile, a=p.autonomy;
  const owner = x => ({bot:'Bot 自己',preset:'插件预设',template:'事实模板',policy:'预设边界'}[x]);
  const pending=state.wakes.filter(w=>w.status==='pending');
  const budget=state.budget,activities=state.activities||[], sessions=state.sessions||[];
  const tabs=[
    ['appearance','称呼与外观',`<section class="setting-panel appearance-panel"><div class="appearance-intro"><h2>称呼与外观</h2><p>用你习惯的名字和颜色。仅保存在当前浏览器，不改变角色设定。</p></div><form id="appearance-form"><label class="field" for="display-name">Bot 的称呼<input id="display-name" name="display_name" value="${esc(displayName)}" maxlength="24" required autocomplete="off" aria-describedby="name-hint"></label><p id="name-hint" class="label">1–24 个字符；空白称呼不会保存。</p><div class="detail-actions"><button class="button primary" type="submit">保存称呼</button><button class="button secondary" type="button" data-action="reset-name">恢复默认称呼</button></div><p id="appearance-error" role="alert"></p></form>${appearanceChoices()}<div class="appearance-motion">${motionSelect()}<p class="label">首页封面与生活场景共用此效果。系统开启减少动态效果时，停止自动轮播并使用静态切换。</p></div></section>`],

    ['bounds','一天的边界',`<section class="setting-panel"><h2>一天的边界</h2><p>适用于所有唤醒来源。</p><div class="stat-line"><span>时区</span><strong>${esc(p.timezone)}</strong></div><div class="stat-line"><span>安静时段</span><strong>${p.quiet_start} — ${p.quiet_end}</strong></div><div class="stat-line"><span>运行形态</span><strong>${({phone:'手机版 · 纯 API',cpu_pc:'无独显电脑',gpu_pc:'有独显电脑'})[p.form]||esc(p.form)}</strong></div><div class="stat-line"><span>每日工具时间上限</span><strong>${Math.round(p.max_seconds/60)} 分钟</strong></div><div class="stat-line"><span>每日调用上限</span><strong>${p.max_calls} 次</strong></div><div class="stat-line"><span>每日费用上限</span><strong>${micros(p.max_cost)}</strong></div><div class="stat-line"><span>每次醒来待多久</span><strong>${p.awake_minutes?p.awake_minutes+' 分钟':'办完就收'}</strong></div><div class="stat-line"><span>旧版时长（不强制）</span><strong>${p.min_online_minutes?p.min_online_minutes+' 分钟':'不强制'}</strong></div><div class="stat-line"><span>额外唤醒上限</span><strong>${p.max_wakes} 次</strong></div><div class="detail-actions">${button('config','调整边界','','secondary')}${button('rule','日程规则','','secondary')}</div></section>`],
    ['wake','唤醒与会话',`<section class="setting-panel"><h2>唤醒与会话</h2><p>${pending.length} 个待触发唤醒 · ${sessions.length} 个近期会话（最多显示 10 个）</p>${state.wakes.slice(0,12).map(w=>`<div class="stat-line"><span>${esc(wakeTime(w.due_at))} · ${esc(w.reason)}<br><small>${labels[w.status]||esc(w.status)} · ${w.source==='base'?'基础':w.source==='bot'?'Bot 自建':w.source==='plan'?'日程提醒':'管理员'}</small></span>${w.status==='pending'&&['manual','bot'].includes(w.source)?`<button class="text-button" data-action="cancel-wake" data-id="${w.id}">取消</button>`:''}</div>`).join('')||'<p>还没有唤醒记录。</p>'}<div class="detail-actions">${button('wake','添加唤醒','','secondary')}${button('wake-config','基础唤醒','','secondary')}${button('tick','立即扫描一次','','secondary')}</div><p>手动扫描只触发一次现有调度逻辑；不会绕过安静时段、暂停状态或工具未接入边界。</p>${sessions.map((s,i)=>`<div class="stat-line"><span>会话 ${i+1} · ${labels[s.status]||esc(s.status)} · ${new Date(s.created_at).toLocaleString('zh-CN',{timeZone:p.timezone})}</span>${button('session','查看事件',s.id,'secondary small')}</div>`).join('')}</section>`],
    ['budget','预算台账',`<section class="setting-panel"><h2>预算台账</h2><p>仅可信适配器可以结算。未知状态会继续冻结预留，不自动重发。</p><div class="stat-line"><span>当日已用 / 上限</span><strong>${budget.used_calls||0} / ${p.max_calls} 次 · ${Math.round((budget.used_seconds||0)/60)} / ${Math.round(p.max_seconds/60)} 分钟</strong></div><div class="stat-line"><span>预留冻结</span><strong>${budget.held_calls||0} 次 · ${Math.round((budget.held_seconds||0)/60)} 分钟 · ${micros(budget.held_cost)}</strong></div><div class="stat-line"><span>当日保守扣账</span><strong>${micros(budget.used_cost)}</strong></div><div class="stat-line"><span>额外唤醒已用</span><strong>${budget.extra_wakes||0} / ${p.max_wakes} 次</strong></div><div class="callout">${state.runtime.mode==='preview'?'独立预览不调用真实模型。':state.runtime.request_cap_micros<0?'尚未确认模型计价，自动调用会被拒绝。请在插件配置填写每次请求的扣账上界。':'按配置上界扣账，不是供应商账单。公开检索：'+(state.runtime.search?'已允许':'关闭')+'。从绫协作：'+(state.runtime.peer_enabled?'已启用，需对端配合':'关闭')+'。'}</div></section>`],
    ['exec','执行事实与断点',`<section class="setting-panel"><h2>执行事实与断点</h2><p>来自后端执行台账的最近事项；状态未知代表结果尚待核对。计划和插画不算执行凭据。</p>${activities.length?activities.map(x=>`<div class="stat-line activity-line"><span>${esc(x.local_date)} · ${esc(topicName(x.topic_id))} × ${esc(actionName(x.action_id))}<br><strong>${esc(activityTitle(x.schedule_id))}</strong><br><small>${labels[x.status]||esc(x.status)}${x.checkpoint&&x.checkpoint!=='{}'?' · 断点 '+esc(x.checkpoint):''}</small></span></div>`).join(''):'<p>还没有真实执行登记。未接入的工具不会在此生成完成记录。</p>'}</section>`],
    ['outbox','旧素材包',`<section class="setting-panel"><h2>从绫素材投递箱</h2><p>这里显示旧素材包。聊天手札同步请看「从绫协作」。</p>${state.outbox.slice(0,8).map(o=>`<div class="stat-line"><span>${esc(o.day)} · 第 ${o.revision} 版 · ${labels[o.status]||esc(o.status)}<br><small>重试 ${o.attempts} 次${o.error?' · '+esc(o.error):''}</small></span></div>`).join('')||'<p>尚未整理可投递素材。</p>'}<div class="detail-actions">${button('material','整理今日素材','','secondary')}</div><p>当前 receiver 未绑定，不会向其它插件实际发送。</p></section>`],
  ];
  tabs.unshift(['rules','唤醒规则',Live.rules()],['peer','从绫协作',Live.peer()]);
  const cur=tabs.find(t=>t[0]===settingsTab)||tabs[0];
  return pageHead('生活设置','完全自主 · 管理员会话唤醒')+
    `<div class="subtabs" role="tablist" aria-label="设置分类">${tabs.map(([k,label])=>`<button type="button" role="tab" aria-selected="${k===cur[0]}" class="subtab ${k===cur[0]?'is-active':''}" data-action="settings-tab" data-tab="${k}">${label}</button>`).join('')}</div>`+
    `<div class="subtab-panel" role="tabpanel">${cur[2]}</div>`;
}
/* ------------------------------------------------------------------ 更新
   参考从绫的「更新」：按版本列，最新在最上面。
   第一次发布，先把插件介绍写在这里；以后每版往上加一条。 */
const CHANGELOG = [
  {
    version: '0.6.0',
    date: '2026-12-29',
    tag: '书架与留言板',
    lead: '作品架长成了一架**书架**，散着的稿子归成一本本书，点开就真的翻开它。她独处时能**记下想你的那一瞬**，也能在这本册子里**读到你的留言**。',
    sections: [
      { title: '重点 · 作品架变成书架', items: [
        '==作品架上的散稿，现在按「书」归拢==：一本一本立在架上，各有书名、一句话简介与篇数',
        '**点开一本书就真的翻开它**：封面页 → 目录页 → 正文，纸页能拖着翻，正文按页读',
        '用的是**《从绫开始》那本 diarybook 组件**，手感和从绫的书一致',
        '书里哪一篇有多个版本，书页右上角会出现**版本下拉**，一次读到它改过的每一版',
        '哪本书新添了内容，书脊上挂一枚**「新」小圆点**，翻开一次就自动消掉',
      ]},
      { title: '重点 · 书的封面，她自己画（新）', items: [
        '每本书都能有一张**自己画的封面**：书架上铺满，翻开书的第一页就是它',
        '`life_studio action=cover` 挂封面 —— 图从哪来都行（==本地生图 / 云端生图==），给个图片路径就好',
        '**标题怎么放由她自己挑**：`baked`＝书名直接画进图里，书页上不再叠字；`typeset`＝图只当画，书名与简介另排在封面上',
        '封面图跟手札配图存在同一个目录，用的是同一套校验；`image` 留空就是把封面撤下来',
        '书架上的书：有封面的铺图 + 书名压底，没封面的还是原来的纸面书脊',
      ]},
      { title: '重点 · 留言板（新）', items: [
        '面板今天页多了一个按钮「**留一条言**」，写给独处时的她 —— ==不是安排，也不用非得回==',
        '她醒来时，没看过的留言会**跟着独处材料亮一次**；看过就收走，不会反复提醒',
        '她可以挑一条**回一句话**（life_guestbook），回了的话就摊在右页上',
        '你**只能撤下她还没看到的那几条**，看过的撤不下来 —— 话出口了就是出口了',
        '留言板是一册**双页手账**：左页你的话、右页她的回信，中缝是金属环；三套纸随时换 —— **青山 / 花笺 / 星夜**',
      ]},
      { title: '重点 · 唤醒日志（新）', items: [
        '每一次独处（成功或失败）都留一条账：**时间 / 来源 / 缘由 / 步数 / 用时**',
        '下面是她那一刻**思考的全文与用过的工具** —— 想知道她一个人时在忙什么，看这里',
        '可按来源筛：**日程 / 自己 / 管理员 / 自己的时间 / 在线**，30 条一页往下翻',
        '还没到点的未来唤醒不上日志（这是有意的）',
      ]},
      { title: '重点 · 发出去的消息，留个来路', items: [
        '之前留了个坑：她独处时给你发消息，下一轮聊天里**不记得这条消息是为什么发的** —— ==这一版补上了==',
        '新工具 **life_message_context**：发消息前先写一句来路（当时在做什么、为什么想起这个）',
        '来路会**跟着那个会话的下一轮请求一起被她看到**，但只给模型看：不进历史、聊天窗口里也不显示',
        '同一个会话**24 小时内有效、最多同时 3 条**，不会越堆越长；也能用它读别的会话最近聊了什么',
      ]},
      { title: '独处里能发消息了', items: [
        '把 AstrBot 自带的 **send_message_to_user** 挂进了独处的工具层 —— 之前她一个人时手里没有这张牌',
        '独处仍然**不等于主动聊天**：醒来不等于要发消息，真有话说才发',
      ]},
      { title: '工具层', items: [
        '独处时挂给模型的工具 **21 个 → 23 个**，新增 life_message_context / life_guestbook',
        '**life_studio 重写**：list 列书架 / 列书目、new 开一本新书、save 往书里存或续写、read 读一篇、move 把一篇挪到别的书',
      ]},
      { title: '数据表', items: [
        '新增 **collections**（书）、**chat_context**（消息来路）、**guestbook**（留言板）三张表',
        'collections 加了封面三列：**cover / cover_mode / cover_at**',
        'drafts 加了一列 collection；老库自动迁移：没有归处的稿子先进「**散页**」，不会丢',
      ]},
      { title: '修', items: [
        '面板嵌在 iframe 里**没有弹窗权限**，confirm() / prompt() 一律静默失效（window.confirm 永远返回 false）—— 留言「撤下」改成页面内的确认框',
        '面板的插件页在 sandbox iframe 里（没有 allow-same-origin），**img 直连插件接口带不上登录态**，401 之后被浏览器当垃圾挡掉（ORB）—— 封面图与手札配图改走接口取 base64 再塞回 img，==图这才显示得出来==',
      ]},
    ],
  },
  {
    version: '0.5.1',
    date: '2026-12-25',
    tag: '首次发布',
    lead: '这是「自有日常 · 生活」的第一个版本。它给 AI 一段属于自己的时间：不聊天的时候也能自己醒来，决定想做点什么，做完把经历留下来。',
    sections: [
      { title: '自主唤醒', items: [
        '固定时刻 / 固定间隔 / 时间窗口随机 / 仅自主，四种唤醒规则',
        '安静时段、单次独处时长、每日额外唤醒次数与额度',
        '日程到期唤醒、AI 自己设的提醒、管理员手动唤醒',
      ]},
      { title: '独处思考', items: [
        '每次醒来按当前人格、时间、日程、历史进度与可用工具自己决定做什么',
        '可翻阅过去的记录、继续没做完的事，也可主动休息 1–240 分钟',
        '独处不等于主动聊天：醒来不等于要发消息',
      ]},
      { title: '日程 · 兴趣 · 牵挂', items: [
        'AI 自己排日程：可改期、暂缓、取消、完成',
        '兴趣会自己记录、自己扩展',
        '牵挂四种状态：想继续 / 等一等 / 先搁置 / 已放下',
      ]},
      { title: '生活手札（图文混排）', items: [
        '手札可带图片、视频、链接，在正文里用 {{1}} {{2}} 决定位置',
        '标记单独成行＝整段大图；跟在句子后面＝贴在一侧的小图；{{1,2}}＝并排',
        '可标重要度、主题与工具；改过的手札保留修订记录',
        '页面是阅读器格式，可按日期、分类、关键词翻看',
      ]},
      { title: '作品架与活动记录', items: [
        '文章、小说、诗歌等可保存为作品，支持多版本继续写',
        '活动、成果与进度都会留下来，下次独处接着做',
      ]},
      { title: '工具层（按需挂载）', items: [
        '先给目录，挑中再挂具体工具，不把几十个工具一次塞进提示词',
        '四种接入：AstrBot 插件 / 本地工具包 / 手写流程 / 自定义 API',
        '工具探测、故障分析与 AI 修复，管理面板里点点就能接',
      ]},
      { title: '与「从绫开始」协作', items: [
        '读它的作息与睡眠状态，休息时不打扰',
        '手札可同步过去，日记可逐篇授权',
      ]},
      { title: '边界与安全', items: [
        '默认暂停：装上不会自己动，需要管理员手动开启',
        '每日调用次数 / 工具时间 / 费用上限，安静时段',
        '文件访问规则：默认不动 C 盘，白名单可直接用、黑名单一律不碰，都不在由她自己判断，还能写自定义规则',
        '追加式审计：改过的记录保留历史，不会悄悄被覆盖',
      ]},
      { title: '管理面板', items: [
        '今天 / 日程 / 生活记忆 / 图册 / 工具 / 唤醒设置 / 更新',
        '独立于 AstrBot 自身界面，浅色深色两套主题',
      ]},
      { title: '0.5.1 修订', items: [
        '作者署名改为「洛水 & 望山」',
        '安装包与仓库剔除运行期数据（手札配图、data/ 临时目录），包体 14 MB',
      ]},
      { title: '0.5.2 修订', items: [
        '日志改用 AstrBot 提供的 logger（不再用 Python 内置 logging）',
        '手札附件改存 data/plugin_data/astrbot_plugin_life/journal/，页面经插件接口读取',
        '搜索工具包的日报与去重表改存 data/plugin_data/astrbot_plugin_life/search/',
      ]},
      { title: '0.5.3 修订', items: [
        '独立预览脚本（server.py）的默认数据库改存 data/plugin_data/astrbot_plugin_life/，不再写 .life-data',
      ]},
    ],
  },
];
/* 更新页里允许两种轻标记：**加粗**（重点词）、==强调色==（这一版最要紧的一句）。
   先 esc 再换，别让内容里的尖括号跑成标签。 */
function rich(t) {
  return esc(t)
    .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
    .replace(/==(.+?)==/g, '<mark class="cl-hl">$1</mark>');
}
function changelog() {
  const rels = CHANGELOG.map(rel => `
    <article class="cl-rel">
      <div class="cl-head">
        <span class="cl-ver">v${esc(rel.version)}</span>
        <span class="cl-date">${esc(rel.date)}</span>
        ${rel.tag ? `<span class="cl-tag">${esc(rel.tag)}</span>` : ''}
      </div>
      ${rel.lead ? `<p class="cl-lead">${rich(rel.lead)}</p>` : ''}
      ${(rel.sections||[]).map(sec => `
        <section class="cl-sec">
          <h3>${rich(sec.title)}</h3>
          <ul>${(sec.items||[]).map(x => `<li>${rich(x)}</li>`).join('')}</ul>
        </section>`).join('')}
    </article>`).join('');
  return pageHead('更新', `自有日常 · 生活　·　v${esc(CHANGELOG[0]?.version||'0.6.0')}　·　${esc(CHANGELOG[0]?.tag||'首次发布')}`) +
    `<div class="cl-wrap">
       <section class="cl-intro">
         <img class="cl-logo" src="./media/04.webp" alt="自有日常 · 生活">
         <div>
           <h2>自有日常 · 生活</h2>
           <p>让 AI 在不聊天的时候，也有自己的时间。</p>
           <p class="cl-meta">astrbot_plugin_life · 0.6.0 · 默认暂停，需要管理员开启</p>
         </div>
       </section>
       ${rels}
     </div>`;
}
/* 两列分栏：按时间左右交替放，短的就往上顶，不会像 grid 那样互相撑出空洞。
   窄屏直接单列，顺序还是对的。 */
function twoCols(rows, draw){
  if(window.innerWidth <= 900) return rows.map(draw).join('');
  const left=[], right=[];
  rows.forEach((row,i)=>(i%2?right:left).push(row));
  return `<div class="journal-cols"><div class="journal-col">${left.map(draw).join('')}</div>`
       + `<div class="journal-col">${right.map(draw).join('')}</div></div>`;
}

async function activitiesPage(){
  let rows=[],decisions=[];let failure='';
  try{[rows,decisions]=await Promise.all([api('/activities'),api('/activity-decisions')]);rows=rows||[];decisions=decisions||[];}catch(e){failure=e.message||'暂时无法读取活动';}
  const stateLabel={ready:'待开始',running:'进行中',paused:'已暂停',review:'待你复核',completed:'已完成',abandoned:'已放弃'};
  const actions={ready:[['start','开始']],running:[['checkpoint','保存断点'],['pause','暂停'],['complete','完成']],paused:[['resume','恢复至复核'],['abandon','放弃']],review:[['continue','确认继续'],['complete','确认完成'],['abandon','放弃']]};
  const cards=rows.map(a=>`<article class="activity-card"><div class="activity-card-head"><div><span class="activity-state state-${esc(a.state)}">${stateLabel[a.state]||esc(a.state)}</span><h2>${esc(a.title)}</h2><small>版本 ${a.revision} · 更新 ${new Date(a.updated_ms).toLocaleString('zh-CN')}</small></div><button class="text-button" data-action="activity-history" data-id="${esc(a.id)}">查看记录</button></div><pre class="activity-checkpoint">${esc(JSON.stringify(JSON.parse(a.checkpoint||'{}'),null,2))}</pre><div class="activity-actions">${(actions[a.state]||[]).map(([action,label])=>`<button class="button secondary small" data-action="activity-${action}" data-id="${esc(a.id)}" data-revision="${a.revision}">${label}</button>`).join('')}</div></article>`).join('');
  return pageHead('持续活动','由你明确创建和推进；中断恢复后先交回复核，不会自动重做。')+`<section class="setting-panel activity-create"><h2>新建一件事</h2><form id="activity-create-form"><label class="field">活动名称<input name="title" maxlength="100" required placeholder="例如：整理一份阅读清单"></label><button class="button primary" type="submit">登记活动</button><p class="label">目前只记录状态和断点，不调用模型、工具或发送消息。</p><p id="activity-error" role="alert"></p></form></section>${failure?`<p role="alert">${esc(failure)}</p>`:''}<section class="setting-panel choice-history"><h2>最近的自主选择</h2><p>每次心跳只记一次选择；“跳过”也算一个完整决定。这里只记录选择，不代表外部任务已执行。</p>${decisions.map(d=>`<div class="stat-line"><span>${esc(new Date(d.created_ms).toLocaleString('zh-CN'))} · ${d.choice==='skip'?'这次跳过':esc(rows.find(a=>a.id===d.activity_id)?.title||'活动已归档')}<br><small>${esc(d.reason||'没有补充理由')}</small></span></div>`).join('')||'<p>还没有自主选择记录。</p>'}</section><section class="activity-list" aria-live="polite">${cards||'<div class="empty-state"><h2>还没有持续活动</h2><p>创建后，活动会留在自己的记录里。</p></div>'}</section><dialog id="activity-history-dialog" class="activity-history-dialog"><div class="dialog-head"><div><span class="eyebrow">活动事件</span><h2>变更记录</h2></div><button class="icon-button" data-close="activity-history-dialog" aria-label="关闭">×</button></div><ol id="activity-history-items"></ol><div class="dialog-actions"><button class="button secondary" data-close="activity-history-dialog">关闭</button></div></dialog>`;
}
let renderVersion=0;
function render() {
  const version=++renderVersion;
  $('#crumb').textContent=titles[view];
  document.title=titles[view]+' · '+displayName+'的自有日常';
  renderIdentity();
  document.querySelectorAll('.nav-item').forEach(b=>{ b.classList.toggle('active',b.dataset.view===view); b.setAttribute('aria-current',b.dataset.view===view?'page':'false'); });
  $('#main').innerHTML=({today,focus:Live.focus,schedule:Live.schedule,journal:Live.journal,guestbook:Live.guestbook,works:Live.works,wakeLog:()=>'<div class="loading">正在读取唤醒日志…</div>',gallery,capabilities,settings,changelog,conversations:typeof conversations==='function'?conversations:()=>pageHead('会话观察','观察组件加载失败，请刷新。')})[view]?.()||'<div class="loading">正在读取活动…</div>';
  if(view==='conversations' && typeof loadConversationFeed==='function')loadConversationFeed();
  if(view==='journal' && jzScroll){ centerJournalDay(jzScroll); jzScroll=''; }
  if(view==='focus' && fxScroll){ centerFocusDay(fxScroll); fxScroll=''; }
  Live.beforeRender();
  if(view==='activities')Live.activities().then(html=>{if(view==='activities'&&version===renderVersion){ $('#main').innerHTML=html;Live.beforeRender();bindActivityForm(); }});
  if(view==='wakeLog')Live.wakeLog().then(html=>{if(view==='wakeLog'&&version===renderVersion){ $('#main').innerHTML=html }});
  
  const jd=$('#journal-date');
  if(jd) jd.addEventListener('change', e=>{ journalDate=e.target.value||''; jzScroll=journalDate||state.today; render(); });
  syncCarousel();
  $('#carousel-control').hidden=view!=='today'||coverSlides().length<2;
  $('#carousel-control').textContent=carouselPlaying?'Ⅱ':'▶';
  $('#carousel-control').setAttribute('aria-label',carouselPlaying?'暂停封面轮播':'继续封面轮播');
  $('#carousel-control').title=carouselPlaying?'暂停封面轮播':'继续封面轮播';
  const motion=$('#motion-select');if(motion)motion.onchange=()=>{carouselMotion=validMotion(motion.value);let saved=true;try{localStorage.setItem('life-motion',carouselMotion)}catch{saved=false};notify(saved?'轮播效果已保存。':'效果已应用，但浏览器未允许保存；刷新后将恢复。')};
  bindGuidance();
  bindFilesPanel();
  Live.afterRender();
  const appearance=$('#appearance-form');if(appearance)appearance.onsubmit=event=>{event.preventDefault();saveDisplayName($('#display-name').value)};
  const themeSelect=$('#theme-select');if(themeSelect)themeSelect.onchange=()=>applyTheme(themeSelect.value);
  const effectSelect=$('#card-effect-select');if(effectSelect)effectSelect.onchange=()=>applyCardEffect(effectSelect.value);
}
function saveDisplayName(value){
  const name=value.trim();
  if(!name||name.length>24||/[\u0000-\u001f\u007f]/u.test(name)){$('#appearance-error').textContent='请输入 1–24 个字符的称呼，不含控制字符。';return;}
  let saved=true;try{localStorage.setItem('life-display-name',name)}catch{saved=false}
  displayName=name;render();notify(saved?'称呼已保存。':'称呼已应用，但浏览器未允许保存；刷新后将恢复。');
}
function applyTheme(name,save=true){Live.theme(name==='night'||name==='dark'?'dark':'light')}
let lastLightTheme='dusk';
function applyCardEffect(value,save=true){
  const valid=Object.hasOwn(cardEffects,value)?value:'prism';
  document.body.dataset.cardEffect=valid;
  const select=$('#card-effect-select');if(select)select.value=valid;
  if(save)try{localStorage.setItem('life-card-effect',valid)}catch{notify('卡片效果已应用，但浏览器未允许保存；刷新后将恢复。')}
}
function showUndo(message, action) {
  lastUndo=action;clearTimeout(undoTimer);
  $('#toast').innerHTML=`${esc(message)}<button class="undo-action" data-action="undo">撤销</button>`;
  $('#toast').classList.add('show');undoTimer=setTimeout(()=>{$('#toast').classList.remove('show');lastUndo=null},6000);
}
async function openCondition(id) {
  const r=getRecord(id);if(!r)return;
  const head=`<h2 id="detail-title">${esc(r.payload.title)}</h2>`;
  $('#detail-content').innerHTML=head+`<p class="drawer-note">正在核对条件…</p>`;
  $('#detail-drawer').showModal();
  let res;
  try { res=await api('/conditions/'+id); }
  catch(e){ $('#detail-content').innerHTML=head+`<p class="drawer-note">核对失败：${esc((e&&e.message)||e)}</p>`; return; }
  const checks=res&&res.checks?res.checks:[];
  const bad=checks.find(c=>!c.ok);
  const line=c=>`<div class="cond-line ${c.ok?'ok':'bad'}"><span>${esc(c.label)}</span><strong><i>${c.ok?'✓':'✗'}</i>${esc(c.text)}</strong></div>`;
  $('#detail-content').innerHTML=head+
    `<p>${dateText(r.payload.day)}${r.payload.at?' '+esc(r.payload.at):''} · ${esc(planTool(r.payload))} × ${esc(topicName(r.payload.topic_id))} · 约 ${r.payload.minutes} 分钟</p>`+
    `<p class="drawer-note">${res&&res.ready?'条件都齐了，下一次醒来它就能照着干。':bad?`卡在「${esc(bad.label)}」这一步：${esc(bad.text)}`:'核对结果不完整。'}</p>`+
    `<div class="cond-list">${checks.map(line).join('')}</div>`+
    `<div class="detail-actions">${button('edit','修改安排',r.id)}${button('history','查看修改记录',r.id)}</div>`;
}
function openDetail(id) {
  const r=getRecord(id);if(!r)return;
  const p=r.payload;
  const fact = (k, v) => v ? `<div><dt>${k}</dt><dd>${v}</dd></div>` : '';
  const acts = r.archived
    ? button('restore', '恢复', r.id)
    : button('edit', '修改安排', r.id)
      + (p.status === 'planned' ? button('defer', '先放一放', r.id) : button('resume', '恢复安排', r.id))
      + (p.status === 'planned' ? button('start', '打算怎么干', r.id) : '')
      + button('archive', '归档', r.id);
  $('#detail-content').innerHTML = `<h2 id="detail-title">${esc(p.title)}</h2>
    <p class="detail-when">${dateText(p.day)}${p.at ? ' ' + esc(p.at) : ' · 时间未定'}　<span class="row-status ${esc(p.status)}">${planStatus(p.status)}</span></p>
    <dl class="detail-facts">
      ${fact('工具', esc(planTool(p)))}
      ${fact('主题', esc(topicName(p.topic_id)))}
      ${fact('大约', (p.minutes || 0) + ' 分钟')}
      ${fact('具体做法', esc(p.how || ''))}
      ${p.status === 'done' ? fact('做完之后', esc(p.done_note || '没留说明')) : ''}
      ${fact('补充说明', esc(p.note || ''))}
    </dl>
    <div class="detail-actions">${acts}${button('history', '查看修改记录', r.id)}</div>`;
  $('#detail-drawer').showModal();
}
function openImage(slot) {
  const specs={cover:['首页封面','横向 16:9 · 推荐 1600×900 以上'],portrait:['个人肖像','竖向 3:4 · 推荐 900×1200'],avatar:['头像','正方形 1:1 · 推荐 400×400 以上']};
  const [label,spec]=specs[slot]||[slot.startsWith('journal:')?'生活记忆配图':'兴趣封面',slot.startsWith('journal:')?'横向 3:2 · 推荐 1200×800':'横向 4:3 · 推荐 1200×900'];
  $('#image-title').textContent=label+' · 图片试放';$('#image-spec').textContent=spec+' · JPEG / PNG / WebP / AVIF / GIF · 最大 12MB。';
  $('#image-error').textContent='';$('#image-preview').innerHTML=imageSlot(slot,label);$('#clear-image').dataset.slot=slot;$('#image-file').value='';$('#image-file').dataset.slot=slot;$('#image-dialog').showModal();
}
function galleryItems(){return galleryFilter==='全部素材'?mediaItems:mediaItems.filter(x=>x.group===galleryFilter)}
function openGalleryImage(id){const list=galleryItems();galleryIndex=list.findIndex(x=>x.id===id);if(galleryIndex<0){galleryFilter='全部素材';galleryIndex=mediaItems.findIndex(x=>x.id===id);}renderGalleryViewer()}
function renderGalleryViewer(){const list=galleryItems();if(!list.length)return;galleryIndex=(galleryIndex+list.length)%list.length;const item=list[galleryIndex];$('#viewer-image').src=item.src;$('#viewer-image').alt=item.alt;$('#viewer-caption').textContent=`${galleryIndex+1} / ${list.length} · ${item.title} · ${item.group.replace(/^\d+_/,'').replaceAll('_',' ')} · 角色场景插画 / 非真实事件`;if(!$('#gallery-viewer').open)$('#gallery-viewer').showModal()}
function field(label, name, value='', type='text', extra='') { return `<label class="field">${label}<input name="${name}" type="${type}" value="${esc(value)}" ${extra}></label>`; }
function textarea(label,name,value='') { return `<label class="field">${label}<textarea name="${name}" maxlength="8000">${esc(value)}</textarea></label>`; }
function select(label,name,items,value) { return `<label class="field">${label}<select name="${name}">${items.map(([id,title])=>`<option value="${esc(id)}" ${id===value?'selected':''}>${esc(title)}</option>`).join('')}</select></label>`; }
/* 打算使用的工具：下拉选一个，再用按钮加 / 换 / 自定义 */
let toolPicks = [];
let toolAuto = false;

function renderToolPicks() {
  const box = document.getElementById('tool-chips'); if (!box) return;
  const note = document.getElementById('tool-note');
  if (toolAuto) {
    box.innerHTML = '';
    if (note) note.textContent = '醒来时由 Bot 自己选择工具。';
    return;
  }
  if (note) note.textContent = '';
  box.innerHTML = toolPicks.length
    ? toolPicks.map(id => `<span class="tool-chip">${esc(state.catalog.find(c=>c.id===id)?.name || id)}<button type="button" class="text-button" data-action="tool-drop" data-id="${esc(id)}" aria-label="移除">×</button></span>`).join('')
    : '<span class="label">未添加工具时，由 Bot 自己选择。</span>';
}

function openEditor(kind, record=null, preset={}) {
  editing={kind,record,op_id:op()};
  const p=record?.payload||{};
  $('#dialog-title').textContent=({schedule:'留一个安排',journal:'写一则记忆',config:'一天的边界',wake:'设一个唤醒',rule:'日程的规则','wake-config':'基础唤醒'})[kind];
  $('#form-error').textContent=''; $('#save-record').hidden=false; $('#save-record').disabled=false;
  let html='';
  if (kind === 'schedule') {
    toolPicks = String(p.tool||'').split(',').map(x=>x.trim()).filter(x=>x && x!=='auto');
    toolAuto = p.tool === 'auto';
    const usable = state.catalog.filter(c=>!['think','mcp','package'].includes(c.id));
    html = field('标题','title',p.title,'text','required maxlength="180"')
      + `<div class="editor-topic"><label class="field">主题<select name="topic_id">${state.topics.map(t=>`<option value="${esc(t.id)}" ${t.id===(p.topic_id||state.topics[0]?.id)?'selected':''}>${esc(t.name)}</option>`).join('')}</select></label><button type="button" class="button secondary small" data-action="topic-manage">管理主题</button></div>`
      + `<div class="field"><label for="tool-pick">打算使用的工具</label><div class="bind-tools"><select id="tool-pick">${usable.map(c=>`<option value="${esc(c.id)}">${esc(c.name)}</option>`).join('')}</select><button type="button" class="button secondary small" data-action="tool-add">添加工具</button><button type="button" class="button secondary small" data-action="tool-swap">换工具</button><button type="button" class="button secondary small" data-action="tool-custom">由 Bot 自选</button></div><div id="tool-chips" class="tool-chips"></div><p id="tool-note" class="label"></p></div>`
      + `<div class="form-grid">${field('预计分钟','minutes',p.minutes||10,'number','required min="1" max="1440"')}${field('日期','day',p.day||preset.day||state.today,'date','required')}</div>`
      + `<div class="form-grid">${field('预计几点做（选填）','at',p.at||'','time')}${select('状态','status',[['planned','待开始'],['deferred','暂时搁置'],['done','已完成'],['cancelled','已取消']],p.status||'planned')}</div>`
      + field('要做成什么（一句话）','how',p.how||'','text','maxlength="500"')
      + textarea('完成说明（必填）','done_note',p.done_note||'')
      + textarea('留给下一次醒来的说明','note',p.note||'')
      + '<p class="label">填了时间，到点会自动醒一次（安静时段内不叫醒）。</p>';
  }
  if(kind==='journal') html+=`<div class="form-grid">${field('日期','day',p.day||state.today,'date',record?'required readonly':'required')}${select('写在哪一页','level',record?[[p.level,labels[p.level]]]:[['note','随记 · 不作为完成凭据'],['day','一天']],p.level||'note')}</div>`+textarea('想写下的话','text',p.text||'')+textarea('还没尽兴，下次想继续…','unfinished',p.unfinished||'')+(p.level==='event'?`<label class="check-label"><input type="checkbox" name="selected" ${p.selected?'checked':''}>作为精选小手札交给从绫</label>`:'');
  if(kind==='journal') html+=`<div class="form-grid">${select('重要程度','importance',[['','未标'],['1','1 很轻'],['2','2 较轻'],['3','3 平常'],['4','4 重要'],['5','5 记牢']],p.importance?String(p.importance):'')}${select('主题标签','topic',[['','不标主题'],...state.topics.map(t=>[t.id,t.name])],p.topic||'')}</div>`+field('工具标签（能力名，多个用逗号）','tool',p.tool||'','text','maxlength="200"');
  if(kind==='config') {const c=state.profile; html=`<div class="form-grid">${field('生活时区（IANA，例如 Asia/Shanghai）','timezone',c.timezone,'text','required maxlength="80" autocomplete="off"')}${field('每日工具分钟','max_minutes',Math.floor(c.max_seconds/60),'number','min="0" max="16666" required')}${field('每日调用上限','max_calls',c.max_calls,'number','min="0" max="1000000" required')}${field('每日额外唤醒上限','max_wakes',c.max_wakes,'number','min="0" max="1000000" required')}${field('每日费用上限（微元，1 元 = 1000000 微元）','max_cost',c.max_cost,'number','min="0" max="1000000" required')}${field('安静时段开始','quiet_start',c.quiet_start,'time','required')}${field('安静时段结束','quiet_end',c.quiet_end,'time','required')}${field('每次醒来待多久（分钟，0 = 办完就收）','awake_minutes',c.awake_minutes ?? 15,'number','min="0" max="240" required')}${field('旧版最短时长（兼容保留，不催促）','min_online_minutes',c.min_online_minutes ?? 5,'number','min="0" max="240" required')}</div><p class="label">时区须为有效 IANA 名称。保存后，待触发的基础唤醒会按新时区重新生成；自建闹钟保持绝对时间，日程保持当地时间。</p>`+select('运行形态','form',[['phone','手机版 · 纯 API'],['cpu_pc','无独显电脑'],['gpu_pc','有独显电脑']],c.form);}
  if(kind==='wake') html=field('唤醒时间（按当前生活时区输入）','due','', 'datetime-local','required')+field('为何醒来','reason','','text','required maxlength="500"')+'<p class="label">这里只创建唤醒。不会自动开启生活，也不会补写计划。</p>';
  if(kind==='wake-config') {const c=state.profile;html=select('唤醒方式','wake_mode',[['fixed','固定时刻'],['interval','固定间隔'],['random','每天随机时刻']],c.wake_mode)+field('固定时刻，使用英文逗号分隔','times',(c.wake_spec.times||['09:00','15:00','21:00']).join(','))+field('间隔分钟（30–1440）','minutes',c.wake_spec.minutes||120,'number','min="30" max="1440"')+field('随机次数（1–12）','count',c.wake_spec.count||3,'number','min="1" max="12"')+'<p class="label">仅保存当前选择的方式对应参数；安静时段内不唤醒。</p>';}
  if(kind==='rule') {const rule=record||records('rule')[0];editing.record=rule||null;const v=rule?.payload||{};html=field('规则名称','title',v.title||'留些空白','text','required maxlength="180"')+`<div class="form-grid">${field('每日任务数','max_tasks',v.max_tasks??3,'number','min="0" max="100" required')}${field('每日计划分钟','max_minutes',v.max_minutes??30,'number','min="0" max="1440" required')}${field('每日计划点数','max_points',v.max_points??6,'number','min="0" max="1000" required')}</div>`+textarea('补充说明','note',v.note||'');}
  $('#form-fields').innerHTML=html;
  if(kind==='schedule'){
    renderToolPicks();
    const status=$('#editor [name=status]'),done=$('#editor [name=done_note]');
    status.onchange=()=>{done.closest('label').hidden=status.value!=='done';done.required=status.value==='done'};
    status.onchange();
  }
  if(kind==='journal')$('#editor [name=text]').required=true;
  if(record&&['journal','schedule'].includes(kind))$('#dialog-title').textContent=kind==='journal'?'修改记忆':'修改安排';
  $('#form-fields').scrollTop=0;
  $('#editor').showModal();
}

/* ---- 管理主题：改名 / 删除 / 新增 ---- */
let pendingSchedule=null;
function resumeSchedule(){
  if(!pendingSchedule)return false;
  const {edit,values,picks,auto}=pendingSchedule;pendingSchedule=null;
  openEditor('schedule',edit.record);editing=edit;
  for(const [name,value] of Object.entries(values)){
    const el=$('#editor-form').elements.namedItem(name);
    if(el&&(!(el instanceof HTMLSelectElement)||Array.from(el.options).some(o=>o.value===value)))el.value=value;
  }
  toolPicks=picks;toolAuto=auto;renderToolPicks();$('#editor [name=status]').onchange();return true;
}
function openTopics() {
  if(editing?.kind==='schedule')pendingSchedule={edit:editing,values:Object.fromEntries(new FormData($('#editor-form'))),picks:toolPicks.slice(),auto:toolAuto};
  editing = {kind:'topics', record:null, op_id:op()};
  $('#dialog-title').textContent = '主题';
  $('#form-error').textContent = '';
  $('#save-record').hidden = false; $('#save-record').disabled = false;
  $('#form-fields').innerHTML =
    state.topics.map(t=>`<div class="topic-row" data-id="${esc(t.id)}"><input class="topic-name" type="text" maxlength="40" value="${esc(t.name)}"><button type="button" class="text-button" data-action="topic-del" data-id="${esc(t.id)}">删除</button></div>`).join('')
    + '<label class="field">再加一个主题<input id="topic-add" type="text" maxlength="40" placeholder="新主题名"></label>'
    + '<p class="label">改完点保存。重名会被拒；还有日程或活动在用的主题删不掉。</p>';
  $('#editor').showModal();
}

async function showHistory(id, session=false) {
  const rows=await api(session?`/sessions/${id}/messages`:`/records/${id}/history`);
  $('#dialog-title').textContent=session?'连续会话事件':'每一次修改，都留下了';
  $('#form-fields').innerHTML='<div class="history-list">'+rows.map(r=>`<article><small>${session?esc(r.kind):'第 '+r.version+' 版 · '+esc(r.author)}</small><p>${esc(session?JSON.stringify(r.payload,null,2):(r.payload.text||r.payload.title||''))}</p></article>`).join('')+'</div>';
  $('#form-error').textContent='';$('#save-record').hidden=true;$('#editor').showModal();
}
async function saveForm(event) {
  event.preventDefault();
  const save=$('#save-record');save.disabled=true;$('#form-error').textContent='';
  try {
    const form=Object.fromEntries(new FormData(event.target));
    const {kind,record,op_id}=editing;
    if(kind==='focus') {
      await api('/focus',{record_id:record.id,mode:form.mode,focus_version:editing.version,expected_revision:record.revision,op_id,resume_ms:form.mode==='waiting'?Date.now()+Number(form.hours)*3600000:null});
    } else if(kind==='config') {
      await api('/config',{patch:{timezone:form.timezone.trim(),max_seconds:Number(form.max_minutes)*60,max_calls:Number(form.max_calls),max_wakes:Number(form.max_wakes),max_cost:Number(form.max_cost),awake_minutes:Number(form.awake_minutes),min_online_minutes:Number(form.min_online_minutes),quiet_start:form.quiet_start,quiet_end:form.quiet_end,form:form.form},expected_revision:state.profile.revision,op_id});
    } else if(kind==='topics') {
      for (const row of [...document.querySelectorAll('.topic-row')]) {
        const id = row.dataset.id, val = (row.querySelector('.topic-name').value||'').trim();
        const old = state.topics.find(t=>t.id===id);
        if (old && val && val !== old.name) await api('/topics/rename',{id, name:val, op_id:op()});
      }
      const add = ($('#topic-add')?.value||'').trim();
      if (add) await api('/topics',{name:add, op_id:op()});
    } else if(kind==='wake-config') {
      const wake_spec=form.wake_mode==='fixed'?{times:form.times.split(',').map(t=>t.trim()).filter(Boolean)}:form.wake_mode==='interval'?{minutes:Number(form.minutes)}:{count:Number(form.count)};
      await api('/config',{patch:{wake_mode:form.wake_mode,wake_spec},expected_revision:state.profile.revision,op_id});
    } else if(kind==='wake') {
      // This preview uses Asia/Shanghai by default. Resolve in the configured IANA timezone,
      // not the browser timezone (which may differ on a remote Windows desktop).
      const date=new Date(form.due+'Z');
      const localized=new Date(date.toLocaleString('en-US',{timeZone:state.profile.timezone}));
      const utcLocal=new Date(date.toLocaleString('en-US',{timeZone:'UTC'}));
      const due_at=date.getTime()-(localized-utcLocal);
      await api('/wakes',{due_at,reason:form.reason,op_id});
    } else {
      let payload={...record?.payload,...form};
      if(kind==='schedule'){
        const pickedAction=toolPicks.find(x=>state.catalog.some(c=>c.id===x));payload.action_id = record?.payload?.action_id || pickedAction || 'think';
        const raw=record?.payload?.tool||'';const same=raw.split(',').map(x=>x.trim()).filter(x=>x&&x!=='auto').join(',')===toolPicks.join(',')&&toolAuto===(raw==='auto');if(!record||!same)payload.tool=(toolAuto||!toolPicks.length)?'auto':toolPicks.join(',');
        payload.minutes = Number(payload.minutes);
        if(payload.status==='done'&&!payload.done_note.trim())throw new Error('标记完成时，请写一句完成交代。');
      }
      if(kind==='rule') for(const key of ['max_tasks','max_minutes','max_points']) payload[key]=Number(payload[key]);
      if(kind==='journal') {
        payload.checkpoint=record?.payload.checkpoint||{};payload.selected=form.selected==='on';
        // 生活记忆：重要程度 1–5 与工具 / 主题标签，空的就是不标
        const imp=String(payload.importance??'').trim();
        if(imp) payload.importance=Number(imp); else delete payload.importance;
        payload.tool=String(payload.tool||'').trim(); if(!payload.tool) delete payload.tool;
        payload.topic=String(payload.topic||'').trim(); if(!payload.topic) delete payload.topic;
      }
      await api('/records',{kind,payload,op_id,record_id:record?.id||null,expected_revision:record?.revision||0});
    }
    if(kind==='topics'&&pendingSchedule){await reload();resumeSchedule();notify('主题已保存，已返回原安排。');return}
    $('#editor').close();await reload();notify('已保存，历史记录会保留。');
  } catch(error) {$('#form-error').textContent=error.message;editing.op_id=op();}
  finally{save.disabled=false;}
}
function bindActivityForm(){const form=$('#activity-create-form');if(form)form.onsubmit=async e=>{e.preventDefault();const button=form.querySelector('button[type=submit]'),error=$('#activity-error');button.disabled=true;error.textContent='';try{await api('/activities',{title:form.querySelector('[name=title]').value.trim(),op_id:op()});render();notify('活动已登记。');}catch(x){error.textContent=x.message||'登记失败';button.disabled=false;}};}
async function activityAction(button){const id=button.dataset.id,action=button.dataset.action.slice('activity-'.length),revision=Number(button.dataset.revision);if(action==='history'){const data=await api('/activities/'+encodeURIComponent(id));$('#activity-history-items').innerHTML=(data||[]).map(x=>`<li><strong>v${x.revision} · ${esc(labels[x.kind]||x.kind)}</strong><time>${new Date(x.created_ms).toLocaleString('zh-CN')}</time><pre>${esc(x.payload)}</pre></li>`).join('')||'<li>暂无历史记录</li>';$('#activity-history-dialog').showModal();return;}let checkpoint;if(action==='checkpoint'){const old=await api('/activities');const row=old.find(x=>x.id===id);let value=prompt('填写 JSON 格式的活动断点（只记录，不执行）',row?.checkpoint||'{}');if(value===null)return;try{checkpoint=JSON.parse(value);if(!checkpoint||Array.isArray(checkpoint)||typeof checkpoint!=='object')throw Error();}catch{throw Error('断点必须是 JSON 对象');}}await api('/activities/'+encodeURIComponent(id),{action,expected_revision:revision,op_id:op(),...(checkpoint===undefined?{}:{checkpoint})});render();notify('活动状态已更新。');}
async function act(buttonElement) {
  if(buttonElement.dataset.action?.startsWith('activity-'))return activityAction(buttonElement);

  const action=buttonElement.dataset.action, id=buttonElement.dataset.id;
  if(action==='draft-history'){
    const versions=await api('/draft-history',{title:id});
    $('#dialog-title').textContent=id;$('#form-error').textContent='';$('#save-record').hidden=true;
    $('#form-fields').innerHTML=versions.map((d,i)=>`<details class="draft" ${i?'':'open'}><summary>第 ${d.version} 版 · ${esc(wakeTime(d.written_at))}</summary><p>${esc(d.body)}</p></details>`).join('');
    $('#editor').showModal();return;
  }
  if(action==='diary-grant'){
    const r=getRecord(id),enabled=!state.diary_grants.includes(id);
    if(!confirm(enabled?'允许从绫把此版生活记忆前 100 字交给日记模型？仅适用于私人日记。':'撤回后，引用这版生活记忆的日记将暂停展示。继续吗？'))return;
    await api('/diary-grant',{record_id:id,expected_revision:r.revision,enabled,op_id:op()});
    await reload();notify(enabled?'已授权当前版本。':'已撤回授权。');return;
  }
  if(action==='focus')return editFocus(getRecord(id));
  if(action==='reset-name'){saveDisplayName(DEFAULT_NAME);return;}
  /* 能力页那几个：都不走"保存 + 刷新"那套，各自开自己的门 */
  if(action==='bind') return openBind(id);
  if(action==='probe') return startProbe(id);
  if(action==='probe-log') return showProbe(id);
  if(action==='roots') return openRoots();
  if(action==='bind-mode'){Live.stash();
    if(!bindState)return;
    const next=buttonElement.dataset.mode;
    if(next!==bindState.mode){
      // 两种模式的地盘不一样，各自记各自看到哪儿，别拿插件路径去查工具白名单
      bindState.curs[bindState.mode]=bindState.cur;
      bindState.mode=next;
      bindState.cur=bindState.curs[next]||'';
      bindState.filter='';
    }
    renderBind();
    if(bindState.mode==='api'){ ensureProviders().then(()=>{ if(bindState) renderBind(); }); return undefined; }
    return bindState.mode==='manual' ? undefined : loadDir(bindState.cur);
  }
  if(action==='bind-dir') return loadDir(buttonElement.dataset.path);
  if(action==='bind-up') return loadDir(bindState?.parent||'');
  if(action==='bind-go') return loadDir(document.getElementById('bind-manual-path')?.value||'');
  if(action==='bind-example'){bindState.flow=BILIBILI_FLOW;const box=$('#bind-flow');if(box)box.value=BILIBILI_FLOW;return;}
  if(action==='pick-native') return pickNative(buttonElement.dataset.target);
  if(action==='api-source'){Live.stash();
    if(bindState){ bindState.api.source=buttonElement.dataset.source; renderBind(); }
    return;
  }
  if(action==='scan-up') return scanUp(id);
  if(action==='rebind') return rebind(buttonElement);
  if(action==='scan') return openScan('');
  if(action==='scan-one') return openScan(id);
  if(action==='scan-root'){
    if(scanState){ scanState.root=buttonElement.dataset.path; renderScan(); }
    return;
  }
  if(action==='scan-run') return startScan();
  if(action==='scan-pick-all'){
    const boxes=[...document.querySelectorAll('[data-scan-pick]')];
    const allOn=boxes.every(b=>b.checked);
    boxes.forEach(b=>{ b.checked=!allOn; });
    return;
  }
  if(action==='scan-apply') return applyScan(false);
  if(action==='scan-apply-probe') return applyScan(true);
  if(action==='fix') return openFix(id);
  if(action==='tool-new') return openTool(id);
  if(action==='tool-next') return nextTool();
  if(action==='ov-slide'){ ovShow(Number(buttonElement.dataset.slide)||0); return; }
  if(action==='fs-browse'){ openFsBrowser(buttonElement.dataset.target||'fs_allow'); return; }
  if(action==='fs-remove'){ fsRemovePath(buttonElement.dataset.target||'fs_allow', buttonElement.dataset.path||''); return; }
  if(action==='rule-tab'){ rulesTab=buttonElement.dataset.ruleTab||'base'; render(); return; }
  if(action==='settings-tab'){ settingsTab=buttonElement.dataset.tab||'appearance'; render(); return; }
  if(action==='cal-month'){
    const base = calMonth || monthKey(scheduleDay || state.today);
    calMonth = shiftMonth(base, Number(buttonElement.dataset.delta) || 0);
    render(); return;
  }
  if(action==='cal-today'){
    scheduleDay = state.today; calMonth = monthKey(state.today); render(); return;
  }
  if(action==='sched-day'){
    const day = buttonElement.dataset.day || '';
    scheduleDay = (scheduleDay === day) ? '' : day;   // 再点一次就是取消
    if(scheduleDay) calMonth = monthKey(scheduleDay);  // 月历跟着翻到那一天所在的月
    render(); return;
  }
  if(action==='tool-add'){
    const v=document.getElementById('tool-pick')?.value;
    if(!v) return;
    toolAuto=false;
    if(!toolPicks.includes(v)) toolPicks.push(v); else notify('已经在里面了。');
    renderToolPicks(); return;
  }
  if(action==='tool-swap'){
    const v=document.getElementById('tool-pick')?.value;
    if(!v) return;
    toolAuto=false; toolPicks=[v]; renderToolPicks(); return;
  }
  if(action==='tool-custom'){ toolAuto=true; toolPicks=[]; renderToolPicks(); return; }
  if(action==='tool-drop'){
    toolPicks=toolPicks.filter(x=>x!==id); renderToolPicks(); return;
  }
  if(action==='topic-manage'){ openTopics(); return; }
  if(action==='topic-del'){
    const t = state.topics.find(x=>x.id===id);
    if(!confirm(`删除主题「${t?.name||id}」？`)) return;
    try { await api('/topics/delete',{id, op_id:op()}); await reload(); notify('主题已删除。'); openTopics(); }
    catch(e) { $('#form-error').textContent = e.message; }
    return;
  }
  if(action==='del-mode'){ delMode=!delMode; delPicked.clear(); render(); return; }
  if(action==='del-pick'){ if(delPicked.has(id)) delPicked.delete(id); else delPicked.add(id); render(); return; }
  if(action==='del-all'){ state.catalog.filter(c=>!c.builtin).forEach(c=>delPicked.add(c.id)); render(); return; }
  if(action==='del-clear'){ delPicked.clear(); render(); return; }
  if(action==='del-go'){ deleteConfirm(); return; }
  if(action==='del-do'){ return deleteDo(); }
  if(action==='fix-apply') return applyFix(id);
  if(action==='fix-log') return showFixes(id);
  if(action==='fix-all') return showFixes('');
  if(action==='cover-next'||action==='cover-prev'||action==='cover-goto'){
    const slides=coverSlides();if(!slides.length)return;
    carouselIndex=action==='cover-goto'?Number(buttonElement.dataset.index):(carouselIndex+(action==='cover-next'?1:slides.length-1))%slides.length;render();return;
  }
  if(action==='ambient-next'||action==='ambient-prev'||action==='ambient-goto'){
    const slides=ambientScenes();if(!slides.length)return;
    ambientIndex=action==='ambient-goto'?Number(buttonElement.dataset.index):(ambientIndex+(action==='ambient-next'?1:slides.length-1))%slides.length;render();return;
  }
  if(action==='gallery-next'||action==='gallery-prev'){galleryIndex+=action==='gallery-next'?1:-1;renderGalleryViewer();return;}
  if(action==='journal-day'){journalDate=buttonElement.dataset.day||'';jzScroll=journalDate||state.today;render();return;}
  if(action==='focus-day'){focusDayPick=buttonElement.dataset.day||'';fxScroll=focusDayPick||state.today;render();return;}
  if(action.startsWith('new-')){
    const kind=action.slice(4);
    return openEditor(kind, null, kind==='schedule' && scheduleDay ? {day:scheduleDay} : {});
  }
  if(action==='edit') {const r=getRecord(id);if($('#detail-drawer').open)$('#detail-drawer').close();return openEditor(r.kind,r);}
  if(action==='wake-config'){settingsTab='rules';return render()}
  if(['config','wake','rule'].includes(action)) return openEditor(action);
  if(action==='history'||action==='session') return showHistory(id,action==='session');
  if(action==='detail') return openDetail(id);
  if(action==='undo') {
    if(!lastUndo)return;
    const undo=lastUndo;lastUndo=null;clearTimeout(undoTimer);
    const r=getRecord(undo.id);
    if(!r||r.revision!==undo.revision){$('#toast').classList.remove('show');notify('这条安排已有新修改，请刷新后查看。');return;}
    await api('/records',{kind:'schedule',payload:{...r.payload,status:undo.status},record_id:r.id,expected_revision:r.revision,op_id:op()});
    $('#toast').classList.remove('show');await reload();notify('已恢复到刚才的安排。');return;
  }
  buttonElement.disabled=true;
  try {
    let message='已保存。';
    if(action==='tier'||action==='toggle') {
      const patch=action==='tier'?{tier:Number(buttonElement.dataset.tier)}:{enabled:!state.profile.enabled};
      await api('/config',{patch,expected_revision:state.profile.revision,op_id:op()});
      message=action==='tier'?'自主权已更新，硬预算保持不变。':patch.enabled?'已开启唤醒，请在设置中核对调用额度。':'生活已暂停，记录保留。';
    } else if(['archive','restore'].includes(action)) {
      const r=getRecord(id);
      await api(`/records/${id}/archive`,{expected_revision:r.revision,archived:action==='archive',op_id:op()});
      $('#detail-drawer').close();
      message=action==='archive'?'已归档，可在「已归档」中恢复。':'条目已恢复。';
    } else if(['defer','resume'].includes(action)) {
      const r=getRecord(id);
      await api('/records',{kind:r.kind,payload:{...r.payload,status:action==='defer'?'deferred':'planned'},record_id:id,expected_revision:r.revision,op_id:op()});
      if(action==='defer'){
        $('#detail-drawer').close();await reload();showUndo('已暂缓。安排还在，之后可以重新决定。',{id,revision:r.revision+1,status:r.payload.status});return;
      }
      $('#detail-drawer').close();
      message='已恢复计划，尚未执行。';
    } else if(action==='start') {
      if($('#detail-drawer').open)$('#detail-drawer').close();
      return openCondition(id);
    } else if(action==='material') {
      await api('/material/'+state.today,{});message='素材已保存在本地发件箱，等待从绫接入。';
    } else if(action==='tick') {
      const result=await api('/tick',{});message=result.status==='idle'?'已扫描：当前没有到时的唤醒。':'已提交扫描，结果请查看近期会话。';
    } else if(action==='cancel-wake') {await api(`/wakes/${id}/cancel`,{});message='唤醒已取消。';}
    await reload();notify(message);
  } finally {buttonElement.disabled=false;}
}
/* ---- 能力接入 -----------------------------------------------------------
   三种指法：手写流程（进提示词）、本地插件（指向插件目录，用它的工具）、
   路径工具包（指向目录，认入口脚本，检测时真跑一次）。
   只登记不复制文件；撤销就是把那条记录删掉。
   ------------------------------------------------------------------------ */
const BILIBILI_FLOW = [
  '1. 搜索：curl "https://search.bilibili.com/all?keyword=<关键词>" 拿 HTML，从里面挑 /video/BV[0-9A-Za-z]+',
  '2. 拼地址：https://www.bilibili.com/video/BVxxxx',
  '3. 取音频：yt-dlp -f bestaudio -x --audio-format mp3 -o "<目录>/%(title)s.%(ext)s" <视频地址>',
  '4. 转码：ffmpeg -i in.mp3 -ar 24000 -ac 1 -c:a libopus out.ogg，再用 silk 编码器转成 .silk',
  '5. 发送：把 .silk 当 QQ 语音条发出去，超过单条大小就切几份',
  '成功标志：.silk 有实际大小、能被播放器打开；失败最常见是 403（缺 Referer/UA）和需要登录'
].join('\n');
const probeStatusText = {ok:'正常',broken:'异常',empty:'无内容'};
let capRoots=[], capToolsDir='';
let bindState=null, probeTimer=null, probeTarget='';

const capItem = id => state.catalog.find(c=>c.id===id);
const capName = id => capItem(id)?.name || id;
const parentOf = p => {
  const clean = String(p||'').replace(/[\\/]+$/,'');
  const cut = Math.max(clean.lastIndexOf('\\'), clean.lastIndexOf('/'));
  return cut > 0 ? clean.slice(0, cut) : '';
};

async function loadCapMeta() {
  try {
    const meta = await api('/capabilities');
    capRoots = (meta.roots||[]).filter(Boolean);
    capToolsDir = meta.tools_dir || '';
    if (view === 'capabilities') render();
  } catch {}
}

async function openBind(actionId, preset) {
  const c = capItem(actionId); if (!c) return;
  const b = c.binding;
  const api = b?.api || {};
  bindState = {action:actionId, name:c.name, mode:preset?.mode || b?.mode || 'manual',
    flow:b?.flow||'', cur:preset?.path || b?.ref || '', parent:'', dirs:[], tools:[],
    curs:{manual:'', plugin:'', toolkit:'', api:''},
    suggest:[], title:'', desc:'', filter:'',
    picked:(b?.tools||[]).slice(), entryPreview:'', loading:false, error:'',
    api:{source:api.source||'astrbot', provider_id:api.provider_id||'',
         base_url:api.base_url||'', model:api.model||'', api_key:'',
         api_type:api.api_type||'openai',
         has_key:!!api.has_key, key_hint:api.key_hint||''}};
  if (preset?.path) bindState.curs[bindState.mode] = preset.path;
  else if (b?.mode && b.ref) bindState.curs[b.mode] = b.ref;
  renderBind();
  $('#bind-dialog').showModal();
  if (bindState.mode === 'manual') return;
  if (bindState.mode === 'api') { ensureProviders().then(()=>{ if(bindState) renderBind(); }); return; }
  if (bindState.mode === 'plugin' && bindState.cur) {
    // 先列插件清单（这才看得见中文名），当前指向先记在手上，别被冲掉
    const keep = bindState.cur;
    await loadDir(keep);
    focusCurrentDir();
    return;
  }
  await loadDir(bindState.cur);
  focusCurrentDir();
}

/* AstrBot 里已经配好的提供商 + 主流端点预设，只在要开 API 那张表时拉一次 */
let capProviders = {providers:[], presets:[]}, providersLoaded = false;
async function ensureProviders() {
  if (providersLoaded) return capProviders;
  try {
    capProviders = await api('/providers');
    providersLoaded = true;
  } catch { capProviders = {providers:[], presets:[]}; }
  return capProviders;
}


async function loadDir(path, retry=true) {
  const s = bindState; if (!s) return;
  s.loading = true; s.error = ''; renderBind();
  try {
    const mode=s.mode,requestId=op();s.requestId=requestId;
    const data = await api('/fs/list', {mode, ref:path||''});
    if(bindState!==s||s.mode!==mode||s.requestId!==requestId)return;
    s.cur = data.path || '';
    s.curs[s.mode] = s.cur;
    s.parent = data.parent || '';
    s.dirs = data.dirs || [];
    s.entryPreview = data.entry || '';
    s.suggest = data.suggest || [];
    s.loadError = data.load_error || null;
    s.title = data.title || '';
    s.desc = data.desc || '';
    if (s.mode === 'plugin') s.tools = data.tools || [];
  } catch (e) {
    s.error = e.message; s.dirs = []; s.tools = []; s.entryPreview = ''; s.suggest = []; s.loadError = null;
    s.loading = false;
    // 换模式后原来的目录可能不在新范围里，退回根目录再列一次
    if (retry && path) return loadDir('', false);
    renderBind();
    return;
  }
  s.loading = false; renderBind();
}

function renderBind() {
  const s = bindState; if (!s) return;
  $('#bind-title').textContent = s.name + ' · 接入方式';
  $('#bind-error').textContent = s.error || '';
  const modes = [['manual','手写流程','写清怎么做，进提示词'],
                 ['plugin','本地插件','指向已装插件，用它注册好的工具'],
                 ['toolkit','路径工具包','指向一个目录，入口脚本或让 AI 自己认'],
                 ['api','API 注入','这件事交给一个 API 端点']];
  let html = `<div class="bind-modes">${modes.map(([id,label,hint])=>
    `<button type="button" class="bind-mode ${s.mode===id?'active':''}" data-action="bind-mode" data-mode="${id}"><strong>${label}</strong><small>${hint}</small></button>`).join('')}</div>`;

  if (s.mode === 'manual') {
    html += `<label class="field">做法说明<textarea id="bind-flow" placeholder="第一步做什么、命令在哪、怎么算成功、失败常见原因…" maxlength="8000">${esc(s.flow)}</textarea></label>`
      + `<p class="label">这段会接在唤醒提示词后面。手写流程没法真跑，检测只能审读，卡片上会标出来。</p>`
      + `<div class="detail-actions"><button type="button" class="button secondary small" data-action="bind-example">填入示例（B 站扒音频）</button></div>`;
  } else if (s.mode === 'api') {
    html += apiForm(s);
  } else {
    html += (s.title?`<p class="bind-title">${esc(s.title)}${s.desc?`<small>${esc(s.desc)}</small>`:''}</p>`:'')
      + `<div class="bind-pathbar"><code class="bind-path" title="${esc(s.cur)}">${s.cur?esc(s.cur):'还没选目录'}</code>`
      + `<button type="button" class="text-button" data-action="bind-up" ${s.parent?'':'disabled'}>上一级</button></div>`
      + `<div class="bind-tools"><button type="button" class="button secondary small" data-action="pick-native" data-target="bind">打开系统文件夹</button>`
      + `<input id="bind-manual-path" type="text" placeholder="也可以直接粘贴路径" value="${esc(s.cur)}">`
      + `<button type="button" class="button secondary small" data-action="bind-go">前往</button></div>`
      + (s.loading ? '<p class="label">正在读目录…</p>'
        : `${s.dirs.length>8?'<input id="bind-filter" class="bind-filter" type="text" placeholder="按中文名或目录名筛一下" autocomplete="off">':''}`
          + `<div class="dir-list">${s.dirs.length
            ? s.dirs.map(d=>`<button type="button" class="dir-row ${d.path===s.cur?'current':''}" data-action="bind-dir" data-path="${esc(d.path)}" data-search="${esc(((d.title||'')+' '+(d.name||'')+' '+(d.desc||'')).toLowerCase())}" title="${esc(d.desc||d.path)}"><span class="dir-name"><strong class="${d.load_error?'has-error':''}">${esc(d.title||d.name)}</strong>${d.title?`<small>${esc(d.name)}</small>`:''}</span><small class="dir-tag ${d.load_error?'bad':''}">${d.load_error?'加载失败':d.path===s.cur?'· 当前指向':d.is_plugin?'插件':d.has_entry?'有入口':'目录'}</small></button>`).join('')
            : '<p class="label">这里没有子目录。当前这层本身就能指。</p>'}</div>`)
      + (!s.entryPreview && s.suggest && s.suggest.length
          ? `<div class="bind-suggest"><p class="label">这层本身没有入口，但下面有更像工具本体的：</p>`
            + s.suggest.map(x=>`<button type="button" class="suggest-row" data-action="bind-dir" data-path="${esc(x.path)}"><strong>${esc(x.title||x.name)}</strong><small>${esc((x.marks||[]).join(' · '))}</small></button>`).join('')
            + '</div>'
          : '')
      + (s.entryPreview ? `<p class="cap-detail line-pending">入口会认成：${esc(s.entryPreview)}</p>` : '');

    if (s.mode === 'plugin') {
      if (s.loadError) {
        html += `<div class="bind-loaderr"><strong>这个插件在 AstrBot 里没加载成功</strong>`
          + `<p>${esc(s.loadError.error)}</p>`
          + '<small>导入期就报错的话，里面的工具一个都注册不上——先修它，修好再回来检测。</small></div>';
      }
      html += `<div class="bind-tool-pick"><p class="label">${s.loadError
        ? '加载失败，所以这里没有可勾的工具。'
        : s.tools.length
          ? `这个插件在 AstrBot 里注册了 ${s.tools.length} 个工具，勾上的会进可用工具集：`
          : '这层没对上已注册的工具（插件可能没启用，或者还得往里点一层）。'}</p>`
        + s.tools.map(t=>`<label class="check-label"><input type="checkbox" data-bind-tool="${esc(t.name)}" ${s.picked.includes(t.name)?'checked':''}> ${esc(t.name)}${t.desc?` <small>${esc(t.desc.slice(0,60))}</small>`:''}</label>`).join('')
        + '</div>';
    }
  }
  $('#bind-body').innerHTML = html;
  const box = $('#bind-filter');
  if (box) { box.value = s.filter || ''; if (s.filter) applyDirFilter(s.filter); }
}

/* 66 个插件一屏放不下，筛是纯前端的事，不去重发请求 */
function applyDirFilter(q) {
  const needle = String(q||'').trim().toLowerCase();
  document.querySelectorAll('#bind-body .dir-row').forEach(row => {
    row.hidden = !!needle && !(row.dataset.search || '').includes(needle);
  });
}

function focusCurrentDir() {
  const row = document.querySelector('#bind-body .dir-row.current');
  if (row) row.scrollIntoView({block:'center'});
}

/* API 注入那张表：要么用宿主里已经跑着的提供商，要么自己填 key + 地址 */
function apiForm(s) {
  const a = s.api;
  const provs = capProviders.providers || [];
  const presets = capProviders.presets || [];
  let html = `<div class="bind-modes two">`
    + `<button type="button" class="bind-mode ${a.source==='astrbot'?'active':''}" data-action="api-source" data-source="astrbot"><strong>AstrBot 已配置</strong><small>用宿主里已经在跑的提供商</small></button>`
    + `<button type="button" class="bind-mode ${a.source==='custom'?'active':''}" data-action="api-source" data-source="custom"><strong>自己填</strong><small>key + 地址，主流的那几家都行</small></button></div>`;

  if (a.source === 'astrbot') {
    if (!provs.length) {
      html += '<p class="label">没读到 AstrBot 的提供商列表——要么一个都没配，要么这是在独立预览里跑的。</p>';
    } else {
      const opts = provs.map(p=>`<option value="${esc(p.id)}" ${p.id===a.provider_id?'selected':''}>${esc(p.label)} · ${esc(p.kind)}${p.model?' · '+esc(p.model):''}${p.enabled?'':'（已禁用）'}</option>`).join('');
      html += `<label class="field">提供商<select id="bind-provider"><option value="">— 选一个 —</option>${opts}</select></label>`
        + '<p class="label">这里列的全是 AstrBot 里已经配好的。它能干什么由类型决定：对话／多模态、语音合成、语音转写、向量、重排。检测时会直接调它自己的自检，比看配置靠得住。</p>';
    }
  } else {
    const items = presets.map(p=>`<option value="${esc(p.url)}" ${p.url===a.base_url?'selected':''}>${esc(p.label)}</option>`).join('');
    html += `<label class="field">主流端点<select id="bind-preset"><option value="">— 选一个自动填地址，也可以自己写 —</option>${items}</select></label>`
      + `<label class="field">地址（openai 兼容，一般写到 /v1）<input id="bind-url" type="text" placeholder="https://api.deepseek.com/v1" value="${esc(a.base_url)}"></label>`
      + `<div class="form-grid"><label class="field">API Key<input id="bind-key" type="password" autocomplete="off" placeholder="${a.has_key?esc(a.key_hint+'（留空＝不改'):'本机服务可以留空'}"></label>`
      + `<label class="field">模型名（可留空）<input id="bind-model" type="text" placeholder="deepseek-chat" value="${esc(a.model)}"></label></div>`
      + '<p class="label">key 只存在本机这个库里，接口永远不回明文。目前只支持 openai 兼容协议（/chat/completions）——国产中转、Ollama、LM Studio 都是这套。</p>';
  }
  return html;
}

/* ---- AI 扫一遍 -----------------------------------------------------------
   本地先把候选扫出来，模型只负责认领，不许它自己编路径。
   认领结果可以一条条勾，勾了才接。
   ------------------------------------------------------------------------ */
let scanState = null;
const baseName = p => {
  const s = String(p || '');
  const i = Math.max(s.lastIndexOf(String.fromCharCode(92)), s.lastIndexOf('/'));
  return i >= 0 ? s.slice(i + 1) : s;
};
const SCAN_CONF = {high:'能确定', medium:'像但不确定', low:'猜的'};

async function openScan(actionId = '') {
  const item = actionId ? capItem(actionId) : null;
  let root = (capRoots[0] || capToolsDir || '');
  if (item?.binding?.ref && item.binding.mode !== 'api') root = parentOf(item.binding.ref) || root;
  scanState = {action: actionId, name: item?.name || '', root, depth: 2,
               status: 'idle', stage: '', error: '', items: [], scanned: 0, tick: null};
  renderScan();
  $('#scan-dialog').showModal();
  $('#scan-title').textContent = actionId ? `${item?.name || actionId} · 自动找` : 'AI 扫一遍';
}

function stopScan() {
  if (scanState?.tick) { clearInterval(scanState.tick); scanState.tick = null; }
}

function renderScan() {
  const s = scanState; if (!s) return;
  const roots = (capRoots || []).filter(Boolean);
  let html = `<div class="scan-form">
    <label class="field">从哪个目录开始<input id="scan-root" type="text" placeholder="E:\\AI工作区" value="${esc(s.root)}"></label>
    <div class="bind-tools">
      ${roots.map(r=>`<button type="button" class="button secondary small" data-action="scan-root" data-path="${esc(r)}">${esc(baseName(r))}</button>`).join('')}
      <button type="button" class="button secondary small" data-action="pick-native" data-target="scan">打开系统文件夹</button>
      <select id="scan-depth" aria-label="扫描深度">${[1,2,3].map(d=>`<option value="${d}" ${d===s.depth?'selected':''}>${d===1?'只看这一层':d===2?'往下两层':'往下三层'}</option>`).join('')}</select>
      <button type="button" class="button primary small" data-action="scan-run" ${s.status==='running'?'disabled':''}>开始扫描</button>
    </div>
    ${s.action?`<p class="label">只找「${esc(s.name)}」能用的那一个。</p>`:`<p class="label">扫一遍整棵树，让模型把工具认到能力上。认领结果可以一条条勾。</p>`}
  </div>`;

  if (s.status === 'running') html += `<p class="cap-probing"><i></i>${esc(s.stage || '正在扫…')}</p>`;
  if (s.error) html += `<p class="cap-error">${esc(s.error)}</p>`;

  if (s.status === 'done') {
    if (!s.items.length) {
      html += `<p class="label">扫了 ${s.scanned} 个候选，没有能对上的。换个目录，或者直接给某个能力点「接入方式」自己指。</p>`;
    } else {
      html += `<p class="label">扫了 ${s.scanned} 个候选，认领了 ${s.items.length} 个能力：</p><div class="scan-list">`
        + s.items.map((it, i) => {
          const conf = SCAN_CONF[it.confidence] || it.confidence;
          return `<label class="scan-row ${esc(it.confidence)}">
            <input type="checkbox" data-scan-pick="${i}" ${it.picked?'checked':''}>
            <span class="scan-main">
              <span class="scan-cap">${esc(it.action_name || it.action_id)}${it.current?' <small class="scan-has">已有指向，会被换掉</small>':''}</span>
              <small class="scan-path">${esc(it.path)}</small>
              ${it.why?`<small class="scan-why">${esc(it.why)}</small>`:''}
              ${(it.tools||[]).length?`<small class="scan-why">工具：${esc(it.tools.join(' / '))}</small>`:''}
            </span>
            <span class="scan-tag ${esc(it.confidence)}">${esc(conf)}</span>
          </label>`;
        }).join('') + '</div>'
        + `<div class="detail-actions"><button type="button" class="button secondary small" data-action="scan-pick-all">全选</button>`
        + `<button type="button" class="button primary small" data-action="scan-apply">接入选中</button>`
        + `<button type="button" class="button secondary small" data-action="scan-apply-probe">接入并检测</button></div>`;
    }
  }
  $('#scan-body').innerHTML = html;
}

async function startScan() {
  const s = scanState; if (!s) return;
  const root = (document.getElementById('scan-root')?.value || '').trim();
  const depth = Number(document.getElementById('scan-depth')?.value || 2);
  if (!root) { $('#scan-error').textContent = '先填一个要扫的目录'; return; }
  s.root = root; s.depth = depth;
  s.status = 'running'; s.stage = '正在扫目录…'; s.items = []; s.error = '';
  $('#scan-error').textContent = '';
  renderScan();
  try {
    await api('/scan/start', {root, depth, action_id: s.action || ''});
    pollScan();
  } catch (e) {
    s.status = 'error'; s.error = e.message; renderScan();
  }
}

function pollScan() {
  const s = scanState; if (!s) return;
  stopScan();
  s.tick = setInterval(async () => {
    try {
      const st = await api('/scan/state');
      if (!scanState) return;
      s.status = st.status; s.stage = st.stage || ''; s.error = st.error || '';
      if (st.result) {
        s.scanned = st.result.scanned || 0;
        s.items = (st.result.items || []).map(x => ({...x, picked: x.confidence !== 'low'}));
      }
      renderScan();
      if (st.status !== 'running') stopScan();
    } catch { stopScan(); }
  }, 2000);
}

async function applyScan(thenProbe) {
  const s = scanState; if (!s) return;
  const picked = [...document.querySelectorAll('[data-scan-pick]')]
    .filter(el => el.checked).map(el => s.items[Number(el.dataset.scanPick)]);
  if (!picked.length) { notify('一个都没勾。'); return; }
  const items = picked.map(p => ({action_id: p.action_id, mode: p.mode,
                                  ref: p.path, tools: p.tools || []}));
  try {
    const res = await api('/scan/apply', {items});
    const ok = (res.results || []).filter(r => r.status === 'ok');
    const bad = (res.results || []).filter(r => r.status === 'error');
    stopScan(); scanState = null;
    $('#scan-dialog').close();
    await reload();
    notify(`接入了 ${ok.length} 个${bad.length ? `，${bad.length} 个没成：${bad[0].message}` : ''}`);
    if (thenProbe && ok.length) {
      for (const row of ok) {
        try { await api(`/capabilities/${encodeURIComponent(row.action_id)}/probe`, {}); } catch {}
      }
      await reload();
      watchProbe(ok[0].action_id);
    }
  } catch (e) { notify(e.message); }
}

/* ---- AI 修一下 -----------------------------------------------------------
   模型只能改我们递给它的那几份文件，且必须精确查找替换。
   这里只负责把方案摊开让人过一眼——应用那一下在 applyFix 里。
   ------------------------------------------------------------------------ */
let fixState = null;

async function openFix(actionId) {
  const item = capItem(actionId); if (!item) return;
  fixState = {action: actionId, name: item.name, status: 'running', stage: '正在看现场…',
              error: '', plan: null, files: [], tick: null};
  renderFix();
  $('#fix-dialog').showModal();
  $('#fix-title').textContent = `${item.name} · AI 修一下`;
  try {
    await api(`/capabilities/${encodeURIComponent(actionId)}/fix`, {});
    pollFix();
  } catch (e) {
    fixState.status = 'error'; fixState.error = e.message; renderFix();
  }
}

function stopFix() {
  if (fixState?.tick) { clearInterval(fixState.tick); fixState.tick = null; }
}

function pollFix() {
  const s = fixState; if (!s) return;
  stopFix();
  s.tick = setInterval(async () => {
    try {
      const st = await api(`/capabilities/${encodeURIComponent(s.action)}/fix/view`);
      if (!fixState) return;
      s.status = st.status; s.stage = st.stage || ''; s.error = st.error || '';
      s.plan = st.plan || s.plan; s.files = st.files || s.files;
      renderFix();
      if (st.status !== 'running') stopFix();
    } catch { stopFix(); }
  }, 2000);
}

function renderFix() {
  const s = fixState; if (!s) return;
  let html = '';
  if (s.status === 'running') {
    html += `<p class="cap-probing"><i></i>${esc(s.stage || '正在想怎么修…')}</p>`;
  }
  if (s.error) html += `<p class="cap-error">${esc(s.error)}</p>`;

  if (s.plan) {
    const plan = s.plan;
    if (!plan.fixable) {
      html += `<div class="fix-head"><strong>这个它不敢修</strong><p>${esc(plan.why || plan.diagnosis || '没给出原因')}</p></div>`;
    } else {
      html += `<div class="fix-head"><strong>它认为根因是</strong><p>${esc(plan.diagnosis || '（没写）')}</p></div>`;
      (plan.patches || []).forEach((patch, i) => {
        html += `<div class="fix-patch"><small>${esc(patch.file)}</small>
          <pre class="fix-before">${esc(patch.before)}</pre>
          <pre class="fix-after">${esc(patch.after)}</pre></div>`;
      });
      if (plan.base_url) html += `<p class="label">顺带把地址改成 <code>${esc(plan.base_url)}</code></p>`;
      if (plan.flow) html += `<p class="label">顺带重写手写流程</p>`;
      if (plan.reload_plugin) html += '<p class="label">改完会重载那个插件</p>';
      if ((plan.dropped || []).length) {
        html += `<div class="fix-dropped"><strong>这些补丁没敢用：</strong>${plan.dropped.map(x=>`<p>${esc(x)}</p>`).join('')}</div>`;
      }
      html += `<div class="detail-actions"><button type="button" class="button primary small" data-action="fix-apply" data-id="${esc(s.action)}">应用并重测</button>`
        + '<button type="button" class="button secondary small" data-close="fix-dialog">算了</button></div>';
    }
  }
  if (!html) html = '<p class="label">还在等结果…</p>';
  $('#fix-body').innerHTML = html;
}

async function applyFix(actionId) {
  const s = fixState;
  try {
    const res = await api(`/capabilities/${encodeURIComponent(actionId)}/fix/apply`, {});
    stopFix();
    fixState = null;
    $('#fix-dialog').close();
    await reload();
    if (res.status !== 'ok') { notify('没改成：' + (res.error || '未知问题')); return; }
    const touched = (res.applied || []).length;
    notify(`改了 ${touched} 处${(res.notes || []).length ? ' · ' + res.notes.join(' · ') : ''}`);
    await api(`/capabilities/${encodeURIComponent(actionId)}/probe`, {});
    await reload();
    watchProbe(actionId);
  } catch (e) { notify(e.message); }
}

async function showFixes(actionId = '') {
  try {
    const data = actionId
      ? await api(`/capabilities/${encodeURIComponent(actionId)}/fixes`)
      : await api('/fixes');
    const rows = data.items || [];
    $('#dialog-title').textContent = actionId ? `${capName(actionId)} · 修复记录` : 'AI 修复记录';
    $('#form-fields').innerHTML = rows.length
      ? rows.map(r=>`<article class="probe-row">
          <small>${new Date(r.created_at).toLocaleString('zh-CN',{timeZone:state.profile.timezone})} · ${esc(r.action_id)} · ${esc(r.mode)}</small>
          <p class="probe-verdict">${esc(r.diagnosis || '（没写根因）')}</p>
          ${(r.patches||[]).map(p=>`<pre class="fix-before">${esc(p.before)}</pre><pre class="fix-after">${esc(p.after)}</pre>`).join('')}
          ${(r.files||[]).length?`<p class="probe-advice">动了：${r.files.map(esc).join('、')}</p>`:''}
          ${(r.backups||[]).length?`<p class="probe-advice">备份：${esc(r.backups[0])}</p>`:''}
          ${r.reload?`<p class="probe-advice">${esc(r.reload)}</p>`:''}
        </article>`).join('')
      : '<p>还没有修复记录。</p>';
    $('#form-error').textContent = '';
    $('#save-record').hidden = true;
    $('#editor').showModal();
  } catch (e) { notify(e.message); }
}

/* ---- 新建工具：不让模型写，登记一个能力 + 选四种指向之一 ---------------- */
let toolState = null;

async function openTool(actionId = '') {
  const fallback = state.catalog.find(c => !c.binding)?.id || state.catalog[0]?.id || '';
  toolState = {action: actionId || fallback, error: '', newId: '', newName: '', newDesc: ''};
  renderTool();
  $('#tool-dialog').showModal();
}

function stopTool() { toolState = null; }

function renderTool() {
  const t = toolState; if (!t) return;
  const isNew = t.action === '__new__';
  let html = `<label class="field">接给哪个<select id="tool-action">`
    + state.catalog.map(c=>`<option value="${esc(c.id)}" ${c.id===t.action?'selected':''}>${esc(c.name)}（${esc(c.id)}）</option>`).join('')
    + `<option value="__new__" ${isNew?'selected':''}>＋ 新建一个…</option></select></label>`
    + (isNew ? `<div class="form-grid">
        <label class="field">英文名<input id="tool-new-id" type="text" placeholder="codex bridge" value="${esc(t.newId||'')}"></label>
        <label class="field">中文名<input id="tool-new-name" type="text" placeholder="看天气" value="${esc(t.newName||'')}"></label>
      </div>
      <label class="field">描述<textarea id="tool-new-desc" maxlength="200" placeholder="一句话说清它是干什么的——例如：给一个城市名，查今天的天气。">${esc(t.newDesc||'')}</textarea></label>
      <p class="label">先登记这一项。下一步跟别的工具一样进「选择指向」，四种接法在那边挑。</p>` : '')
    + `<div class="detail-actions"><button type="button" class="button primary small" data-action="tool-next">下一步：选择指向</button></div>`;
  if (t.error) html += `<p class="cap-error">${esc(t.error)}</p>`;
  $('#tool-body').innerHTML = html;
}

async function nextTool() {
  const t = toolState; if (!t) return;
  let action = document.getElementById('tool-action')?.value || t.action;
  if (action === '__new__') {
    const newId = (document.getElementById('tool-new-id')?.value || '').trim();
    const newName = (document.getElementById('tool-new-name')?.value || '').trim();
    const newDesc = (document.getElementById('tool-new-desc')?.value || '').trim();
    t.newId = newId; t.newName = newName; t.newDesc = newDesc;
    if (!newId) { t.error = '还缺一个名字'; renderTool(); return; }
    if (newId.length > 64) { t.error = '名字最多 64 个字符'; renderTool(); return; }
    if (/[\\/]/.test(newId)) { t.error = '名字里不能有斜杠——它要放进地址里'; renderTool(); return; }
    if (!newName) { t.error = '还得有个中文名'; renderTool(); return; }
    if (!newDesc) { t.error = '描述也写一句——它是干什么的'; renderTool(); return; }
    try {
      await api('/capabilities/new', {action_id: newId, name: newName, desc: newDesc});
      await reload();
      action = newId;
    } catch (e) { t.error = String(e.message || e).slice(0, 200); renderTool(); return; }
  }
  toolState = null;
  $('#tool-dialog').close();
  await openBind(action);
}

async function saveBinding() {
  const s = bindState; if (!s) return;
  const btn = $('#bind-save');
  btn.disabled = true; $('#bind-error').textContent = '';
  try {
    const payload = {mode:s.mode, ref:'', flow:'', label:s.name, tools:[], op_id:op()};
    if (s.mode === 'manual') {
      payload.flow = ($('#bind-flow')?.value || '').trim();
      if (!payload.flow) throw new Error('手写流程不能是空的——写清第一步做什么、命令在哪、怎么算成功');
    } else if (s.mode === 'api') {
      const apiPayload = {source:s.api.source, provider_id:'', provider_label:'',
        base_url:'', api_key:'', api_type:'openai', model:''};
      if (s.api.source === 'astrbot') {
        apiPayload.provider_id = document.getElementById('bind-provider')?.value || '';
        if (!apiPayload.provider_id) throw new Error('先选一个提供商');
        const found = (capProviders.providers||[]).find(p=>p.id===apiPayload.provider_id);
        apiPayload.provider_label = found?.label || apiPayload.provider_id;
        apiPayload.model = found?.model || '';
      } else {
        apiPayload.base_url = (document.getElementById('bind-url')?.value || '').trim();
        apiPayload.api_key = (document.getElementById('bind-key')?.value || '').trim();
        apiPayload.model = (document.getElementById('bind-model')?.value || '').trim();
        if (!apiPayload.base_url) throw new Error('地址不能空');
      }
      payload.api = apiPayload;
      payload.ref = apiPayload.provider_id ? 'provider:'+apiPayload.provider_id : apiPayload.base_url;
    } else {
      if (!s.cur) throw new Error('先在上面选一个目录');
      payload.ref = s.cur;
      if (s.mode === 'plugin') {
        const boxes = [...document.querySelectorAll('[data-bind-tool]')];
        payload.tools = boxes.filter(el=>el.checked).map(el=>el.dataset.bindTool);
        // 一个都没勾但有货：拦住，别存一条空指向
        if (boxes.length && !payload.tools.length) throw new Error('至少勾一个工具');
        // 列表都没出来（插件没启用）：保留原来的勾选，让检测去说哪儿不对
        if (!boxes.length) payload.tools = s.picked;
      }
    }
    await api(`/capabilities/${encodeURIComponent(s.action)}/binding`, payload);
    $('#bind-dialog').close();
    bindState = null;
    await reload();
    notify('指向已登记。点「AI 检测」才知道它到底能不能用。');
  } catch (e) {
    $('#bind-error').textContent = e.message;
  } finally { btn.disabled = false; }
}

/* 检测只有一条路：先普通检测，没过自动上 agent 复检 */
async function startProbe(actionId) {
  const c = capItem(actionId);
  if (c?.probing) { notify('这个能力正在检测，等它跑完。'); return; }
  try {
    const res = await api(`/capabilities/${encodeURIComponent(actionId)}/probe`, {strategy: 'auto'});
    notify(res.stage || '开始检测…');
    await reload();
    watchProbe(actionId);
  } catch (e) { notify(e.message); }
}

function watchProbe(actionId) {
  clearInterval(probeTimer);
  probeTarget = actionId;
  probeTimer = setInterval(async () => {
    try {
      await reload();
      const c = capItem(probeTarget);
      if (view !== 'capabilities' || !c || !c.probing) {
        clearInterval(probeTimer); probeTimer = null;
        const done = probeTarget; probeTarget = '';
        const row = capItem(done);
        if (row?.probe_status === 'ok') notify('检测通过，这个能力能用了。');
        else if (row?.probe_status === 'broken') notify('检测没过。卡片上有 AI 说的原因，只是参考。');
        else if (row?.probe_error) notify('检测没跑起来：' + row.probe_error);
      }
    } catch { clearInterval(probeTimer); probeTimer = null; probeTarget = ''; }
  }, 2500);
}

async function showProbe(actionId) {
  try {
    const rows = await api(`/capabilities/${encodeURIComponent(actionId)}/probes`);
    $('#dialog-title').textContent = capName(actionId) + ' · 检测记录';
    $('#form-fields').innerHTML = rows.length
      ? rows.map(r=>`<article class="probe-row">
          <small>${new Date(r.created_at).toLocaleString('zh-CN',{timeZone:state.profile.timezone})} · ${probeStatusText[r.status]||esc(r.status)} · ${(Number(r.elapsed_ms)/1000).toFixed(1)}s${r.strategy==='agent'?' · agent 实测':r.strategy==='auto'?' · agent 复检':''}</small>
          <p class="probe-verdict">${esc(r.verdict||'（没有给出原因）')}</p>
          ${r.advice?`<p class="probe-advice">${esc(r.advice)}</p>`:''}
          ${r.command?`<pre>${esc(r.command)}</pre>`:''}
          ${r.stdout?`<pre>${esc(r.stdout)}</pre>`:''}
          ${r.stderr?`<pre class="probe-err">${esc(r.stderr)}</pre>`:''}
          <small class="probe-note">AI 生成，请注意甄别 · 建议前往「从绫开始」插件官方群聊咨询</small>
        </article>`).join('')
      : '<p>还没有检测记录。</p>';
    $('#form-error').textContent = '';
    $('#save-record').hidden = true;
    $('#editor').showModal();
  } catch (e) { notify(e.message); }
}

function openRoots() {
  $('#roots-body').innerHTML =
    '<p class="label">插件自带的 <code>tools/</code> 始终允许；另外两个位置由你填。'
    + '工具包只能指向这些范围里，别的一律拒。</p>'
    + `<label class="field">固定范围（只读）<input value="${esc(capToolsDir)}" readonly></label>`
    + [0,1].map(i=>`<div class="bind-tools"><input id="cap-root-${i}" type="text" placeholder="例如 E:\\AI工作区" value="${esc(capRoots[i]||'')}">`
      + `<button type="button" class="button secondary small" data-action="pick-native" data-target="root${i}">浏览</button></div>`).join('');
  $('#roots-error').textContent = '';
  $('#roots-dialog').showModal();
}

async function saveRoots() {
  const btn = $('#roots-save');
  btn.disabled = true; $('#roots-error').textContent = '';
  try {
    const roots = [0,1].map(i => (document.getElementById('cap-root-'+i)?.value || '').trim());
    const res = await api('/fs/roots', {roots});
    capRoots = (res.roots||[]).filter(Boolean);
    $('#roots-dialog').close();
    render();
    notify('范围已保存。');
  } catch (e) {
    $('#roots-error').textContent = e.message;
  } finally { btn.disabled = false; }
}

/* 指的这一层是坏的：往上翻，看哪层里有像样的东西 */
async function scanUp(actionId) {
  const c = capItem(actionId);
  const ref = c?.binding?.ref || '';
  if (!ref) { notify('这条还没有指向，先选个接入方式。'); return; }
  const mode = c.binding.mode;
  const rows = await api('/fs/scan', {mode, ref});
  const list = rows.candidates || [];
  $('#dialog-title').textContent = capName(actionId) + ' · 往上找找';
  $('#form-fields').innerHTML = list.length
    ? `<p class="label">从这一层往上找了几层，这些位置里的东西更像能用的工具。</p>`
      + list.map(x=>`<article class="probe-row">
          <small>${x.level==='self'?'就是这一层':'子目录'} · ${esc((x.marks||[]).join(' · '))}</small>
          <p class="probe-verdict">${esc(x.title || x.name)}</p>
          <p class="probe-advice">${esc(x.path)}</p>
          <div class="detail-actions"><button class="button primary small" data-action="rebind" data-id="${esc(actionId)}" data-path="${esc(x.path)}">指到这里</button></div>
        </article>`).join('')
    : '<p>往上几层也没找到像样的工具。它可能根本不是命令行工具——试试手写流程，或者 API 注入。</p>';
  $('#form-error').textContent = '';
  $('#save-record').hidden = true;
  $('#editor').showModal();
}

async function rebind(buttonElement) {
  const id = buttonElement.dataset.id;
  const path = buttonElement.dataset.path;
  const c = capItem(id);
  const mode = c?.binding?.mode;
  if (!mode || (mode !== 'toolkit' && mode !== 'plugin')) {
    notify('这种接法不能直接换目录，去「选择指向」里换。');
    return;
  }
  buttonElement.disabled = true;
  try {
    await api(`/capabilities/${encodeURIComponent(id)}/binding`,
      {mode, ref:path, flow:'', label:c.name, tools:[], op_id:op()});
    $('#editor').close();
    await reload();
    notify('指向改好了，点「AI 检测」验一下。');
  } catch (e) { notify(e.message); }
  finally { buttonElement.disabled = false; }
}

async function pickNative(target) {
  $('#bind-error').textContent = '';
  $('#roots-error').textContent = '';
  notify('系统文件夹对话框弹出来了，去桌面上选一个。');
  try {
    const res = await api('/fs/pick', {title:'选择文件夹'});
    if (target === 'bind') { if (bindState) await loadDir(res.path); }
    else if (target === 'scan') {
      if (scanState) { scanState.root = res.path; renderScan(); }
    }
    else {
      const el = document.getElementById('cap-root-' + String(target).replace('root',''));
      if (el) el.value = res.path;
    }
  } catch (e) {
    const msg = e.message + '（也可以直接把路径粘进输入框）';
    if (bindState) $('#bind-error').textContent = msg;
    $('#roots-error').textContent = msg;
    notify(msg);
  }
}

document.addEventListener('click',async event=>{
  const theme=event.target.closest('[data-theme-choice]');
  if(theme){applyTheme(theme.dataset.themeChoice);return;}
  const galleryImage=event.target.closest('[data-gallery-image]');
  if(galleryImage){openGalleryImage(galleryImage.dataset.galleryImage);return;}
  const image=event.target.closest('[data-image-slot]');
  if(image){openImage(image.dataset.imageSlot);return;}
  const close=event.target.closest('[data-close]');
  if(close){document.getElementById(close.dataset.close).close();return;}
  const detail=event.target.closest('[data-detail]');
  if(detail&&!event.target.closest('button')){openDetail(detail.dataset.detail);return;}
  const el=event.target.closest('button'); if(!el)return;
  try {
    if(el.dataset.view){if(el.dataset.tab)settingsTab=el.dataset.tab;view=el.dataset.view;activeFilter='all';search='';scheduleDay='';calMonth='';journalDate='';jzScroll='';Live.resetSelection(el.dataset.noteId);focusDayPick='';fxScroll=view==='focus'?state.today:'';history.replaceState(null,'','#'+view);render();window.scrollTo(0,0);return;}
    if(el.dataset.filter){activeFilter=el.dataset.filter;render();return;}
    if(el.dataset.galleryFilter){galleryFilter=el.dataset.galleryFilter;galleryIndex=0;render();return;}
    if(el.dataset.action)await act(el);
  } catch(error){notify(error.message);}
});
$('#carousel-control').onclick=()=>{carouselPlaying=!carouselPlaying;syncCarousel();$('#carousel-control').textContent=carouselPlaying?'Ⅱ':'▶';$('#carousel-control').setAttribute('aria-label',carouselPlaying?'暂停封面轮播':'继续封面轮播');$('#carousel-control').title=carouselPlaying?'暂停封面轮播':'继续封面轮播';};
document.addEventListener('input',event=>{
  if(event.target.id==='bind-filter'){ if(bindState) bindState.filter=event.target.value; applyDirFilter(event.target.value); return; }
  if(view==='gallery'||event.target.id!=='search')return;  search=event.target.value;const start=event.target.selectionStart;render();const input=$('#search');input.focus();input.setSelectionRange(start,start);
});
$('#editor-form').addEventListener('submit',saveForm);
$('#bind-save').onclick=saveBinding;
$('#roots-save').onclick=saveRoots;
/* 扫目录那个对话框一关就停轮询，别在后台空转 */
$('#scan-dialog').addEventListener('close',()=>{ stopScan(); scanState=null; });
$('#fix-dialog').addEventListener('close',()=>{ stopFix(); fixState=null; });
$('#tool-dialog').addEventListener('close',()=>{ stopTool(); toolState=null; });
/* 选了主流端点就把地址填进输入框，但用户随时能改 */
document.addEventListener('change',event=>{
  if(!bindState) return;
  if(event.target.id==='bind-preset' && event.target.value){
    bindState.api.base_url=event.target.value;
    const box=$('#bind-url');
    if(box) box.value=event.target.value;
  }
});
/* 新建工具那张表：切到「新建一个能力」时要重画那两格 */
document.addEventListener('change',event=>{
  if(!toolState) return;
  if(event.target.id==='tool-action'){
    toolState.action=event.target.value;
    renderTool();
  }
});
$('#close-dialog').onclick=$('#cancel-dialog').onclick=()=>{if(!resumeSchedule())$('#editor').close()};
$('#editor').addEventListener('cancel',e=>{if(resumeSchedule())e.preventDefault()});
$('#image-file').addEventListener('change',async event=>{
  const file=event.target.files?.[0];if(!file)return;
  const supported=['image/png','image/jpeg','image/webp','image/avif','image/gif'];
  if(!supported.includes(file.type)||file.size>12*1024*1024){$('#image-error').textContent='请选择支持的图片格式，且文件不超过 12MB。';event.target.value='';return;}
  const slot=event.target.dataset.slot;const old=imageUrls.get(slot);if(old)URL.revokeObjectURL(old);
  const url=URL.createObjectURL(file);const probe=new Image();probe.src=url;
  try{await probe.decode()}catch{URL.revokeObjectURL(url);$('#image-error').textContent='这个文件无法作为有效图片打开。';event.target.value='';return;}
  imageUrls.set(slot,url);render();$('#image-error').textContent='图片只在当前页面临时显示，尚未上传或保存到记录。';$('#image-preview').innerHTML=imageSlot(slot,$('#image-title').textContent);
});
$('#clear-image').onclick=()=>{const slot=$('#clear-image').dataset.slot;const old=imageUrls.get(slot);if(old)URL.revokeObjectURL(old);imageUrls.delete(slot);render();$('#image-preview').innerHTML=imageSlot(slot,$('#image-title').textContent);$('#image-error').textContent=slotArtwork(slot)?'已恢复默认插画。':'已恢复渐变占位。';};
reducedMotion.addEventListener('change',()=>syncCarousel());
document.addEventListener('keydown',event=>{
  if(event.key==='Enter'){const rowEl=event.target.closest('[data-detail]');if(rowEl&&!event.target.closest('button'))openDetail(rowEl.dataset.detail);}
  if(!$('#gallery-viewer').open)return;
  if(event.key==='ArrowRight'){galleryIndex++;renderGalleryViewer();}
  if(event.key==='ArrowLeft'){galleryIndex--;renderGalleryViewer();}
});
$('#refresh').onclick=async()=>{try{await reload();notify('已是最新记录。');}catch(e){notify(e.message);}};
$('#theme-toggle').onclick=()=>applyTheme(document.body.dataset.theme==='night'?lastLightTheme:'night');
window.addEventListener('hashchange',()=>{const next=location.hash.slice(1);if(titles[next]){view=next;activeFilter='all';search='';render();}});
async function init(){
  try{
    try{applyTheme(localStorage.getItem('life-theme')||(document.documentElement.dataset.theme==='dark'?'night':'dusk'),false)}catch{applyTheme('light',false)}
    try{applyCardEffect(localStorage.getItem('life-card-effect')||'plain',false)}catch{applyCardEffect('plain',false)}
    boot=await api('/bootstrap');
    try{const library=await api('/media');mediaItems=(library.items||[]).map(m=>({...m,src:mediaUrl(m.id,m.src)}))}catch{mediaItems=[]}
    try{carouselMotion=validMotion(localStorage.getItem('life-motion'));const name=localStorage.getItem('life-display-name')?.trim();if(name&&name.length<=24&&!/[\u0000-\u001f\u007f]/u.test(name))displayName=name}catch{}
    $('#demo-label').textContent=boot.demo?'示例数据':'管理员空间';
    if(titles[location.hash.slice(1)])view=location.hash.slice(1);
    await reload();
    await loadCapMeta();
  }catch(error){$('#main').innerHTML=empty('暂时没能打开生活空间',esc(error.message))+'<p class="page-description">确认本地服务仍在运行，再刷新页面。</p>';}
}
// mounted by live.js

/* ---- 顶栏暂停开关 ------------------------------------------------------ */
function syncWakeToggle(){
  const b=$('#wake-toggle'); if(!b) return;
  const on=!!(state.profile&&state.profile.enabled);
  b.dataset.on=on?'1':'0';
  b.textContent=on?'暂停':'开启';
  const label=on?'暂停生活唤醒':'开启生活唤醒';
  b.setAttribute('aria-label',label);
  b.title=on?'暂停后不再自主唤醒，已有记录保留':'开启后按设置自主唤醒，请先核对调用额度';
}
$('#wake-toggle').onclick=async()=>{
  const b=$('#wake-toggle');
  if(b.disabled||!state.profile) return;
  b.disabled=true;
  try{
    const enabled=!state.profile.enabled;
    await api('/config',{patch:{enabled},expected_revision:state.profile.revision,op_id:op()});
    await reload();
    notify(enabled?'已开启唤醒，请核对调用额度。':'生活已暂停，记录保留。');
  }catch(error){
    notify(error.message||'操作没有成功');
  }finally{
    b.disabled=false;
  }
};
