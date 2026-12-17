"""4.0.10 한국남부발전 하동빛드림본부 미이용 산림바이오매스 개찰결과(밍굴 12-16 16:36 '남부발전 입찰 낙찰 부분에 적용').

근거: 밍굴이 준 '남부발전_입찰낙찰현황 26.12.16.png'(개찰결과 6건 G042600002·G042600194·G042600257·G042600324·G042600424·G042600520 정리).
- 낙찰업체·낙찰수량은 6건 모두, 낙찰단가는 아주녹화개발만 있음 → 다른 업체는 '단가 미공개'로 낙찰 수량에만 넣는다.
- 2026년 2차는 자료 없음. 투찰만 하고 낙찰 없는 에스와이에너지(5,000t)는 비고에만.
- 2027년 1차(2026.12.10 개찰)는 2027년 납품분이라 2027년으로 둔다.
설치 묶음에는 .json을 넣을 수 없어 이 모듈로 bid_sources332.json 줄을 더하고 고친다(원본 json은 그대로).
"""
SRC = dict(source='남부발전_입찰낙찰현황 26.12.16.png', path='1.에코에너지원 자료\\남부발전 입찰\\남부발전_입찰낙찰현황 26.12.16.png',
           sha256='bffabee3c0fc2f8d1fcf164f5cff351981b0ec14ca51433eb1271a9c19732805', sourceDate='2026-12-16', checkedAt='2026-12-16')
BASE = dict(buyer='한국남부발전', station='하동빛드림본부', origin='국내산 미이용', currency='KRW', unit='원/t', qtyUnit='t',
            vat='미확인', url='', conflict=False, evidence=[], publicAwardVerified=False)

# 회차: (공고 id, 연도, 차수, 공고번호, 개찰일, 품목, 전체 투찰, 전체 낙찰, [(업체, 낙찰수량, 투찰수량, 단가, 투찰률)])
ROUNDS = [
    ('kospo-g042600002', 2026, 'SP01', 'G042600002', '2026-01-12', '미이용 산림바이오매스', 41300, 19000,
     [('아주녹화개발', 11000, 11000, 360800, '94.239%'), ('두림', 4700, None, None, ''), ('바이오에너텍', 3300, None, None, '')]),
    ('kospo-g042600194', 2026, 'SP03', 'G042600194', '2026-04-24', '미이용 산림바이오매스', 34000, 24600,
     [('바이오에너텍', 3000, None, None, ''), ('두림', 12600, None, None, ''), ('아주녹화개발', 9000, 9000, 358490, '94.820%')]),
    ('kospo-g042600257', 2026, 'SP04', 'G042600257', '2026-06-12', None, 37500, 35500,
     [('바이오에너텍', 3500, None, None, ''), ('두림', 4000, None, None, ''), ('명륜산업', 12000, None, None, ''), ('아주녹화개발', 16000, 18000, 379610, '98.588%')]),
    ('kospo-g042600324', 2026, 'SP05', 'G042600324', '2026-08-06', None, 66000, 43000,
     [('고성바이오온', 18000, None, None, ''), ('바이오에너텍', 4000, None, None, ''), ('아주녹화개발', 18000, 18000, 370810, '96.678%'), ('조흥산업', 3000, None, None, '')]),
    ('kospo-g042600424', 2026, 'SP06', 'G042600424', '2026-10-15', None, 48000, 25000,
     [('고성바이오온', 20000, None, None, ''), ('아주녹화개발', 5000, 12000, 362780, '95.474%')]),
    ('kospo-hd-2027-sp01k', 2027, None, None, '2026-12-10', None, 33500, 29000,
     [('바이오에너텍', 5000, None, None, ''), ('고성바이오온', 8000, None, None, ''), ('이맥스파워', 10000, None, None, ''), ('조흥산업', 6000, None, None, '')]),
]
REF = '개찰결과 정리표 1·2절'


def extend(out):
    """verified_rows 사전에 남부발전 하동 개찰결과를 더한다(같은 id가 있으면 공고 줄만 보완)."""
    for pid, year, rnd, notice, opened, item, bid_all, award_all, wins in ROUNDS:
        parent = out.get(pid)
        head = f'개찰 {opened} · 전체 투찰 {bid_all:,}t · 전체 낙찰 {award_all:,}t (남부발전_입찰낙찰현황 26.12.16)'
        if parent is None:
            parent = dict(BASE, **SRC, id=pid, year=year, item=item or '미이용 산림바이오매스', status='공고', winner='', qty=None, price=None,
                          amount=None, bidDate=opened, awardDate='', noticeQty=None, bidDeadline=opened, bidDeadlineTime='', round=rnd,
                          notice=notice, procurementNo=notice, deliveryYear=year, ref=REF + ' · ' + notice, note=head)
            out[pid] = parent
        else:
            parent = dict(parent)
            if parent.get('status') == '공고안':
                parent['status'] = '공고'                  # 개찰까지 끝난 공고
            parent['year'] = year
            parent['bidDate'] = parent.get('bidDate') or opened
            if pid == 'kospo-hd-2027-sp01k':
                parent['procurementNo'] = parent.get('procurementNo') or 'G042600520'
                parent['note'] = '2026.12.10 개찰 · 2027년 1~3월 납품. 공고안 36,000t. ' + head + '. 낙찰단가 미확인.'
            else:
                parent['note'] = ((parent.get('note') or '') + ' ' + head).strip()
            out[pid] = parent
        for n, (who, qty, bid, price, rate) in enumerate(wins, 1):
            rid = f'{pid}-w{n}'
            note = [f'{parent.get("round") or ""} 낙찰 {qty:,}t']
            if bid:
                note.append(f'투찰 {bid:,}t · 투찰률 {rate} · ' + ('전량 낙찰' if bid == qty else '부분 낙찰'))
            if not price:
                note.append('낙찰단가는 정리표에 없음(아주녹화개발만 공개)')
            if pid == 'kospo-g042600002' and n == 1:
                note.append('2026년 2차는 자료 없음')
            out[rid] = dict(BASE, **SRC, id=rid, year=year, item=parent.get('item') or '미이용 산림바이오매스', status='낙찰', winner=who,
                            qty=qty, price=price, amount=(qty * price if price else None), bidQty=bid, bidDate=opened, awardDate=opened,
                            noticeQty=None, bidDeadline='', bidDeadlineTime='', round=parent.get('round') or '', notice=parent.get('notice') or '',
                            procurementNo=parent.get('procurementNo') or notice or '', bidId=pid, rank=None, deliveryYear=parent.get('deliveryYear') or year,
                            priceUndisclosed=not price, ref=REF + ' · ' + (parent.get('procurementNo') or notice or ''), note=' · '.join(note))
    out['kospo-g042600002']['note'] += ' · 6건 누계: 에스와이에너지 투찰 5,000t 낙찰 0(회차 미기재)'
    return out
