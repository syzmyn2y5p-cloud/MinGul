"""신청서와 증명서의 두 출력물. 내부 입력 근거는 보관함의 case.json에만 넣는다."""
from dataclasses import asdict
from pathlib import Path
import tempfile
import threading

from . import submission_pdf

_RETRY_LOCK = threading.Lock()


def _print(source, output):
    try:
        return submission_pdf.render(source, output)
    except submission_pdf.PrintProblem:
        raise
    except OSError as exc:
        raise submission_pdf.PrintProblem('신청서 파일을 읽거나 저장할 수 없습니다. 파일을 닫고 다시 시도하세요.') from exc
    except Exception as exc:
        raise submission_pdf.PrintProblem('Excel 인쇄본을 확인할 수 없습니다. Excel에서 인쇄 미리 보기를 확인하세요.') from exc


def save(store, record, xlsx, ledger, checks, say):
    """PDF 변환에 실패해도 신청서와 입력 근거를 보관하고 다시 인쇄할 수 있게 한다."""
    pdf = xlsx.with_suffix('.pdf')
    files = {'xlsx': xlsx}
    record['_evidence'] = dict(
        facts=[asdict(f) for f in ledger.facts.values()],
        notes=list(ledger.notes), links=list(ledger.links), checks=checks)
    record.update(xlsxName=xlsx.name, pdfName=None, pdfError='')
    say('Excel 신청서 PDF 인쇄 중')
    try:
        record['verify'].update(_print(xlsx, pdf))
    except submission_pdf.PrintProblem as exc:
        record['pdfError'] = str(exc)
    else:
        files['pdf'] = pdf
        record['pdfName'] = pdf.name
    say('보관함에 저장 중')
    saved = store.save(record, files)
    return dict(saved, xlsxPath=str(xlsx), pdfPath=str(pdf) if 'pdf' in files else None)


def ensure_pdf(store, cid):
    """새 건, 이전 버전의 건, Excel 수정 후 재인쇄에 공통으로 사용한다."""
    with _RETRY_LOCK:
        record = store.get(cid)
        xlsx = store.file(cid, 'xlsx')
        metadata = record.get('verify') or {}
        existing = record['files'].get('pdf')
        if existing:
            pdf = store.file(cid, 'pdf')
            if pdf.is_file():
                if metadata.get('pdfSha256') != submission_pdf.digest(pdf):
                    raise submission_pdf.PrintProblem('기존 PDF가 별도로 수정되었습니다. 보관함 폴더에서 해당 파일을 확인하세요.')
                # 과거 증명서 PDF에는 참고용 거래처 탭이 남아 있을 수 있다.
                layout_ok = (record.get('kind') != 'cert' or
                             metadata.get('pdfPrintRevision') == submission_pdf.PRINT_REVISION)
                if layout_ok and metadata.get('pdfSourceSha256') == submission_pdf.digest(xlsx):
                    return pdf
        with tempfile.TemporaryDirectory(prefix='mui-reprint-', ignore_cleanup_errors=True) as td:
            tmp = Path(td) / 'form.pdf'
            result = _print(xlsx, tmp)
            return store.attach_pdf(cid, tmp, result)
