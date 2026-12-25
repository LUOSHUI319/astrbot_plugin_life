"""Narrow self-choice tool for one isolated life heartbeat; never executes tasks."""
import asyncio
from dataclasses import dataclass,field
from typing import Any
from astrbot.core.agent.tool import FunctionTool

@dataclass
class ActivityChoiceTool(FunctionTool):
    name: str = 'life_choose_activity'
    description: str = ('仅用于统计手札，不是通用任务入口，不需要统计时无需调用。list 查看待开始事项；start 选择一件已有的本地手札索引活动；create 登记并执行本地手札索引；skip 什么也不做。' 
        '每次心跳最多一次；手札索引只读取数量与日期，不读取正文；不调用外部工具、不发消息。暂停/待复核事项不会自动继续；想休息时选 skip。')
    parameters: dict = field(default_factory=lambda:{'type':'object','properties':{
        'choice':{'type':'string','enum':['list','start','create','skip']},
        'activity_id':{'type':'string','description':'choice=start 时从 list 返回的索引活动列表选择其 ID'},
        'reason':{'type':'string','description':'可选的一句选择理由，最多 240 字'}},'required':['choice']})
    core: Any = None
    app: Any = None
    wake_id: str = ''
    lease_token: str = ''

    async def call(self,context,**kwargs):
        p=await asyncio.to_thread(self.core.profile)
        if p['tier']<4 or not p['enabled'] or p['solo_guidance']!='C':return '当前独处权限不允许自主活动选择。'
        if not self.wake_id:return '唤醒身份缺失，没有记录选择。'
        if kwargs.get('choice')=='list':
            try:items=await asyncio.to_thread(self.app.choices,self.wake_id,self.lease_token)
            except Exception:return '当前心跳不可用。'
            if not items:return '没有待开始活动。仅需要统计手札时才用 create。'
            return '待开始活动（只能选其中一件，不能自动继续暂停/待复核事项）：\n'+''.join(f"- {x['id']} | {x['title']} | {x['state']}\n" for x in items)
        try:
            row=await asyncio.to_thread(self.app.choose,self.wake_id,str(kwargs.get('choice') or ''),
                'choice:'+self.wake_id,lease_token=self.lease_token,activity_id=kwargs.get('activity_id'),title=str(kwargs.get('title') or ''),reason=str(kwargs.get('reason') or ''))
        except Exception as exc:return f'选择未记录：{str(exc)[:180]}'
        if row['choice']=='skip':return '已记录：这次先不安排活动。'
        try:
            result=await asyncio.to_thread(self.app.execute_local,row['activity_id'],self.wake_id,lease_token=self.lease_token)
        except Exception as exc:
            try:reviewed=await asyncio.to_thread(self.app.review_failed_local,row['activity_id'],self.wake_id,str(exc))
            except Exception:reviewed=False
            return ('执行没有完成，活动已转入待复核：' if reviewed else '执行状态需要人工核对：')+str(exc)[:150]
        activity=await asyncio.to_thread(self.app.get,row['activity_id'])
        return (f"已完成本地手札索引「{activity['title']}」：{result['journal_entries']} 条手札，"
                f"覆盖 {result['journal_day_range'][0] or '无'} 至 {result['journal_day_range'][1] or '无'}。"
                '只统计数量和日期，没有向模型返回正文、改写手札或调用外部工具。')
