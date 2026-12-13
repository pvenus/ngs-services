"""Story direction's published-only, ordered image context and publication path."""
import base64
from contextlib import contextmanager
from hashlib import sha256
import json
from unittest import TestCase
from unittest.mock import MagicMock, patch

from project_data_service.filex_read import digest
from project_data_service.story_contract import empty_bindings
from project_data_service.workflow_cinematic import Denied, CinematicConflict
from project_data_service.workflow_cinematic_project import (
    SOURCE, WorkflowCinematicProject, validate_input,
)


def oid(n):return 'request.official.'+n*64
def png(n):return b'\x89PNG\r\n\x1a\n'+n.encode()*60
def hs(raw):return sha256(raw).hexdigest()
def b64(raw):return base64.b64encode(raw).decode('ascii')
def descriptor(raw):
    return {'assetId':hs(raw)+'.png','sha256':hs(raw),'bytes':len(raw),'width':1024,'height':1024,
            'mediaType':'image/png','frameDurationsMs':[]}

NPC='npc.seojin';CHAPTER=oid('1');PARENT=oid('2');REQUEST=oid('3')
PORTRAIT=png('A');BACKGROUND=png('B');PROP=png('C');SCALE=png('D');RAW=png('E')
BEAT={'id':'open','kind':'direction','roleId':None,'text':'','direction':'The incense has gone out.'}
STORY={'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':CHAPTER,'officialRequestId':CHAPTER,
       'revision':1,'title':'밤','intent':'Stage the scene','script':{'roles':[],'beats':[BEAT]},'bindings':empty_bindings(),
       'design':{'kind':'chapter','story':{'id':PARENT,'revision':1,'officialRequestId':PARENT},'chapter':None}}
def scaled(raw):
    return {**descriptor(raw),'width':512,'height':512}
PROP_MANIFEST={'schemaVersion':'ngs.prop-package.v1','projectId':'binari','propId':'jar-variation','revision':1,
               'officialRequestId':oid('4'),'requestSha256':'e'*64,'designContextSha256':'f'*64,'title':'흙 묻은 항아리',
               'parentSha256':None,'sourceProp':{'propId':'original-jar','revision':1,'sha256':'b'*64},
               'media':{'detail':descriptor(PROP)},'renderOriginal':descriptor(RAW),
               'scaleVariants':[{'scalePercent':50,'pixel':scaled(SCALE),'spirit':scaled(png('F'))}],
               'interaction':{'pixelOpen':None,'detailTrigger':None},'animations':[]}

class Reader:
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def get(self,path,limit=None):
        if path.endswith('assets/portraits/night/image.png'):return PORTRAIT
        if path.endswith('npcs/meta/content.json'):return json.dumps({'characterOrder':[NPC]}).encode()
        if path.endswith(f'npcs/{NPC}/metadata.json'):
            return json.dumps({'id':NPC,'name':'서진','namedPortraits':{'night':{'assetId':hs(PORTRAIT)+'.png','name':'밤'}}}).encode()
        raise FileNotFoundError(path)


class StoryDirectionImages(TestCase):
    def setUp(self):
        self.background=MagicMock()
        self.background.__enter__.return_value=self.background
        self.background.call.return_value={'sha256':hs(BACKGROUND),'base64':b64(BACKGROUND),'title':'방','sourceSha256':'a'*64}
        self.props=MagicMock()
        self.props.__enter__.return_value=self.props
        def prop_call(method,path,body,**kwargs):
            if path.endswith('/read'):return {'manifest':PROP_MANIFEST}
            raw=RAW if body['assetId']==hs(RAW)+'.png' else PROP
            return {'base64':b64(raw),'bytes':len(raw),'assetId':hs(raw)+'.png','sha256':hs(raw)}
        self.props.call.side_effect=prop_call
        for target,result in [('read_story_source',STORY),('scoped_writer',self.props)]:
            patcher=patch(f'project_data_service.workflow_cinematic_project.{target}',return_value=result)
            patcher.start(); self.addCleanup(patcher.stop)
        self.obj=WorkflowCinematicProject(None,SOURCE,writer_factory=lambda:self.background,source_reader=Reader)
        self.refs={'backgroundSha256':None,'characters':[],'story':{'storyId':CHAPTER,'revision':1,'beatIds':['open']},
                   'images':[{'kind':'portrait','npcId':NPC,'posePreset':'named-night','sha256':hs(PORTRAIT)},
                             {'kind':'background-composite','bundleId':'background.layers.'+'a'*64,'revision':2,
                              'officialRequestId':oid('5'),'sha256':'a'*64},
                             {'kind':'prop','propId':'jar-variation','revision':1,'sha256':digest(PROP_MANIFEST),'assetSha256':hs(PROP)}]}
        self.inp={'title':'연출','prompt':'[이미지 3]은 왼쪽으로. [이미지 1]은 오른쪽으로.','references':self.refs}

    def test_keeps_exact_picker_order_and_both_prop_pngs(self):
        self.assertEqual(validate_input(SOURCE,self.inp),self.inp)
        self.assertEqual(self.obj.source_reference_context(self.refs),{
            'images':[{'kind':'character','sha256':hs(PORTRAIT),'base64':b64(PORTRAIT),'label':'서진 (밤)'},
                      {'kind':'background','sha256':hs(BACKGROUND),'base64':b64(BACKGROUND),'label':'방 (레이어 합성본)','sourceSha256':'a'*64},
                      {'kind':'prop','sha256':hs(PROP),'base64':b64(PROP),'label':'흙 묻은 항아리'}],
            'characters':[],'story':{'title':'밤','beats':[BEAT],'casting':'referenced','parentStoryId':PARENT},
        })
        self.refs['images'][2]['assetSha256']=hs(RAW)
        self.assertEqual(self.obj.source_reference_context(self.refs)['images'][2]['base64'],b64(RAW))

    def test_refuses_duplicate_invalid_scope_and_prop_scales(self):
        for images in ([],[*self.refs['images'],dict(self.refs['images'][0])],[{**self.refs['images'][0],'posePreset':'expanded-n'}]):
            with self.assertRaises(Denied):
                validate_input(SOURCE,{**self.inp,'references':{**self.refs,'images':images}})
        self.refs['images'][2]['assetSha256']=hs(SCALE)
        with self.assertRaisesRegex(CinematicConflict,'PROP_REFERENCE'):
            self.obj.source_reference_context(self.refs)
        self.assertFalse(any(call.args[1].endswith('/asset') for call in self.props.call.call_args_list))

    def test_rejects_mismatched_composite_source_pin(self):
        self.background.call.return_value['sourceSha256']='0'*64
        with self.assertRaisesRegex(CinematicConflict,'BACKGROUND_LAYER_REFERENCE'):
            self.obj.source_reference_context(self.refs)

    def test_parent_scoped_result_for_referenced_and_uncast(self):
        @contextmanager
        def claim(*args):yield REQUEST,self.inp
        @contextmanager
        def save(*args):yield None
        def store(path,value):return value['manifest']
        artifact={**{k:descriptor(png('Z'))[k] for k in ('sha256','bytes','width','height')},'base64':b64(png('Z'))}
        with patch('project_data_service.workflow_cinematic_project.exact_claim',new=claim),patch(
            'project_data_service.workflow_cinematic_project.optionally_save',new=save),patch.object(
            self.obj,'provider',side_effect=store) as filex:
            for has_images in (True,False):
                if not has_images:self.refs.pop('images')
                context=self.obj.source_reference_context(self.refs)
                self.assertEqual(context['story']['casting'],'referenced' if has_images else 'uncast')
                out=self.obj.operate('publish',{'claim':{'claimStamp':42},'artifact':artifact})
                self.assertEqual(out,{'ok':True,'resultRef':f'binari/stories/{PARENT}/directions/{REQUEST}/metadata.json'})
                self.assertEqual(filex.call_args.args[1]['manifest']['storyDirection'],self.refs['story'])

class ExistingDirectionReference(TestCase):
    def test_binds_one_png_to_published_owner_chapter_and_exact_bytes(self):
        original=png('S')
        pin={'storyId':CHAPTER,'revision':1,'beatIds':['open']}
        basis={'kind':'story-direction','officialRequestId':REQUEST,'storyOwnerId':PARENT,'sha256':hs(original)}
        refs={'backgroundSha256':None,'characters':[],'story':pin,'images':[basis]}
        paths={
            f'canonical-files/binari/stories/{PARENT}/directions/{REQUEST}/metadata.json':json.dumps({
                'schemaVersion':'ngs.cinematic-source-result.v1','projectId':'binari','officialRequestId':REQUEST,
                'title':'선대의 손','sha256':hs(original),'bytes':len(original),'width':1536,'height':768,
                'storyOwnerId':PARENT,'storyDirection':pin}).encode(),
            f'canonical-files/binari/stories/{PARENT}/directions/{REQUEST}/source.png':original,
        }
        @contextmanager
        def reader():
            class Scoped:
                def get(self,key,limit=None):
                    if key not in paths:raise FileNotFoundError(key)
                    assert len(paths[key])<=limit
                    return paths[key]
            yield Scoped()
        svc=WorkflowCinematicProject(None,SOURCE,source_reader=reader)
        body={'title':'선대의 손 변형','prompt':'항아리 크기만 줄여 주세요.','references':refs}
        self.assertEqual(validate_input(SOURCE,body),body)
        result=svc.source_reference_context(refs)
        self.assertEqual(result['story']['parentStoryId'],PARENT)
        self.assertEqual(result['images'],[{'kind':'story-direction','sha256':hs(original),'base64':b64(original),'label':'선대의 손'}])
        with self.assertRaises(Denied):validate_input(SOURCE,{**body,'references':{**refs,'images':[basis,{**basis,'sha256':'e'*64}]}})
        with self.assertRaises(CinematicConflict):
            svc.source_reference_context({**refs,'images':[{**basis,'storyOwnerId':oid('5')}]})
        leaf=f'canonical-files/binari/stories/{PARENT}/directions/{REQUEST}/source.png'
        paths[leaf]=png('X')
        with self.assertRaises(CinematicConflict):svc.source_reference_context(refs)
        del paths[leaf]
        with self.assertRaises(CinematicConflict):svc.source_reference_context(refs)
