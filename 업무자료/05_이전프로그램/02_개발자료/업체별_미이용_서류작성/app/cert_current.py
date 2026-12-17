"""Use the cells of the completed application attached to this filing."""
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.utils.cell import coordinate_from_string, get_column_letter

FRONT = {
    'D6':'certApplicant','I6':'certPhone','D7':'certAddress','D8':'harvestAuthority',
    'D9':'harvestNo','I9':'harvestDate','D10':'holder','D11':'site',
    'D12':'purpose','D13':'purpose','D14':'purpose','D15':'workType','I15':'species',
    'D16':'collectAreaM2','I16':'treeCount','D18':'logVolume','H18':'permitPlannedTotal',
    'D19':'permitNo','I19':'permitDate','D20':'actualFrom','H20':'actualTo',
    'D23':'actualVolume','F23':'actualTotalSource','H23':'actualCon','J23':'actualBroad',
    'D25':'supplyCompany','H25':'supplyRepresentative','J25':'supplyPhone',
    'F26':'pelletT','J26':'chipT','A28':'certDate','A29':'certApplicant','A30':'authority',
}
ROLE_NAMES=('발급신청서','공급계약서','원목생산업','제재업','세금계산서','사진대지','계측증명서','거래처')
WEIGH_KEYS=('group','date','workCode','vehicle','firstTime','secondTime','firstWeightKg',
    'secondWeightKg','deductKg','netKg','site','supplier','major','middle','product')

def _role(name):
    return next((i for i,x in enumerate(ROLE_NAMES) if x in re.sub(r'\s+','',name)),None)

def _read(path):
    sheets={};extra=[]
    # Read only effective values; the supplied workbook is never opened with its links enabled.
    if path.suffix.lower()=='.xls':
        import xlrd
        import io
        b=xlrd.open_workbook(str(path),on_demand=True,logfile=io.StringIO())
        try:
            for idx,name in enumerate(b.sheet_names()):
                role=_role(name)
                s=b.sheet_by_index(idx)
                if s.visibility and role!=6:continue
                if role is None or role in sheets:
                    if not s.visibility:extra.append(name)
                    continue
                values={}
                for row in range(s.nrows):
                    for col,c in enumerate(s.row(row)):
                        if c.ctype in (0,5,6) or c.value=='':continue
                        value=c.value
                        if c.ctype==xlrd.XL_CELL_DATE:
                            try:value=xlrd.xldate_as_datetime(value,b.datemode)
                            except (ValueError,OverflowError):pass
                        values[get_column_letter(col+1)+str(row+1)]=value
                if role not in sheets:sheets[role]=(name,values)
                b.unload_sheet(idx)
        finally:b.release_resources()
    else:
        b=load_workbook(path,read_only=False,data_only=True,keep_links=False)
        try:
            for s in b:
                role=_role(s.title)
                if s.sheet_state!='visible' and role!=6:continue
                if role is None or role in sheets:
                    if s.sheet_state=='visible':extra.append(s.title)
                    continue
                sheets[role]=(s.title,{c.coordinate:c.value for c in s._cells.values()
                                     if c.value is not None and c.value!='' and c.data_type!='e'})
        finally:b.close()
    sheets['extra']=[n for n in extra if not re.search(r'주소록|업체목록|거래처|첨부목록|첨부 원본|과거|이전|샘플|예시|검토표|입력근거',n)]
    return sheets

def shift(addr,offset):
    col,row=coordinate_from_string(addr);return f'{col}{row+offset}'

def compact(value):
    return re.sub(r'\s+','',str(value or ''))

def parcel_ok(a,b):
    from extract import parcel_anchor
    if not a or not b:return True
    if compact(a)==compact(b):return True
    pa,pb=parcel_anchor(str(a)),parcel_anchor(str(b))
    if not pa or pa!=pb:return False
    for rg in (r'외(\d+)필', r'([가-힣]{2,}[시군구])(?:\s|$)'):
        x=re.search(rg,str(a).replace(' ','') if rg.startswith('외') else str(a))
        y=re.search(rg,str(b).replace(' ','') if rg.startswith('외') else str(b))
        if x and y and x[1]!=y[1]:return False
    return True

def weigh_rows(grid,file,sheet,site,total):
    """Take only the actual ledger rows. Footer totals never become trips."""
    from cert_legacy import _day
    header=next((int(a[1:]) for a,v in grid.items() if re.fullmatch(r'J\d+',a) and '실중량' in compact(v)),0)
    if not header:return []
    rows=sorted({int(a[1:]) for a in grid if re.fullmatch(r'J\d+',a) and int(a[1:])>header})
    trips=[]
    for r in rows:
        vals=[grid.get(get_column_letter(i+1)+str(r)) for i in range(15)]
        if not _day(vals[1]):continue
        if not parcel_ok(vals[10],site):return []
        try:
            gross,tare,loss,net=[Decimal(str(v or 0).replace(',','')) for v in vals[6:10]]
            if not net.is_finite() or net<=0 or abs(gross-tare)-loss!=net:return []
        except InvalidOperation:return []
        row=dict(zip(WEIGH_KEYS,vals));row.update(date=_day(vals[1]),netKg=float(net),sourceFile=file,location=f'{sheet}!A{r}:O{r}')
        trips.append(row)
    if not trips:return []
    if total not in (None,''):
        try:
            if abs(sum(Decimal(str(r['netKg'])) for r in trips)/1000-Decimal(str(total)))>Decimal('0.000000001'):return []
        except InvalidOperation:return []
    return trips

def choose(attachments,data,warnings):
    from cert_legacy import _same_form,is_verified_archive
    options=[]
    for a in attachments:
        path=Path(a['path'])
        if not is_verified_archive(a) or path.suffix.lower() not in ('.xls','.xlsx'):continue
        try: sheets=_read(path)
        except Exception as ex:
            warnings.append(a['name']+' · 증명 원본의 셀 판독을 완료하지 못했습니다. '+type(ex).__name__);continue
        if 0 not in sheets:continue
        front=sheets[0][1]
        def at(row,col):return front.get(get_column_letter(col+1)+str(row+1))
        if not _same_form(at,data):continue
        options.append((a,sheets))
    if len(options)==1:return options[0]
    if len(options)>1:
        warnings.append('이번 첨부 안에 작성된 증명 신청 엑셀이 두 개 이상입니다. 각 파일이 일치하는 공통 신청값을 사용하고 개별 계약 조문 전사는 보류했습니다.')
    return None

def add_ledger(chosen,data,warnings):
    if not chosen or 6 not in chosen[1]:return data
    a,sheets=chosen;name,grid=sheets[6]
    trips=weigh_rows(grid,a['name'],name,data.get('site'),data.get('actualTotal'))
    if not trips:return data
    a['_currentLedgerCount']=len(trips)
    if data.get('weighRows'):return data
    if 'actualTotalSource' in data.get('_held',[]):return data
    return {**data,'weighRows':trips}

PARTY_FIELDS={
    'collector':('수집자',35,'collectorCompany','collectorReg','collectorAddress','collectorRep'),
    'supply':('공급처',39,'supplyCompany','supplyReg','supplyAddress','supplyRepresentative'),
    'distributor':('유통자',43,'distributorCompany','distributorReg','distributorAddress','distributorRep'),
}
def source_parties(table):
    """Read the printed role and field captions. Old contracts place the supplier on row 45."""
    result={}
    for row in range(30,71):
        if compact(table.get('E'+str(row)))!='상호':continue
        caption=compact(table.get('B'+str(row)))+compact(table.get('B'+str(row+1)))
        matches=[spec for spec in PARTY_FIELDS.values() if spec[0] in caption]
        if len(matches)!=1:continue
        for i,suffix in enumerate(('상호','사업자번호','주소','대표이사')):
            source_row=str(row+i)
            title=compact(table.get('E'+source_row))
            if i==0:correct=title=='상호'
            elif i==1:correct=title in ('사업자번호','사업자등록번호')
            elif i==2:correct=title=='주소'
            else:correct=title in ('대표','대표자','대표이사','성명')
            addr='F'+source_row
            if correct and compact(table.get(addr)) not in ('','-','0'):
                result[matches[0][i+2]]=(addr,table[addr])
    return result

def adopt_contract_roles(chosen,data,warnings):
    """Use this site's identified contracting parties only when the grant and original agree."""
    if not chosen:return {}
    a,sheets=chosen
    if 1 not in sheets:return {}
    f=sheets[0][1];name,t=sheets[1]
    off=-1 if compact(f.get('A5'))=='신청자' else 0
    established=compact(t.get('C19'))
    if not (established and established==compact(f.get(shift('D19',off))) and
            established==compact(data.get('permitNo')) and t.get('B5') and data.get('site') and
            parcel_ok(t['B5'],data['site'])):return {}
    roles=source_parties(t)
    def company(value):
        return re.sub(r'주식회사|유한회사|㈜|㈲|[\\s,.·()-]','',str(value or '').replace('(주)','').replace('(유)',''))
    def old_value(key):return str(data.get(key) or '')
    firms={company(roles[k][1]) for k in ('collectorCompany','distributorCompany','supplyCompany') if k in roles}
    selected=company(data.get('_fieldVendor'))
    if selected and selected not in firms:
        warnings.append(a['name']+' · 첨부 계약에 선택한 현장업체 상호가 확인되지 않아 작성용 계약에는 선택한 기본정보를 유지했습니다.')
        return {}
    result={}
    for group in ('collector','distributor'):
        label,_,*keys=PARTY_FIELDS[group];party=keys[0]
        # The old layout lists a permittee and a distributor. A permittee is not
        # by itself proof of the collector. Do not assign both roles to the distributor.
        ambiguous=(group=='collector' and party not in roles and 'distributorCompany' in roles and
                   company(old_value(party))==company(roles['distributorCompany'][1]))
        if party not in roles and not ambiguous:continue
        new_party=roles.get(party,('', ''))[1]
        different=company(old_value(party))!=company(new_party)
        for key in keys:
            if key in data.get('_held',[]):continue
            if key in roles:addr,value=roles[key]
            elif different or ambiguous:
                addr=roles[party][0] if party in roles else roles['distributorCompany'][0]
                value=''
            else:continue
            loc=name+'!'+addr if addr else name
            if str(old_value(key))!=str(value) and key in (keys[0],keys[3]) and not ambiguous:
                warnings.append(f'{label} {("상호" if key==keys[0] else "대표자")} · {old_value(key) or "공란"} → {value or "공란"} ({a["name"]} · {loc}).')
            excerpt=(f'{label} · {value}' if value else f'해당 {label} 인적사항을 첨부 계약의 명시된 역할에서 확인할 수 없음')
            result[key]={'value':value,'file':a['name'],'loc':loc,'origin':'이번 첨부 계약의 역할표','excerpt':excerpt}
        if ambiguous:
            warnings.append(f'{a["name"]} · {name}에서 선택 업체는 유통자로 기재되어 있습니다. 별도 수집자 근거가 없어 수집자 칸은 비웠습니다.')
    return result

def contract_conflicts(draft,source,label,warnings):
    """A conflicting sample party is not evidence of what a signed attachment says."""
    names=('상호','사업자번호','주소','대표자')
    def ident(x):
        return re.sub(r'[\\s(),.·-]|주식회사|유한회사|㈜|㈲','',str(x or '').replace('(주)','').replace('(유)',''))
    for spec in PARTY_FIELDS.values():
        role,row,*keys=spec
        for index,field in enumerate(keys):
            if field not in source:continue
            coordinate,original=source[field]
            current=draft['F'+str(row+index)].value
            if ident(current)==ident(original):continue
            # Show company and representative names directly. Keep registration numbers
            # and contact addresses in the source cells instead of exposing them in logs.
            detail=f'작성용 {current or "공란"}, 첨부 {original}' if index in (0,3) else '작성용과 첨부 원문이 다름'
            msg=f'{label} · {coordinate} · {role} {names[index]} ({detail}). 체결 내용은 첨부 원본 기준입니다.'
            if msg not in warnings:warnings.append(msg)
            if index==0:break

def copy_contract(wb,attachment,name,table):
    from certfill import _read_xls,_read_xlsx,_area,put
    from openpyxl.utils.cell import coordinate_to_tuple
    source=Path(attachment['path'])
    read=_read_xls if source.suffix.lower()=='.xls' else _read_xlsx
    read(source,only=name,target=wb)
    ws=wb.worksheets[-1]
    ws.title='첨부 원본_공급계약서'
    if not ws.print_area:ws.print_area='A1:M'+str(min(70,ws.max_row))
    c1,r1,c2,r2=_area(ws)
    for ref,value in table.items():
        row,col=coordinate_to_tuple(ref)
        if r1<=row<=r2 and c1<=col<=c2:
            put(ws,ref,value)
    ws['A1'].comment=Comment(attachment['name']+' · '+name+' (첨부 계약 원래 시트의 셀 값. 날인·서명은 첨부원본 파일 참조)','첨부 출처')
    return ws

def transfer(wb,chosen,data,target_offset,warnings):
    from certfill import put
    from openpyxl.cell.cell import MergedCell
    if not chosen:return
    a,sheets=chosen;locations=[]
    held=set(data.get('_held',[]))
    f_name,front=sheets[0];source_offset=-1 if compact(front.get('A5'))=='신청자' else 0
    def copycell(ws,dest,value,loc,overwrite=False):
        if value is None or value=='' or isinstance(ws[dest],MergedCell):return
        if not overwrite and ws[dest].value not in ('',None):return
        put(ws,dest,value)
        ws[dest].comment=Comment(a['name']+' · '+loc,'이번 신청 첨부')
    count=0
    for addr,key in FRONT.items():
        if data.get('_applicantBasis') and addr in ('D6','I6','D7','A29','D25','H25','J25'):
            # Company details have already been resolved for this role in the new application.
            continue
        if key in held or (key=='certApplicant' and 'certRepresentative' in held):continue
        src=shift(addr,source_offset);dest=shift(addr,target_offset);value=front.get(src)
        if value in (None,''):continue
        if addr=='D16' and compact(front.get(shift('B16',source_offset))).lower()!=compact(wb.worksheets[0][shift('B16',target_offset)].value).lower():continue
        if key=='purpose' and data.get('purpose'):continue
        # The jurisdiction and partial author date can occupy more than one source cell.
        if addr=='A30' and not data.get(key):value=str(value)+str(front.get(shift('C30',source_offset),''))
        use_verbatim=(addr in ('A28','A29','D6','D12','D13','D14') and not data.get(key)) or (addr=='D6' and data.get('certApplicant') and compact(data['certApplicant']) in compact(value))
        copycell(wb.worksheets[0],dest,value,f'{f_name}!{src}',use_verbatim)
        count+=1
    if count:locations.append((wb.worksheets[0].title,'D'+str(6+target_offset)))
    front_site=front.get(shift('D11',source_offset))
    if 1 in sheets:
        name,table=sheets[1];permit=front.get(shift('D19',source_offset))
        same_site=bool(front_site and table.get('B5') and parcel_ok(table['B5'],front_site))
        same_permit=not (permit and table.get('C19') and compact(permit)!=compact(table['C19']))
        if same_site and same_permit:
            # Retain the actual, source-attributed cells separately. A new agreement
            # must never inherit an old signature date, stamp or counterparty.
            before=len(wb.worksheets)
            try:
                source_contract=copy_contract(wb,a,name,table)
                locations.append((source_contract.title,'A1'))
                contract_conflicts(wb.worksheets[1],source_parties(table),a['name']+' · '+name,warnings)
            except (ValueError,IndexError,KeyError,TypeError) as error:
                for partial in wb.worksheets[before:]:wb.remove(partial)
                warnings.append(a['name']+' · 계약 원래 시트의 셀 전사가 제한되어 첨부원본 파일로 보관했습니다 ('+type(error).__name__+').')
        elif table.get('B5'):
            warnings.append(a['name']+' · 공급계약서 소재지 또는 허가번호가 신청 첫 페이지와 달라 첨부 원본에서만 확인할 수 있습니다.')
    # Printed captions are useful even if an externally linked photograph is absent.
    for idx in (4,5):
        if idx not in sheets:continue
        name,table=sheets[idx];n=0
        for addr in (['B6','B7'] if idx==4 else ['B4','B5','B7','B8','B10','B11','F4','F7','F10']):
            v=table.get(addr)
            if idx==5 and addr in ('B4','B7','B10') and not parcel_ok(v,front_site):continue
            if v not in (None,''):copycell(wb.worksheets[idx],addr,v,name+'!'+addr,True);n+=1
        if n:locations.append((wb.worksheets[idx].title,'A2'))
    if a.get('_currentLedgerCount'):locations.append((wb.worksheets[6].title,'A3'))
    a['_currentCells']=locations
    a['_currentExtraSheets']=sheets.get('extra',[])
