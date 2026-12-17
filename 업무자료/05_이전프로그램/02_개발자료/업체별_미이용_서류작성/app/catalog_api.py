"""Catalog, preview and download metadata for locally archived documents."""
from datetime import date,datetime,time
from itertools import islice
from pathlib import Path
from zipfile import ZipFile
from urllib.parse import quote
from openpyxl import load_workbook
import json
from case_store import GROUP_LABEL
from project import HERE,TEMPLATES
import vendors
import workbook_media
import attachment_pack
import field_examples

def config(output_dir=None):
    companies=vendors.list_vendors(output_dir)
    default=next((v['id'] for v in companies if v['id']=='전주원목' or v['label']=='전주원목'),'auto')
    return dict(templates=vendors.sample_choices(),vendors=companies,defaultVendor=default,applicantLabel='포레스트 주식회사',fieldExamples=field_examples.list_examples(),
                uploadRoles=[dict(id=key,label=value) for key,value in GROUP_LABEL.items()],
                defaultCollect='sample2')

def parse_options(request,prior,output_dir=None,current_files=()):
    out={key:prior.get(key,'auto') for key in ('mode','vendor','collectTemplate','certTemplate')}
    for key in out:
        if key in request:
            value=request[key]
            if not isinstance(value,str) or len(value)>175:raise ValueError('업체 또는 서식 선택값을 확인하세요.')
            out[key]=value or 'auto'
    out['applicantBasis']=request.get('applicantBasis',prior.get('applicantBasis','auto'))
    if out['applicantBasis'] not in ('auto','forest','vendor'):raise ValueError('신청인 기준을 확인하세요.')
    if out['mode'] not in ('auto','collect','cert','both'):raise ValueError('업무 구분을 확인하세요.')
    if out['vendor']!='auto':
        v=vendors.vendor_for(out['vendor'],output_dir,current_files)
        if not v:raise ValueError('목록에 있는 업체를 선택하세요.')
        out['vendor']=v['id']
    choices=vendors.sample_choices()
    for k in ('cert','collect'):
        field=k+'Template'
        if out[field]!='auto' and not any(r['id']==out[field] for r in choices[k]):
            raise ValueError('이 업무에 등록된 샘플을 선택하세요.')
    return out

def recognize(kind,digest):
    if kind not in ('collect','cert'):raise ValueError('샘플 업무를 선택하세요.')
    mapping=json.loads((HERE/'sample_signatures.json').read_text(encoding='utf8'))
    ids=mapping[kind].get(digest,[])
    record=next((r for r in TEMPLATES[kind] if r['id'] in ids),None)
    if not record:
        raise ValueError('등록된 샘플 원본과 일치하지 않습니다. 작성된 현장 서류는 ‘기존 작성자료’로 첨부하고 사용할 양식은 목록에서 선택하세요.')
    return dict(kind=kind,id=record['id'],name=record['name'])

def decorated(rec):
    rec=dict(rec)
    items=[]
    for item in rec.get('items',[]):
        item=dict(item)
        prefix='api/cases/'+quote(rec['id'],safe='')
        item['url']=prefix+'/files/'+quote(item['id'],safe='')
        if Path(item['name']).suffix.lower()=='.xlsx':
            item['previewUrl']=prefix+'/preview/'+quote(item['id'],safe='')
        if rec.get('bundleVersion') and item['kind'] in ('collect','cert'):
            item['bundleUrl']=prefix+'/bundle?kind='+item['kind']
            item['bundleName']=attachment_pack.record_name(rec,item['kind'])
        items.append(item)
    if rec.get('bundleVersion'):
        rec['bundleUrl']='api/cases/'+rec['id']+'/bundle'
        rec['bundleName']=attachment_pack.record_name(rec)
    rec['items']=items
    return rec

def preview(path,media_base='',query=None):
    query=query or {}
    if Path(path).suffix.lower()!='.xlsx':raise ValueError('엑셀(.xlsx) 미리보기만 지원합니다.')
    if path.stat().st_size>120*1024*1024:raise ValueError('큰 엑셀은 파일로 열어 주세요.')
    with ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist())>450*1024*1024:raise ValueError('큰 엑셀은 파일로 열어 주세요.')
    row=int(query.get('row',['1'])[0]);col=int(query.get('col',['1'])[0])
    if not 1<=row<=1048576 or not 1<=col<=16384:raise ValueError('행·열 범위를 확인하세요.')
    target=query.get('sheet',[None])[0]
    nrows,ncols=80,32
    wb=load_workbook(path,read_only=True,data_only=True,keep_links=False)
    result=[]
    try:
        visible=[s for s in wb if s.sheet_state=='visible']
        if target is not None and target not in {s.title for s in visible}:raise ValueError('표시할 시트를 찾을 수 없습니다.')
        pictures=workbook_media.previews(path,media_base) if media_base else {}
        for i,sheet in enumerate(visible):
            if target and sheet.title!=target:continue
            if sheet.max_row is None or sheet.max_column is None:sheet.calculate_dimension(force=True)
            lastrow=sheet.max_row or 1;lastcol=sheet.max_column or 1
            deferred=not target and i>=64
            rows=[]
            if not deferred and lastrow>=row and lastcol>=col:
                for values in sheet.iter_rows(min_row=row,max_row=min(lastrow,row+nrows-1),min_col=col,max_col=min(lastcol,col+ncols-1),values_only=True):
                    vals=[v.isoformat() if isinstance(v,(date,datetime,time)) else v if isinstance(v,(int,float,bool)) or v is None else str(v) for v in values]
                    while vals and vals[-1] is None:vals.pop()
                    rows.append(vals)
                while rows and not rows[-1]:rows.pop()
            result.append(dict(name=sheet.title,rows=rows,images=pictures.get(sheet.title,[]),deferred=deferred,
                               rowStart=row,columnStart=col,hasMoreRows=lastrow>=row+nrows,hasMoreCols=lastcol>=col+ncols))
    finally:wb.close()
    return dict(sheets=result,rowStart=row,columnStart=col,rowLimit=nrows,columnLimit=ncols)
