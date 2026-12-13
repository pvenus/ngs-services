"""Generic request boundary; configured authorities, not PDS domain decisions."""
from dataclasses import dataclass
from urllib.parse import urlsplit
import re
import sqlite3

from .workflow_save_reservation import save_handoff
from .workflow_delete_claim import ClaimDenied as PlannerClaimDenied
from .database import DataError
from .filex_cas_transport import PinnedDeleteRejected

PATH='/v1/storage/delete-target'
NPC_STANDALONE_CAPABILITY=PATH+'/npc-standalone'
NPC_ANIMATION_ITEM_CAPABILITY=PATH+'/npc-animation-item'
NPC_PORTRAIT_GROUP_CAPABILITY=PATH+'/npc-portrait-group'
NPC_DESIGN_VARIANT_CAPABILITY=PATH+'/npc-design-variant'
BACKGROUND_CAPABILITY=PATH+'/background'
MAP_CAPABILITY=PATH+'/map'
LAYER_CAPABILITY=PATH+'/background-layer'
PROP_ASSEMBLY_CAPABILITY=PATH+'/assembly-prop'
ASSEMBLY_CAPABILITY=PATH+'/assembly'
ACTOR_CAPABILITY=PATH+'/actor'
STORY_CAPABILITY=PATH+'/story'
CHARACTER_PLAN_CAPABILITY=PATH+'/character-plan'
MOTION_CAPABILITY=PATH+'/motion-preset'
UI_CAPABILITY=PATH+'/ui'
EFFECT_CAPABILITY=PATH+'/effect'
TTS_CAPABILITY=PATH+'/tts'
TITLE_CAPABILITY=PATH+'/title'
CINEMATIC_CAPABILITY=PATH+'/cinematic'
CINEMATIC_INVENTORY=PATH+'/cinematic-inventory'
SCHEMA='workflow.single-target-delete.v1'
SEGMENT=re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',re.ASCII)
OPERATION=re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,179}',re.ASCII)
RECOVERY=re.compile(r'[a-f0-9]{64}',re.ASCII)

class ClaimDenied(Exception):pass

def path_string(v):
    return type(v)is str and 0<len(v)<=1024 and all(SEGMENT.fullmatch(x) for x in v.split('/'))

def target_value(target):
    return (type(target)is dict and set(target)=={'root','path','kind'} and
            target['kind'] in ('file','directory') and path_string(target['root']) and path_string(target['path']))

@dataclass(frozen=True)
class AuthorizedStorage:
    # authorize(claim) is a caller-owned context manager yielding an exact
    # {operationId,target}, optionally with an operation-specific expected pin. The planner resolver belongs outside this module.
    authorize: object
    # execute(command) returns the full verified outcome. A domain can combine
    # its own bookkeeping and the generic writer move behind this port.
    execute: object
    ready: object

def filex_execute(factory,command):
    with factory() as t:return t.call('POST',PATH,command)

def filex_ready(factory):
    with factory() as t:return t.capabilities().get('singleTargetRecoverableDeleteV1') is True

class SingleTargetDelete:
    def __init__(self,roots,*,dedicated=(),planner=None):
        self.planner=planner
        if type(roots)is not dict or any(not path_string(k) or not isinstance(v,AuthorizedStorage)
            or not all(callable(f) for f in (v.authorize,v.execute,v.ready)) for k,v in roots.items()):
            raise ValueError('storage delete roots')
        self.roots=dict(roots)
        self.dedicated=frozenset(dedicated)
        if not self.dedicated<=self.roots.keys():raise ValueError('storage delete dedicated roots')
    def capability(self):
        roots=sorted(k for k,v in self.roots.items() if k not in self.dedicated and v.ready() is True)
        return {'enabled':bool(roots),'schemaVersion':SCHEMA,'roots':roots}
    def run(self,envelope,started):
        if type(envelope)is not dict or set(envelope)!={'claim','target'} or type(envelope['claim'])is not dict or not target_value(envelope['target']):
            raise ClaimDenied()
        target=envelope['target'];provider=self.roots.get(target['root'])
        if provider is None:raise ClaimDenied()
        if provider.ready() is not True:raise ValueError('storage delete root unavailable')
        with provider.authorize(envelope['claim']) as binding:
            if (type(binding)is not dict or set(binding) not in ({'operationId','target'},{'operationId','target','expected'}) or
                binding['target']!=target or type(binding['operationId'])is not str or not OPERATION.fullmatch(binding['operationId'])):
                raise ClaimDenied()
            started.append(True)
            if self.planner is not None:
                with save_handoff(self.planner,envelope['claim']):
                    receipt=provider.execute(binding)
            else:
                receipt=provider.execute(binding)
        if (type(receipt)is not dict or set(receipt)!={'ok','operationId','targetAbsent','recoveryId'} or
            receipt['ok'] is not True or receipt['targetAbsent'] is not True or receipt['operationId']!=binding['operationId'] or
            type(receipt['recoveryId'])is not str or not RECOVERY.fullmatch(receipt['recoveryId'])):
            raise ValueError('storage delete receipt unknown')
        return receipt

def serve(handler):
    svc=getattr(handler.server,'single_target_delete',None)
    if not isinstance(svc,SingleTargetDelete):return handler.respond(404,{'error':'STORAGE_DELETE_DISABLED'})
    npc_only=handler.path==NPC_STANDALONE_CAPABILITY and handler.command=='GET'
    npc_animation_item_only=handler.path==NPC_ANIMATION_ITEM_CAPABILITY and handler.command=='GET'
    npc_design_variant_only=handler.path==NPC_DESIGN_VARIANT_CAPABILITY and handler.command=='GET'
    npc_portrait_group_only=handler.path==NPC_PORTRAIT_GROUP_CAPABILITY and handler.command=='GET'
    background_only=handler.path==BACKGROUND_CAPABILITY and handler.command=='GET'
    layer_only=handler.path==LAYER_CAPABILITY and handler.command=='GET'
    prop_assembly_only=handler.path==PROP_ASSEMBLY_CAPABILITY and handler.command=='GET'
    map_only=handler.path==MAP_CAPABILITY and handler.command=='GET'
    assembly_only=handler.path==ASSEMBLY_CAPABILITY and handler.command=='GET'
    actor_only=handler.path==ACTOR_CAPABILITY and handler.command=='GET'
    story_only=handler.path==STORY_CAPABILITY and handler.command=='GET'
    character_plan_only=handler.path==CHARACTER_PLAN_CAPABILITY and handler.command=='GET'
    cinematic_only=handler.path==CINEMATIC_CAPABILITY and handler.command=='GET'
    motion_only=handler.path==MOTION_CAPABILITY and handler.command=='GET'
    tts_only=handler.path==TTS_CAPABILITY and handler.command=='GET'
    effect_only=handler.path==EFFECT_CAPABILITY and handler.command=='GET'
    ui_only=handler.path==UI_CAPABILITY and handler.command=='GET'
    title_only=handler.path==TITLE_CAPABILITY and handler.command=='GET'
    inventory=urlsplit(handler.path).path==CINEMATIC_INVENTORY and handler.command=='GET'
    if (not (npc_only or npc_animation_item_only or npc_portrait_group_only or npc_design_variant_only or background_only or layer_only or prop_assembly_only or map_only or actor_only or story_only or character_plan_only or assembly_only or cinematic_only or motion_only or effect_only or tts_only or ui_only or title_only or inventory) and (handler.path!=PATH or handler.command not in ('GET','POST')) or
        handler.server.server_address[0]!='127.0.0.1' or handler.client_address[0]!='127.0.0.1' or
        handler.headers.get_all('Host')!=['127.0.0.1:'+str(handler.server.server_port)] or
        handler.headers.get('Origin') is not None or handler.headers.get('Transfer-Encoding') is not None or
        handler.command=='POST' and handler.headers.get('Content-Type')!='application/json'):
        return handler.respond(403,{'error':'STORAGE_DELETE_INTERNAL_ONLY'})
    started=[]
    try:
        if effect_only or tts_only or ui_only or title_only:
            from .workflow_file_delete import UI_ROOT,TITLE_ROOT,EFFECT_ROOT,TTS_ROOT
            root=TTS_ROOT if tts_only else EFFECT_ROOT if effect_only else UI_ROOT if ui_only else TITLE_ROOT
            enabled=root in svc.roots and svc.roots[root].ready() is True
            return handler.respond(200,{'enabled':enabled,'schemaVersion':SCHEMA,'roots':[root] if enabled else []})
        if background_only or layer_only or prop_assembly_only or map_only or actor_only or story_only or character_plan_only or assembly_only or motion_only:
            from .workflow_file_delete import BACKGROUND_ROOT,LAYER_ROOT,PROP_ASSEMBLY_ROOT,MAP_ROOT,ASSEMBLY_ROOT,MOTION_ROOT,ACTOR_ROOT,STORY_ROOT,CHARACTER_PLAN_ROOT
            root=PROP_ASSEMBLY_ROOT if prop_assembly_only else LAYER_ROOT if layer_only else MOTION_ROOT if motion_only else CHARACTER_PLAN_ROOT if character_plan_only else STORY_ROOT if story_only else ACTOR_ROOT if actor_only else ASSEMBLY_ROOT if assembly_only else MAP_ROOT if map_only else BACKGROUND_ROOT
            enabled=root in svc.roots and svc.roots[root].ready() is True
            return handler.respond(200,{'enabled':enabled,'schemaVersion':SCHEMA,'roots':[root] if enabled else []})
        if inventory or cinematic_only:
            from .workflow_file_delete import CINEMATIC_ROOT
            provider=svc.roots.get(CINEMATIC_ROOT)
            inventory_fn=getattr(handler.server,'cinematic_delete_inventory',None)
            enabled=provider is not None and provider.ready() is True and callable(inventory_fn)
            if cinematic_only:return handler.respond(200,{'enabled':enabled,'schemaVersion':SCHEMA,'roots':[CINEMATIC_ROOT] if enabled else []})
            if not enabled:
                return handler.respond(404,{'error':'STORAGE_DELETE_DISABLED'})
            match=re.fullmatch('sourceSha256=([a-f0-9]{64})',urlsplit(handler.path).query)
            if not match:return handler.respond(400,{'error':'STORAGE_DELETE_SOURCE_INVALID'})
            return handler.respond(200,inventory_fn(match[1]))
        if npc_animation_item_only:
            from .workflow_file_delete import NPC_ANIMATION_ITEM_ROOT
            enabled=NPC_ANIMATION_ITEM_ROOT in svc.roots and svc.roots[NPC_ANIMATION_ITEM_ROOT].ready() is True
            return handler.respond(200,{'enabled':enabled,'schemaVersion':SCHEMA,'roots':[NPC_ANIMATION_ITEM_ROOT] if enabled else []})
        if npc_design_variant_only:
            from .workflow_file_delete import NPC_DESIGN_VARIANT_ROOT
            enabled=NPC_DESIGN_VARIANT_ROOT in svc.roots and svc.roots[NPC_DESIGN_VARIANT_ROOT].ready() is True
            return handler.respond(200,{'enabled':enabled,'schemaVersion':SCHEMA,'roots':[NPC_DESIGN_VARIANT_ROOT] if enabled else []})
        if npc_portrait_group_only:
            from .workflow_file_delete import NPC_PORTRAIT_GROUP_ROOT
            enabled=NPC_PORTRAIT_GROUP_ROOT in svc.roots and svc.roots[NPC_PORTRAIT_GROUP_ROOT].ready() is True
            return handler.respond(200,{'enabled':enabled,'schemaVersion':SCHEMA,'roots':[NPC_PORTRAIT_GROUP_ROOT] if enabled else []})
        if npc_only:
            from .workflow_file_delete import NPC_ROOT
            enabled=getattr(handler.server,'npc_standalone_delete',False) is True and NPC_ROOT in svc.roots and svc.roots[NPC_ROOT].ready() is True
            return handler.respond(200,{'enabled':enabled,'schemaVersion':SCHEMA,'roots':[NPC_ROOT] if enabled else []})
        if handler.command=='GET':return handler.respond(200,svc.capability())
        handler.connection.settimeout(5)
        return handler.respond(200,svc.run(handler.read_json(max_body=8192),started))
    except PinnedDeleteRejected:return handler.respond(409,{'error':'STORAGE_DELETE_STALE_TARGET'})
    except (ClaimDenied,PlannerClaimDenied):
        code,error=(409,'STORAGE_DELETE_NOT_CONFIRMED') if started else (403,'STORAGE_DELETE_CLAIM_DENIED')
        return handler.respond(code,{'error':error})
    except (ValueError,KeyError,TypeError,DataError):return handler.respond(409,{'error':'STORAGE_DELETE_NOT_CONFIRMED'})
    except (OSError,sqlite3.Error):return handler.respond(503,{'error':'STORAGE_DELETE_OUTCOME_UNCONFIRMED'})
