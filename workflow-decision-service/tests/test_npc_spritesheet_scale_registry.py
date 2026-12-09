import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"contracts"))
from workflow_selection import select_workflow


class SpriteScaleRegistryTest(unittest.TestCase):
    def test_v2v_and_portrait_routes_stay_disjoint(self):
        registry=json.loads((Path(__file__).resolve().parents[1]/'workflow_decision_service/workflow_registry.json').read_bytes())
        family='npc.animation.spritesheet'
        common={'schemaVersion':'ngs.npc-animation-spritesheet.v1','projectId':'binari','npcId':'npc.test','name':'walk'}
        def stages(request):
            selected=select_workflow({'requestType':family,'mode':'aggregate','request':request},lambda:(registry,'repo fixture'))
            return [(stage['id'].removeprefix(family+'.'),stage['workerId']) for stage in selected['stages']]
        self.assertEqual(stages(dict(common,portraitName='standard-representative',v2vItemId='animation.'+'a'*64)),
                         [('prepare','postprocess'),('render-sheet','image'),('upscale-sheet','upscale'),('assemble','postprocess')])
        self.assertEqual(stages(dict(common,portraitName='standard-idle',variants=['quarter'],motionPrompt='Walk.')),
                         [('render','image'),('split','postprocess')])
        self.assertEqual(stages(dict(common,portraitName='standard-idle',variants=['pixel'],motionPrompt='Walk.')),
                         [('render','image'),('pixel','postprocess'),('split','postprocess')])
        upscale=family+'.upscale'
        p=dict(common,schemaVersion='ngs.npc-animation-spritesheet-upscale',sourceItemId='request.official.'+'b'*64,
               direction='se',sourceVariant='quarter',sourceFrameSha256=['c'*64]*16)
        selected=select_workflow({'requestType':upscale,'mode':'single','request':p},lambda:(registry,'repo fixture'))
        self.assertEqual([(x['id'],x['workerId']) for x in selected['stages']],[(upscale,'upscale')])
