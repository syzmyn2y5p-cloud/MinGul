from project import *
import attachment_pack
import print_layout
from addresses13 import display_site
from copy import deepcopy
from tempfile import TemporaryDirectory
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from collections import Counter
import math

def safe_string(cell,value):
    if isinstance(value,(dict,list)):value=json.dumps(value,ensure_ascii=False)
    if isinstance(value,str):value=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]','',value)[:32300]
    cell.value=value
    if isinstance(value,str):cell.data_type='s'

def audit_book(path,sheets):
    wb=Workbook();wb.remove(wb.active)
    for name,(head,rows,widths) in sheets.items():
        sh=wb.create_sheet(name);sh.freeze_panes='A2'
        for i,vals in enumerate([head]+rows,1):
            for j,v in enumerate(vals,1):
                cell=sh.cell(i,j);safe_string(cell,v)
                cell.alignment=Alignment(horizontal='center' if i==1 or j==3 and name=='입력 근거' else ('right' if isinstance(v,(int,float)) else 'left'),vertical='center',wrap_text=True)
                cell.font=Font(name='맑은 고딕',size=10,bold=i==1,color='674D3D' if i==1 else '262522')
                if i==1:cell.fill=PatternFill('solid',fgColor='F2EDE8')
            def wrapped_lines(value,width):
                lines=str(value or '').splitlines() or ['']
                return sum(max(1,math.ceil(sum(2 if unicodedata.east_asian_width(ch) in 'WF' else 1 for ch in line)/max(1,width-3))) for line in lines)
            line_count=max(wrapped_lines(v,widths[col]) for col,v in enumerate(vals))
            sh.row_dimensions[i].height=32 if i==1 else min(408,max(29,17*line_count+10))
        for j,width in enumerate(widths,1):sh.column_dimensions[get_column_letter(j)].width=width
        sh.auto_filter.ref=sh.dimensions;sh.sheet_view.showGridLines=False;sh.print_title_rows='1:1';sh.sheet_properties.pageSetUpPr.fitToPage=True;sh.page_setup.orientation='landscape';sh.page_setup.fitToWidth=1;sh.page_setup.fitToHeight=0
    wb.save(path)

def fit_plots(template,plots):
    """Keep each plot in its matched template tab. Oversized plots get full separate pages."""
    from openpyxl import load_workbook
    if not plots:return [],[]
    wb=load_workbook(template,read_only=True,data_only=True,keep_links=False)
    fitted=[];rest=[]
    try:
        tabs=[w for w in wb if re.fullmatch(r'수량표(?: \(\d+\))?',w.title)]
        for i,plot in enumerate(plots):
            if i>=len(tabs):rest.append(plot);continue
            heading=next((r for r,(v,) in enumerate(tabs[i].iter_rows(min_col=5,max_col=5,values_only=True),1)
                          if '수량요약표' in re.sub(r'\s+','',str(v or ''))),None)
            rows=plot.get('trees') or []
            if not heading or len(rows)>heading-6 or len({r['species'] for r in rows if r.get('species')})>6:
                rest.append(plot);fitted.append({})
            else:fitted.append(plot)
    finally:wb.close()
    return fitted,rest


def export(job,settings,*,workbooks_only=False):
    if job.state!='ready':raise ValueError('첨부자료 읽기를 먼저 완료하세요.')
    mode=settings.get('mode')
    if mode not in ('collect','cert','both'):raise ValueError('출력할 업무를 선택하세요.')
    num=batch_id(settings.get('batch'))
    if mode in ('cert','both') and not num and not workbooks_only:raise ValueError('증명 신청 차수를 확인해 주세요.')
    if num!=job.analysis_batch and mode in ('cert','both') and not workbooks_only:
        raise ValueError('신청 차수가 바뀌었습니다. 새 차수로 자료를 다시 읽어 주세요.')
    kinds={k:v for k,v in settings.get('kinds',{}).items() if v in KINDS}
    held={k for k in settings.get('held',[]) if k in LABEL}
    data={}
    for key,v in settings.get('values',{}).items():
        if key not in LABEL or not isinstance(v,(str,int,float)) or not val(v) or key in held:continue
        if TYPES[key]=='number':
            try:
                amount=Decimal(str(v).replace(',',''))
                if not amount.is_finite() or amount<0 or abs(amount)>Decimal('1E15') or (key=='treeCount' and amount!=int(amount)):raise ValueError()
                v=int(amount) if amount==int(amount) else float(amount)
            except (ValueError,OverflowError,InvalidOperation):raise ValueError(LABEL[key]+' 숫자를 확인하세요.')
        elif TYPES[key]=='select':
            field=next(item for item in FIELDS if item['key']==key)
            if v not in field.get('options',[]):raise ValueError(LABEL[key]+' 선택값을 확인하세요.')
        elif TYPES[key]=='date':
            try:v=date.fromisoformat(str(v)).isoformat()
            except ValueError:raise ValueError(LABEL[key]+' 날짜를 확인하세요.')
        else:v=str(v).strip()[:4000]
        data[key]=v
    scope={f['key'] for f in FIELDS if f['scope'] in ('common',mode) or mode=='both'}
    missing_choice=[LABEL[k] for k,info in job.fields.items() if k in scope and info['needsReview'] and k not in data and k not in held]
    if missing_choice:raise ValueError('원본 확인 또는 보류를 선택하세요. '+', '.join(missing_choice))
    templates={}
    for kind in ((mode,) if mode!='both' else ('collect','cert')):
        key=settings.get(kind+'Template') or (job.suggested if kind=='cert' else 'sample2')
        if kind=='cert' and key=='auto':key=job.suggested
        template=next((r for r in TEMPLATES[kind] if r['id']==key),None)
        if not template:raise ValueError(('증명 신청의 해당 업체' if kind=='cert' else '수집')+' 양식을 선택하세요.')
        templates[kind]=template
    notes=list(job.warnings)+list(getattr(job,'auto_notes',[]));attachments=[];form_attachments=[]
    job.bundle_paths={}
    job.placements=[]
    for f in job.files:
        cp=dict(f);cp['kind']=kinds.get(f['id'],f['kind']);cp['role']=cp['kind'];attachments.append(cp)
        reason=f.get('referenceReason') or f.get('attachmentHold')
        if reason:notes.append(f['name']+' · '+reason+' (근거자료에 원본 보관)')
        elif not f.get('container'):
            if workbooks_only and settings.get('mixedBatch') and cp['kind'] not in (
                    '수집 신청서','수집예정수량조사서','수집허가증','설계·조사 자료','벌채·산림사업 증빙','원목생산업 등록증','제재업 등록증'):
                continue
            if workbooks_only:
                cp=dict(cp)
                cp.pop('archive_path',None)
                cp.pop('relative_path',None)
                rel=attachment_pack.source_path(cp)
                job.bundle_paths[cp['id']]=rel
                cp['workbookLink']='../'+rel
            form_attachments.append(cp)
        notes.extend(f['name']+' · '+str(item) for item in f['warnings'])
    calc_sources=[f for f in getattr(job,'calculation_sources',[]) if not f.get('attachmentHold') and not f.get('referenceReason')]
    if mode=='collect':form_attachments.extend(calc_sources)
    if mode in ('both','cert') and not settings.get('mixedBatch'):
        from cert_legacy import confirm_uploaded_baselines
        confirm_uploaded_baselines(form_attachments, getattr(job,'scopes',[]))
    if not val(data.get('mode')) and mode in ('both','collect'):notes.append('수집 신청 구분 미확인. 원본에서 신규허가·변경허가·변경신고를 구분하세요.')
    derived=set()
    for prefix in ('planned','actual'):
        con,broad=data.get(prefix+'Con'),data.get(prefix+'Broad');original=data.get(prefix+'TotalSource')
        if val(original):
            data[prefix+'Total']=original
            if val(con) and val(broad) and abs(Decimal(str(con))+Decimal(str(broad))-Decimal(str(original)))>Decimal('0.000001'):
                title='수집예정' if prefix=='planned' else '실제 수집'
                if prefix in settings.get('roundedTotals',[]):
                    notes.append(title+' 중량은 동일 원본 셀의 반올림 전 저장값으로 합계를 검산했습니다. 각 칸에는 해당 원본의 표시값을 반영했습니다.')
                elif prefix in settings.get('printedRounding',[]):
                    notes.append(title+' 중량 세 칸은 같은 신청서 PDF 한 행의 인쇄값입니다. 표시 소계와 합계가 0.01톤 이내로 다르며 PDF에서 반올림 전 값은 확인되지 않습니다.')
                else:
                    notes.append(title+' 침·활엽수 소계와 원문 합계가 다릅니다. 원문 합계를 유지했습니다.')
        elif val(con) and val(broad) and prefix+'TotalSource' not in held:
            data[prefix+'Total']=float(Decimal(str(con))+Decimal(str(broad)));derived.add(prefix+'Total')
    if mode in ('cert','both') and val(data.get('permitPlannedTotal')) and val(data.get('actualTotal')):
        permitted=Decimal(str(data['permitPlannedTotal']))
        actual=Decimal(str(data['actualTotal']))
        if actual>permitted:
            message=(f'이번 자료의 허가증 기재 예정중량 {permitted:,.2f}톤, 실수집량 {actual:,.2f}톤, '
                     f'차이 +{actual-permitted:,.2f}톤입니다. 해당 차수와 변경허가 자료를 대조하세요.')
            notes.append(message)
            if hasattr(job,'auto_notes'):job.auto_notes.append(message)
    for a,b in [('harvestFrom','harvestTo'),('planFrom','planTo'),('actualFrom','actualTo')]:
        if val(data.get(a)) and val(data.get(b)) and data[b]<data[a]:raise ValueError(LABEL[b]+'이 시작일보다 빠릅니다.')
    for k,ls in job.detail.items():data[k]=deepcopy(ls)
    overflow_species={}
    for key,title in [('speciesRows','수종별 현황'),('surveySpeciesRows','예정수량조사서 수종별 현황')]:
        rows=data.get(key) or []
        if len(rows)>6:
            overflow_species[title]=rows
            data[key]=rows[:6]
            data['speciesRowsComplete']=False
            notes.append(f'{title} {len(rows)}개 행은 수집 엑셀의 수종별 명세에 모두 기재했습니다.')
    if mode in ('collect','both'):
        current_books={f['id'] for f in form_attachments if Path(f['name']).suffix.lower() in ('.xls','.xlsx','.xlsm') and f.get('kind') in ('수집 신청서','수집예정수량조사서','설계·조사 자료')}
        for key in ('plannedVolume','plannedTotalSource','plannedCon','plannedBroad'):
            field=job.fields.get(key,{})
            if not field.get('conflict') or key not in held:continue
            choices=[c for c in field.get('choices',[]) if c['id'] in current_books]
            if len({c['id'] for c in choices})>1 and len({normalized(key,c['value']) for c in choices})>1:
                data['_collectionQtyConflict']=True
                break
    if held:
        # Empty confirmed holds must also guard template-side fallbacks.
        data['_held']=sorted(held)
    if workbooks_only:
        data['_automatic']=True
        if val(data.get('applicant')):
            data['_literalApplicant']=any(
                not c.get('ocr') and not c.get('review') and normalized('applicant',c['value'])==normalized('applicant',data['applicant'])
                and re.search(r'(?:허가신청서|수집신청서|수집신고서|변경신고서)!D[0-9]+$',c.get('loc',''))
                for c in job.fields.get('applicant',{}).get('choices',[]))
        data['_genericCertLayout']=bool(settings.get('genericLayout'))
        data['_contractEvidenceValues']=settings.get('contractEvidenceValues',{})
    if data.get('weighRows') and (not val(data.get('actualTotal')) or 'actualTotalSource' in held):
        data['weighRows']=[]
        notes.append('전체 중량이 미확정인 계근 상세는 원본으로 보관했습니다.')
    if data.get('weighRows') and val(data.get('actualTotal')):
        comparable=[r for r in data['weighRows'] if val(r.get('netKg'))]
        measured=sum(Decimal(str(r['netKg'])) for r in comparable)/1000
        if len(comparable)!=len(data['weighRows']) or abs(measured-Decimal(str(data['actualTotal'])))>Decimal('0.000001'):
            notes.append('선택한 증명 중량과 계근 상세 합계가 달라 계측증명서에 개별 운행을 자동 이기하지 않았습니다. 첨부 계근 원본을 확인하세요.');data['weighRows']=[]
    site_title=attachment_pack.site_title(data.get('site'),attachment_pack.upload_site(attachments))
    sites=safename(display_site(site_title) or '현장 미확인')[:100].rstrip(' .')
    today=datetime.now(timezone(timedelta(hours=9))).date().strftime('%Y%m%d')
    current=job.path/('o'+uuid4().hex[:10]);current.mkdir()
    evidence=[];outputs=[];overflow_plots=[]
    required={'collect':['mode','site','authority','applicant','harvestNo','collectAreaM2','plannedTotal','planFrom','planTo'],'cert':['site','certApplicant','permitNo','permitDate','actualFrom','actualTo','actualTotal','supplyCompany']}
    for kind,t in templates.items():
        ref=TEMPLATE_DIR/('수집' if kind=='collect' else '증명')/t['file']
        if not ref.is_file():raise ValueError('프로그램 전체를 먼저 압축 해제하세요. 찾지 못한 양식: '+t['name'])
        missing=[LABEL.get(k,{'actualTotal':'실제 수집량','plannedTotal':'수집예정량'}.get(k,k)) for k in required[kind] if not val(data.get(k))]
        if kind=='collect' and val(data.get('planPeriodText')):
            missing=[label for label in missing if label not in (LABEL['planFrom'],LABEL['planTo'])]
        state='작성중' if missing or bool(held & scope) or any(f.get('attachmentHold') for f in job.files) else '작성본'
        name=(f'미이용산림바이오매스 수집신고 - {sites} - {today}_{state}.xlsx' if kind=='collect' else f'미이용산림바이오매스 증명 발급신청서 - {sites} - {num}차_{state}.xlsx')
        if workbooks_only:
            pieces=['미이용 산림바이오매스 '+attachment_pack.application_title(kind,data.get('mode',''))]
            if getattr(job,'resolved_vendor_label',''):pieces.append(safename(job.resolved_vendor_label)[:28])
            pieces.append(sites)
            if kind=='cert' and num:pieces.append(num+'차')
            pieces.append(today)
            name=' - '.join(pieces)+'.xlsx'
        fill=collectfill.fill if kind=='collect' else certfill.fill
        disk=current/(kind+'.xlsx')
        profile=settings.get('sampleProfiles',{}).get(kind,{})
        basis=settings.get('applicantBases',{}).get(kind,'forest')
        form_data={**data,'site':display_site(data.get('site')),'_sourceSite':data.get('site',''),'_sampleProfile':profile,'_applicantBasis':basis,'_fieldVendor':settings.get('fieldVendor',''),
                   '_certTemplateId':settings.get('certTemplate',''), '_forestCollectionDefault':kind=='collect' and basis=='forest',
                   '_delegate':{k:v['value'] for k,v in profile.items() if k.startswith('delegate') and v.get('value')}}
        if kind=='collect' and profile.get('applicant'):form_data['_literalApplicant']=True
        if kind=='collect' and getattr(job,'case_options',{}).get('collectTemplate')==t['id'] and (src:=getattr(job,'collection_sources',{}).get(t['id'])):
            form_data={**form_data,'_collectionSourcePath':str(src)}
        if kind=='collect' and data.get('plots'):
            fitted,overflow_plots=fit_plots(ref,data['plots'])
            form_data={**form_data,'plots':fitted}
            if overflow_plots:
                note=f'수량표 기본 칸보다 큰 소반 {len(overflow_plots)}개의 전체 측정행은 같은 엑셀의 소반 측정명세에 기재했습니다.'
                notes.append(note)
                if hasattr(job,'auto_notes'):job.auto_notes.append(note)
        warns=fill(ref,disk,form_data,form_attachments) or []
        if kind=='cert':
            for key,entry in form_data.get('_adoptedContractRoles',{}).items():
                if key in LABEL:
                    data[key]=entry['value']
                    job.supplemental[key]=entry
        if kind=='collect':
            import seals13
            delegate=(form_data.get('_delegate') or {}).get('delegateCompany') or form_data.get('agentCompany')
            job.collection_seals=seals13.apply(disk,'collect',form_data.get('applicant') or '',delegate,t['id'])
            entry=form_data.get('_collectionRegistryEvidence')
            if entry:
                ext=Path(entry['name']).suffix.lower()
                if ext not in ('.pdf','.png','.jpg','.jpeg'):raise ValueError('등록증 파일 형식을 확인하세요.')
                ref_name='원목생산업등록증_'+entry['sha256'][:12]+ext
                ref_path=current/ref_name
                ref_path.write_bytes(entry['bytes'])
                if sha256(ref_path.read_bytes()).hexdigest()!=entry['sha256']:raise ValueError('등록증 원본의 확인값이 다릅니다.')
                job.registry_evidence=(ref_path,'서식근거/'+ref_name,entry['source'],entry['sha256'])
        page_locations=print_layout.apply(disk,kind,form_data.get('site'))
        if kind=='cert':print_layout.relocate(form_attachments,page_locations)
        if kind=='collect':
            import collect_overflow
            if overflow_plots or overflow_species:collect_overflow.append(disk,overflow_plots,overflow_species)
            # Uploaded source spreadsheets are available in the case ZIP and audit workbook.
        notes.extend(str(x) for x in warns)
        if missing:notes.append(t['name']+' · 미입력 주요 항목: '+', '.join(missing))
        outputs.append((disk,name))
        effective=getattr(job,'resolved_templates',{}).get(kind,{}) if workbooks_only else {}
        evidence.append([getattr(job,'resolved_vendor_label','') or '업체 미확정',
                         '수집신고' if kind=='collect' else '증명 발급신청',
                         effective.get('name') or t['name'],t['sourceName'],name,state,' / '.join(missing)])
    records=[]
    for key in sorted(scope,key=lambda k:list(LABEL).index(k)):
        value=data.get(key,'');info=job.fields.get(key,{});choices=info.get('choices',[])
        source=getattr(job,'supplemental',{}).get(key,{}) if workbooks_only else {}
        if source:
            records.append([LABEL[key],value,source.get('origin','원문 입력'),source.get('file',''),source.get('loc',''),source.get('excerpt','')])
            if not choices:continue
        if not choices:
            records.append([LABEL[key],value,'직접 입력' if val(value) else ('보류' if key in held else '미확인'),'','','']);continue
        match=any(normalized(key,c['value'])==normalized(key,value) for c in choices)
        for c in choices:
            selected=val(value) and normalized(key,c['value'])==normalized(key,value)
            status='보류' if key in held else ('채택' if selected else '비채택' if val(value) else '미확인')
            records.append([LABEL[key],value,status,c['file'],c['loc'],str(c['value'])+' | '+c['excerpt']+(' [OCR]' if c['ocr'] else '')])
        if val(value) and not match and not source:records.append([LABEL[key],value,'직접 수정','','',''])
    if derived:
        for key in derived:records.append(['예정 중량 합계' if key=='plannedTotal' else '실제 중량 합계',data[key],'산식','','','침엽수 중량 + 활엽수 중량'])
    for kind,profile in settings.get('sampleProfiles',{}).items():
        for key,entry in profile.items():
            if key in LABEL or not key.startswith('delegate'):continue
            name={'delegateCompany':'수임인 업체명','delegateRep':'수임인 대표자','delegateReg':'수임인 사업자등록번호','delegateAddress':'수임인 주소'}.get(key,key)
            records.append([name,entry.get('value'),entry.get('origin','지정 샘플'),entry.get('file'),entry.get('loc'),entry.get('sha256','')])
    for t in job.traces:records.append([t['type'],'','상세행 근거',t['file'],t['loc'],t['excerpt']])
    categories={'auto':'자동 분류','baseline':'기존 작성자료','permit':'허가·공문','design':'설계·조사','weigh':'계근','contract':'공급계약','tax':'세금계산서','photo':'사진','other':'기타'}
    filetable=[[f['name'],categories.get(f.get('category','auto'),'자동 분류'),f['kind'],'\n'.join([f.get('relativePath',f['name'])]+f.get('alsoAt',[])),f.get('referenceReason') or f.get('attachmentHold') or ('묶음 원본' if f.get('container') else ('동일 현장 보관 원본 대조' if f.get('localReference') else '현재 작업 근거')),f['size'],f['hash']] for f in attachments]
    for row,attachment in zip(filetable,attachments):
        item=attachment.get('exampleEvidence',{})
        source_info=item.get('source','')
        if item.get('page'):source_info+=' '+str(item['page'])+'쪽'
        row.extend([source_info,item.get('sourceSha256','')])
    check=current/'입력근거_검토표.xlsx'
    sheets={'출력 양식':(['업체','업무','선택 양식','기준 샘플 원본','생성 파일','작성 상태','미입력 주요 항목'],evidence,[20,19,30,52,65,14,54]),'입력 근거':(['항목','출력값','반영 구분','파일','원문 위치','후보값 및 발췌'],records,[30,32,23,48,36,86]),'첨부 원본':(['파일명','첨부 구분','판독한 문서 종류','첨부 폴더·파일','사용 범위','크기 (바이트)','SHA-256','예시 출처·발췌 쪽','발췌 전 원본 SHA-256'],filetable,[48,23,25,60,52,19,69,50,69]),'확인 사항':(['내용'],[[n] for n in dict.fromkeys(notes)] or [['추가 자동검사 경고 없음. 출력본은 제출 전에 확인하세요.']],[105])}
    if getattr(job,'registry_evidence',None):
        _,ref_path,ref_source,ref_hash=job.registry_evidence
        sheets['업체 등록증 근거']=(['묶음 내부 경로','원본 서식·쪽','원본 SHA-256'],[[ref_path,ref_source,ref_hash]],[54,64,70])
    if getattr(job,'collection_seals',[]):
        stamps=job.collection_seals
        sheets['직인 근거']=(['적용 내용'],[[json.dumps(row,ensure_ascii=False)] for row in stamps],[120])
    if calc_sources:
        sheets['같은 현장 산출 근거']=(['현장 원본','업체','사용 목적','원본 SHA-256'],[[f['name'],f['linkedVendor'],'동일 필지·동일 증빙으로 확인된 수집계획 및 수량표 산출 근거',f['hash']] for f in calc_sources],[55,22,65,70])
    if 'cert' in templates and workbooks_only:
        used={f['id']:f for f in form_attachments}
        rows=[]
        for item in attachments:
            f=used.get(item['id'],{})
            pos=f.get('_certPlacement') or {}
            disposition=pos.get('disposition') or ('원본 보관' if f else '현재 신청 제외')
            note=pos.get('note') or item.get('referenceReason') or item.get('attachmentHold') or ''
            sheets_used=pos.get('sheets') or []
            if isinstance(sheets_used,str):sheets_used=[sheets_used]
            pages=pos.get('pages',0)
            if isinstance(pages,(tuple,list)):pages=len(pages)
            job.placements.append(dict(name=item['name'],role=item['kind'],sheets=sheets_used,pages=pages,disposition=disposition,note=note))
            rows.append([item['name'],item['kind'],disposition,' · '.join(sheets_used),pages,note])
        sheets['증명 첨부 배치']=(['원본 파일명','종류','반영 결과','엑셀 시트','삽입 쪽·그림 수','반영 내용'],rows,[55,25,30,48,17,70])
    if overflow_plots:
        measurements=[]
        for plot in overflow_plots:
            for n,r in enumerate(plot.get('trees') or [{}],1):
                measurements.append([plot.get('code'),plot.get('site'),plot.get('areaM2'),plot.get('sampleAreaM2'),n]+
                                    [r.get(k) for k in ('species','dbhCm','heightM','count','unitM3','unitKg','branch','leaf','yieldPct')])
        sheets['소반 측정행']=(['소반','소재지','대상면적(㎡)','표준지면적(㎡)','행','수종','흉고직경(cm)','수고(m)','본수','단재적(㎥)','단목중량(kg)','가지 계수','잎 계수','조재율(%)'],measurements,[18,42,18,18,9,23,16,16,13,16,16,13,13,13])
    audit_book(check,sheets)
    if workbooks_only:
        job.audit_path=check
        return [(path.stem,path,label) for path,label in outputs]
    result=current/'result.zip'
    restore={'values':{k:v for k,v in data.items() if k in LABEL},'held':list(held),'kinds':{f['hash']:f['kind'] for f in attachments},'mode':mode,'name':settings.get('name',''),'batch':num,**{k+'Template':t['id'] for k,t in templates.items()}}
    with ZipFile(result,'w',ZIP_DEFLATED,compresslevel=4) as z:
        for f,n in outputs:z.write(f,n)
        z.write(check,check.name)
        for f in attachments:z.write(f['path'],f['archive_path'])
        z.writestr('작업기록.json',json.dumps({'format':'eco-forms-v2','engineVersion':3,'paths':{f['archive_path']:f.get('relativePath',f['name']) for f in attachments},'settings':restore},ensure_ascii=False,indent=1).encode('utf8'))
    return result,attachment_pack.bundle_name(mode,data.get('site') or attachment_pack.upload_site(attachments),num)

