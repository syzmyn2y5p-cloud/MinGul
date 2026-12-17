"""검색된 업무 원문을 미리보기·PDF·엑셀이 함께 쓰는 표로 만든다."""
from decimal import Decimal
from .report_numbers import amount, digits_for
import json
import math
import re
import unicodedata

LABELS = {
    'contracts': '계약 현황', 'collect': '수집허가', 'cert': '미이용 증명',
    'inbound': '원재료 입고', 'shipments': '제품 출하', 'history': '과거 구매',
    'cash': '수금계획', 'environment': '환경 업무', 'eco': '경영·운영 자료',
    'files': '원본 자료', 'agenda': '업무 일정', 'mixed': '통합검색'
}
BLANK = '—'
CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]')


def _plain(value):
    if value is None or value == '':
        return BLANK
    if isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return '예' if value else '아니요'
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else BLANK
    return CONTROL.sub('', str(value)) or BLANK


def _sum(items, key, unit, digits=None):
    vals = [r.get('tons') if key == 'tons' else r['details'].get(key) for r in items]
    if not vals or not all(type(v) in (int, float) and math.isfinite(v) for v in vals):
        return BLANK
    total = sum(Decimal(str(v)) for v in vals)
    if digits is None:
        digits = 2 if unit.strip().lower() in ('t','톤','kg','㎥','m³','ha','㎡') else 0
    return amount(total,digits) + unit


def _count(items):
    return f'{len(items):,}건'


def _fact(details):
    if details.get('확인 내용'):
        return details['확인 내용']
    facts = []
    for key, value in details.items():
        if key in ('구분', '분야', '근거', '출처', '시트', '비고') or value in (None, ''):
            continue
        text = amount(value, 2) if type(value) in (int,float) and digits_for(key,value)==2 else f'{value:,}' if type(value) in (int, float) else str(value)
        facts.append(f'{key} {text}')
    return ' · '.join(facts[:3]) or details.get('근거')


def _table(kind, items, columns):
    data = []
    for r in items:
        d = r.get('details') or {}
        task = r.get('task') or {}
        status = task.get('status') or r.get('status')
        when = r.get('date')
        company = r.get('company')
        title = r.get('title')
        if kind == 'contracts':
            period = d.get('계약·공급기간') or d.get('납품기간')
            values = [company, title, d.get('번호'), period, r.get('tons'),
                      d.get('VAT 포함 단가(원/t)'), d.get('VAT 포함 계약액(원)'), r.get('status')]
        elif kind == 'collect':
            values = [when, company, title, d.get('계산 구분'), d.get('기존 신청량(t)'),
                      d.get('신규 규칙 중량(t)'), d.get('승인 수량(t)'), r.get('status')]
        elif kind == 'cert':
            values = [when, company, title, r.get('batch') or d.get('차수'), d.get('신청량 (t)'),
                      r.get('tons'), d.get('발급 근거 수량 (t)'), r.get('status')]
        elif kind == 'inbound':
            values = [when, company, title, d.get('전표(건)'), r.get('tons'),
                      d.get('실중량 가중단가(원/t)'), d.get('금액(원)')]
        elif kind == 'shipments':
            values = [when, company, title, d.get('호차(건)'), r.get('tons'),
                      d.get('발전소 기재량(t)'), d.get('발전소 중량 공란(건)')]
        elif kind == 'cash':
            values = [when, company, title, d.get('정산 물량(t)'), d.get('공급가액(원)'),
                      d.get('부가세 포함(원)'), r.get('status')]
        elif kind == 'history':
            values = [when, company, d.get('품목 구분'), d.get('원본 입고수량'), d.get('공급가(원)'), d.get('행수')]
        elif kind == 'files':
            values = [r.get('edited'), r.get('topic'), r.get('name'), r.get('extension'),
                      r.get('size'), r.get('level')]
        elif kind == 'agenda':
            values = [r.get('due'), r.get('area'), title, r.get('owner'), status, r.get('memo')]
        elif kind == 'mixed':
            values = [LABELS.get(r.get('kind'), r.get('kind')), when, company,
                      title, status, task.get('due') or r.get('due')]
        else:
            values = [when, d.get('분야'), company, title, _fact(d), status, task.get('due')]
        if len(values) != len(columns):
            raise ValueError('보고서의 표 머리와 열 수가 다릅니다.')
        data.append([_plain(v) for v in values])
    return data


def build(kind, rows, title, criteria):
    """화면에서 선택한 순서를 유지한다. 업무별 합산 대상과 제외 근거를 표기한다."""
    if kind not in LABELS:
        raise ValueError('보고서 업무를 선택해 주세요.')
    counted = [r for r in rows if r.get('counted') is True]
    pending = [r for r in rows if r.get('pending')]
    metrics = [('조회 내역', _count(rows)), ('검토할 자료', _count(pending))]
    if kind == 'contracts':
        columns = ['계약자·거래처','발주처·품목','계약번호','공급기간','물량(t)','단가(원/t)','계약액(원)','상태']
        rows = counted
        widths = [13,29,24,17,11,12,15,10]
        metrics = [('원계약', _count(counted)), ('계약 수량', _sum(counted,'tons',' t')),
                   ('계약액 · 부가세 포함', _sum(counted,'VAT 포함 계약액(원)','원'))]
        note = '공급 원계약 기준 · 단가와 계약액은 부가세 포함. 원장 금액으로 합산합니다.'
        if any('SP17' in r['title'] for r in rows):
            note += ' SP17은 발주서 단가와 총액 환산 단가가 달라 계약액은 발주서 총액을 따릅니다.'
    elif kind == 'collect':
        columns = ['기준일','업체','현장','산정 구분','기존 신청(t)','재계산(t)','기재 승인량(t)','상태']
        widths = [14,14,30,12,13,13,13,12]
        approved = [r for r in rows if r['details'].get('승인 수량(t)') is not None]
        metrics += [('승인량 기재', _count(approved)), ('신청서 기재 승인량', _sum(approved,'승인 수량(t)',' t'))]
        note = '신청서에 기재된 승인량은 참고용입니다. 허가원장 기준 합계는 수집 승인에서 확인하세요.'
    elif kind == 'cert':
        columns = ['기준일','업체','현장','차수','신청(t)','계측(t)','발급 근거(t)','상태']
        widths = [14,14,30,11,13,13,13,12]
        matched = [r for r in counted if r['details'].get('발급 근거 수량 (t)') is not None]
        metrics = [('신청', _count(counted)), ('계측 합계', _sum(counted,'tons',' t')),
                   ('발급 근거 연결', _count(matched)), ('발급 근거 합계', _sum(matched,'발급 근거 수량 (t)',' t'))]
        note = '차수별 계측량과 발급 근거가 연결된 수량을 따로 집계합니다. 중복 제외 건은 합계에서 제외합니다.'
    elif kind == 'cash':
        columns = ['수금일','거래처','정산 내역','정산 물량(t)','공급가액(원)','부가세 포함(원)','수금 상태']
        widths = [15,16,30,14,18,18,12]
        metrics = [('조회 내역', _count(rows))]
        for state in ['수금 예정','수금 완료']:
            group = [r for r in rows if r.get('status') == state]
            metrics.append((state + ' · 부가세 포함', _sum(group,'부가세 포함(원)','원')))
        note = '수금 상태는 수금계획 원문 기준입니다. 선금과 정산 물량은 구분해 확인하세요.'
    elif kind == 'inbound':
        columns = ['입고월','공급업체','원재료','전표(건)','입고량(t)','가중단가(원/t)','금액(원)']
        widths = [12,23,26,12,13,16,19]
        metrics = [('조회 내역',_count(rows)),('전표',_sum(counted,'전표(건)','건')),
                   ('입고량',_sum(counted,'tons',' t')),('장부 금액',_sum(counted,'금액(원)','원'))]
        note = '공장 계근 실중량을 기준으로 합니다. 금액은 입고대장 기재액입니다.'
    elif kind == 'shipments':
        columns = ['출하월','납품처','제품·계약','운송(건)','공장 출하(t)','발전소 기재(t)','중량 공란(건)']
        widths = [12,18,29,12,15,15,15]
        metrics = [('조회 내역',_count(rows)),('운송',_sum(counted,'호차(건)','건')),
                   ('공장 출하',_sum(counted,'tons',' t')),('발전소 중량 공란',_sum(counted,'발전소 중량 공란(건)','건'))]
        note = '출하량은 공장 계량 기준입니다. 발전소 기재량은 중량이 기재된 전표에 한합니다.'
    elif kind == 'history':
        columns = ['대상월','거래처','구분','원본 입고수량','공급가(원)','원본 행수']
        widths = [14,29,20,18,22,13]
        metrics = [('조회 내역',_count(rows)),('구매 자료 행수',_sum(rows,'행수','행'))]
        note = '과거 구매 자료에 기재된 수량과 금액입니다. 부대비용과 입고수량은 구분해 확인하세요.'
    elif kind == 'files':
        columns = ['수정일','업무 분야','파일명','형식','크기(바이트)','검색 범위']
        widths = [14,16,48,10,16,15]
        metrics = [('파일 수',f'{len(rows):,}개'),('업무 분야',f"{len({r.get('topic') for r in rows if r.get('topic')}):,}개")]
        note = '수정일은 파일의 최종 수정일입니다. 원본 위치는 엑셀의 자료 출처 시트에서 확인할 수 있습니다.'
    elif kind == 'agenda':
        columns = ['확인일','분야','업무명','담당','상태','진행 내역']
        widths = [14,14,30,13,13,35]
        metrics = [('등록 업무',_count(rows)),('처리 완료',_count([r for r in rows if r.get('status')=='처리 완료']))]
        note = '직접 등록한 업무의 최근 상태와 다음 확인일을 표시합니다.'
    elif kind == 'mixed':
        columns = ['업무','기준일','업체·기관','내역','상태','확인일']
        widths = [17,15,20,38,15,14]
        note = '서로 다른 업무의 조회 목록입니다. 수량과 금액은 각 업무의 보고서에서 집계합니다.'
    else:
        columns = ['기준일','분야','업체·기관','내역','주요 내용','상태','확인일']
        widths = [14,13,14,24,35,13,13]
        note = '동일 대상을 다룬 계획·실적·참고 기록은 문서별로 확인하세요. 기준일과 단위는 원문을 따릅니다.'
    if kind in ('contracts','collect','cert','inbound','shipments','cash','history'):
        note += ' 수량은 원값 합계에서 소수점 둘째 자리까지 표시합니다.'
    return dict(title=_plain(title or LABELS[kind]), criteria=_plain(criteria or '전체'),
                headers=columns, widths=widths, metrics=metrics, rows=_table(kind,rows,columns), note=note)


def _lines(value, width):
    lines = str(value).split('\n')
    return sum(max(1, math.ceil(sum(2 if unicodedata.east_asian_width(c) in 'FWA' else 1 for c in s)
                                / max(4, width - 3))) for s in lines)


def xlsx(path, report, rows):
    """같은 검색 결과에서 보고서, 근거 경로, 원문 상세를 순서대로 작성한다."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.properties import PageSetupProperties

    wb = Workbook(write_only=True)
    styles = {
        'title': ('17263C', 'FFFFFF', 17, True),
        'criteria': ('EBF0F5', '30465F', 11, False),
        'metrics': ('DBEEE9', '124D46', 11, True),
        'note': ('F8F8F7', '594B42', 10, False),
        'head': ('E9E5DF', '423931', 11, True),
        'plain': ('FFFFFF', '17263C', 10.5, False),
        'even': ('F3F6F8', '17263C', 10.5, False)
    }
    fonts = {k:Font(name='맑은 고딕', size=size, color=ink, bold=bold)
             for k, (_,ink,size,bold) in styles.items()}
    fills = {k:PatternFill('solid', fgColor=spec[0]) for k,spec in styles.items()}
    aligns = {p: Alignment(horizontal=p, vertical='center', wrap_text=True) for p in ('left','right','center')}
    rule = Border(bottom=Side(style='thin',color='DDE3EB'))

    def cell(sheet, value, style, pos):
        value = _plain(value)
        c = WriteOnlyCell(sheet, value=value)
        if isinstance(value,str):
            c.data_type = 's'
        elif sheet.title=='원문 상세' and isinstance(value,float) and not value.is_integer():
            c.number_format = '#,##0.00'
        else:
            c.number_format = '#,##0'
        c.font = fonts[style]
        c.fill = fills[style]
        c.alignment = (Alignment(horizontal='right',vertical='center',shrink_to_fit=True)
                       if type(value) in (int,float) else aligns[pos])
        c.border = rule
        return c

    def table(name, headers, widths, source, summary=False):
        sh = wb.create_sheet(name)
        sh.sheet_view.showGridLines = False
        sh.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
        sh.page_setup.orientation = 'landscape'
        sh.page_setup.paperSize = '9'  # A4
        sh.page_setup.fitToWidth = 1
        sh.page_setup.fitToHeight = 0
        sh.page_margins.left = sh.page_margins.right = .32
        sh.page_margins.top = sh.page_margins.bottom = .52
        sh.oddFooter.center.text = '&P / &N'
        sh.oddFooter.right.text = '에코에너지원'
        for i, size in enumerate(widths,1):
            sh.column_dimensions[get_column_letter(i)].width = size
        end = get_column_letter(len(widths))
        title = report['title'] if summary else f"{report['title']}  ·  {name}"
        bars = [('title',title,36), ('criteria',report['criteria'],24)]
        if summary:
            display = '     |     '.join(f'{k}  {v}' for k,v in report['metrics'])
            bars.extend([('metrics',display,30),('note',report['note'],24)])
        top = len(bars)+1
        sh.freeze_panes = f'B{top+1}'
        sh.print_title_rows = f'1:{top}'
        for n,(style,text,height) in enumerate(bars,1):
            sh.merged_cells.add(f'A{n}:{end}{n}')
            sh.row_dimensions[n].height = min(395, max(height, 18*_lines(text,sum(widths)*.86)+7))
            sh.append([cell(sh,text,style,'center')])
        sh.row_dimensions[top].height = 34
        sh.append([cell(sh,h,'head','center') for h in headers])
        last = top
        for last,values in enumerate(source,top+1):
            line = []
            height = 1
            for val, width in zip(values,widths):
                if type(val) in (int,float):
                    position = 'right'
                else:
                    position = 'center' if summary or val in (None,'',BLANK) or width<=14 else 'left'
                    height = max(height, _lines(val, width*.92))
                c = cell(sh,val,'plain' if last%2==0 else 'even',position)
                if type(val) in (float,int):
                    label=str(values[4]) if name=='원문 상세' and len(line)==5 else headers[len(line)]
                    if digits_for(label,val)==2:
                        c.number_format='#,##0.00'
                    elif re.search(r'\(원\)|금액|계약액|\(건\)|건수|행수',label):
                        c.number_format='#,##0'
                line.append(c)
            sh.row_dimensions[last].height = min(395, max(25, 17*height+7))
            sh.append(line)
        sh.auto_filter.ref = f'A{top}:{end}{last}'
        sh.print_area = f'A1:{end}{last}'

    def sources():
        for i,r in enumerate(rows,1):
            d = r.get('details') or {}
            t = r.get('task') or {}
            where = d.get('문서') or d.get('근거') or d.get('중량 출처') or d.get('수량 근거')
            yield [i,r.get('title') or r.get('name'),r.get('path') or r.get('source'),
                   where or r.get('tags'),t.get('status') or r.get('status'),
                   t.get('due') or r.get('due'),t.get('memo') or r.get('memo')]

    def fields():
        for i, r in enumerate(rows,1):
            items = r.get('details') or {}
            for label,v in items.items():
                # 장문의 전표 행 번호는 원본 글자를 순서대로 분할해 인쇄한다.
                chunks = [v]
                if isinstance(v,str) and len(v)>450:
                    chunks = [v[p:p+450] for p in range(0,len(v),450)]
                for n,part in enumerate(chunks,1):
                    tag = label if len(chunks)==1 else f'{label} ({n}/{len(chunks)})'
                    yield [i,r.get('date'),r.get('company'),r.get('title'),tag,part]

    widths = [max(14, round(x*1.24)) for x in report['widths']]
    table('보고서', report['headers'], widths, report['rows'], True)
    table('자료 출처', ['순번','내역','원본 경로','근거 위치·분류어','처리 상태','확인일','처리 메모'],
          [8,26,47,29,14,15,27],sources())
    if any(r.get('details') for r in rows):
        table('원문 상세', ['순번','기준일','업체·기관','내역','항목','기재값'],
              [8,15,19,28,25,62], fields())
    wb.save(path)
