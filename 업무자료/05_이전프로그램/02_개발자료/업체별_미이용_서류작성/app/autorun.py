"""Generate individual Excel files and save them in a new local results folder."""
from pathlib import Path
from threading import Thread
import os
import case_store
import attachment_pack
import sys
from automatic import create_automatic, infer_batch

def default_output_dir():
    downloads = Path.home() / 'Downloads'
    if sys.platform == 'win32':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as key:
                raw = winreg.QueryValueEx(key, '{374DE290-123F-4565-9164-39C4925E467B}')[0]
                dest = Path(os.path.expandvars(raw))
                if dest.is_absolute():
                    downloads = dest
        except OSError:
            pass
    return downloads / '미이용_자동작성'

def begin(server, job, jobid, mode):
    if mode not in ('auto','collect','cert','both'):
        raise ValueError('업무 구분을 확인해 주세요.')
    with job.lock:
        if job.auto_state=='working':
            return
        if not any(not f.get("container") for f in job.files):
            raise ValueError('파일이나 폴더를 먼저 선택하세요.')
        job.submitted=True
        job.auto_state='working'
        job.auto_cancel=False
        job.auto_files={}
        job.auto_folder=''
        job.case_folder=''
        job.case_id=''
        job.saved_names={}
        job.placements=[]
        job.bundle_paths={}
        job.auto_notes=[]
        job.done=0
        job.message='첨부를 읽고 있습니다.'
    def run():
        try:
            with server.scans:
                # An empty batch is meaningful. Never carry over a saved manual choice.
                job.options={'mode':mode,'batch':infer_batch(job)}
                job.state='reading'
                job.scan()
                if job.auto_cancel:
                    with job.lock:job.auto_state='cancelled'
                    return
                if job.state!='ready':
                    raise ValueError(job.message)
                with job.lock:
                    job.message='샘플에 입력해 엑셀을 만들고 있습니다.'
                files=list(create_automatic(job,mode))
                if not files:
                    raise ValueError('출력할 엑셀을 생성하지 못했습니다.')
                results={}
                for kind,path,name in files:
                    if kind not in ('collect','cert') or kind in results or Path(name).name != name or not Path(path).is_file() or not name.lower().endswith('.xlsx'):
                        raise ValueError('생성한 파일을 확인할 수 없습니다.')
                    results[kind]=(Path(path),name)
                with job.lock:
                    if job.auto_cancel:
                        job.auto_state='cancelled'
                        return
                    job.message='신청서와 원본 첨부를 업체별 보관함에 저장하고 있습니다.'
                case_id=''
                try:
                    case_id,path=case_store.save_case(job,files,server.output_dir,mode)
                    folder=str(path)
                except OSError as error:
                    code=getattr(error,'winerror',None) or error.errno
                    detail=f'운영체제 오류 {code}, 경로 {len(str(error.filename or ""))}자'
                    print('보관함 저장 오류 · '+detail,flush=True)
                    folder=''
                with job.lock:
                    if not folder:
                        job.auto_notes.append('업체별 보관함에 쓸 수 없습니다. '+detail+'. 아래 엑셀 링크로 저장해 주세요.')
                    job.case_id=case_id
                    job.auto_files=results
                    job.case_folder=folder
                    job.auto_folder=str(Path(folder)/'작성서류') if folder else ''
                    job.message='엑셀 작성 완료'
                    job.auto_state='ready'
        except case_store.CaseCancelled:
            with job.lock:job.auto_state='cancelled'
        except Exception as exc:
            with job.lock:
                job.auto_state='error'
                job.message=str(exc) or '엑셀을 생성하지 못했습니다.'
    Thread(target=run,daemon=True).start()

def status(job, jobid):
    with job.lock:
        return dict(exampleId=getattr(job,'example_id',''),state=job.auto_state,message=job.message,done=job.done,total=len(job.files),
                    savedFolder=job.auto_folder,caseFolder=getattr(job,'case_folder',''),caseId=getattr(job,'case_id',''),notes=list(job.auto_notes),
                    placements=list(getattr(job,'placements',[])) if job.auto_state=='ready' else [],
                    bundleName=attachment_pack.job_name(job) if job.auto_state=='ready' else '',
                    bundleUrl=f'api/jobs/{jobid}/bundle' if job.auto_state=='ready' else '',
                    results=[dict(kind=kind,name=getattr(job,'saved_names',{}).get(kind,name),displayName=name,
                                  bundleUrl=f'api/jobs/{jobid}/bundle?kind={kind}',bundleName=attachment_pack.job_name(job,kind),
                                  url=f'api/jobs/{jobid}/xlsx/{kind}') for kind,(path,name) in job.auto_files.items()])
