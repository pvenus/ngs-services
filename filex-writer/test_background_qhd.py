import base64
import copy
import json
import tempfile
import unittest

from media_store import CinematicProjectStore,seq_manifest,source_entry,seq_png
from project_data_service.workflow_cinematic_project import source_result,BACKGROUND
from project_data_service.workflow_cinematic_sequence import verify_manifest
from test_cinematic_sequence_http import png,sha

OID='request.official.'+'6'*64

class BackgroundQhd(unittest.TestCase):
    def test_qhd_still_persists_and_old_native_profile_remains_readable(self):
        with tempfile.TemporaryDirectory() as d:
            store=CinematicProjectStore(d)
            for i,(w,h) in enumerate(((1536,1024),(2560,1440)),1):
                raw=png(i,w,h); oid='request.official.'+str(i)*64
                record={'schemaVersion':'ngs.background-source-result.v1','projectId':'binari',
                        'officialRequestId':oid,'title':'Test','bytes':len(raw),
                        'width':w,'height':h,'sha256':sha(raw)}
                source_result(record,oid,'Test',BACKGROUND)
                self.assertEqual(store.cinematic_source_generate({'manifest':record,'claimStamp':i,
                     'base64':base64.b64encode(raw).decode()},background=True),record)
                got=store.background_pixel_source({'sourceSha256':record['sha256']})
                self.assertEqual(base64.b64decode(got['base64']),raw)
            for bad in ((2560,1441),(2560,1280),(512,288)):
                candidate={**record,'width':bad[0],'height':bad[1]}
                with self.assertRaises(ValueError):source_entry(candidate,True)
                with self.assertRaises(ValueError):source_result(candidate,oid,'Test',BACKGROUND)
    def test_exact_qhd_compact_geometry_pds_and_writer_agree(self):
        play={'durationFrames':84,'speedCurve':[{'frame':0,'rate':1/6}],
              'cameraCurve':[{'frame':0,'x':.5,'y':.5,'zoom':1}]}
        source='c'*64
        raw=png(7,2560,1440)
        for variant in ('cinematic','pixel'):
            group={'requestId':OID,'variant':variant,'backgroundSha256':'b'*64}
            oid='request.official.'+sha(json.dumps([OID,'background_animation_'+variant],separators=(',',':')).encode())
            items=[{'index':i,'sha256':sha(raw),'bytes':len(raw)} for i in range(8)]
            u={'model':'seedvr2-7b-fp16','scale':2,'sourceWidth':512,'sourceHeight':288,
               'finalGeometry':{'method':'uniform-resize-v1','width':2560,'height':1440}}
            if variant=='pixel':u['pixelCorrection']={'method':'reference-palette-v1','upscaledFramesSha256':'e'*64,'downscale':2}
            m={'schemaVersion':'ngs.cinematic-sequence-result.v1','projectId':'binari','officialRequestId':oid,
               'sourceSha256':source,'width':2560,'height':1440,'masterFps':24,'frameCount':8,'frames':items,
               'playback':play,'upscale':u,'group':group}
            self.assertEqual(seq_png(raw,items[0]),(2560,1440))
            self.assertEqual(seq_manifest(m),m)
            verify_manifest(m,oid,{'sourceSha256':source,'playback':play},group)
            for edit in (lambda v:v.pop('group'),lambda v:v['upscale'].pop('finalGeometry'),
                          lambda v:v['upscale'].update(sourceHeight=320),lambda v:v.update(height=1441)):
                bad=copy.deepcopy(m);edit(bad)
                with self.assertRaises(ValueError):seq_manifest(bad)
                with self.assertRaises(ValueError):verify_manifest(bad,oid,{'sourceSha256':source,'playback':play},group)

    def test_native_short_qhd_accepts_all_17_frames_and_publishes_at_16fps(self):
        play={'durationFrames':17,'speedCurve':[{'frame':0,'rate':1}],
              'cameraCurve':[{'frame':0,'x':.5,'y':.5,'zoom':1}]}
        source='c'*64
        raw=png(7,2560,1440)
        with tempfile.TemporaryDirectory() as folder:
            store=CinematicProjectStore(folder)
            for variant in ('spiritual','pixel'):
                group={'requestId':OID,'variant':variant,'backgroundSha256':'b'*64}
                oid='request.official.'+sha(json.dumps([OID,'background_animation_'+variant],separators=(',',':')).encode())
                items=[{'index':i,'sha256':sha(raw),'bytes':len(raw)} for i in range(17)]
                u={'model':'seedvr2-7b-fp16','scale':2,'sourceWidth':512,'sourceHeight':288,
                   'finalGeometry':{'method':'uniform-resize-v1','width':2560,'height':1440}}
                if variant=='pixel':u['pixelCorrection']={'method':'reference-palette-v1','upscaledFramesSha256':'e'*64,'downscale':2}
                m={'schemaVersion':'ngs.cinematic-sequence-result.v1','projectId':'binari','officialRequestId':oid,
                   'sourceSha256':source,'width':2560,'height':1440,'masterFps':16,'frameCount':17,'frames':items,
                   'playback':play,'upscale':u,'group':group}
                self.assertEqual(seq_manifest(m),m)
                verify_manifest(m,oid,{'sourceSha256':source,'playback':play},group)
                for entry in items:
                    result=store.cinematic_sequence_frame({'officialRequestId':oid,'frame':{**entry,'base64':base64.b64encode(raw).decode()}})
                    self.assertEqual(result,{'ok':True,'index':entry['index'],'sha256':entry['sha256']})
                self.assertEqual(store.cinematic_sequence_publish({'manifest':m}),m)
                wrong={**m,'masterFps':24}
                with self.assertRaises(ValueError):seq_manifest(wrong)
                with self.assertRaises(ValueError):verify_manifest(wrong,oid,{'sourceSha256':source,'playback':play},group)
