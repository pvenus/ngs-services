"""Read known Master Concept references; group catalogs are only a legacy authority."""
import json
import re
from datetime import datetime, timezone
from .filex_read import (FilexRead, TTS_GUIDE_INDEX, read_flat_concept_item, require,
                         STRUCTURED_CONCEPT_IDS, MASTER_CONCEPT_COPY_IDS, reference_mapping)

EXPRESSION='expression'
NPC='category.add.4ba227a1a35a4d94b410143177e45571'
CINEMATIC='category.add.ab33d46cb2f60e8467b4a3a37db9ca3d'
BACKGROUND='category.add.22ea3e79a6d349534c5b92d939b34c30'
SPIRITUAL='category.add.a0e8220bcf67b2be3252ecd122ec299b'
IMAGE_SCOPES={
    'npc':(NPC,), 'cinematic':(CINEMATIC,), 'background':(BACKGROUND,EXPRESSION),
    'background-chain':(BACKGROUND,EXPRESSION,CINEMATIC),
    'background-spiritual':(BACKGROUND,EXPRESSION,SPIRITUAL),
}

def project_section(reader,cid,target):
    row=read_flat_concept_item(reader,target,limit=1024*1024 if cid in STRUCTURED_CONCEPT_IDS else 24000)
    text=row['markdown']
    meta=re.match(r'^<!-- ngs/category:({[^\n]*}) -->\n',text)
    if meta is None:
        require(cid not in STRUCTURED_CONCEPT_IDS,'FILEX_STRUCTURED_CONCEPT_MARKDOWN')
        section={'id':cid,'title':row['title'],'fields':[{'id':'content','value':text}]}
    else:
        header=json.loads(meta[1])
        fields=[{**json.loads(field[1]),'value':field[4]} for field in re.finditer(
            r'^<!-- ngs/field:({[^\n]*}) -->\n(#+ [^\n]*\n)?(`{3,})text\n([\s\S]*?)\n\3\n',text[meta.end():],re.M)]
        ids=header.pop('fieldIds')
        require(header['id']==cid and [f['id'] for f in fields]==ids and len(set(ids))==len(fields),
                'FILEX_STRUCTURED_CONCEPT_MARKDOWN')
        section={**header,'title':row['title'],'fields':fields}
    return section,row

def flat_sections(ids,reader_factory=FilexRead):
    with reader_factory() as reader:
        targets=getattr(reader,'concept_targets',{})
        if not targets:
            try: reader.get(TTS_GUIDE_INDEX,4*1024*1024)
            except FileNotFoundError: pass
            else: return None
        return [project_section(reader,cid,targets.get(cid,cid))[0] for cid in ids]

def reference_snapshot(legacy_reader,ids,reader_factory=FilexRead):
    sections=flat_sections(ids,reader_factory)
    return legacy_reader() if sections is None else {
        'schemaVersion':'ngs.concept-reference.v1','document':{'projectId':'ProjectBS','sections':sections}}

def projected_current(legacy_reader,*,expose_new_ids=False,reader_factory=FilexRead,targets=None):
    """Temporary wire projection for consumers that need a whole master document.
    It never reads/writes a shared catalog when the replacement policy is active.
    Semantic role IDs stay only in the internal planning adapter.
    """
    if not (reference_mapping() if targets is None else targets):return legacy_reader()
    with reader_factory() as reader:
        mapping=reader.concept_targets
        require(set(mapping)==MASTER_CONCEPT_COPY_IDS,'FILEX_CONCEPT_REFERENCE_MAP')
        sections=[];updated=0;revision=0
        for cid,target in sorted(mapping.items()):
            section,meta=project_section(reader,cid,target)
            if expose_new_ids:section['id']=target
            sections.append(section)
            revision=max(revision,meta['revision']);updated=max(updated,meta['updatedAt'])
        saved_at=datetime.fromtimestamp(updated/1000,tz=timezone.utc).isoformat()
        return {'revision':revision,'savedAt':saved_at,'note':'Individual Master Concept items',
                'document':{'projectId':'ProjectBS','schemaVersion':2,'title':'NPC 제작 마스터 컨셉',
                            'sections':sections}}
