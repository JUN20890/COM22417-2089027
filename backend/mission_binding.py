"""선택 미션과 실제 DB 규약을 대조합니다. 조회는 연계 기록을 만들지 않습니다."""
import json
import re
from pathlib import Path
from . import service
from .sql_files import query
from .mission_guide import table_sql

# Keep PL/SQL quoted strings and identifiers intact while skipping source comments.
_SOURCE_PART = re.compile(
    r"""q'(?:\[.*?\]|\{.*?\}|\(.*?\)|<.*?>|(?P<delim>[^\s]).*?(?P=delim))'|"""
    r"""'(?:''|[^'])*'|"(?:""|[^"])*"|(?P<comment>/\*.*?\*/|--[^\n]*)""", re.S | re.I)


def catalog():
    return json.loads((Path(__file__).resolve().parents[1]/'data/catalog.json').read_text(encoding='utf-8'))


def table_issues(item, kind, columns):
    actual={row['column_name']:row for row in columns}
    issues=[]
    for expected in table_sql(item,kind)['columns']:
        name=expected['name'];row=actual.get(name);typ=expected['type']
        if not row or row['data_type'].split('(')[0]!=typ.split('(')[0]:
            issues.append(name+' '+typ+' 필요')
        elif '(' in typ and row.get('char_length',0)<int(re.search(r'\d+',typ)[0]):
            issues.append(name+' 길이 부족')
        elif expected['nullable']=='필수' and row.get('nullable')!='N':
            issues.append(name+' NOT NULL 필요')
    return issues


def inspect(conn, selected, state):
    items=catalog();item=next((i for i in items if i['key']==selected),None)
    cfg=state['config'];objects=state['objects']
    tables={kind:query(conn,'schema_columns.sql',table_name=cfg[field]) if any(o['object_name']==cfg[field] and o['object_type']=='TABLE' for o in objects) else []
            for kind,field in [('training','training_table'),('prepared','prepared_table'),('prediction','prediction_table')]}
    has_run=any(o['object_name']==cfg['procedure_name'] and o['object_type']=='PROCEDURE' for o in objects)
    source=query(conn,'procedure_source.sql',procedure_name=cfg['procedure_name']) if has_run else []
    # USER_SOURCE의 각 행은 LINE 하나입니다. 원문 지문은 그대로 두고 규약 검사에서만 줄을 복원합니다.
    definition='\n'.join((row['text'] or '').rstrip('\r\n') for row in source)
    sql=_SOURCE_PART.sub(lambda token: ' ' if token['comment'] else token[0],definition).upper()
    features={i['key']:{name.upper() for name in i['columns'][1:4]} for i in items}
    tokens=set(re.findall(r'[A-Z][A-Z0-9_]*',sql))
    present_tables={kind:rows for kind,rows in tables.items() if rows}
    all_present=len(present_tables)==3 and has_run
    present_columns={row['column_name'] for rows in present_tables.values() for row in rows}
    labels={i['key']:set(next(f['valid'] for f in i['layout'] if f['name']=='label').split(' / ')) for i in items}
    seen_labels={label for label in set.union(*labels.values()) if "'"+label+"'" in sql}
    candidates=[]
    for candidate in items:
        own=features[candidate['key']]
        foreign=set.union(*(v for k,v in features.items() if k!=candidate['key']))-own
        expected_labels=labels[candidate['key']]
        identified_tables=all_present and own<=present_columns and not foreign&present_columns
        if (all(not table_issues(candidate,kind,rows) for kind,rows in present_tables.items())
                and ((all_present and state['ready'] and expected_labels<=seen_labels) or not foreign & present_columns)
                and (not has_run or ((own<=tokens or identified_tables) and not foreign&tokens
                                     and (expected_labels<=seen_labels or seen_labels<=expected_labels)))):
            candidates.append(candidate)
    match=candidates[0] if len(candidates)==1 else None
    detected=match if all_present else None
    run_incomplete=bool(has_run and match and match['key']==selected
                        and not (features[selected]<=tokens and labels[selected]<=seen_labels))
    can_link=bool(item and state['ready'] and detected and detected['key']==selected and not run_incomplete)
    # 규약으로 선택 미션을 식별할 수 있으면, 미생성·INVALID·인자 오류는 해당 객체에서만 표시합니다.
    partial=bool(match and match['key']==selected and not can_link
                 and len({obj['object_name'] for obj in objects})==len(present_tables)+int(has_run)
                 and any(obj['status']=='VALID' for obj in objects))
    saved=service.read_state(conn).get('mission_binding',{})
    applied=next((i for i in items if i['key']==saved.get('key')),None)
    stamp=service.json_fingerprint([tables,objects,source])
    linked=bool(can_link and saved.get('key')==selected and saved.get('stamp')==stamp)
    code='matched' if can_link else 'partial' if partial else 'mismatch' if detected and item else 'unknown'
    if can_link:
        reason=''
    elif run_incomplete:
        reason='RUN: 선택 미션의 설명변수와 라벨 규약을 확인하세요.'
    elif partial:
        reason='현재 객체에서 선택 미션을 확인했습니다. 미생성·오류 객체는 현황의 안내에 따라 준비하세요.'
    elif item:
        reason='선택 미션과 DB가 다르거나 적용 중입니다. DATA → PREPARED → PREDICT → RUN을 확인하세요.'
    else:
        reason='미션을 선택하세요.'
    problems=[]
    if item:
        for kind,title in [('training','DATA'),('prepared','PREPARED'),('prediction','PREDICT')]:
            wrong=table_issues(item,kind,tables[kind])
            if wrong:problems.append(title+': '+', '.join(wrong))
        if not features[selected]<=tokens:problems.append('RUN: 선택 미션 설명변수 확인 필요')
    return dict(selected=selected,selected_title=item['title'] if item else '선택 전',
                detected=detected['key'] if detected else '',detected_title=detected['title'] if detected else '미확인 · 객체별 확인 필요',
                applied=saved.get('key',''),applied_title=applied['title'] if applied else '연계 기록 없음',
                ready=can_link,linked=linked,can_link=can_link,partial=partial,code=code,reason=reason,stamp=stamp,
                problems=problems,run_incomplete=run_incomplete,
                model_after=max((str(o['last_ddl_time']) for o in objects if o.get('last_ddl_time') and o['object_name']!=cfg['prediction_table']),default=''),
                tables={kind:bool(item and not table_issues(item,kind,rows)) for kind,rows in tables.items()})


def require(info, *, linking=False):
    if not info['can_link' if linking else 'ready']:
        raise ValueError(info['reason'])


def bind(saved, info):
    require(info,linking=True)
    previous=saved.get('mission_binding',{}).get('key')
    if previous and previous!=info['selected']:
        saved.get('practice_evidence',{}).pop('mission',None)
    saved['mission_binding']={'key':info['selected'],'stamp':info['stamp']}


def model_matches(conn, name, selected):
    items=catalog();own=next(i for i in items if i['key']==selected)
    features={n.upper() for n in own['columns'][1:4]}
    foreign={n.upper() for i in items if i['key']!=selected for n in i['columns'][1:4]}-features
    rows=query(conn,'dictionary_attributes.sql',model_name=name)
    inputs={r['attribute_name'] for r in rows if r['target']=='NO'}
    return bool(inputs&features and not inputs&foreign and any(r['target']=='YES' and r['attribute_name']=='LABEL' for r in rows))
