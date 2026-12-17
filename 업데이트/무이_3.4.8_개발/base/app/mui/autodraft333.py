"""폴더별 별도 작성. 원본과 실적 원장은 수정하지 않는다."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid

from . import cert, templates333, uploads, pipeline, settings, companies, classify
from .store import Store

KINDS = {'collect': '수집신고', 'cert': '증명신청'}
KST = timezone(timedelta(hours=9))
GATE = threading.Lock()


def local_child(base, child):
    # 심볼릭 링크·정션을 따라 지정한 입력/출력 트리 밖을 다루지 않는다.
    if (child.is_symlink() or getattr(child, 'is_junction', lambda:False)()
            or not child.resolve().is_relative_to(base.resolve())):
        raise ValueError('폴더 바로가기 대신 실제 현장 폴더를 넣어 주세요.')
    return child


def bundle_folder(folder):
    """업체 묶음 폴더인지 본다. 이름에 번지 숫자가 없고, 바로 아래에 파일 없이 번지가 적힌 현장 폴더만 있을 때다."""
    if re.search(r'\d', folder.name):
        return []
    children = [c for c in sorted(folder.iterdir())
                if not uploads.housekeeping(c.name) and c.name != '__MACOSX']
    if not children or not all(c.is_dir() and re.search(r'\d', c.name) for c in children):
        return []
    return children


def site_folders(inbox):
    """자동 폴더 바로 아래를 현장 단위로 푼다. (폴더, 표시 이름) 또는 폴더 밖 파일이면 (파일, None)."""
    for folder in sorted(inbox.iterdir()):
        if uploads.housekeeping(folder.name) or folder.name == '__MACOSX':
            continue
        if not folder.is_dir():
            yield folder, None
            continue
        try:
            local_child(inbox, folder)
            inner = bundle_folder(folder)
        except (OSError, ValueError):
            inner = []
        if inner:
            for child in inner:
                yield child, folder.name+'/'+child.name
        else:
            yield folder, folder.name


def site_path(inbox, name):
    parts = str(name).split('/')
    if (not 1 <= len(parts) <= 2 or
            any(x in ('', '.', '..') or ':' in x or '\\' in x or x != x.strip() for x in parts)):
        raise ValueError('다시 작성할 현장 폴더를 선택하세요.')
    return inbox.joinpath(*parts)


def roles(analysis):
    """파일마다 어떤 자료로 읽었고 이번 서류에 썼는지 화면에 알려 줄 짧은 목록."""
    out = []
    for doc in analysis.get('inputs', analysis['docs'])[:80]:
        copy = getattr(doc, 'duplicate_of', '')
        failed = bool(getattr(doc, 'error', ''))
        unknown = doc.group == 'other' and not doc.subtype
        used = bool(doc.in_scope) and not copy and not failed
        note = ('읽지 못함' if failed else '같은 파일 사본' if copy else
                '이번 현장 자료가 아니라서 제외' if not doc.in_scope else
                '종류를 알 수 없음' if unknown else '')
        out.append(dict(name=str(getattr(doc, 'name', ''))[:120], role=classify.GROUPS.get(doc.group, '기타자료'),
                        used=used, note=note))
    return out


def file_list(folder):
    return tuple((p.relative_to(folder).as_posix(), templates333.revision(p))
                 for p in uploads.folder_files(folder))


def stamp(data):
    return hashlib.sha256(repr(data).encode('utf8')).hexdigest()


@contextmanager
def exclusive(path):
    # 기존 창과 새 창이 동시에 살아 있는 몇 초 동안에도 한 번만 처리한다.
    with path.open('a+b') as handle:
        if os.name=='nt':
            import msvcrt
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                yield False
                return
        else:
            import fcntl
            try:
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
        yield True


class Drafts:
    def __init__(self, root, store, options):
        self.base = Path(root)
        self.store = Path(store)
        self.options = options
        self.meta = self.store/'_자동작성333'
        self.dest = self.base/'작성결과'
        self.waiting = {}
        self.inbox_keys = None
        self.working = ''
        self.warning = ''
        self.checked = ''
        self.seen = None
        self.mutex = threading.Lock()

    def open_folder(self, kind):
        if kind not in (*KINDS, 'result'):
            raise ValueError('자동작성 폴더 종류를 확인하세요.')
        local_child(self.base.parent, self.base).mkdir(exist_ok=True,parents=True)
        for p in (self.dest, *(self.base/v for v in KINDS.values())):
            local_child(self.base,p).mkdir(exist_ok=True)
        return self.dest if kind=='result' else self.base/KINDS[kind]

    def _read(self):
        path=self.meta/'현장.json'
        return json.loads(path.read_text('utf8')) if path.exists() else {}

    def _save(self, data):
        tmp=self.meta/('state-'+uuid.uuid4().hex+'.tmp')
        tmp.write_text(json.dumps(data,ensure_ascii=False,indent=1),'utf8')
        os.replace(tmp,self.meta/'현장.json')

    def status(self):
        try:
            items=sorted((x for k,x in self._read().items() if k not in self.waiting
                          and (self.inbox_keys is None or k in self.inbox_keys)
                          and (self.base/KINDS[x['mode']]/x['name']).is_dir()),
                         key=lambda x:x['at'],reverse=True)
        except (OSError,ValueError):
            return dict(enabled=False,items=[],warning='자동작성 기록을 확인하세요.')
        latest = [x for kind in KINDS for x in [r for r in items if r.get('mode')==kind][:6]]
        for item in latest:
            if not item.get('id'):
                continue
            xlsx=self.base/item['output']/item['file']
            if not xlsx.is_file():
                item.update(state='check',message='작성 파일이 없어 다시 준비합니다.',id=None)
            elif item.get('pdf') and not xlsx.with_suffix('.pdf').is_file():
                item.update(state='check',pdf=False,message=item['message'].replace('엑셀 · PDF','엑셀')+' · PDF 변환 확인 필요')
        try:
            board=self.board()
        except (OSError,ValueError):
            board=dict(rows=[],loose=[],counts={},checked=self.checked,warning='자동 폴더를 열 수 없습니다.')
        return dict(enabled=self.base.is_dir(), active=self.working, board=board,
                    waiting=len(self.waiting), warning=self.warning,
                    items=[{k:x[k] for k in ('name','mode','at','message','count','state','id','pdf') if k in x}
                           for x in latest])

    def board(self):
        """자동 폴더에 들어 있는 현장 폴더 전부와 지금 상태. 읽기만 한다."""
        states=self._read() if (self.meta/'현장.json').exists() else {}
        rows=[]
        loose=[]
        labels=dict(ready='작성 완료',check='확인 필요',error='작성 실패',working='작성 중',
                    queued='작성 대기',empty='자료 없음',sync='저장 중')
        for mode,kind in KINDS.items():
            inbox=self.base/kind
            if not inbox.is_dir():
                continue
            for folder,name in site_folders(inbox):
                if name is None:
                    loose.append(kind+' / '+folder.name)
                    continue
                key=mode+'/'+name
                last=states.get(key,{})
                row=dict(mode=mode,kind=kind,name=name,key=key,count=0,at=last.get('at',''),files=[],message='')
                try:
                    local_child(inbox,folder)
                    inputs=file_list(folder)
                except (OSError,ValueError) as exc:
                    row.update(state='sync',message=str(exc) if isinstance(exc,ValueError) else '파일을 저장하거나 동기화하는 중입니다. 끝나면 다시 읽습니다.')
                    inputs=None
                if inputs is not None:
                    row['count']=len(inputs)
                    changed=bool(last.get('inputs')) and last['inputs']!=stamp(inputs)
                    if not inputs:
                        row.update(state='empty',message='폴더에 파일이 없습니다. 공문과 기초자료를 넣어 주세요.')
                    elif self.working==name:
                        row.update(state='working',message='지금 서류를 작성하고 있습니다.')
                    elif not last:
                        row.update(state='queued',message='새로 들어온 폴더입니다. 파일 저장이 끝난 것을 확인한 뒤 작성합니다.')
                    elif changed:
                        row.update(state='queued',message='자료가 바뀌었습니다. 다시 작성합니다. 이전 작성본은 그대로 있습니다.')
                    else:
                        row.update(state=last.get('state') if last.get('state') in ('ready','check','error') else 'check',
                                   message=last.get('message',''))
                        if row['state']=='error' and last.get('retry'):
                            row['retryAt']=datetime.fromtimestamp(last['retry'],KST).strftime('%H:%M')
                    done=last.get('files') if last and not changed else None
                    row['files']=done or [dict(name=rel,role='',used=None,note='') for rel,_ in inputs[:80]]
                    row['read']=bool(done)
                if last.get('id') and last.get('output') and last.get('file'):
                    if (self.base/last['output']/last['file']).is_file():
                        row.update(id=last['id'],pdf=bool(last.get('pdf')) and (self.base/last['output']/last['file']).with_suffix('.pdf').is_file(),
                                   output=last['output'])
                    elif row.get('state') in ('ready','check'):
                        row.update(state='queued',message='작성 파일이 없어 다시 작성합니다.')
                audit=last.get('audit') or {}
                row['site']=audit.get('site') or ''
                row['label']=labels[row['state']]
                rows.append(row)
        counts={}
        for row in rows:
            counts[row['state']]=counts.get(row['state'],0)+1
        return dict(rows=rows,loose=loose[:20],counts=counts,checked=self.checked,
                    folder=str(self.base),result=str(self.dest))

    def download(self, uid, kind):
        if not re.fullmatch('[a-f0-9]{32}',str(uid)) or kind not in ('xlsx','pdf'):
            raise ValueError('작성본 선택을 확인하세요.')
        item=next((r for r in self._read().values() if r.get('id')==uid),None)
        if not item or not item.get('output'):
            raise ValueError('최신 작성본을 선택하세요.')
        local_child(self.base.parent,self.base)
        local_child(self.base,self.dest)
        directory=local_child(self.dest,self.base/item['output'])
        if not directory.is_dir() or directory==self.dest:
            raise ValueError('작성결과 폴더를 확인하세요.')
        xlsx=local_child(directory,directory/item['file'])
        if xlsx.parent!=directory or xlsx.suffix.lower()!='.xlsx' or not xlsx.is_file():
            raise ValueError('작성본 엑셀을 찾지 못했습니다.')
        if kind=='xlsx':
            return xlsx
        pdf=local_child(directory,xlsx.with_suffix('.pdf'))
        if not pdf.is_file():
            raise ValueError('PDF 만들기를 먼저 눌러 주세요.')
        return pdf

    def print_again(self, uid):
        from . import submission_pdf
        if not self.mutex.acquire(False):
            raise ValueError('폴더의 변경을 처리하고 있습니다. 잠시 후 다시 시도하세요.')
        try:
            with exclusive(self.meta/'자동작성.lock') as ok:
                if not ok:
                    raise ValueError('다른 창에서 처리 중입니다.')
                data=self._read()
                xlsx=self.download(uid,'xlsx')
                item=next(r for r in data.values() if r.get('id')==uid)
                dest=local_child(xlsx.parent,xlsx.with_suffix('.pdf'))
                if dest.exists():
                    raise ValueError('같은 이름의 PDF가 있습니다. 작성결과 폴더를 확인하세요.')
                if submission_pdf.digest(xlsx)!=item.get('hash'):
                    raise ValueError('작성 후 별도로 수정된 엑셀입니다. Excel에서 직접 인쇄하세요.')
                with GATE, tempfile.TemporaryDirectory(prefix='eco-reprint-',ignore_cleanup_errors=True) as folder:
                    out=Path(folder)/'retry.pdf'
                    try:
                        submission_pdf.render(xlsx,out)
                    except submission_pdf.PrintProblem as e:
                        raise ValueError(str(e)) from e
                    if submission_pdf.digest(xlsx)!=item.get('hash'):
                        raise ValueError('인쇄 중 엑셀이 바뀌었습니다.')
                    with out.open('rb') as src, dest.open('xb') as dst:
                        shutil.copyfileobj(src,dst)
                item['pdf']=True
                if '엑셀 · PDF' not in item['message']:
                    item['message']=item['message'].replace(' · PDF 변환 확인 필요','').replace('엑셀','엑셀 · PDF',1)
                if item['message']=='엑셀 · PDF':
                    item['state']='ready'
                self._save(data)
                return dict(ok=True)
        finally:
            self.mutex.release()

    def _signature(self, mode, inputs, vendor=None):
        options = settings.load(self.store)['forms']
        if mode=='cert':
            source=cert.find_sample(vendor) if vendor else None
            if source:
                p=Path(source['path'])
                samples=(str(p),templates333.revision(p))
            else:
                samples=tuple((str(p),v) for p,v in templates333.originals(mode)[0])
        else:
            selected=templates333.collect_template()
            samples=(str(selected),templates333.revision(selected))
        return stamp((inputs,mode,samples,sorted(options.items())))

    def retry(self, mode, name):
        """선택한 폴더만 다시 작성한다. 새 결과가 생길 때까지 기존 기록과 파일을 보존한다."""
        if mode not in KINDS or not isinstance(name, str):
            raise ValueError('다시 작성할 현장 폴더를 선택하세요.')
        if not self.mutex.acquire(False):
            raise ValueError('폴더의 변경을 처리하고 있습니다. 잠시 후 다시 시도하세요.')
        try:
            local_child(self.base.parent, self.base)
            local_child(self.store, self.meta)
            inbox = local_child(self.base, self.base/KINDS[mode])
            folder = local_child(inbox, site_path(inbox, name))
            if not folder.is_dir() or not self.meta.is_dir():
                raise ValueError('이전 자동작성 기록과 현장 폴더를 확인하세요.')
            with exclusive(self.meta/'자동작성.lock') as ok:
                if not ok:
                    raise ValueError('다른 창에서 처리 중입니다.')
                key = mode+'/'+name
                states = self._read()
                if key not in states:
                    raise ValueError('이전 자동작성 기록을 찾지 못했습니다.')
                self.working = name
                inputs = file_list(folder)
                if not inputs:
                    raise ValueError('현장 폴더에 자료가 없습니다.')
                old_vendor = states[key].get('vendor')
                sig = self._signature(mode, inputs, old_vendor)
                with tempfile.TemporaryDirectory(prefix='eco-redraft-', ignore_cleanup_errors=True) as tmp:
                    result = self._generate(Path(tmp), folder, mode, inputs)
                    if self._signature(mode, file_list(folder), old_vendor) != sig:
                        raise ValueError('작성 중 원본 또는 설정이 바뀌었습니다. 다시 시도하세요.')
                    vendor = result.get('vendorId')
                    sig = self._signature(mode, inputs, vendor)
                    row = self._publish(Path(tmp), folder, mode, result, sig)
                row.update(mode=mode, name=name, sig=sig, vendor=vendor, inputs=stamp(inputs),
                           at=datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S'))
                states[key] = row
                self._save(states)
                self.waiting.pop(key, None)
                self.working = ''
                return dict(ok=True, id=row['id'], status=self.status())
        finally:
            self.working = ''
            self.mutex.release()

    def tick(self, owner=lambda:True):
        if not self.base.is_dir() or not self.mutex.acquire(False):
            return
        try:
            if not owner():
                return
            local_child(self.base.parent,self.base)
            local_child(self.store,self.meta).mkdir(parents=True,exist_ok=True)
            with exclusive(self.meta/'자동작성.lock') as ok:
                if ok and owner():
                    self._process(owner)
        except Exception as exc:
            self.warning='자동작성 폴더를 확인하세요. '+type(exc).__name__
        finally:
            self.working=''
            self.mutex.release()

    def _process(self, owner):
        states=self._read()
        self.warning=''
        found=set()
        queue=[]
        for mode,kind in KINDS.items():
            inbox=self.base/kind
            if not inbox.is_dir():
                continue
            local_child(self.base,inbox)
            for folder,name in site_folders(inbox):
                if name is None:
                    self.warning='현장별 하위 폴더에 파일을 넣어 주세요.'
                    continue
                key=mode+'/'+name
                previous=states.get(key,{})
                try:
                    local_child(inbox,folder)
                    inputs=file_list(folder)
                    if not inputs:
                        continue
                    found.add(key)
                    sig=self._signature(mode,inputs,previous.get('vendor'))
                except (OSError, ValueError) as exc:
                    self.warning=name+' · '+(str(exc) if isinstance(exc,ValueError) else '파일 저장 또는 동기화 중')
                    self.waiting.pop(key,None)
                    continue
                present=(previous.get('output') and previous.get('file') and
                         (self.base/previous['output']/previous['file']).is_file())
                # 구버전에서 미완료로 남았거나 필수 근거가 빠진 현장만 판독기를 교체한 뒤 한 번 다시 읽는다.
                stats=(previous.get('audit') or {}).get('stats') or {}
                old_gap=previous.get('reader')!='3.4.6' and (
                    previous.get('state') in ('error','check') or
                    mode=='cert' and (any(k in stats and not stats[k] for k in ('permitDate','permitNo','fellingCount','collectAreaM2'))
                                      or not stats.get('approvalNo') or stats.get('weighTotalT') is None
                                      or stats.get('approvedTotalT') is None) or
                    mode=='collect' and (stats.get('collectTotalT') is None or any(k in stats and not stats[k] for k in ('fellingCount','fellingAreaM2'))))
                if not old_gap and sig==previous.get('sig') and (present or
                        (previous.get('state')=='error' and time.time()<previous.get('retry',0))):
                    self.waiting.pop(key,None)
                    continue
                if self.waiting.get(key)==sig:
                    queue.append((mode,folder,key,inputs,sig,name))
                self.waiting[key]=sig
        self.inbox_keys=frozenset(found)
        self.waiting={k:v for k,v in self.waiting.items() if k in found}
        for mode,folder,key,inputs,sig,name in queue:
            if not owner():
                return
            self.working=name
            self.seen=None
            old_vendor=states.get(key,{}).get('vendor')
            row=dict(mode=mode,name=name,sig=sig,count=len(inputs),vendor=old_vendor,reader='3.4.6',inputs=stamp(inputs))
            try:
                with tempfile.TemporaryDirectory(prefix='eco-autodraft-',ignore_cleanup_errors=True) as tmp:
                    if self._signature(mode,file_list(folder),old_vendor)!=sig:
                        continue
                    result=self._generate(Path(tmp),folder,mode,inputs)
                    if not owner() or self._signature(mode,file_list(folder),old_vendor)!=sig:
                        continue
                    row['vendor']=result.get('vendorId')
                    row['sig']=self._signature(mode,inputs,row['vendor'])
                    row.update(self._publish(Path(tmp),folder,mode,result,row['sig']))
            except Exception as exc:
                row.update(state='error',message=(str(exc)[:190] if isinstance(exc,ValueError)
                            else '파일을 확인하세요. '+type(exc).__name__),retry=time.time()+900)
                if self.seen:
                    row['files']=self.seen
                # 업그레이드 후 같은 입력으로 재작성에 실패해도 기존 작성본은 내려받을 수 있게 둔다.
                last=states.get(key,{})
                if last.get('id') and last.get('sig')==sig and last.get('file') and last.get('output'):
                    row.update({k:last[k] for k in ('id','file','output','hash','pdf','audit') if k in last})
                    row.update(state='check',message='다시 작성 실패 · 이전 작성본 유지 · '+row['message'])
            row['at']=datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S')
            states[key]=row
            self._save(states)
            self.waiting.pop(key,None)
        self.checked=datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S')

    def _generate(self,tmp,folder,mode,inputs):
        session=dict(files=[])
        # 업체 묶음 폴더 안의 현장은 '업체/현장' 이름으로 근거 경로를 남긴다.
        label=folder.relative_to(self.base/KINDS[mode]).as_posix()
        for i,(rel,stat) in enumerate(inputs):
            source=local_child(folder,folder/rel)
            copy=tmp/str(i)/source.name
            copy.parent.mkdir()
            if templates333.revision(source)!=stat:
                raise ValueError('저장 중인 파일은 다음 확인 때 다시 읽습니다.')
            shutil.copyfile(source,copy)
            uploads.register(session,uploads.entries(copy,source.name,label+'/'+rel))
        prefs=settings.load(self.store)['forms']
        pref=prefs.get('collectApplicant' if mode=='collect' else 'certApplicant')
        applicant=pref if pref and pref!='auto' and companies.get(pref) else None
        # 폴더명·파일명에 남은 회차는 이번 신청의 차수를 지정하지 않는다.
        args=dict(mode=mode,applicant=applicant,batch='',store_root=str(self.store))
        analysis=pipeline.analyze(session['files'],**args)
        try:
            self.seen=roles(analysis)
        except Exception:
            self.seen=None
        options=self.options(dict(mode=mode,receiptDate=datetime.now(KST).date().isoformat(),
                                  useOriginal=False))
        # 임시 보관함으로만 생성하여 계약·수금·증명 발급 실적과 섞이지 않게 한다.
        with GATE:
            result=pipeline.generate(analysis,store=Store(tmp/'store'),out_dir=tmp/'new',options=options,lookup_root=self.store)
        result['inputCount']=len(session['files'])
        result['readErrors']=sum(bool(getattr(doc,'error','')) or
                                 (doc.group == 'other' and not doc.subtype)
                                 for doc in analysis['docs'])
        result['copies']=result['inputCount']-len(analysis['docs'])
        result['files']=self.seen or []
        return result

    def _publish(self,tmp,folder,mode,result,sig):
        src=Path(result['xlsxPath'])
        docs=[src]
        if result.get('pdfPath'):
            docs.append(Path(result['pdfPath']))
        root=local_child(self.base,self.dest)
        parent=local_child(root,root/KINDS[mode]/folder.relative_to(self.base/KINDS[mode]))
        parent.mkdir(parents=True,exist_ok=True)
        name=datetime.now(KST).strftime('%Y%m%d-%H%M%S')+'-'+sig[:8]
        target=parent/name
        if target.exists():
            target=parent/(name+'-'+uuid.uuid4().hex[:6])
        stage=parent/('.ready-'+uuid.uuid4().hex)
        stage.mkdir()
        try:
            for doc in docs:
                if not doc.resolve().is_relative_to(tmp.resolve()) or doc.suffix.lower() not in {'.xlsx','.xls','.pdf'}:
                    raise ValueError('작성 파일 형식 확인 필요')
                shutil.copyfile(doc,stage/doc.name)
            stage.rename(target)
        finally:
            if stage.is_dir():
                shutil.rmtree(stage)
        notes=[]
        if result.get('readErrors'):
            notes.append('판독 확인 '+str(result['readErrors'])+'건')
        stats=result.get('stats') or {}
        if result.get('mode')=='cert' or 'weighTotalT' in stats:
            if not stats.get('approvalNo'):notes.append('수집 승인번호 확인 필요')
            if stats.get('weighTotalT') is None:notes.append('계근량 확인 필요')
            if stats.get('approvedTotalT') is None:notes.append('공문 허가량 확인 필요')
        if stats.get('permitSplitDeltaT'):
            notes.append(f"허가증·수종 합계 차이 {abs(stats['permitSplitDeltaT']):,.2f} t")
        if stats.get('approvedTotalT') is not None and stats.get('weighTotalT') is not None and stats['approvedTotalT'] < stats['weighTotalT']:
            notes.append(f"계근량이 허가량보다 {stats['weighTotalT']-stats['approvedTotalT']:,.2f} t 많음")
        if result.get('blocking'):
            notes.append('입력값 확인 필요')
        conflicts=sum(1 for level,_ in getattr(result.get('ledger'),'notes',[]) if level=='충돌')
        if conflicts:
            notes.append('첨부 근거가 서로 다른 항목 '+str(conflicts)+'건')
        weight=(result.get('verify') or {}).get('weighSummary') or {}
        if weight.get('seen') is not None:
            info_weight=f"계측 {weight['seen']}건 중 반영 {weight.get('included',0)}건 · 중복 {weight.get('duplicate',0)}건 · 보류 {weight.get('held',0)}건"
            if weight.get('priorCount'):notes.append(f"기존 발급신청서 {weight['priorCount']}건 포함 · 이전 신청 중복 확인")
            elif weight.get('review'):notes.append('계측 확인 필요')
        needs=[x.get('label') for x in result.get('needs',[]) if x.get('label')]
        if needs:
            notes.append('확인 '+str(len(needs))+'건 · '+', '.join(needs[:3]))
        if not result.get('pdfPath'):
            notes.append('PDF 변환 확인 필요')
        info=[]
        if weight.get('seen') is not None:info.append(info_weight)
        if result.get('copies'):
            info.append('동일 사본 '+str(result['copies'])+'건 중복 집계 방지')
        return dict(state='check' if notes else 'ready',count=result.get('inputCount',0),reader='3.4.6',
                    id=uuid.uuid4().hex, file=src.name,hash=hashlib.sha256(src.read_bytes()).hexdigest(),
                    pdf=bool(result.get('pdfPath')),files=result.get('files') or [],
                    audit=dict(site=result.get('site'), vendor=result.get('vendor'), batch=result.get('batch'),
                               needs=needs, excluded=len(result.get('excluded') or []),
                               attached=len(result.get('attachments') or []),
                               stats={k:stats.get(k) for k in ('approvedTotalT','weighTotalT','weighCount','collectTotalT',
                                                              'permitSplitDeltaT','plannedSplitTotalT','approvalNo','permitNo','permitDate','fellingCount','fellingAreaM2','collectAreaM2')}),
                    message=' · '.join(['엑셀 · PDF' if len(docs)==2 else '엑셀', *notes, *info]),
                    output=target.relative_to(self.base).as_posix())

