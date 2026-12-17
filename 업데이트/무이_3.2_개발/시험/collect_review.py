"""13번 폴더 수집신청 제출본(추출 JSON rules_all.json)을 역산해 서로 안 맞는 곳을 찾는다.
사용: collect_review.py <rules_all.json> <xcheck13.json> <out.json>
이름·주소 같은 개인정보는 읽지 않는다. 폴더 이름 끝의 ‘- 이름’은 떼고 적는다.
"""
import json
import re
import sys
from collections import Counter, defaultdict


def num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(',', ''))
    except ValueError:
        return None


def val(cell):
    return cell[0] if isinstance(cell, list) and cell else cell


def close(a, b, tol):
    return a is not None and b is not None and abs(a - b) <= tol


def label(rel):
    parts = rel.replace('\\', '/').split('/')
    company = parts[0] if parts[0] != '수집신청자료' else (parts[1] if len(parts) > 2 else parts[0])
    folder = parts[-2] if len(parts) > 1 else ''
    folder = re.sub(r'^\d+\.\s*', '', folder)
    folder = re.sub(r'\s*-\s*[가-힣]{2,4}(?:\s*외\s*\d+\s*[명인])?\s*$', '', folder)   # 끝의 사람 이름
    folder = re.sub(r'\s*-\s*[가-힣]{2,4}\s*\([^)]*\)\s*$', '', folder)
    name = re.sub(r'\.xls[xm]?$', '', parts[-1])
    name = re.sub(r'^미이용\s*산림바이오매스\s*수집\s*(신고|신청|허가\s*신청)\s*-?\s*', '', name)
    name = re.sub(r'\s*-\s*[가-힣]{2,4}\s*$', '', name)
    return company, (folder.strip() if re.search(r'[시군구]\s|리\s|동\s|산\d', folder) else name.strip())


def main():
    recs = json.load(open(sys.argv[1], encoding='utf8'))
    cross = {e['rel']: e for e in json.load(open(sys.argv[2], encoding='utf8'))}
    out = []
    for e in recs:
        app, sv, tally, qty = e['app'], e['survey'], e['tally'], e['quantity']
        issues = []
        company, folder = label(e['rel'])
        text = json.dumps(e, ensure_ascii=False)
        bad = sorted(set(re.findall(r'#(?:REF|DIV/0|N/A|VALUE|NAME\?|NUM)!?', text)))
        if bad:
            issues.append(('오류값', '칸에 ' + ', '.join(bad) + ' 오류가 남아 있음'))
        ct, cf, bl = num(app.get('collectT')), num(app.get('coniferT')), num(app.get('broadT'))
        cv = num(app.get('collectVol'))
        if None not in (ct, cf, bl) and not close(ct, cf + bl, 0.011):
            issues.append(('신청서', f'수집 중량 합계 {ct:,.2f}톤 ≠ 침엽 {cf:,.2f} + 활엽 {bl:,.2f} (= {cf+bl:,.2f})'))
        tot = sv.get('total') or {}
        tj, to, tr, tu = (num(val(tot.get(k))) for k in ('J', 'O', 'R', 'U'))
        for name, a, b in (('수집 재적', cv, tj), ('수집 중량', ct, to), ('침엽수 중량', cf, tr), ('활엽수 중량', bl, tu)):
            if a is not None and b is not None and not close(a, b, 0.011):
                issues.append(('신청서↔조사서', f'{name}: 신청서 {a:,.2f} ≠ 조사서 계 {b:,.2f}'))
        fells = sv.get('fell') or []
        fa, fc = num(app.get('fellArea')), num(app.get('fellCount'))
        sum_e = sum(num(val(f.get('E'))) or 0 for f in fells)
        sum_h = sum(num(val(f.get('H'))) or 0 for f in fells)
        sum_k = sum(num(val(f.get('K'))) or 0 for f in fells)
        if fells and fa is not None and sum_e and not close(fa, sum_e, 1.01):
            issues.append(('신청서↔조사서', f'벌채면적: 신청서 {fa:,.0f}㎡ ≠ 조사서 벌채예정 합 {sum_e:,.0f}㎡'))
        if fells and fc is not None and sum_h and not close(fc, sum_h, 0.51):
            issues.append(('신청서↔조사서', f'벌채본수: 신청서 {fc:,.0f}본 ≠ 조사서 벌채예정 합 {sum_h:,.0f}본'))
        ca = num(app.get('collectArea'))
        if fa is not None and ca is not None and not close(fa, ca, 1.01):
            issues.append(('신청서', f'수집면적 {ca:,.0f}㎡ ≠ 벌채면적 {fa:,.0f}㎡'))
        # 조사서 벌채예정 ↔ 수량표(시트가 하나이고 벌채 줄도 하나일 때만 곧바로 견준다)
        visible = [q for q in qty if q.get('state') == 'visible']
        clear = '모두베기' in str(app.get('workType') or '') and '솎아' not in str(app.get('workType') or '')
        if len(fells) == 1 and len(visible) == 1 and clear:
            q = visible[0]
            qv, qc = num(q.get('totalVol')), num(q.get('totalCnt'))
            k, h = num(val(fells[0].get('K'))), num(val(fells[0].get('H')))
            if k is not None and qv is not None and not close(k, round(qv, 2), 0.011):
                issues.append(('조사서↔수량표', f'벌채예정 재적: 조사서 {k:,.2f}㎥ ≠ 수량표 총 재적 {qv:,.2f}㎥'))
            if h is not None and qc is not None and not close(h, round(qc), 1.01):
                issues.append(('조사서↔수량표', f'벌채예정 본수: 조사서 {h:,.0f}본 ≠ 수량표 전체본수 {qc:,.0f}본'))
        elif len(fells) == len(visible) and len(fells) > 1 and clear:
            qv = sum(num(q.get('totalVol')) or 0 for q in visible)
            qc = sum(num(q.get('totalCnt')) or 0 for q in visible)
            if sum_k and qv and abs(sum_k - qv) > 0.011 * len(fells) + 0.01:
                issues.append(('조사서↔수량표', f'벌채예정 재적 합: 조사서 {sum_k:,.2f}㎥ ≠ 수량표 합 {qv:,.2f}㎥'))
            if sum_h and qc and abs(sum_h - qc) > 0.51 * len(fells):
                issues.append(('조사서↔수량표', f'벌채예정 본수 합: 조사서 {sum_h:,.0f}본 ≠ 수량표 합 {qc:,.0f}본'))
        # 수량표 보정값 크기
        for q in visible:
            area, plot, per = num(q.get('area')), num(q.get('plot')), num(q.get('volPerHa'))
            tv = num(q.get('totalVol'))
            rows = q.get('rows') or []
            if not rows:
                issues.append(('수량표', f"{q.get('sheet')}: 측정 줄이 없음"))
                continue
            if not plot and len(visible) == 1:
                issues.append(('수량표', f"{q.get('sheet')}: 표준지 면적이 비어 있음"))
            adj = sum(abs(num(q.get(k)) or 0) for k in ('volPerHaAdj', 'totalVolAdj'))
            if per and area and tv is not None:
                raw = (per - (num(q.get('volPerHaAdj')) or 0)) * area
                if raw > 0 and abs(tv - raw) / raw > 0.2:
                    issues.append(('수량표 보정', f"{q.get('sheet')}: 총 재적 {tv:,.2f}㎥가 측정 계산값 {raw:,.2f}㎥와 {abs(tv-raw)/raw*100:.0f}% 차이(보정값이 큼)"))
            blank_species = sum(1 for r in rows if not r.get('species') and (r.get('count') or r.get('dbh')))
            if blank_species:
                issues.append(('수량표', f"{q.get('sheet')}: 수종이 빈 측정 줄 {blank_species}줄"))
        # 원본 대조
        x = cross.get(e['rel'])
        if x:
            for key, name, unit in (('areaIn', '벌채면적', '㎡'), ('volIn', '벌채 재적', '㎥'), ('cntIn', '벌채 본수', '본')):
                if x.get(key) == '못찾음':
                    v = x.get(key[:-2])
                    issues.append(('원본 대조', f'{name} {v:,.2f}{unit}가 같은 폴더의 공문·기초자료 글자에서 안 보임' if isinstance(v, float) else f'{name}가 원본에서 안 보임'))
            if x.get('noIn') is False:
                issues.append(('원본 대조', '벌채 허가번호가 같은 폴더의 공문에서 안 보임'))
        out.append(dict(company=company, folder=folder, date=e.get('date'), month=(e.get('date') or '')[:7],
                        issues=issues, sourceFiles=(x or {}).get('pdfs', 0) + (x or {}).get('books', 0) if x else None))
    json.dump(out, open(sys.argv[3], 'w', encoding='utf8'), ensure_ascii=False, indent=1)
    kinds = Counter(k for r in out for k, _ in r['issues'])
    print('제출본', len(out), '· 문제 없는 것', sum(not r['issues'] for r in out))
    print(kinds.most_common())
    by = defaultdict(Counter)
    for r in out:
        per = 'B(7월 이후)' if (r['month'] or '') >= '2026-07' else 'A(6월 이전)'
        by[per]['건수'] += 1
        for k in {k for k, _ in r['issues']}:
            by[per][k] += 1
    for k, v in sorted(by.items()):
        print(k, dict(v))


main()
