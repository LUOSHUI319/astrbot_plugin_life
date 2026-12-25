/* Read-only, no transcripts, no recipient selector. Uses the existing page bridge. */
function conversations(){
  return `<section class="life-review" aria-labelledby="life-review-title">
    <header><div><h1 id="life-review-title">会话观察</h1><p>只读 · 回复由 AstrBot 负责</p></div>
    <button type="button" data-view="today">返回今天</button></header>
    <div id="life-review-feed" aria-live="polite">正在核对当前对话…</div>
  </section>`;
}
let reviewEpoch=0, reviewTimer;
document.addEventListener('visibilitychange',loadConversationFeed);
async function loadConversationFeed(){
  const ticket=++reviewEpoch;
  clearTimeout(reviewTimer);
  const node=document.getElementById('life-review-feed');
  if(!node)return;
  if(document.hidden){ node._snapshot=null;node.replaceChildren(); return; }
  const current=()=>ticket===reviewEpoch && node.isConnected && !document.hidden;
  const note=text=>{if(current()){node._snapshot=null;node.textContent=text;}};
  let deadline;
  try{
    const timeout=new Promise((_,reject)=>{deadline=setTimeout(()=>reject(Error('timeout')),2200);});
    const data=await Promise.race([api('/shadow'),timeout]);
    if(!current())return;
    if(data?.mode==='off') return note('观察尚未开启。原生聊天照常运行。');
    if(data?.mode!=='fixture'||!Array.isArray(data.items))return note('当前对话无法核实，已隐藏记录。请刷新后重试。');
    const items=data.items;
    const preview=await Promise.race([api('/shadow/candidates').catch(()=>null),timeout]);
    if(!current())return;
    const fmt=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
    const lines=items.map(item=>{
      const stamp=fmt.format(new Date(Number(item.received_ms)));
      return `<li><time>${esc(stamp)}</time><div><b>收到来信${item.linked?' · 已关联共同事项':''}</b>
       <p>${item.generated?'已生成回复':'尚未观察到回复正文'}${item.send_flow?' · 发送流程已结束':' · 未观察到发送结束'}</p></div>
       <span>${item.send_flow?'送达未知':'无送达凭据'}</span></li>`;
    }).join('');
    const candidates = preview?.mode==='fixture' && Array.isArray(preview.items)?preview.items:[];
    const candidateRows = candidates.map(row => {
      const id=String(row.suffix||'');
      const masked=/^\d{4}$/.test(id)?'…'+id.slice(-4):'····';
      return `<li class="candidate-row"><div><b>QQ 私聊 ${esc(masked)}</b><p>${Number(row.segments)||0} 段对话；仅列出元数据</p></div><button type="button" disabled aria-disabled="true">绑定未开放</button></li>`;
    }).join('');
    const html=`<div class="review-caption">隔离演示 · 当前对话段 · 最近 ${items.length} 条 · 北京时间</div>
      ${items.length?`<ol>${lines}</ol>`:`<p>这段对话还没有可显示的来信。</p>`}
      ${candidates.length?`<section class="candidate-list"><h2>可选联系渠道</h2><p>只展示元数据；预览历史和绑定需要你后续明确授权。</p><ul>${candidateRows}</ul>${preview.partial?'<p>列表未载入完整。</p>':''}</section>`:`<p>${preview?.mode==='off'?'联系人预览未开启。':preview?.mode!=='fixture'?'联系人预览暂不可用。':preview.partial?'列表未载入完整。':'未找到可预览的私聊。'}</p>`}
      <p>这里只显示流程记录，不显示聊天原文。发送流程结束不代表对方已收到。</p>`;
    if(node._snapshot!==html){node.innerHTML=html;node._snapshot=html;}
  }catch{note('无法读取会话状态。请确认插件版本并刷新。');}
  finally{
    clearTimeout(deadline);
    if(current())reviewTimer=setTimeout(loadConversationFeed,3000);
  }
}
