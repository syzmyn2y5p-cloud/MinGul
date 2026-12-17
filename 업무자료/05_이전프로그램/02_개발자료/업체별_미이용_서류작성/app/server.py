"""Run locally on Windows. Closing the launcher stops the session."""
from pathlib import Path
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlsplit,parse_qs,quote
from tempfile import TemporaryDirectory
from threading import Thread,BoundedSemaphore
from uuid import uuid4
from secrets import token_urlsafe
from zipfile import BadZipFile
import argparse,json,os,shutil,sys,webbrowser,signal
from project import Job,TEMPLATES,FIELDS,KINDS,HERE
from outputs import export
import autorun
import case_store, catalog_api
from hashlib import sha256
import mimetypes
import attachment_pack, workbook_media, field_examples, vendors

def job_options(job, args, root):
    if getattr(job,'example_id',''):
        for key in ('mode','vendor'):
            requested=args.get(key,'auto')
            initial=job.case_options[key]
            if requested not in ('auto','',initial):
                raise ValueError('예시의 업무와 현장업체는 선택한 자료에 맞춰져 있습니다. 새 건은 이번 신청의 자료를 첨부하세요.')
            args={**args,key:initial}
    return catalog_api.parse_options(args,job.case_options,root,job.files)

class LocalServer(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=False
    def __init__(self,root,port=0,output_dir=None):
        super().__init__(('127.0.0.1',port),Handler)
        self.jobs={};self.sample_sources={};self.jobroot=root;self.prefix='/'+token_urlsafe(30)+'/';self.origin='http://127.0.0.1:'+str(self.server_port)
        self.scans=BoundedSemaphore(2)
        self.output_dir=Path(output_dir) if output_dir is not None else autorun.default_output_dir()

class Handler(BaseHTTPRequestHandler):
    server_version='EcoForms/6'
    def log_message(self,*args):pass
    def send_bytes(self,status,body,content_type):
        self.send_response(status);self.send_header('Content-Type',content_type);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.end_headers();self.wfile.write(body)
    def reply(self,obj,status=200):self.send_bytes(status,json.dumps(obj,ensure_ascii=False,default=str).encode('utf8'),'application/json; charset=utf-8')
    def send_bundle(self,entries,name):
        with TemporaryDirectory(prefix='eco-pack-') as tmp:
            file=attachment_pack.build(Path(tmp)/'documents.zip',entries)
            with file.open('rb') as stream:
                self.send_response(200)
                self.send_header('Content-Type','application/zip')
                self.send_header('Content-Disposition',"attachment; filename=documents.zip; filename*=UTF-8''"+quote(name,safe=''))
                self.send_header('Content-Length',str(file.stat().st_size))
                self.send_header('Cache-Control','no-store');self.end_headers()
                shutil.copyfileobj(stream,self.wfile)
    def request_data(self):
        n=int(self.headers.get('Content-Length',0))
        if n>8*1024*1024 or n<0:raise ValueError('요청 데이터 크기를 확인하세요.')
        out=json.loads(self.rfile.read(n).decode('utf-8-sig')) if n else {}
        if not isinstance(out,dict):raise ValueError('요청 형식을 확인하세요.')
        return out
    def route(self,method):
        u=urlsplit(self.path);s=self.server
        if self.headers.get('Host','')!=s.origin.removeprefix('http://') or self.headers.get('Origin',s.origin)!=s.origin or not u.path.startswith(s.prefix):
            self.reply({'error':'실행창에서 열린 이 PC의 작업 주소로 접속하세요.'},403);return
        path=u.path[len(s.prefix):]
        if method=='GET' and path in ('','index.html'):
            self.send_bytes(200,(HERE/'index.html').read_bytes(),'text/html; charset=utf-8');return
        if method=='GET' and path=='api/config':
            self.reply({**catalog_api.config(s.output_dir),'fields':FIELDS,'kinds':KINDS});return
        if method=='POST' and path=='api/vendors/current':
            inputs=self.request_data().get('files',[])
            if not isinstance(inputs,list) or len(inputs)>600:raise ValueError('파일은 현장별로 600개까지 선택하세요.')
            current=[]
            for item in inputs:
                if not isinstance(item,dict):raise ValueError('첨부 파일 목록을 확인하세요.')
                clean={}
                for key in ('name','relativePath'):
                    value=item.get(key,'')
                    if not isinstance(value,str) or len(value)>1400:raise ValueError('첨부 파일 이름을 확인하세요.')
                    clean[key]=value
                current.append(clean)
            items=vendors.list_vendors(s.output_dir,current)
            self.reply({'vendors':items,'currentVendorIds':[v['id'] for v in items if '이번 현장 첨부' in v.get('sources',[])]});return
        query=parse_qs(u.query)
        if method=='GET' and path=='api/originals':
            self.reply({'originals':[]});return
        if method=='POST' and path=='api/templates/identify':
            size=int(self.headers.get('Content-Length',0))
            if not 0<size<=70*1024*1024:raise ValueError('샘플 파일 크기를 확인하세요.')
            kind=query.get('kind',[''])[0]
            hashed=sha256()
            with TemporaryDirectory(dir=s.jobroot) as temp:
                incoming=Path(temp)/'원본.xlsx'
                with incoming.open('wb') as output:
                    while size:
                        buf=self.rfile.read(min(size,1024*1024))
                        if not buf:raise ValueError('샘플 전송이 중단되었습니다.')
                        hashed.update(buf);output.write(buf);size-=len(buf)
                digest=hashed.hexdigest()
                entry=catalog_api.recognize(kind,digest)
                if kind=='collect':
                    layouts=json.loads((HERE/'collection_layout.json').read_text('utf-8'))
                    if any(digest in (v['original'],v['portable']) for v in layouts.values()):
                        dest=s.jobroot/(uuid4().hex+'.xlsx')
                        incoming.replace(dest)
                        token=uuid4().hex
                        s.sample_sources[token]=(entry['id'],dest)
                        entry['sampleToken']=token
            self.reply(entry);return
        seg=path.split('/')
        if method=='GET' and seg[:2]==['api','cases']:
            if len(seg)==2:
                self.reply({'cases':case_store.list_cases(s.output_dir)});return
            if len(seg)==3:
                self.reply(catalog_api.decorated(case_store.case_detail(s.output_dir,seg[2])));return
            if len(seg)==4 and seg[3]=='bundle':
                record=case_store.case_detail(s.output_dir,seg[2])
                if not record.get('bundleVersion'):raise ValueError('이 작업을 다시 작성하면 첨부 묶음을 받을 수 있습니다.')
                kind=attachment_pack.requested_kind(query,record['mode'])
                self.send_bundle(attachment_pack.saved_entries(record,kind),attachment_pack.record_name(record,kind));return
            if len(seg)==6 and seg[3]=='media':
                disk,_=case_store.item_path(s.output_dir,seg[2],seg[4])
                data,mime=workbook_media.read_image(disk,seg[5])
                self.send_bytes(200,data,mime);return
            if len(seg)==5 and seg[3] in ('preview','files'):
                disk,display=case_store.item_path(s.output_dir,seg[2],seg[4])
                if seg[3]=='preview':
                    self.reply(catalog_api.preview(disk,f'api/cases/{seg[2]}/media/{seg[4]}',query));return
                with disk.open('rb') as stream:
                    self.send_response(200);self.send_header('Content-Type',mimetypes.guess_type(display)[0] or 'application/octet-stream')
                    self.send_header('Content-Disposition',"attachment; filename=document; filename*=UTF-8''"+quote(display,safe=''))
                    self.send_header('Content-Length',str(disk.stat().st_size));self.send_header('Cache-Control','no-store')
                    self.send_header('X-Content-Type-Options','nosniff');self.end_headers()
                    shutil.copyfileobj(stream,self.wfile)
                return
        if method=='POST' and path=='api/jobs':
            args=self.request_data();ident=uuid4().hex;job=Job(s.jobroot/ident[:12])
            job.auto_state='';job.auto_files={};job.auto_folder='';job.auto_notes=[];job.attachment_count=0
            if args.get('baseCase') or args.get('originalCase'):
                raise ValueError('새 신청은 빈 첨부함에서 시작합니다. 이번 건에 사용할 파일을 직접 선택하세요.')
            job.output_root=s.output_dir
            example=args.get('exampleId')
            defaults=field_examples.attach(job,example) if example else {}
            if example:
                job.example_id=example
                job.example_note=next((case.get('caseNote','') for case in field_examples.CASES if case['id']==example),'')
                job.attachment_count=len(job.files)
            job.case_options=catalog_api.parse_options(defaults if example else args,{},s.output_dir,job.files)
            s.jobs[ident]=job
            self.reply({'id':ident,'options':job.case_options,'files':job.status()['files']});return
        seg=path.split('/')
        if method=='GET' and len(seg)==5 and seg[:2]==['api','jobs'] and seg[3]=='xlsx' and seg[2] in s.jobs:
            job=s.jobs[seg[2]]
            with job.lock:entry=job.auto_files.get(seg[4])
            if not entry:self.reply({'error':'엑셀 파일을 찾을 수 없습니다.'},404);return
            result,name=entry
            with result.open('rb') as stream:
                self.send_response(200);self.send_header('Content-Type','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                self.send_header('Content-Length',str(result.stat().st_size));self.send_header('Cache-Control','no-store')
                self.send_header('Content-Disposition',"attachment; filename="+seg[4]+".xlsx; filename*=UTF-8''"+quote(name))
                self.end_headers();shutil.copyfileobj(stream,self.wfile)
            return
        if len(seg)!=4 or seg[:2]!=['api','jobs'] or seg[2] not in s.jobs:
            self.reply({'error':'작업을 찾을 수 없습니다. 실행창을 다시 열었다면 자료를 다시 선택하세요.'},404);return
        job=s.jobs[seg[2]];act=seg[3]
        if method=='GET' and act=='bundle':
            if job.auto_state!='ready':raise ValueError('작성 완료 후 받을 수 있습니다.')
            kind=attachment_pack.requested_kind(query,job.resolved_mode)
            if getattr(job,'case_id',''):
                rec=case_store.case_detail(s.output_dir,job.case_id)
                self.send_bundle(attachment_pack.saved_entries(rec,kind),attachment_pack.record_name(rec,kind))
            else:self.send_bundle(attachment_pack.job_entries(job,kind),attachment_pack.job_name(job,kind))
            return
        if method=='GET' and act=='status':
            self.reply(autorun.status(job,seg[2]) if job.auto_state else job.status());return
        if method=='POST' and act=='auto':
            args=self.request_data()
            with job.lock:
                if not getattr(job,'submitted',False):
                    job.case_options=job_options(job,args,s.output_dir)
                    token=args.get('collectSampleToken')
                    job.collection_sources={}
                    if token:
                        record=s.sample_sources.get(token)
                        if not record or record[0]!=job.case_options['collectTemplate']:
                            raise ValueError('선택한 수집 샘플을 다시 확인하세요.')
                        job.collection_sources[record[0]]=record[1]
                    autorun.begin(s,job,seg[2],job.case_options['mode'])
            self.reply({'ok':True});return
        if method=='POST' and act=='cancel':
            self.request_data()
            with job.lock:
                job.auto_cancel=True
            self.reply({'ok':True});return
        if method=='POST' and act=='file':
            with job.lock:
                if getattr(job,'example_id',''):raise ValueError('예시를 비운 뒤 실제 신청 자료를 첨부하세요.')
                if getattr(job,'submitted',False):raise ValueError('이 신청은 이미 작성했습니다. 새 신청에서 이번 건의 파일을 첨부하세요.')
                if job.state=='reading':raise ValueError('자료를 읽은 다음 새 파일을 추가하세요.')
                filename=(parse_qs(u.query).get('name') or ['자료'])[0].replace('\\','/').split('/')[-1]
                n=int(self.headers.get('Content-Length',0))
                previous_files=list(job.files)
                previous_state=job.state
                previous_restore=job.restored
                try:
                    relative=(parse_qs(u.query).get('relativePath') or [''])[0]
                    category=query.get('category',['auto'])[0]
                    if category not in case_store.GROUP_LABEL:raise ValueError('자료 구분을 확인하세요.')
                    messages=job.add(filename,self.rfile,n,relative_path=relative,category=category)
                except Exception:
                    job.files=previous_files
                    job.state=previous_state
                    job.restored=previous_restore
                    raise
                job.attachment_count+=1;job.auto_state='';job.auto_files={};job.auto_folder=''
                job.warnings.extend(messages);self.reply({'files':job.status()['files'],'messages':messages})
            return
        if method=='POST' and act=='analyze':
            args=self.request_data()
            with job.lock:
                if job.auto_state=='working':raise ValueError('자동작성 작업이 진행 중입니다.')
                if not job.files:raise ValueError('이 현장과 차수의 근거자료를 먼저 선택하세요.')
                if job.state!='reading':
                    job.options={k:args[k] for k in ('mode','batch','name') if k in args}
                    job.warnings=[]
                    job.state='reading';job.done=0;job.message='자료 읽기 대기'
                    def run():
                        with s.scans:job.scan()
                    Thread(target=run,daemon=True).start()
            self.reply({'ok':True});return
        if method=='POST' and act=='export':
            args=self.request_data()
            with job.lock:
                if not getattr(job,'submitted',False):
                    if job.state!='ready':raise ValueError('첨부 자료를 먼저 읽어 주세요.')
                    mode=args.get('mode') or job.options.get('mode') or 'auto'
                    if args.get('batch') and str(args['batch'])!=str(job.analysis_batch or ''):
                        raise ValueError('선택한 차수로 자료를 다시 읽어 주세요.')
                    job.auto_notes=[];job.auto_cancel=False
                    job.case_options=job_options(job,args,s.output_dir)
                    mode=job.case_options['mode'] if getattr(job,'example_id','') else mode
                    files=autorun.create_automatic(job,mode,overrides=args)
                    job.auto_files={kind:(disk,name) for kind,disk,name in files}
                    try:
                        job.case_id,folder=case_store.save_case(job,files,s.output_dir,mode)
                        job.case_folder=str(folder);job.auto_folder=str(folder/'작성서류')
                    except OSError:
                        job.case_id='';job.auto_notes.append('보관 저장에 실패해 다운로드용 묶음으로 제공합니다.')
                    job.submitted=True;job.auto_state='ready'
                if job.auto_state!='ready':raise ValueError('작성 완료 후 내려받을 수 있습니다.')
            if getattr(job,'case_id',''):
                rec=case_store.case_detail(s.output_dir,job.case_id)
                self.send_bundle(attachment_pack.saved_entries(rec),attachment_pack.record_name(rec))
            else:self.send_bundle(attachment_pack.job_entries(job),attachment_pack.job_name(job))
            return
        self.reply({'error':'지원하지 않는 요청입니다.'},404)
    def guarded(self,m):
        try:self.route(m)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
        except (ValueError,KeyError,TypeError,BadZipFile) as e:self.reply({'error':str(e)},400)
        except Exception as e:self.reply({'error':'처리 중 확인이 필요합니다. '+str(e)},500)
    def do_POST(self):self.guarded('POST')
    def do_GET(self):self.guarded('GET')

def main():
    p=argparse.ArgumentParser();p.add_argument('--no-browser',action='store_true');p.add_argument('--port',type=int,default=0);p.add_argument('--output-dir',type=Path);a=p.parse_args()
    with TemporaryDirectory(prefix='eco-') as temp,LocalServer(Path(temp),a.port,a.output_dir) as s:
        url=s.origin+s.prefix
        print('미이용 산림바이오매스 · 원본양식 자동작성',flush=True);print(url,flush=True)
        print('현장 자료를 선택하면 엑셀을 자동으로 만듭니다. 작성이 끝날 때까지 이 창을 열어 두세요.',flush=True)
        if not a.no_browser:webbrowser.open(url,new=2)
        try:s.serve_forever()
        except KeyboardInterrupt:pass

if __name__=='__main__':main()

