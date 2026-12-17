"""Associate local field companies with the available workbook templates."""
from pathlib import Path
from functools import lru_cache
import io
import json
import os
import re
import unicodedata
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError
from xlrd.biffh import XLRDError

HERE = Path(__file__).resolve().parent
VENDORS = json.loads((HERE / 'vendor_catalog.json').read_text('utf8'))
TEMPLATES = json.loads((HERE / 'templates.json').read_text('utf8'))
COMMON = 'cert-common'

def normal(value):
    return re.sub(r'주식회사|유한회사|\([주유]\)|[㈜㈲\s]', '', unicodedata.normalize('NFKC',str(value or ''))).casefold()

def list_vendors(output_dir=None,current_files=()):
    """Only sources present for this user or this job create a visible field-company option."""
    import field_examples
    from field_catalog import archive_companies, current_companies, desktop_companies
    grouped=desktop_companies(desktops())
    for case in field_examples.CASES:
        # Portable examples are actual case documents. Master workbook templates alone do not qualify.
        if (field_examples.PORTABLE/case['id']).is_dir() and field_examples._source(case):
            grouped.setdefault(case['vendorId'],set()).add('포함된 현장 예시')
    for name in archive_companies(output_dir):
        grouped.setdefault(name,set()).add('저장한 현장 작업')
    metadata={normal(n):v for v in VENDORS for n in (v['label'],*v.get('aliases',[]))}
    names=set(grouped)|{v['label'] for v in VENDORS}
    for name in current_companies(current_files,names):
        grouped.setdefault(name,set()).add('이번 현장 첨부')
    result={}
    for label,sources in grouped.items():
        key=normal(label)
        if not key:continue
        v=metadata.get(key)
        if v is None:
            v=dict(id=label,label=label,name=label,aliases=[],group='현장 업체',
                   collectTemplate='sample2',certTemplate=COMMON,collectDedicated=False,certDedicated=False)
        canonical=normal(v['id'])
        item=result.setdefault(canonical,{**v,'sources':[]})
        item['sources']=sorted(set(item['sources'])|sources)
    order={normal(v['id']):i for i,v in enumerate(VENDORS)}
    return sorted(result.values(),key=lambda v:(order.get(normal(v['id']),len(order)),v['label']))

def vendor_for(name,output_dir=None,current_files=()):
    if isinstance(name,dict):name=name.get('id','')
    key=normal(name)
    if not key:return None
    for item in list_vendors(output_dir,current_files):
        if key in {normal(n) for n in (item['id'],item['label'],*item['aliases'])}:
            return item
    return None

def sample_choices():
    result={}
    for kind,rows in TEMPLATES.items():
        result[kind]=[dict(id=t['id'],name=t['name'],label=t['label'],sourceName=t['sourceName']) for t in rows]
    result['cert'].insert(0,dict(id=COMMON,name='공통 증명 발급신청서',label='공통 증명 발급신청서',
                                 sourceName='업체정보를 비운 증명 발급신청서 8시트'))
    return result

def desktops():
    roots=[]
    if os.name=='nt':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as registry:
                roots.append(Path(os.path.expandvars(winreg.QueryValueEx(registry,'Desktop')[0])))
        except OSError:
            pass
    drives=[Path.home()/'OneDrive']
    for key in ('OneDrive','OneDriveCommercial','OneDriveConsumer'):
        if os.environ.get(key):drives.append(Path(os.environ[key]))
    roots.extend(d/n for d in [*drives,Path.home()] for n in ('Desktop','바탕 화면'))
    return list(dict.fromkeys(root for root in roots if root.is_dir()))

def local_file(folder,filename):
    if Path(filename).name!=filename:return None
    for root in desktops():
        candidate=root/folder/filename
        if candidate.is_file():return candidate
    return None

def source(value,path,sheet,coord,origin):
    return dict(value=value,file=path.name if isinstance(path,Path) else str(path),
                loc=sheet+'!'+coord,excerpt=origin,origin='업체 서식의 반복 명의')

def identity(raw):
    """Split a front-page '대표자 (업체명)' without confusing ㈜ or (주)."""
    text=str(raw or '').strip().replace('(주)','㈜').replace('(유)','㈲')
    match=re.fullmatch(r'([가-힣\s]{2,11})\s*\(\s*([^()]{2,38}?)\s*\)',text)
    if match:
        rep=''.join(match[1].split())
        if 2<=len(rep)<=5:return match[2].strip(),rep
    return text,''

def plain_company(raw):
    text=str(raw or '').strip()
    return 2<=len(text)<=48 and not re.search(r'[:;=@/\n\d]|주소|담당|전화|연락|신청인',text)

def phone(raw):
    text=str(raw or '').strip()
    # Read only a telephone-labelled cell in the selected local original. A
    # parenthetical e-mail is not part of the requested telephone field.
    text=re.sub(r'\s*\(\s*[\w.+-]+@[\w.-]+\s*\)\s*$','',text)
    return text if re.fullmatch(r'(?:02|0[3-6]\d|070|010)[ -]?\d{3,4}[ -]?\d{4}',text) else ''

def address(raw):
    text=' '.join(str(raw or '').split())
    if not 6<=len(text)<=125 or re.search(r'@|아파트|빌라|\d+\s*동\s*\d+\s*호|개인|자택',text):return ''
    if not re.search(r'(?:로|길|동|리|산단)\s*\d+',text):return ''
    return text

def representative(raw):
    name=''.join(str(raw or '').split())
    return str(raw).strip() if re.fullmatch(r'[가-힣]{2,5}',name) and name not in ('대표이사','대표자') else ''

def same(left,right):
    return normal(identity(left)[0])==normal(identity(right)[0])

def role_allowed(role,name,values,held):
    return role not in held and (not values.get(role) or same(values[role],name))

def add_group(out,role,name,fields,path,sheet,values,held):
    if not plain_company(name) or not role_allowed(role,name,values,held):return
    differs=any(raw and key!=role and values.get(key) and
                normal(values[key])!=normal(raw) for key,raw,_ in fields)
    for key,raw,cell in fields:
        if differs and key!=role:continue
        if not raw or key in held or values.get(key) not in ('',None):continue
        out[key]=source(raw,path,sheet,cell,'선택한 업체 서식에서 역할과 업체명을 대조한 항목')

@lru_cache(maxsize=48)
def read_cert(path,size,mtime):
    import xlrd
    wb=xlrd.open_workbook(str(path),on_demand=True,logfile=io.StringIO())
    try:
        names=wb.sheet_names()
        if not names or '발급신청서' not in names[0].replace(' ',''):return {}
        sh=wb.sheet_by_index(0)
        def cell(addr):
            rr=int(addr[1:])-1;cc=ord(addr[0])-65
            return sh.cell_value(rr,cc) if rr<sh.nrows and cc<sh.ncols else ''
        off=0 if '수집량' in str(cell('B21')).replace(' ','') else -1
        def at(a):return a[0]+str(int(a[1:])+off)
        if '성명' not in str(cell(at('B6'))).replace(' ','') or '목재펠릿' not in str(cell(at('D26'))).replace(' ',''):return {}
        roles={}
        nm,rp=identity(cell(at('D6')))
        if plain_company(nm):
            roles['certApplicant']=(nm,[('certApplicant',nm,at('D6')),('certRepresentative',rp,at('D6')),
                             ('certPhone',phone(cell(at('I6'))),at('I6')),('certAddress',address(cell(at('D7'))),at('D7'))],sh.name)
        nm=str(cell(at('D25')) or '').strip()
        if plain_company(nm):
            roles['supplyCompany']=(nm,[('supplyCompany',nm,at('D25')),('supplyRepresentative',representative(cell(at('H25'))),at('H25')),
                                     ('supplyPhone',phone(cell(at('J25'))),at('J25'))],sh.name)
        return roles
    finally:wb.release_resources()

def sample_cert(vendor,sample_id):
    selection=vendor['certTemplate']
    if selection==COMMON or sample_id!=selection:return None,None
    template=next((t for t in TEMPLATES['cert'] if t['id']==selection),None)
    if not template:return None,None
    return template,local_file('14.미이용 증명서 샘플',template['sourceName'])

def certificate_profile(vendor,values,held,sample_id):
    template,path=sample_cert(vendor,sample_id)
    if not template:return {}
    result={}
    if path:
        st=path.stat()
        for role,(nm,entries,sheet) in read_cert(path,st.st_size,st.st_mtime_ns).items():
            add_group(result,role,nm,entries,path,sheet,values,held)
    else:
        # Confirmed identical legal-entity names in both role cells of the 13
        # designated inputs. No person's name, address or number is bundled.
        for role,cell in [('certApplicant','D6'),('supplyCompany','D25')]:
            nm='포레스트㈜'
            add_group(result,role,nm,[(role,nm,cell)],template['sourceName'],'1.발급신청서',values,held)
    return result

def history_files(vendor):
    # Search only the selected vendor's dedicated collection folder. Use a
    # compact manifest of just those workbooks with a named application face.
    for desk in desktops():
        folder=desk/'13.미이용 수집신청서'/vendor['label']
        if not folder.is_dir():continue
        candidates=[f for f in folder.rglob('*.xlsx') if not f.name.startswith('~$') and
                    '샘플' not in f.name and any(w in f.name for w in ('신고','신청'))]
        return sorted(candidates,key=lambda p:p.stat().st_mtime_ns,reverse=True)[:30]
    return []

@lru_cache(maxsize=72)
def read_collect(path,size,mtime,vendor):
    from openpyxl import load_workbook
    w=load_workbook(path,read_only=True,data_only=True,keep_links=False)
    try:
        for sh in w:
            if '허가신청' not in sh.title.replace(' ',''):continue
            rows=list(sh.iter_rows(min_row=4,max_row=10,max_col=12,values_only=True))
            for i,row in enumerate(rows):
                for j,val in enumerate(row):
                    title=normal(val)
                    if '성명' not in title or '업체명' not in title:continue
                    for cc in range(j+1,len(row)):
                        nm,rp=identity(row[cc])
                        if not same(nm,vendor):continue
                        coord=chr(65+cc)+str(i+4)
                        fields=[('applicant',nm,coord),('representative',rp,coord)]
                        for rridx,other in enumerate(rows):
                            for lab,text in enumerate(other):
                                label=normal(text)
                                if label not in ('주소','전화번호'):continue
                                cleaner,field=(address,'address') if label=='주소' else (phone,'phone')
                                for colid in range(lab+1,len(other)):
                                    raw=other[colid]
                                    if raw in (None,''):continue
                                    value=cleaner(raw)
                                    if value:fields.append((field,value,chr(65+colid)+str(rridx+4)))
                                    break
                        return nm,fields,sh.title
        return None
    finally:w.close()

def collect_profile(vendor,values,held):
    result={}
    selected=vendor['label']
    if not role_allowed('applicant',selected,values,held):return result
    named=None
    if vendor['collectDedicated']:
        named=local_file('12.미이용 수집 샘플','미이용산림바이오매스 수집신고 - 전주원목 샘플.xlsx')
    sources=[named] if named else history_files(vendor)
    grouped={}
    for path in sources:
        if not path:continue
        try:
            st=path.stat()
            item=read_collect(path,st.st_size,st.st_mtime_ns,selected)
        except (OSError,KeyError,ValueError,TypeError,IndexError,BadZipFile,ParseError):
            continue
        if not item:continue
        nm,fields,sheet=item
        for key,v,cell in fields:
            if v:grouped.setdefault(key,{}).setdefault(normal(v),(v,path,sheet,cell))
    for key,found in grouped.items():
        if len(found)==1 and key not in held and not values.get(key):
            v,p,sheet,c=next(iter(found.values()))
            result[key]=source(v,p,sheet,c,'동일 업체 수집 신청서의 일치 항목')
    if vendor['collectDedicated'] and not named and 'applicant' not in grouped and not values.get('applicant'):
        if 'applicant' not in held:
            result['applicant']=source('전주원목','미이용산림바이오매스 수집신고 - 전주원목 샘플.xlsx','허가신청서','D8','업체 전용 수집 샘플에서 확인한 법인·상호명')
    return result

@lru_cache(maxsize=96)
def register_rows(path,size,mtime,organization):
    """Return only the matching row in the supplied original, never its other parties."""
    import xlrd
    wb=xlrd.open_workbook(str(path),on_demand=True,logfile=io.StringIO())
    try:
        names=[n for n in wb.sheet_names() if '거래처' in n]
        if len(names)!=1:return {}
        sh=wb.sheet_by_name(names[0])
        if not sh.nrows or [normal(s) for s in sh.row_values(0)[1:5]]!=['상호','사업자번호','주소','대표이사']:return {}
        found=[]
        match=vendor_for(organization)
        aliases=[organization]+(match['aliases'] if match else [])
        for r in range(1,sh.nrows):
            if not any(same(sh.cell_value(r,1),a) for a in aliases):continue
            found.append((r,sh.row_values(r)[1:5]))
        if len(found)!=1:return {}
        r,row=found[0]
        if len(row)!=4:return {}
        reg=str(row[1]).strip()
        out={}
        for field,value,col in [('name',str(row[0]).strip(),'B'),('reg',reg if re.fullmatch(r'\d{3}-?\d{2}-?\d{5}',reg) else '','C'),('address',address(row[2]),'D'),('rep',representative(row[3]),'E')]:
            if value:out[field]=source(value,path,sh.name,col+str(r+1),'사용한 업체와 명부의 상호·사업자 정보를 대조')
        return out
    finally:wb.release_resources()

def enrich_from_register(result,item,kind,values,held):
    # Role identity must already be established by the current attachments or
    # the corresponding field of the applicant's dedicated original sample.
    template=next((t for t in TEMPLATES['cert'] if t['id']==item['certTemplate']),None)
    if template is None:template=next(t for t in TEMPLATES['cert'] if t['id']=='cert-3')
    path=local_file('14.미이용 증명서 샘플',template['sourceName'])
    if not path:return
    st=path.stat()
    roles={'applicant':{'representative':'rep','address':'address'}} if kind=='collect' else {
        'certApplicant':{'certRepresentative':'rep','certAddress':'address'},
        'collectorCompany':{'collectorRep':'rep','collectorAddress':'address','collectorReg':'reg'},
        'supplyCompany':{'supplyRepresentative':'rep','supplyAddress':'address','supplyReg':'reg'}}
    for role,mapping in roles.items():
        named=values.get(role) or result.get(role,{}).get('value')
        if role in held or not named:continue
        named=identity(named)[0]
        # An unrecognized company name in an unrelated attachment is outside
        # the selected vendor and designated form roles.
        if not (same(named,item['label']) or same(named,'포레스트')):continue
        found=register_rows(path,st.st_size,st.st_mtime_ns,named)
        if any(values.get(k) and f in found and normal(values[k])!=normal(found[f]['value'])
               for k,f in mapping.items()):continue
        for key,field in mapping.items():
            if key in result or key in held or values.get(key) or field not in found:continue
            result[key]=found[field]

def company_profile(vendor,kind,values=None,held=(),sample_id=None):
    """Return missing stable role fields and their source positions, never current-case quantities."""
    item=vendor_for(vendor)
    if not item:return {}
    values=values or {};held=set(held or ())
    try:
        if kind=='collect':result=collect_profile(item,values,held)
        elif kind=='cert':result=certificate_profile(item,values,held,sample_id or item['certTemplate'])
        else:return {}
        enrich_from_register(result,item,kind,values,held)
        return result
    except (OSError,ValueError,TypeError,KeyError,IndexError,BadZipFile,ParseError,XLRDError):
        return {}
    return {}

