"""발급 신청서의 계근 및 침·활엽 검증. 검사한 파일이 바뀌면 과거 결과를 분리한다."""
from pathlib import Path
from functools import lru_cache
import json

from . import filecatalog

REPORT = Path(__file__).resolve().parents[1] / 'data' / 'archives' / 'cert_audit.json'


@lru_cache(maxsize=1)
def _snapshot(stamp):
    return json.loads(REPORT.read_text('utf-8'))


def inspect_row(row):
    known = _snapshot(REPORT.stat().st_mtime_ns).get(row['path']) if REPORT.exists() else None
    if known:
        for name, size, stamp in known['sources']:
            try:
                info = (filecatalog.DESKTOP/name).stat()
                if (info.st_size, info.st_mtime_ns) != (size, stamp):
                    return '재검산 필요', {'사유':'검산 이후 신청서나 계근 자료가 변경되었습니다.'}
            except OSError:
                return '재검산 필요', {'사유':'검산에 사용한 원본 경로를 확인하세요.'}
        return known['state'], known['facts']
    return '재검산 필요', {'사유':'이번 검산 이후에 추가한 자료입니다.'}


def enrich(row):
    state, facts = inspect_row(row)
    row['auditStatus'] = state
    row['details'] = {**row['details'], '계근 검산':state, **facts}
    if state != '일치':
        row['review'] = True


def export(file, rows):
    from . import export_report
    listed = sorted(rows, key=lambda r:(r['auditStatus']=='일치', r['auditStatus'], r['company'],r['title']))
    result = []
    for row in listed:
        d = row['details']
        result.append([row['company'], row['title'], d.get('신청 차수') or d.get('차수') or '—', row['auditStatus'],
                       d.get('기존 신청량(t)'), d.get('계근 합계(t)'), d.get('배분 침엽수(t)'),
                       d.get('배분 활엽수(t)'), d.get('검산 내용') or d.get('사유')])
    groups = [(state, str(sum(r['auditStatus']==state for r in listed))+'건')
              for state in ('일치','확인 필요','검산 제외','재검산 필요') if any(r['auditStatus']==state for r in listed)]
    report = dict(title='미이용 산림바이오매스 증명 신청량 검산', criteria='2026. 12. 12.  |  업체·현장·차수별 신청서와 계근자료',
                  metrics=groups, headers=['업체','현장','차수','검산','신청(t)','계근(t)','침엽(t)','활엽(t)','비교 결과와 확인 사유'],
                  widths=[12,27,9,12,10,10,10,10,37], rows=result,
                  note='신청량과 침·활엽수 배분을 비교했습니다. 발급 여부는 증명서에서 확인하세요. 빈칸은 해당 산출값이 없는 경우입니다.')
    export_report.xlsx(file,report,listed)
