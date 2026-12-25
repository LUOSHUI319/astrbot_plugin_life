"""Run from the plugin's parent with python -m unittest astrbot_plugin_life.tests.test_core."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from datetime import datetime
from zoneinfo import ZoneInfo
from ..storage import Store
from ..core import LifeCore, uid
from ..domain import ADMIN,BOT,LifeError
from ..scheduler import Scheduler
from ..thinking import Thinker, assemble
from ..agent_tools import WakeAgent
from ..wake_profile import for_tier
from ..care import mark
from ..studio import StudioTool


class Cases(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.now = int(datetime(2026,12,12,10,tzinfo=ZoneInfo('Asia/Shanghai')).timestamp()*1000)
        self.c = LifeCore(Store(Path(temp.name)/'life.db'),lambda:self.now)
        self.cfg(tier=4,enabled=True,max_calls=12)
        self.s = Scheduler(self.c)

    def cfg(self,**kw):
        self.c.configure(ADMIN,kw,self.c.profile()['revision'],uid())

    def plan(self,**kw):
        p=dict(day='2026-12-12',title='草稿',topic_id='novel',action_id='search',minutes=5,status='planned')
        p.update(kw)
        return self.c.put(BOT,'schedule',p,uid())

    def test_wait_and_cool(self):
        self.cfg(solo_guidance='A')
        r=self.plan()
        opts=dict(record_id=r['id'],mode='waiting',resume_ms=self.now+1000,expected_revision=1,focus_version=0,op_id=uid())
        self.c.focus(BOT,**opts);self.c.focus(BOT,**opts)
        with self.assertRaises(LifeError): self.c.focus(BOT,**dict(opts,op_id=uid()))
        def render():return assemble(self.c.context(),for_tier(4))
        self.assertEqual(render()[1],{})
        self.now+=1001
        self.assertEqual(render(),render());self.assertIn('草稿',render()[0])
        for wake in ('a','a','b'):mark(self.c,wake,[r['id']])
        self.assertEqual(render()[1],{})
        self.now+=86400001
        self.assertIn('草稿',render()[0])

    def test_lease_and_fence(self):
        self.s.add(ADMIN,self.now,'test',uid());w=self.s.claim();ctx=self.s._begin(w)
        self.now+=901000
        self.assertIsNone(self.s.claim())
        self.assertFalse(self.s._finish(dict(ctx,owner='stale'),[('wrong',{})]))
        self.assertTrue(self.s._finish(ctx,[('right',{})]))
        self.assertFalse(self.s._finish(ctx,[('late',{})]))
        self.assertEqual([x['kind'] for x in self.s.messages(ctx['session_id'])],['wake','right'])

    def test_unknown_never_replays(self):
        self.s.add(ADMIN,self.now,'test',uid());ctx=self.s._begin(self.s.claim());self.now+=1100000
        self.assertIsNone(self.s.claim());self.assertEqual(self.c.snapshot()['sessions'][0]['status'],'failed')

    def test_plan_quota(self):
        self.cfg(max_wakes=1);row=self.plan(at='11:00');self.s.ensure_plan();self.s.ensure_plan()
        with self.assertRaises(LifeError): self.s.add(BOT,self.now+7200000,'test',uid())
        self.c.put(BOT,'schedule',dict(row['payload'],status='deferred'),uid(),row['id'],1)
        self.s.add(BOT,self.now+7200000,'test',uid())
        # 档位没了之后，管住日程数量的不再是大档位，而是"自己立的规矩"。
        self.cfg(max_wakes=5)
        self.c.put(BOT,'rule',{'title':'每日额度','max_tasks':1,'max_minutes':10,'max_points':100},uid())
        self.plan(at='13:00',title='第二条')
        with self.assertRaises(LifeError): self.plan(at='14:00',title='第三条')

    def test_studio(self):
        studio=StudioTool(core=self.c)
        self.assertIn('v1',studio.operation('save','x','foo',0))
        self.assertIn('最新',studio.operation('save','x','bar',0))
        studio.operation('save','x','bar',1)
        self.assertIn('foo',studio.operation('read','x',version=1))
        self.assertEqual(self.c.snapshot()['drafts'][0]['version'],2)

    def test_tiers(self):
        """档位已移除：传什么档位，工具集都一样，且全都在。"""
        # 工具层（life_tool_list / life_tool_open）要 solo_tools 开着才挂，
        # 真实运行时 main.py 会写进 core.runtime；测试里手动给一份。
        self.c.runtime = {'solo_tools': True, 'search': False, 'tool_allow': ''}
        seen = None
        for tier in range(6):
            self.cfg(tier=tier)
            names = WakeAgent(None, core=self.c)._toolset().names()
            for tool in ('life_board','life_read','life_write_journal','life_plan','life_finish',
                         'life_focus','life_revise','life_rule','life_topic','life_wake','life_studio',
                         'life_tool_list','life_tool_open'):
                self.assertIn(tool, names, f'tier={tier} 缺 {tool}')
            self.assertNotIn('astrbot_execute_shell', names)
            if seen is None:
                seen = set(names)
            self.assertEqual(seen, set(names), '档位不该再影响工具集')

    def test_wake_is_admin(self):
        """唤醒以管理员身份出场，且带真实 context：插件工具靠这两样才能干活。"""
        agent = WakeAgent(None, core=self.c)
        wrapper = agent._wrapper()
        self.assertTrue(wrapper.context.event.is_admin())
        self.assertEqual(wrapper.context.event.get_sender_role(), 'admin')
        self.assertEqual(wrapper.context.event.get_group_id(), '')

    def test_tool_layer_renders(self):
        from .. import toollayer
        self.assertEqual(toollayer.render_index([]), '')
        self.assertIsInstance(toollayer.render_full([]), str)
        self.assertIsInstance(toollayer.discover(None, self.c), list)

    async def simulate(self,answers):
        self.calls=[]
        async def chat(**kw):
            self.calls.append(kw['contexts'][0]['content'])
            return answers.pop(0)
        async def provider(**kw):return NS(text_chat=chat)
        async def persona(umo):return {'name':'Test','prompt':'Test persona'}
        host=NS(get_using_provider_async=provider,persona_manager=NS(get_default_persona_v3=persona))
        agent=WakeAgent(host,core=self.c);agent.price=0;agent.scheduler=self.s
        self.s.thinker=Thinker(host,self.c,agent)
        self.s.add(ADMIN,self.now,'test',uid())
        result=await self.s.process_async(self.s.claim())
        return result

    async def test_stop(self):
        result=await self.simulate([NS(completion_text='今天就这样。')])
        self.assertEqual(result['status'],'finished',result)
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.c.snapshot()['budget']['used_calls'],1)

    async def test_budget(self):
        self.cfg(max_calls=0)
        result=await self.simulate([])
        self.assertEqual(result['status'],'failed');self.assertEqual(len(self.calls),0)

    async def test_tool(self):
        res=await self.simulate([NS(completion_text='',tools_call_name=['life_write_journal'],tools_call_args=[{'text':'新的随记'}]), NS(completion_text='好了')])
        self.assertEqual(res['status'],'finished',res)
        self.assertEqual(self.c.records('journal')[0]['payload']['text'],'新的随记')
        self.assertEqual(self.c.snapshot()['budget']['used_calls'],3)


    def test_share_revocation(self):
        r=self.c.put(BOT,'journal',dict(day='2026-12-12',level='note',text='私密素材'),uid())
        self.assertFalse(self.c.shared_notes(0,self.now+1))
        self.c.grant_diary(ADMIN,r['id'],1,True,uid())
        ref=self.c.shared_notes(0,self.now+1)[0]['ref']
        self.assertTrue(self.c.shared_notes(0,0,[ref]))
        self.c.put(ADMIN,'journal',dict(r['payload'],text='修改版'),uid(),r['id'],1)
        self.assertFalse(self.c.shared_notes(0,0,[ref]))

    def test_plan_anchor(self):
        row=self.plan(at='10:10');self.s.ensure_plan();self.now+=600000
        ctx=self.s._begin(self.s.claim());self.assertEqual(ctx['frame']['anchor']['id'],row['id'])
        self.s._finish(ctx,[]);self.s.ensure_plan();self.assertIsNone(self.s.claim())

    async def test_silent_stop(self):
        result=await self.simulate([NS(completion_text='',finish_reason='stop')])
        self.assertEqual(result['status'],'finished');self.assertEqual(len(self.calls),1)

    async def test_empty_is_error(self):
        result=await self.simulate([NS(completion_text='')])
        self.assertEqual(result['status'],'failed');self.assertEqual(len(self.calls),1)

