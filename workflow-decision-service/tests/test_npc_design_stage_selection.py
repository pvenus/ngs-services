import json
from pathlib import Path
import unittest

from workflow_selection import select_workflow, SelectionError


class NpcDesignSelection(unittest.TestCase):
    def test_kind_selects_registered_graph(self):
        registry = json.loads((Path(__file__).resolve().parents[1] /
                               'workflow_decision_service/workflow_registry.json').read_bytes())
        snapshot = lambda: (registry, 'repo fixture')
        family = 'npc.design.generate'
        for kind in ('original','variant','portrait','representative'):
            with self.subTest(kind=kind):
                direct = kind in ('portrait','representative')
                request = {'schemaVersion':'ngs.npc-design-generate','projectId':'binari','intent':'예제','kind':kind}
                if kind != 'original':
                    request.update(npcId='npc.seojin', source={'id':'named-portrait/design-'+'a'*40
                                   if kind=='representative' else 'cutout-'+'a'*64,'sha256':'a'*64})
                if kind == 'portrait':
                    request['name'] = '연주 · 걱정'
                r = select_workflow({'requestType':family,'mode':'single' if direct else 'aggregate','request':request},snapshot)
                self.assertEqual([x['id'] for x in r['stages']],[family] if direct else [family,'npc.design.remove-background'])
                if kind == 'portrait':
                    for name in ('', ' 이름 ', '두\n줄', False):
                        with self.assertRaises(SelectionError):
                            select_workflow({'requestType':family,'mode':'single','request':{**request,'name':name}},snapshot)
                if direct:
                    wrong = {**request,'source':{'id':'unexpected','sha256':'a'*64}}
                    with self.assertRaises(SelectionError):
                        select_workflow({'requestType':family,'mode':'single','request':wrong},snapshot)
