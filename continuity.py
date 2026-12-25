"""AI-managed interests and progress across independent wake sessions."""
import asyncio
import json
from dataclasses import dataclass, field
from typing import Any
from astrbot.core.agent.tool import FunctionTool
from .domain import BOT, canonical, text
from .core import uid


@dataclass
class InterestTool(FunctionTool):
    name: str = 'life_interest'
    description: str = '列出兴趣，或记录为什么好奇、喜欢或暂时放下。不会自动建立日程。'
    parameters: dict = field(default_factory=lambda: {'type':'object','properties':{
        'action':{'type':'string','enum':['list','curious','like','pause']},
        'name':{'type':'string'},'reason':{'type':'string'}},'required':['action']})
    core: Any = None

    def change(self,action,name,reason):
        if action=='list':return canonical(self.core.interests())[:3600]
        if action not in ('curious','like','pause'):return '请选择兴趣状态。'
        name=text(name,'主题名',40)
        with self.core.store.atomic() as db:
            topic=self.core.add_topic(BOT,name,uid())
            item=dict(title=name,affinity=action,reason=str(reason or '')[:300],updated=self.core.clock())
            db.execute('INSERT OR REPLACE INTO metadata VALUES(?,?)',('interest:'+topic['id'],canonical(item)))
            self.core._audit(db,'interest.changed',topic['id'],BOT,item)
        return '已记录：'+name

    async def call(self,context,**kw):
        return await asyncio.to_thread(self.change,kw.get('action'),kw.get('name'),kw.get('reason'))


@dataclass
class ProgressTool(FunctionTool):
    name: str = 'life_progress'
    description: str = ('跟进跨天事项。list 查看编号与版本，create 后用 start 开始，checkpoint 记录实际进度。'
        'pause 暂停，resume 后待复核，continue 确认继续，complete 完成，abandon 放下。只登记，不替你执行。')
    parameters: dict = field(default_factory=lambda: {'type':'object','properties':{
        'action':{'type':'string','enum':['list','create','start','checkpoint','pause','resume','continue','complete','abandon']},
        'activity_id':{'type':'string'},'revision':{'type':'integer'},'title':{'type':'string'},'progress':{'type':'string'}},
        'required':['action']})
    core: Any = None

    def change(self,kw):
        app=self.core.activities
        action=kw['action']
        if action=='list':
            return '\n'.join(f"{r['id']} v{r['revision']} {r['state']} {r['title']} {r['checkpoint'][:220]}" for r in app.list(50))[:3800] or '暂时没有活动。'
        if action=='create':
            row=app.get(app.create(kw.get('title'),uid()))
        else:
            aid=kw.get('activity_id');checkpoint=None
            if kw.get('progress'):
                checkpoint=json.loads(app.get(aid)['checkpoint'])
                checkpoint['progress']=text(kw['progress'],'进度',1000)
            row=app.transition(aid,action,kw.get('revision'),uid(),checkpoint)
        return f"{row['id']} v{row['revision']} {row['state']}"

    async def call(self,context,**kw):
        try:return await asyncio.to_thread(self.change,kw)
        except (ValueError,KeyError,TypeError,RuntimeError) as exc:return '未更新，请先 list 核对进度：'+str(exc)[:150]
