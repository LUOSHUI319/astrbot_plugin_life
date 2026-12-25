"""Metadata-only M1 observer. No message filter, send operation or model call."""
import asyncio
from collections import Counter
from .shadow_store import private_umo


class ShadowBridge:
    def __init__(self, context, journal):
        self.host = context
        self.journal = journal
        self._locks = [asyncio.Lock() for _ in range(16)]
        self.review = None
        self.panel_target = None
        self.preview_platform = None
        self.stats = Counter()
        self._pending = {}

    async def list_candidates(self, platform_id, page_size=40, max_pages=10):
        """Metadata only. Bounded, timed and never reads conversation history."""
        if not platform_id or ':' in platform_id or not 1 <= page_size <= 100 or not 1 <= max_pages <= 20:
            raise ValueError('invalid candidate query')
        grouped={};read=0;total=0
        for page in range(1,max_pages+1):
            rows,total=await asyncio.wait_for(self.host.conversation_manager.get_filtered_conversations(
                page=page,page_size=page_size,platform_ids=[platform_id],include_history=False),.25)
            await asyncio.to_thread(self._collect_candidate_page,grouped,rows,platform_id)
            read+=len(rows)
            if not rows or read>=total:break
        return {'items':[{'umo':k,'segments':len(v)} for k,v in sorted(grouped.items())],'partial':read<total}

    @staticmethod
    def _collect_candidate_page(grouped,rows,platform_id):
        for row in rows:
            umo=getattr(row,'user_id',None);cid=getattr(row,'cid',None)
            if umo and cid and private_umo(umo) and umo.split(':')[0]==platform_id:
                grouped.setdefault(umo,set()).add(cid)

    @staticmethod
    def _origin(event):
        umo = event.unified_msg_origin
        if (event.get_platform_name() != 'aiocqhttp' or not private_umo(umo)
                or event.get_group_id() or not event.is_private_chat()
                or str(event.get_sender_id()) != umo.split(':')[2]
                or event.get_sender_id() == event.get_self_id()):
            return None
        return umo

    async def observe(self, event, request):
        try:
            if self.review and event.get_extra('life3_source') is not None:
                event.set_extra('life3_source',None)
            result = await asyncio.wait_for(self._capture(event, request), .25)
        except asyncio.TimeoutError:
            # to_thread may still finish. Never retry with a fabricated new ID.
            result = 'timeout_unknown'
        except Exception:
            result = 'unavailable'
        if result in ('timeout_unknown','unavailable'):
            session=getattr(self,'fixture_session',None)
            if session and event.unified_msg_origin==session.flow.umo:
                session.fail()
        self.stats[result] += 1
        return result

    async def _capture(self, event, request):
        umo = self._origin(event)
        if not umo:
            return 'ignored'
        raw = event.message_obj.raw_message
        if raw.get('post_type')!='message' or raw.get('message_type')!='private':
            return 'ignored'
        if str(raw.get('user_id'))!=str(event.get_sender_id()) or str(raw.get('self_id'))!=str(event.get_self_id()):
            return 'ignored'
        if str(raw.get('message_id'))!=str(event.message_obj.message_id):
            return 'unknown'
        if event.get_extra('handlers_parsed_params',{}) or event.get_message_str().lstrip().startswith('/'):
            return 'command'
        if any(str(m.get('data',{}).get('text','')).lstrip().startswith('/') for m in raw.get('message',[]) if m.get('type')=='text'):
            return 'command'
        received=self.journal.clock()
        # Adapter timestamp is receive time, not the original OneBot event time.
        when=raw.get('time')
        if type(when)!=int or when<=0 or when*1000>received+5000:return 'unknown'
        mid=str(raw.get('message_id'))
        if mid in ('','None','0','-1'):return 'unknown'
        conv=getattr(request,'conversation',None)
        cid=getattr(conv,'cid',None)
        if not cid or getattr(conv,'user_id',None)!=umo:return 'unknown'
        # Join only overlapping deliveries with identical validated metadata.
        # Never retain an event, request, or completed result in the map.
        platform=event.get_platform_name()
        session=getattr(self,'fixture_session',None)
        hold=session.hold_scope(event) if session else None
        key=(umo,str(raw['self_id']),cid,conv.persona_id,platform,mid,when,hold)
        pending=self._pending.get(key)
        if pending is None:
            pending=asyncio.get_running_loop().create_future()
            self._pending[key]=pending
            try:
                status,binding=await self._record(umo,cid,conv.persona_id,platform,mid,when,received,hold)
                pending.set_result((status,binding))
            finally:
                self._pending.pop(key,None)
                if not pending.done():pending.set_result(('timeout_unknown',None))
        else:
            status,binding=await asyncio.shield(pending)
            if status=='recorded':status='duplicate'
        # Each callback must resolve its own live source after the shared write.
        if self.review and status in ('recorded','duplicate'):
            ref=await asyncio.to_thread(self.review.resolve,umo,cid,mid)
            if ref and (ref.binding.id,ref.binding.rev)==(binding.id,binding.rev):
                if await self._current(umo,ref.binding):
                    event.set_extra('life3_source',ref)
        return status

    async def _record(self,umo,cid,persona,platform,mid,when,received,hold):
        async with self._locks[hash(umo) % len(self._locks)]:
            binding=await asyncio.to_thread(self.journal.lookup,umo)
            if binding is None:return 'unbound', None
            from .host import resolve_persona
            pid,selected,_,_=await resolve_persona(self.host,umo,persona,platform)
            if not pid or not selected or selected.get('name')!=pid:return 'unknown', None
            if await self.host.conversation_manager.get_curr_conversation_id(umo)!=cid:return 'stale', None
            status = await asyncio.to_thread(self.journal.accept,binding,umo,cid,pid,mid,when*1000,received,hold=hold)
            return status,binding

    @classmethod
    def recall_target(cls,event):
        raw=event.message_obj.raw_message
        if (raw.get('post_type')!='notice' or raw.get('notice_type')!='friend_recall'
                or raw.get('group_id')):return None
        umo=cls._origin(event)
        account=str(raw.get('self_id'))
        mid=raw.get('message_id')
        if (not umo or str(raw.get('user_id'))!=str(event.get_sender_id())
                or account!=str(event.get_self_id()) or account==str(event.get_sender_id())
                or not account.isascii() or not account.isdecimal() or account.startswith('0')
                or type(mid) not in (int,str)):return None
        value=str(mid)
        digits=value[1:] if value.startswith('-') else value
        if (not digits.isascii() or not digits.isdecimal() or digits.startswith('0')
                or value=='-1' or len(digits)>20):return None
        return umo,account,value

    async def recall_from_adapter(self,event):
        target=self.recall_target(event)
        if not target:return 'ignored'
        umo,_,mid=target
        return await asyncio.to_thread(self.journal.invalidate,umo,mid)

    async def _current(self,umo,binding):
        if await self.host.conversation_manager.get_curr_conversation_id(umo)!=binding.cid:
            return False
        return await self.review.scope_current(umo,binding)

    async def _stage_current(self,umo,ref,stage):
        if not await self._current(umo,ref.binding):return False
        return await asyncio.to_thread(self.review.stage,umo,ref,stage)

    async def observe_stage(self,event,stage):
        if self.review is None:return False
        try:
            ref=event.get_extra('life3_source')
            umo=self._origin(event)
            if ref is None or not umo:return False
            from .shadow_store import origin
            if origin(umo,str(event.message_obj.message_id))!=ref.key:return False
            return await asyncio.wait_for(self._stage_current(umo,ref,stage),.25)
        except Exception:
            self.stats['stage_unavailable']+=1
            return False

    async def preview(self):
        platform=self.preview_platform
        target=self.panel_target
        if not platform or not target or not self.review:return {'mode':'off','items':[]}
        umo,binding=target
        if platform!=umo.split(':')[0]:return {'mode':'unavailable','items':[]}
        async def allowed():
            return (await self._current(umo,binding)
                    and await asyncio.to_thread(self.journal.lookup,umo)==binding
                    and self.panel_target==target and self.preview_platform==platform)
        if await allowed():
            rows=await self.list_candidates(platform)
            if await allowed():
                items=[]
                for row in rows['items']:
                    peer=row['umo'].split(':')[-1]
                    if peer.isascii() and peer.isdecimal():
                        items.append({'suffix':peer[-4:] if len(peer)>4 else '', 'segments':row['segments']})
                return {'mode':'fixture','items':items,'partial':rows['partial']}
        return {'mode':'unavailable','items':[]}

    async def panel(self):
        target=self.panel_target
        if not target or not self.review:return {'mode':'off','items':[]}
        umo,expected=target
        try:
            if await self.host.conversation_manager.get_curr_conversation_id(umo)==expected.cid:
                if await self.review.scope_current(umo,expected):
                    data=await asyncio.to_thread(self.review.timeline,umo,expected)
                    if (await self._current(umo,expected)
                            and await asyncio.to_thread(self.journal.lookup,umo)==expected
                            and self.panel_target==target):return data
        except Exception:
            pass
        return {'mode':'unavailable','items':[]}
