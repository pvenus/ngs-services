import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'contracts'))
from workflow_selection import select_workflow,SelectionError

class SpriteRedrawRegistry(unittest.TestCase):
 def test_exact_contract_selects_one_image_stage(self):
  registry=json.loads((Path(__file__).resolve().parents[1]/'workflow_decision_service/workflow_registry.json').read_bytes())
  kind='npc.animation.spritesheet.frame.redraw'
  oid='request.official.'+'c'*64
  p={'schemaVersion':'ngs.npc-spritesheet-frame-redraw.v1','projectId':'binari',
     'target':{'kind':'spritesheet','root':'canonical-files/binari/npcs','path':f'npc.test/spritesheets/{oid}/n/quarter/frames/raw-1.png'},
     'expected':{'revision':1,'officialRequestId':oid},
     'content':{'motionPrompt':'Move the arm.','sha256':'a'*64,'previousSha256':'b'*64}}
  selected=select_workflow({'requestType':kind,'mode':'single','request':p},lambda:(registry,'repo fixture'))
  self.assertEqual(len(selected['stages']),1)
  self.assertEqual(selected['stages'][0]['id'],kind+'.render')
  self.assertEqual(selected['stages'][0]['workerId'],'image')
  p['content']['previousSha256']=None
  with self.assertRaises(SelectionError):select_workflow({'requestType':kind,'mode':'single','request':p},lambda:(registry,'repo fixture'))
