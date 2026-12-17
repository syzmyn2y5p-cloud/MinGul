"""자동작성 현장별 실제 진행 단계 (4.0.4, 밍굴 2026-12-16 07:39).

"수집신고랑 증명신청 이게 실제로 어디까지 됐는지, 너무 애매하게 만든 건 하지 말고"에 따라
'확인 필요'·'입력값 확인 필요' 같은 뭉뚱그린 말 대신, 작성 결과에서 다음을 계산한다.

- stage: 지금 단계 한 가지 (제출 준비 완료 / 도장 파일만 남음 / 빈칸 N칸 / 수량표 미완성 / 수량 대조 필요 / PDF만 다시 …)
- steps: 자료 읽기 → 칸 채움 → 수량표 → 도장 → 엑셀 → PDF 단계별 결과
- todo: 남은 일. 항목·이유·해결 방법(무엇을 어디에 넣으면 자동으로 다시 작성되는지)을 구체적으로
- auto: 사람에게 묻지 않고 공문 기준 등으로 정한 것

화면(이 PC)과 현장.json에만 남긴다. 업데이트 묶음·보고서에는 이 내용을 넣지 않는다.
"""
import re

SEAL_LABELS = ('위임자 도장', '신청인 직인', '수임인 직인', '신청인 도장', '공급자 도장', '수집자 도장', '유통자 도장')
FILE_LABELS = ('원목생산업 등록증', '자격증 사본')
QTY_LABELS = ('수량표 측정행',)
SEAL_FOLDER = '16.원재료 업체 도장'

STAGES = {
    'done': '제출 준비 완료',
    'seal': '도장 파일만 남음',
    'file': '첨부 파일만 남음',
    'blank': '빈칸 남음',
    'qty': '수량표 미완성',
    'check': '수량 대조 필요',
    'read': '읽지 못한 파일 있음',
    'pdf': 'PDF만 다시 만들기',
}
ORDER = ('check', 'qty', 'read', 'blank', 'file', 'seal', 'pdf', 'done')


def _who(need):
    """'홍길동 · 업체 도장 폴더에 …' → '홍길동'."""
    head = str(need or '').split(' · ')[0].strip()
    return head if head and len(head) <= 40 and '도장' not in head and '이름' not in head else ''


def _short(text, n=150):
    text = re.sub(r'\s+', ' ', str(text or '')).strip()
    return text if len(text) <= n else text[:n - 1] + '…'


def _blocking_item(text):
    """막힌 이유 한 줄을 '무엇이 왜'로 바꾼다."""
    t = str(text)
    if '산출을 보류' in t:
        return dict(kind='qty', item='수량표 측정행',
                    why='기초자료의 매목조사표(경급·수고·본수) 또는 표준지면적을 읽지 못해 수량표를 계산하지 못했습니다.',
                    fix='매목조사 엑셀 파일이나 더 선명한 스캔(PDF)을 이 현장 폴더에 넣으면 자동으로 다시 작성합니다.')
    m = re.search(r'표준지 원산출 ([\d,.]+)㎥와 공식 벌채 재적 ([\d,.]+)㎥가 (\d+)% 다릅니다', t)
    if m:
        return dict(kind='check', item='수량표 재적',
                    why=f'표준지 조사로 계산한 재적 {m.group(1)}㎥가 공문 벌채 재적 {m.group(2)}㎥와 {m.group(3)}% 다릅니다. '
                        '수량표 총 재적은 공문 값으로 맞췄지만 표준지 면적(표준지 수)이 원본과 다르게 읽혔을 수 있습니다.',
                    fix='기초자료의 표준지 수·표준지 면적이 적힌 쪽을 더 선명하게 넣거나 매목조사 엑셀을 넣으면 자동으로 다시 작성합니다.')
    if '수식' in t and '확인하세요' in t:
        return dict(kind='check', item='수식 오류', why=_short(t), fix='작성본 엑셀의 해당 칸을 확인합니다.')
    return dict(kind='check', item=_short(t.split(' · ')[0].split('. ')[0], 40), why=_short(t, 220), fix='')


def evaluate(mode, result, extra=None):
    """작성 결과(pipeline.generate 반환값)에서 현장 진행 단계를 계산한다."""
    extra = extra or {}
    needs = list(result.get('needs') or [])
    blocking = list(result.get('blocking') or [])
    L = result.get('ledger')
    notes = list(getattr(L, 'notes', []) or [])
    todo, seals, files, blanks, qty = [], [], [], [], []
    for n in needs:
        label = n.get('label') or ''
        need = n.get('need') or ''
        if label in SEAL_LABELS:
            who = _who(need)
            if '이름이 없어' in need:
                blanks.append(label)
                todo.append(dict(kind='blank', item=label, why='위임인 이름을 자료에서 찾지 못해 도장도 넣지 못했습니다.',
                                 fix='위임인(신고인) 이름이 적힌 신고수리증을 넣으면 자동으로 다시 작성합니다.'))
                continue
            seals.append(who or label)
            what = f'‘{who}’ 이름의 도장 파일' if who else '같은 이름의 도장 파일'
            todo.append(dict(kind='seal', item=label,
                             why=f'{SEAL_FOLDER} 폴더에 {what}이 없습니다.' if '없음' in need or not need else _short(need, 160),
                             fix=f'{SEAL_FOLDER} 폴더에 {what}(png·jpg, 파일 이름 = 이름)을 넣으면 자동으로 다시 작성합니다. 도장은 새로 만들지 않습니다.'))
        elif label in FILE_LABELS:
            files.append(label)
            todo.append(dict(kind='file', item=label, why=_short(need, 160),
                             fix='해당 파일을 자료 폴더(업체 폴더)나 이 현장 폴더에 넣으면 자동으로 다시 작성합니다.'))
        elif label in QTY_LABELS:
            qty.append(label)
        else:
            blanks.append(label)
            fix = ''
            if '생년월일' in label:
                fix = '이번 신고수리증·공문에 생년월일이 없습니다. 생년월일이 적힌 신고수리증(또는 위임장)을 현장 폴더에 넣으면 자동으로 채웁니다.'
            elif '시행번호' in label or '시행일' in label:
                fix = '벌채(신고) 공문의 시행번호·시행일 부분이 스캔에서 깨지거나 직인에 가려 읽히지 않았습니다. 그 공문을 더 선명하게 넣으면 자동으로 채웁니다.'
            elif '유통자' in label:
                fix = '2자 계약이 맞으면 그대로 두세요. 3자 계약이면 유통자의 계약서나 위임장을 현장 폴더에 넣으면 자동으로 다시 작성합니다.'
            elif '직인' in label or '도장' in label:
                fix = f'{SEAL_FOLDER} 폴더에 그 업체의 도장 파일(파일 이름 = 업체 이름)을 넣으면 자동으로 다시 작성합니다. 도장은 새로 만들지 않습니다.'
            elif '등록증' in label:
                fix = '그 업체의 원목생산업(제재업) 등록증 사본을 현장 폴더에 넣으면 자동으로 붙입니다.'
            elif '서명된 공급계약서' in label:
                fix = '작성된 공급계약서에 서명·날인한 뒤 사본을 현장 폴더에 넣으세요. 서명 전이면 그대로 두어도 엑셀·PDF는 만들어집니다.'
            elif '수집자 정보' in label:
                fix = '수집자의 사업자등록증을 현장 폴더에 넣으면 사업자번호·대표자를 자동으로 채웁니다.'
            elif '주소' in label:
                fix = '신고인 주소가 적힌 신고수리증(또는 위임장)을 넣으면 자동으로 채웁니다.'
            else:
                fix = '이 값이 적힌 공문·신고수리증·허가증을 현장 폴더에 넣으면 자동으로 채웁니다.'
            todo.append(dict(kind='blank', item=label, why=_short(need, 180), fix=fix))
    checks = []
    for b in blocking:
        it = _blocking_item(b)
        if it['kind'] == 'qty':
            if not any(t['kind'] == 'qty' for t in todo):
                todo.append(it)
            qty = qty or ['수량표 측정행']
        else:
            checks.append(it)
    if qty and not any(t['kind'] == 'qty' for t in todo):
        todo.append(_blocking_item('산출을 보류'))
    st = result.get('stats') or {}
    vol, tons = st.get('fellingVolume'), st.get('collectTotalT')
    if mode == 'collect' and isinstance(vol, (int, float)) and isinstance(tons, (int, float)) and vol > 0 and tons > vol * 2:
        # 18곳·27곳 작성본에서 수집 예정량(t)은 공문 벌채 재적(㎥)의 약 0.4~1.1배였다. 2배를 넘으면 수량표 산출을 의심한다.
        hit = next((c for c in checks if c['item'] == '수량표 재적'), None)
        extra_why = f' 그래서 수집 예정량 {tons:,.2f}t이 공문 벌채 재적 {vol:,.2f}㎥의 {tons / vol:.1f}배입니다.'
        if hit:
            hit['why'] += extra_why
        else:
            checks.append(dict(kind='check', item='수집 예정량', why=f'수집 예정량 {tons:,.2f}t이 공문 벌채 재적 {vol:,.2f}㎥의 {tons / vol:.1f}배입니다. 수량표 표준지 면적·측정행이 원본과 다르게 읽혔을 수 있습니다.',
                               fix='기초자료의 표준지 수·표준지 면적이 적힌 쪽을 더 선명하게 넣거나 매목조사 엑셀을 넣으면 자동으로 다시 작성합니다.'))
    conflicts = [tx for lv, tx in notes if lv == '충돌' and tx not in blocking]
    for tx in conflicts[:5]:
        checks.append(dict(kind='check', item='자료끼리 다른 값', why=_short(tx, 220), fix=''))
    todo.extend(checks)
    for it in extra.get('more') or []:
        if isinstance(it, dict) and it.get('item') and not any(t['item'] == it['item'] for t in todo):
            todo.append(dict(kind=it.get('kind') or 'check', item=it['item'], why=it.get('why') or '', fix=it.get('fix') or ''))
            if it.get('kind') == 'blank':
                blanks.append(it['item'])
    read_errors = int(extra.get('readErrors') or result.get('readErrors') or 0)
    if read_errors:
        todo.append(dict(kind='read', item=f'읽지 못한 파일 {read_errors}개',
                         why='내용으로 종류를 알아내지 못했거나 열리지 않는 파일입니다. 아래 파일 목록에서 ‘읽은 종류’가 빈 파일입니다.',
                         fix='같은 서류를 PDF로 다시 저장해 넣으면 자동으로 다시 작성합니다.'))
    pdf = bool(result.get('pdfPath')) if 'pdfPath' in result or 'xlsxPath' in result else bool(extra.get('pdf'))
    if not pdf:
        todo.append(dict(kind='pdf', item='PDF',
                         why='엑셀은 만들었지만 PDF 변환이 끝나지 않았습니다.',
                         fix='다음 확인(30초마다) 때 자동으로 한 번 더 만듭니다. 그래도 안 되면 [PDF 다시 만들기]를 누르거나 Excel에서 인쇄합니다.'))
    auto = []
    for lv, tx in notes:
        if lv in ('공문', '자동') and len(auto) < 10:
            auto.append(_short(re.sub(r'\s*원본과 한 번 대조하세요\.?', '', tx), 200))
    scanned = sum(1 for lv, tx in notes if lv == '판독')
    steps = [
        dict(name='자료 읽기', ok=not read_errors, text='읽기 완료' if not read_errors else f'읽지 못함 {read_errors}개'),
        dict(name='칸 채움', ok=not blanks, text='빈칸 없음' if not blanks else f'빈칸 {len(blanks)}칸'),
    ]
    if mode == 'collect':
        steps.append(dict(name='수량표', ok=not qty and not any(t['kind'] == 'check' and '수량표' in t['item'] for t in todo),
                          text='계산 완료' if not qty else '측정행 못 읽음'))
    steps += [
        dict(name='도장', ok=not seals, text='모두 넣음' if not seals else f'파일 없음 {len(seals)}개'),
        dict(name='엑셀', ok=True, text='작성 완료'),
        dict(name='PDF', ok=pdf, text='완료' if pdf else '다시 만들기 대기'),
    ]
    return restage(dict(steps=steps, todo=todo[:20], auto=auto, scanned=scanned, blanks=len(blanks), seals=len(seals)))


def restage(prog):
    """남은 일(todo)의 종류로 지금 단계와 이름을 정한다.

    4.0.5 (밍굴 12-16 13:41): 도장·첨부 파일이나 PDF만 남은 현장은 서류 내용이 끝났으므로 단계는 ‘제출 준비 완료’로 쓰고
    옆에 ‘도장 파일 N개 남음’만 따로 붙인다(빨간색으로 다 안 된 것처럼 보이지 않게)."""
    todo = prog.get('todo') or []
    kinds = {t['kind'] for t in todo}
    stage = next((k for k in ORDER if k in kinds), 'done')
    n = lambda k: sum(1 for t in todo if t['kind'] == k)
    label = STAGES[stage]
    if stage == 'blank':
        label = f'빈칸 {n("blank")}칸'
    elif stage in ('seal', 'file', 'pdf'):
        label = STAGES['done']
    elif stage == 'check':
        label = f'수량 대조 {n("check")}건'
    notes = []
    if n('seal'):
        notes.append(f'도장 파일 {n("seal")}개 남음')
    if n('file'):
        notes.append(f'첨부 파일 {n("file")}개 남음')
    if n('pdf'):
        notes.append('PDF 다시 만들기')
    ready = stage in ('seal', 'file', 'pdf', 'done')
    # 옆 표시는 ‘제출 준비 완료’ 현장에만 붙인다. 아직 서류 내용이 남은 현장은 그 단계 이름 하나만 보인다.
    prog.update(stage=stage, stageLabel=label, stageNote=' · '.join(notes) if ready else '', ready405=ready)
    return prog


def pdf_done(prog):
    """PDF를 나중에 만들었을 때 단계를 다시 정한다."""
    if not prog:
        return prog
    prog['todo'] = [t for t in prog.get('todo') or [] if t.get('kind') != 'pdf']
    for st in prog.get('steps') or []:
        if st.get('name') == 'PDF':
            st.update(ok=True, text='완료')
    return restage(prog)


def summary(prog, pdf=True):
    """현황표 한 줄 안내: '엑셀 · PDF · 도장 파일 1개만 남음 · 위임자 도장'."""
    head = '엑셀 · PDF' if pdf else '엑셀'
    if not prog:
        return head
    items = [t['item'] for t in prog.get('todo') or [] if t.get('kind') != 'pdf']
    parts = [head, prog.get('stageLabel') or '', prog.get('stageNote') or '']
    if items:
        parts.append(', '.join(dict.fromkeys(items[:4])) + (f' 외 {len(items) - 4}건' if len(items) > 4 else ''))
    if prog.get('auto'):
        parts.append(f'자동 판단 {len(prog["auto"])}건')
    return ' · '.join(p for p in parts if p)
