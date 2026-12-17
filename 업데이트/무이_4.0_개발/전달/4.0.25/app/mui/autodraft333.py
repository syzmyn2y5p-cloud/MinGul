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

from . import cert, templates333, uploads, pipeline, settings, companies, classify, progress404, letters405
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


READER = '4.0.21'
DEFAULT_FORM = '기본'
_SEALS = dict(at=0.0, rev='')


def seal_revision():
    """4.0.4: 업체 도장 폴더(16.원재료 업체 도장)의 파일 이름·크기·수정 시각. 도장 파일을 넣으면 해당 현장을 자동으로 다시 작성한다."""
    now = time.monotonic()
    if now - _SEALS['at'] < 10:
        return _SEALS['rev']
    try:
        from . import seals341
        items = []
        for p in seals341._paths():
            try:
                st = p.stat()
            except OSError:
                continue
            items.append((p.name, st.st_size, int(st.st_mtime)))
        rev = stamp(sorted(items))
    except Exception:
        rev = ''
    _SEALS.update(at=now, rev=rev)
    return rev


def form_of(mode, name):
    """4.0: 양식(업체) 폴더 이름 → (업체 키, 화면에 보일 양식 이름). 수집신고는 신청 업체, 증명신청은 거래처 양식이다.

    이름이 ‘기본’이거나 등록 업체와 맞지 않으면 기본값(수집 전주원목, 증명 포레스트 신청·거래처 자동 판별)이다.
    """
    text = str(name or '')
    hits = [] if text == DEFAULT_FORM else companies.find(text)
    if mode == 'collect':
        hits = [k for k in hits if companies.value(k, 'collect', 'applicant')]
        if len(hits) == 1:
            return hits[0], companies.label(hits[0]) + ' 양식'
        return None, '기본 · 전주원목 양식'
    hits = [k for k in hits if k != companies.FOREST]
    if len(hits) == 1 and cert.find_sample(hits[0]):
        return hits[0], '포레스트 신청 · ' + companies.label(hits[0]) + ' 양식'
    return None, '포레스트 신청 · 거래처 자동 판별'


def is_form_folder(folder):
    """양식(업체) 폴더: 이름에 번지 숫자가 없고 ‘기본’이거나 등록 업체 이름인 폴더. 비어 있어도 현장으로 보지 않는다."""
    if re.search(r'\d', folder.name):
        return False
    return folder.name == DEFAULT_FORM or bool(companies.find(folder.name))


TEMPLATE_EXT = ('.xlsx', '.xlsm')


def form_template(folder):
    """4.0.5: 업체 양식 폴더에 바로 넣은 XLSX는 그 업체 현장의 수집 양식이다(가장 최근 것).

    folder는 현장 폴더 또는 양식 폴더. 양식 폴더가 아니면 None (12번 폴더·화면에서 고른 양식을 쓴다)."""
    if folder is None:
        return None
    try:
        form = folder if is_form_folder(folder) else folder.parent
        if not is_form_folder(form):
            return None
        files = [f for f in form.iterdir() if f.is_file() and f.suffix.lower() in TEMPLATE_EXT
                 and not f.name.startswith(('~$', '.')) and not uploads.housekeeping(f.name)]
    except OSError:
        return None
    return max(files, key=lambda f: (f.stat().st_mtime_ns, f.name)) if files else None


def bundle_folder(folder):
    """업체 묶음 폴더인지 본다. 이름에 번지 숫자가 없고, 바로 아래에 파일 없이 번지가 적힌 현장 폴더만 있을 때다."""
    if re.search(r'\d', folder.name):
        return []
    children = [c for c in sorted(folder.iterdir())
                if not uploads.housekeeping(c.name) and c.name != '__MACOSX']
    if is_form_folder(folder):
        # 4.0: 양식 폴더 안의 폴더는 이름과 상관없이 모두 현장이다. 폴더 밖에 놓인 파일은 현황표에서 따로 알린다.
        return [c for c in children if c.is_dir()] or [None]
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
                if child is not None:
                    yield child, folder.name+'/'+child.name
            if is_form_folder(folder):
                for stray in sorted(folder.iterdir()):
                    # 4.0.5: 양식 폴더에 바로 넣은 XLSX는 업체 양식이므로 현장 밖 파일로 알리지 않는다.
                    if stray.is_file() and not uploads.housekeeping(stray.name) and stray.suffix.lower() not in TEMPLATE_EXT:
                        yield stray, None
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
    for doc in analysis.get('inputs', analysis['docs']):      # 4.0.25: 81개 이상도 전부 기록(화면에서 나눠 보여 줌)
        copy = getattr(doc, 'duplicate_of', '')
        failed = bool(getattr(doc, 'error', ''))
        unknown = doc.group == 'other' and not doc.subtype
        used = bool(doc.in_scope) and not copy and not failed
        scope = str(getattr(doc, 'scope', '') or '')
        fill = scope.startswith('빈칸 채움')
        compare = scope.startswith('비교용')
        used = used or (fill and not failed)
        partial = str(getattr(doc, 'partial405', '') or '')
        note = ('읽지 못함' if failed else '같은 파일 사본' if copy else
                ('사용 · ' + partial) if partial and used else
                '빈칸 채움에 사용(수량 계산은 공문·기초자료 기준)' if fill else
                '함께 넣은 작성자료 · 작성 뒤 비교에 사용' if compare else
                '이번 현장 자료가 아니라서 제외' if not doc.in_scope else
                '종류를 알 수 없어 기타자료로 첨부' if unknown else '')
        out.append(dict(name=str(getattr(doc, 'name', ''))[:120], path=str(getattr(doc, 'relative', '') or '')[:240],
                        role=classify.GROUPS.get(doc.group, '기타자료'), used=used, note=note))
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
        self.batch = dict(running=False, total=0, done=0, started='', ended='', note='')   # 4.0 자동실행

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
        board['batch']=dict(self.batch)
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
                row['form']=form_of(mode,name.split('/')[0] if '/' in name else '')[1]
                row['title']=name.split('/')[-1]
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
                    row['files']=done or [dict(name=rel,role='',used=None,note='') for rel,_ in inputs]
                    row['read']=bool(done)
                if last.get('id') and last.get('output') and last.get('file'):
                    if (self.base/last['output']/last['file']).is_file():
                        row.update(id=last['id'],pdf=bool(last.get('pdf')) and (self.base/last['output']/last['file']).with_suffix('.pdf').is_file(),
                                   output=last['output'])
                    elif row.get('state') in ('ready','check'):
                        row.update(state='queued',message='작성 파일이 없어 다시 작성합니다.')
                audit=last.get('audit') or {}
                row['site']=audit.get('site') or ''
                shown=not (inputs is not None and (not last or changed)) if inputs is not None else False
                row['stats']={k:v for k,v in (audit.get('stats') or {}).items() if v is not None} if shown else {}
                row['needs']=list(audit.get('needs') or [])[:12] if shown else []
                row['vendor']=audit.get('vendor') or ''
                row['label']=labels[row['state']]
                # 4.0.4: 현장별 실제 진행 단계(남은 일·자동 판단). 자료가 바뀌어 다시 작성할 때는 보이지 않는다.
                prog=audit.get('progress') if shown and row['state'] in ('ready','check') else None
                if prog:
                    prog=json.loads(json.dumps(prog))
                    if row.get('id') and not row.get('pdf'):
                        if not any(t.get('kind')=='pdf' for t in prog.get('todo') or []):
                            prog['todo'].append(dict(kind='pdf',item='PDF',why='PDF 파일이 없습니다.',
                                                     fix='다음 확인 때 자동으로 한 번 더 만듭니다. 그래도 안 되면 [PDF 다시 만들기]를 누릅니다.'))
                    progress404.restage(prog)
                    row['progress']=prog
                    row['stage']=prog['stage']
                    row['label']=prog['stageLabel']
                    row['note']=prog.get('stageNote') or ''
                elif row['state'] in ('ready','check') and last.get('reader')!=READER:
                    row['stage']='old'
                    row['label']='새 버전으로 다시 작성 대기'
                else:
                    row['stage']=row['state']
                rows.append(row)
        counts={}
        stages={}
        for row in rows:
            counts[row['state']]=counts.get(row['state'],0)+1
            stages[row['stage']]=stages.get(row['stage'],0)+1
        modes={m:sum(1 for r in rows if r['mode']==m) for m in KINDS}
        return dict(rows=rows,loose=loose[:20],counts=counts,stages=stages,modes=modes,checked=self.checked,
                    folder=str(self.base),result=str(self.dest),forms=self.form_folders(rows))

    def _form_plan(self):
        return {'collect':[DEFAULT_FORM]+[k for k in companies.COMPANIES if companies.value(k,'collect','applicant') and k!=companies.FOREST],
                'cert':[DEFAULT_FORM]+[k for k in companies.COMPANIES if k!=companies.FOREST and cert.find_sample(k)]}

    def form_folders(self, rows=()):
        """4.0.5: 업체별 자동화 양식 폴더 목록(있는 것·만들 수 있는 것), 쓰는 양식 파일, 안에 든 현장 수와 단계."""
        out=[]
        plan=self._form_plan()
        for mode,kind in KINDS.items():
            inbox=self.base/kind
            names=list(plan[mode])
            try:
                if inbox.is_dir():
                    for c in sorted(inbox.iterdir()):
                        if c.is_dir() and is_form_folder(c) and c.name not in names:
                            names.append(c.name)
            except OSError:
                pass
            for name in names:
                folder=inbox/name
                exists=folder.is_dir()
                key,label=form_of(mode,'' if name==DEFAULT_FORM else name)
                if mode=='collect':
                    tpl=form_template(folder) if exists else None
                    try:
                        base=templates333.collect_template().name
                    except (OSError,ValueError):
                        base='12번 폴더 양식 없음'
                    template=(tpl.name+' (이 폴더에 넣은 업체 양식)') if tpl else (base+' (12번 폴더·설정에서 고른 공통 양식)')
                else:
                    src=cert.find_sample(key) if key else None
                    template=(Path(src['path']).name+' (14번 폴더 거래처 샘플)') if src else '거래처 자동 판별 · 14번 폴더 샘플'
                mine=[r for r in rows if r.get('mode')==mode and str(r.get('name','')).split('/')[0]==name]
                stages={}
                for r in mine:
                    st=r.get('stage') or r.get('state')
                    stages[st]=stages.get(st,0)+1
                out.append(dict(mode=mode,kind=kind,name=name,label=label,vendor=companies.label(key) if key else '',
                                exists=exists,template=template,sites=len(mine),stages=stages))
        return out

    def open_form(self, mode, name):
        """4.0.5: 업체 양식 폴더를 (없으면 만들고) 연다. 등록된 업체·기본·이미 있는 양식 폴더만."""
        if mode not in KINDS:
            raise ValueError('양식 폴더 종류를 확인하세요.')
        name=str(name or '')
        inbox=self.open_folder(mode)
        allowed=set(self._form_plan()[mode])
        target=inbox/name
        if name not in allowed and not (target.is_dir() and is_form_folder(target)):
            raise ValueError('등록된 업체 이름의 양식 폴더만 만들 수 있습니다.')
        local_child(inbox,target).mkdir(exist_ok=True)
        return target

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
                self._pdf_made(item)
                self._save(data)
                return dict(ok=True)
        finally:
            self.mutex.release()

    def _pdf_made(self, item):
        item['pdf']=True
        item.pop('pdfRetry',None)
        prog=(item.get('audit') or {}).get('progress')
        if prog:
            progress404.pdf_done(prog)
            item['state']='ready' if prog['stage']=='done' else 'check'
            item['message']=progress404.summary(prog,True)
            return
        if '엑셀 · PDF' not in item['message']:
            item['message']=item['message'].replace(' · PDF 변환 확인 필요','').replace('엑셀','엑셀 · PDF',1)
        if item['message']=='엑셀 · PDF':
            item['state']='ready'

    def _auto_pdf(self, states, owner):
        """4.0.4: 엑셀만 만들어지고 PDF가 빠진 현장은 묻지 않고 한 번 더 자동으로 PDF를 만든다(현장마다 1시간에 한 번, 한 번에 2곳)."""
        from . import submission_pdf
        tried=0
        changed=False
        for key,item in list(states.items()):
            if tried>=2 or not owner():
                break
            if (not item.get('id') or item.get('pdf') or item.get('state') not in ('ready','check')
                    or item.get('reader')!=READER or time.time()<item.get('pdfRetry',0)):
                continue
            tried+=1
            item['pdfRetry']=time.time()+3600
            changed=True
            try:
                xlsx=self.download(item['id'],'xlsx')
                dest=local_child(xlsx.parent,xlsx.with_suffix('.pdf'))
                if not dest.exists():
                    if submission_pdf.digest(xlsx)!=item.get('hash'):
                        continue
                    with GATE, tempfile.TemporaryDirectory(prefix='eco-reprint-',ignore_cleanup_errors=True) as folder:
                        out=Path(folder)/'retry.pdf'
                        submission_pdf.render(xlsx,out)
                        if submission_pdf.digest(xlsx)!=item.get('hash'):
                            continue
                        with out.open('rb') as src, dest.open('xb') as dst:
                            shutil.copyfileobj(src,dst)
                self._pdf_made(item)
            except Exception:
                continue
        if changed:
            self._save(states)

    def _signature(self, mode, inputs, vendor=None, folder=None):
        options = settings.load(self.store)['forms']
        if mode=='cert':
            source=cert.find_sample(vendor) if vendor else None
            if source:
                p=Path(source['path'])
                samples=(str(p),templates333.revision(p))
            else:
                samples=tuple((str(p),v) for p,v in templates333.originals(mode)[0])
        else:
            selected=form_template(folder) or templates333.collect_template()
            samples=(str(selected),templates333.revision(selected))
        return stamp((inputs,mode,samples,sorted(options.items()),seal_revision()))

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
                sig = self._signature(mode, inputs, old_vendor, folder)
                with tempfile.TemporaryDirectory(prefix='eco-redraft-', ignore_cleanup_errors=True) as tmp:
                    result = self._generate(Path(tmp), folder, mode, inputs)
                    if self._signature(mode, file_list(folder), old_vendor, folder) != sig:
                        raise ValueError('작성 중 원본 또는 설정이 바뀌었습니다. 다시 시도하세요.')
                    vendor = result.get('vendorId')
                    sig = self._signature(mode, inputs, vendor, folder)
                    row = self._publish(Path(tmp), folder, mode, result, sig)
                row.update(mode=mode, name=name, sig=sig, vendor=vendor, inputs=stamp(inputs), reader=READER,
                           at=datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S'))
                states[key] = row
                self._save(states)
                self.waiting.pop(key, None)
                self.working = ''
                return dict(ok=True, id=row['id'], status=self.status())
        finally:
            self.working = ''
            self.mutex.release()

    def run_all(self, mode=None, force=False):
        """4.0 자동실행: 자동 폴더의 현장을 지금 한꺼번에 작성한다. force면 이미 작성한 현장도 다시 쓴다. 화면은 바로 돌아오고 뒤에서 처리한다."""
        if mode not in (None, '', *KINDS):
            raise ValueError('자동실행할 서류 종류를 확인하세요.')
        if self.batch.get('running'):
            raise ValueError('이미 자동실행 중입니다. 현황표에서 진행 상태를 확인하세요.')
        self.open_folder('result')
        modes=[mode] if mode else list(KINDS)
        self.batch=dict(running=True,total=0,done=0,started=datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S'),ended='',note='준비 중')

        def work():
            try:
                if not self.mutex.acquire(timeout=120):
                    self.batch.update(note='다른 작성이 끝나지 않아 시작하지 못했습니다. 잠시 뒤 다시 눌러 주세요.')
                    return
                try:
                    local_child(self.base.parent,self.base)
                    local_child(self.store,self.meta).mkdir(parents=True,exist_ok=True)
                    with exclusive(self.meta/'자동작성.lock') as ok:
                        if not ok:
                            self.batch.update(note='다른 창에서 처리 중입니다.')
                            return
                        self.only_modes=set(modes)
                        self.force_all=bool(force)
                        self.waiting={}
                        self._process(lambda:True)          # 1회차: 대상 확인
                        self.batch.update(total=len(self.waiting),note='작성 중')
                        self._process(lambda:True)          # 2회차: 작성
                        self.batch.update(note='끝났습니다.')
                except Exception as exc:
                    self.batch.update(note='자동실행 중 오류 · '+type(exc).__name__)
                finally:
                    self.only_modes=None
                    self.force_all=False
                    self.working=''
                    self.mutex.release()
            finally:
                self.batch.update(running=False,ended=datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S'))
        threading.Thread(target=work,daemon=True,name='eco-run-all').start()
        return dict(ok=True,status=self.status())

    def skeleton(self):
        """4.0: 자동 폴더의 기본 구성을 만든다. 수집신고·증명신청 아래에 ‘기본’과 업체별 양식 폴더. 이미 있는 것은 그대로 둔다."""
        self.open_folder('result')
        made=[]
        plan={'collect':[DEFAULT_FORM]+[k for k in companies.COMPANIES if companies.value(k,'collect','applicant') and k!=companies.FOREST],
              'cert':[DEFAULT_FORM]+[k for k in companies.COMPANIES if k!=companies.FOREST and cert.find_sample(k)]}
        for mode,names in plan.items():
            inbox=local_child(self.base,self.base/KINDS[mode])
            for name in names:
                target=inbox/name
                if not target.exists():
                    local_child(inbox,target).mkdir()
                    made.append(KINDS[mode]+'/'+name)
        guide=self.base/'넣는 방법.txt'
        if not guide.exists():
            guide.write_text('\r\n'.join([
                '에코에너지원 자동 폴더 넣는 방법',
                '',
                '1. 수집신고 또는 증명신청 폴더 안의 양식 폴더를 고릅니다.',
                '   - 기본 : 수집신고는 전주원목 양식, 증명신청은 포레스트 신청(거래처는 자료에서 자동 판별)',
                '   - 업체 이름 폴더 : 그 업체 양식으로 작성합니다.',
                '2. 양식 폴더 안에 현장 이름으로 폴더를 만들고, 그 현장의 파일을 모두 넣습니다.',
                '   - 수집신고 : 지자체 공문(신고수리증·허가증 포함), 기초자료(소반·재적·본수)',
                '   - 증명신청 : 수집허가 공문·수집신청 서류, 계근 자료, 사진(위성 = 반출 전, 드론 = 반출 후), 세금계산서',
                '3. 통합 OS의 자동화 센터에서 [자동실행]을 누르면 넣어 둔 현장을 한꺼번에 작성합니다.',
                '4. 결과는 작성결과 폴더와 자동화 센터의 현황표에서 확인합니다.',
                '',
                '파일 이름은 자유입니다. 내용으로 종류를 읽습니다.']),'utf-8-sig')
            made.append(guide.name)
        return dict(ok=True,made=made,status=self.status())

    def sheet(self):
        """4.0: 현황표 엑셀. 자동 폴더의 현장 전부와 상태·주요 수치·확인할 항목."""
        import io
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
        board=self.board()
        wb=Workbook()
        ws=wb.active
        ws.title='자동작성 현황표'
        # 4.0.4: 상태 한 단어 대신 진행 단계·단계별 결과·남은 일(무엇을 어디에 넣으면 되는지)·자동 판단을 적는다.
        head=['구분','양식','현장 폴더','읽은 현장','진행 단계','자료 읽기','칸 채움','수량표','도장','PDF','남은 일','해결 방법','자동 판단',
              '파일 수','쓴 파일','제외 파일','벌채 본수','수집 예정량(t)','공문 허가량(t)','계근량(t)','허가(승인)번호','작성 시각']
        ws.append(['에코에너지원 자동작성 현황표 · '+datetime.now(KST).strftime('%Y-%m-%d %H:%M')
                   +f" · 수집신고 {board.get('modes',{}).get('collect',0)}곳 · 증명신청 {board.get('modes',{}).get('cert',0)}곳"])
        ws.append(head)
        thin=Side(style='thin',color='9AA5B1')
        for row in board['rows']:
            st=row.get('stats') or {}
            files=row.get('files') or []
            prog=row.get('progress') or {}
            steps={x['name']:('○ ' if x.get('ok') else '✕ ')+x.get('text','') for x in prog.get('steps') or []}
            todo=prog.get('todo') or []
            ws.append([row['kind'],row.get('form',''),row.get('title') or row['name'],row.get('site',''),
                       row['label']+(' · '+row['note'] if row.get('note') else ''),
                       steps.get('자료 읽기',''),steps.get('칸 채움',''),steps.get('수량표','' if row['mode']=='collect' else '해당 없음'),
                       steps.get('도장',''),steps.get('PDF',''),
                       '\n'.join(f"{t['item']}: {t['why']}" for t in todo)[:1500] or (row.get('message','') if not prog else '없음'),
                       '\n'.join(dict.fromkeys(t['fix'] for t in todo if t.get('fix')))[:1200],
                       '\n'.join(prog.get('auto') or [])[:1500],
                       row['count'],
                       sum(1 for f in files if f.get('used') is True) if row.get('read') else None,
                       ', '.join(f['name'] for f in files if f.get('used') is False)[:300] if row.get('read') else '',
                       st.get('fellingCount'),st.get('collectTotalT'),st.get('approvedTotalT'),st.get('weighTotalT'),
                       st.get('approvalNo') or st.get('permitNo') or '',row.get('at','')])
        widths=[10,20,40,30,18,14,14,14,16,14,60,52,52,8,8,24,11,13,13,11,20,18]
        for i,w in enumerate(widths,1):
            ws.column_dimensions[ws.cell(row=2,column=i).column_letter].width=w
        ws['A1'].font=Font(bold=True,size=13)
        for c in ws[2]:
            c.font=Font(bold=True,color='FFFFFF')
            c.fill=PatternFill('solid',fgColor='334862')
            c.alignment=Alignment(horizontal='center',vertical='center',wrap_text=True)
            c.border=Border(left=thin,right=thin,top=thin,bottom=thin)
        for r in ws.iter_rows(min_row=3,max_row=ws.max_row):
            for c in r:
                number=isinstance(c.value,(int,float))
                c.alignment=Alignment(horizontal='right' if number else 'center' if c.column in (1,5,6,7,8,9,10,22) else 'left',vertical='center',
                                      shrink_to_fit=number,wrap_text=c.column in (11,12,13,16))
                c.border=Border(left=thin,right=thin,top=thin,bottom=thin)
                if number and c.column in (18,19,20):
                    c.number_format='#,##0.00'
                elif number:
                    c.number_format='#,##0'
            done=str(r[4].value or '').startswith('제출 준비 완료')
            r[4].fill=PatternFill('solid',fgColor='E3F1E6' if done else 'FCEFD9')
        ws.freeze_panes='A3'
        ws.auto_filter.ref=f'A2:V{max(2,ws.max_row)}'
        out=io.BytesIO()
        wb.save(out)
        return out.getvalue(),'자동작성 현황표 '+datetime.now(KST).strftime('%Y%m%d-%H%M')+'.xlsx'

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
        only=getattr(self,'only_modes',None)
        force=getattr(self,'force_all',False)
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
                if only is not None and mode not in only:
                    if previous:
                        found.add(key)
                    continue
                try:
                    local_child(inbox,folder)
                    inputs=file_list(folder)
                    if not inputs:
                        continue
                    found.add(key)
                    sig=self._signature(mode,inputs,previous.get('vendor'),folder)
                except (OSError, ValueError) as exc:
                    self.warning=name+' · '+(str(exc) if isinstance(exc,ValueError) else '파일 저장 또는 동기화 중')
                    self.waiting.pop(key,None)
                    continue
                present=(previous.get('output') and previous.get('file') and
                         (self.base/previous['output']/previous['file']).is_file())
                # 구버전에서 미완료로 남았거나 필수 근거가 빠진 현장만 판독기를 교체한 뒤 한 번 다시 읽는다.
                stats=(previous.get('audit') or {}).get('stats') or {}
                old_gap=previous.get('reader')!=READER and (
                    previous.get('state') in ('error','check') or
                    mode=='cert' and (any(k in stats and not stats[k] for k in ('permitDate','permitNo','fellingCount','collectAreaM2'))
                                      or not stats.get('approvalNo') or stats.get('weighTotalT') is None
                                      or stats.get('approvedTotalT') is None) or
                    mode=='collect' and (stats.get('collectTotalT') is None or any(k in stats and not stats[k] for k in ('fellingCount','fellingAreaM2'))))
                # 4.0.5: 시행번호가 빈 수집 현장은 공문 색인(다른 현장에서 같은 공문을 읽은 번호)이 늘면 한 번 다시 작성한다.
                if (mode=='collect' and previous.get('state')=='check' and 'permitNo' in stats and not stats.get('permitNo')
                        and previous.get('letters405','')!=letters405.stamp(self.store)):
                    old_gap=True
                if force and key in getattr(self,'_forced',set()):
                    old_gap=False
                elif force:
                    old_gap=True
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
            row=dict(mode=mode,name=name,sig=sig,count=len(inputs),vendor=old_vendor,reader=READER,inputs=stamp(inputs),
                     letters405=letters405.stamp(self.store))
            try:
                with tempfile.TemporaryDirectory(prefix='eco-autodraft-',ignore_cleanup_errors=True) as tmp:
                    if self._signature(mode,file_list(folder),old_vendor,folder)!=sig:
                        continue
                    result=self._generate(Path(tmp),folder,mode,inputs)
                    if not owner() or self._signature(mode,file_list(folder),old_vendor,folder)!=sig:
                        continue
                    row['vendor']=result.get('vendorId')
                    row['sig']=self._signature(mode,inputs,row['vendor'],folder)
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
            if force:
                self._forced=getattr(self,'_forced',set())|{key}
            if self.batch.get('running'):
                self.batch['done']=self.batch.get('done',0)+1
        if force and not queue:
            self._forced=set()
        self._auto_pdf(states,owner)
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
        # 4.0: 양식(업체) 폴더에 넣은 현장은 그 업체 양식으로 작성한다.
        form=form_of(mode,label.split('/')[0] if '/' in label else '')[0]
        if form and mode=='collect':
            args['applicant']=form
        elif form:
            args['vendor']=form
        analysis=pipeline.analyze(session['files'],**args)
        try:
            self.seen=roles(analysis)
        except Exception:
            self.seen=None
        options=self.options(dict(mode=mode,receiptDate=datetime.now(KST).date().isoformat(),
                                  useOriginal=False))
        tpl=form_template(folder) if mode=='collect' else None
        if tpl:
            options['template405']=str(tpl)
        # 임시 보관함으로만 생성하여 계약·수금·증명 발급 실적과 섞이지 않게 한다.
        with GATE:
            result=pipeline.generate(analysis,store=Store(tmp/'store'),out_dir=tmp/'new',options=options,lookup_root=self.store)
        result['inputCount']=len(session['files'])
        result['readErrors']=sum(bool(getattr(doc,'error','')) or
                                 (doc.group == 'other' and not doc.subtype)
                                 for doc in analysis['docs'])
        result['copies']=sum(bool(getattr(d,'duplicate_of','')) for d in analysis.get('inputs',analysis['docs']))   # 4.0.25: 비교용은 사본이 아님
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
        # 4.0.4 (밍굴 12-16 07:39): '확인 필요'·'입력값 확인 필요'처럼 뭉뚱그리지 않고, 남은 일을 항목·이유·해결 방법으로 남긴다.
        more=[]
        stats=result.get('stats') or {}
        if result.get('mode')=='cert' or 'weighTotalT' in stats:
            if not stats.get('approvalNo'):
                more.append(dict(kind='blank',item='수집 승인번호',why='수집허가 공문에서 승인(시행)번호를 읽지 못했습니다.',
                                 fix='가장 최근 수집허가 공문을 현장 폴더에 넣으면 자동으로 채웁니다.'))
            if stats.get('weighTotalT') is None:
                more.append(dict(kind='blank',item='계근량',why='계근(계량) 자료에서 이 현장의 전표를 찾지 못했습니다.',
                                 fix='계근 엑셀·CSV를 현장 폴더에 넣으면 자동으로 다시 작성합니다.'))
            if stats.get('approvedTotalT') is None:
                more.append(dict(kind='blank',item='공문 허가량',why='수집허가 공문(허가증)에서 허가량을 읽지 못했습니다.',
                                 fix='수집허가 공문과 붙임 허가증을 현장 폴더에 넣으면 자동으로 채웁니다.'))
        if stats.get('permitSplitDeltaT'):
            more.append(dict(kind='check',item='허가증·수종 합계',why=f"허가증 합계와 수종별 합계가 {abs(stats['permitSplitDeltaT']):,.2f} t 다릅니다.",fix=''))
        if stats.get('approvedTotalT') is not None and stats.get('weighTotalT') is not None and stats['approvedTotalT'] < stats['weighTotalT']:
            more.append(dict(kind='check',item='계근량 초과',why=f"계근량이 허가량보다 {stats['weighTotalT']-stats['approvedTotalT']:,.2f} t 많습니다.",fix=''))
        weight=(result.get('verify') or {}).get('weighSummary') or {}
        if weight.get('seen') is not None:
            info_weight=f"계측 {weight['seen']}건 중 반영 {weight.get('included',0)}건 · 중복 {weight.get('duplicate',0)}건 · 보류 {weight.get('held',0)}건"
            if weight.get('priorCount'):
                more.append(dict(kind='check',item='이전 신청 중복',why=f"기존 발급신청서 {weight['priorCount']}건의 전표가 함께 있습니다.",fix='이전에 신청한 전표를 빼고 현장 폴더에 넣으면 자동으로 다시 작성합니다.'))
            elif weight.get('review'):
                more.append(dict(kind='check',item='계측 보류 전표',why=f"계측 전표 가운데 보류 {weight.get('held',0)}건이 있습니다.",fix=''))
        needs=[x.get('label') for x in result.get('needs',[]) if x.get('label')]
        prog=progress404.evaluate(mode,result,dict(readErrors=result.get('readErrors'),more=more))
        info=[]
        if weight.get('seen') is not None:info.append(info_weight)
        if result.get('copies'):
            info.append('동일 사본 '+str(result['copies'])+'건 중복 집계 방지')
        return dict(state='ready' if prog.get('ready405') or prog['stage']=='done' else 'check',count=result.get('inputCount',0),reader=READER,
                    id=uuid.uuid4().hex, file=src.name,hash=hashlib.sha256(src.read_bytes()).hexdigest(),
                    pdf=bool(result.get('pdfPath')),files=result.get('files') or [],
                    audit=dict(site=result.get('site'), vendor=result.get('vendor'), batch=result.get('batch'),
                               needs=needs, excluded=len(result.get('excluded') or []),
                               attached=len(result.get('attachments') or []), progress=prog,
                               stats={k:stats.get(k) for k in ('approvedTotalT','weighTotalT','weighCount','collectTotalT',
                                                              'permitSplitDeltaT','plannedSplitTotalT','approvalNo','permitNo','permitDate','fellingCount','fellingAreaM2','collectAreaM2')}),
                    message=' · '.join([progress404.summary(prog,len(docs)==2), *info]),
                    output=target.relative_to(self.base).as_posix())

