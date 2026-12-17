"""4.0.21: 증명신청 원본 비교 자동 고침(수집신고의 _apply_prior416과 같은 방식).

현장 폴더에 같은 소재지의 기존 증명 작성본 엑셀이 있으면 허가·승인 정보가 다른 칸을 그 값으로 고친다.
- 계측(계량) 수량은 이번 계근 자료 그대로 쓴다. 기존 작성본 값으로 바꾸지 않는다.
- 수집 승인(허가)번호·일자는 가장 최근 변경 공문만 쓴다(1217 기준 1절). 이번 공문이 더 최근이면 기존 값을 쓰지 않고,
  변경 전 수량·면적일 수 있는 칸도 기존 값으로 바꾸지 않는다.
- 침·활엽수 예정량은 빈칸이거나, 기존 값의 합계만 허가수량과 맞을 때 고친다.
"""
import re

from . import independent343, parcel, weigh
from .ledger import Source

LABELS = dict(authority='자치단체', permitNo='벌채 허가(신고)번호', permitDate='벌채 허가(신고)일자', holder='수허가자 또는 매수자',
              purpose='벌채목적', workType='작업종', speciesText='수종', fellingCount='본수(본)', collectAreaM2='수집면적(㎡)',
              logVolume='원목 재적(㎥)', approvalNo='수집 승인번호', approvalDate='수집 승인일자',
              plannedConifer='수집예정량 침엽수(톤)', plannedBroadleaf='수집예정량 활엽수(톤)')
PERMIT = ('authority', 'permitNo', 'permitDate', 'holder', 'purpose', 'workType', 'speciesText')
SCALE = ('fellingCount', 'collectAreaM2', 'logVolume')          # 변경 허가로 달라질 수 있는 칸
BLANK = ('', '-', 'ㅡ', '미확인', '0', '0.0', 'None')


def _date(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return weigh._date(v) or ''


def _clean(key, v):
    """기존 작성본 칸 값을 장부에 넣는 모양으로. 쓸 수 없는 값이면 None."""
    if v is None or str(v).strip() in BLANK or str(v).strip().startswith('#'):
        return None
    if key in ('permitDate', 'approvalDate'):
        d = _date(v)
        return d.replace('-', '.') if d else None
    if key in ('collectAreaM2', 'logVolume', 'plannedConifer', 'plannedBroadleaf', 'fellingCount'):
        n = weigh._num(v)
        if n is None or n < 0 or (n == 0 and not key.startswith('planned')):
            return None
        return int(round(n)) if key == 'fellingCount' else float(n)
    if key in ('authority', 'holder'):
        t = re.sub(r'\s+', '', str(v))
        return None if re.search(r'[*＊○●□]', t) else t
    return ' '.join(str(v).split())


def _form(key, v):
    """같은 값인지 볼 때 쓰는 모양."""
    if v in (None, ''):
        return ''
    if key in ('permitDate', 'approvalDate'):
        return _date(v) or str(v)
    if key == 'collectAreaM2':
        return '%.1f' % float(v)
    if key in ('logVolume', 'plannedConifer', 'plannedBroadleaf'):
        return '%.2f' % float(v)
    if key == 'purpose':
        return '·'.join(sorted(x for x in re.split(r'[·ㆍ,]', parcel.compact(str(v))) if x))
    if key in ('permitNo', 'approvalNo'):
        return re.sub(r'[\s제호]', '', str(v)).replace('–', '-').replace('—', '-')
    if key == 'speciesText':
        return ','.join(x for x in re.split(r'[,·ㆍ/]', parcel.compact(str(v))) if x)
    return parcel.compact(str(v))


def _priors(case):
    """같은 소재지의 기존 증명 작성본. 승인일자가 가장 최근인 것부터."""
    found = []
    for d in getattr(case, 'review40', None) or []:
        try:
            if independent343.output_kind(d) != 'cert' or not getattr(d, 'sheets', None):
                continue
            prior = independent343._read(d, 'cert')
            theirs = parcel.parse(str((prior.get('site') or ('',))[0] or ''))
            if not (theirs and case.parcel and parcel.same(theirs, case.parcel)):
                case.L.note(f'{d.name}은 소재지가 달라 원본 비교 고침에 쓰지 않았습니다.', '대조')
                continue
        except Exception:  # noqa: BLE001
            continue
        found.append((_date((prior.get('approvalDate') or ('',))[0]), d.name, d, prior))
    found.sort(key=lambda x: x[:2], reverse=True)
    return found


def apply(case):
    L = case.L
    case.prior416 = []
    case.kept421 = []
    found = _priors(case)
    if not found:
        return
    when, _name, doc, prior = found[0]

    def theirs(key):
        v, ref = prior.get(key) or (None, '')
        return _clean(key, v), ref

    def write(key):
        value, ref = theirs(key)
        cur = L.get(key)
        if value is None or _form(key, cur) == _form(key, value):
            return
        fact = L.put(key, value, LABELS[key], Source(doc.name, ref, sha256=doc.sha256), status='기존작성본',
                     note=f'원본 비교: 자동 값 ‘{cur if cur not in (None, "") else "빈칸"}’ 대신 기존 작성본 값', override=True)
        fact.need = ''
        case.prior416.append(dict(key=key, label=LABELS[key], old='' if cur is None else str(cur), new=str(value), file=doc.name))

    def keep(key, why):
        value, _ref = theirs(key)
        cur = L.get(key)
        if value is not None and _form(key, cur) != _form(key, value):
            case.kept421.append(dict(key=key, label=LABELS[key], now='' if cur is None else str(cur), old=str(value), why=why, file=doc.name))

    for key in PERMIT:
        write(key)
    ours = _date(L.get('approvalDate'))
    newer = bool(ours and when and ours > when and L.get('approvalNo'))
    if newer:
        why = f'이번 수집허가 공문({ours.replace("-", ".")})이 기존 작성본({when.replace("-", ".")})보다 최근'
        for key in ('approvalNo', 'approvalDate', *SCALE, 'plannedConifer', 'plannedBroadleaf'):
            keep(key, why)
    else:
        for key in ('approvalNo', 'approvalDate', *SCALE):
            write(key)
        pair = [theirs(k)[0] for k in ('plannedConifer', 'plannedBroadleaf')]
        mine = [L.get(k) for k in ('plannedConifer', 'plannedBroadleaf')]
        total = L.get('approvedTotal')
        if None not in pair and sum(pair) > 0:
            fits = lambda p: total is None or abs(sum(p) - total) <= 0.0151
            if None in mine or (not fits(mine) and fits(pair)):
                write('plannedConifer')
                write('plannedBroadleaf')
                if total is None:
                    L.put('approvedTotal', round(sum(pair), 2), '기존 작성본 수집예정량(톤)',
                          Source(doc.name, theirs('plannedConifer')[1], sha256=doc.sha256), status='기존작성본', override=True)
                    L.facts['approvedTotal'].need = ''
                case.blocking = [b for b in case.blocking if not b.startswith('실계근량까지 집계했습니다')]
            else:
                for key in ('plannedConifer', 'plannedBroadleaf'):
                    keep(key, '허가증 수종별 수량을 그대로 씀')
    if case.prior416:
        L.note(f"{doc.name}과 다른 {len(case.prior416)}칸({', '.join(x['label'] for x in case.prior416)})을 기존 작성본 값으로 고쳤습니다.", '선택')
    if case.kept421:
        L.note(f"{doc.name}과 다르지만 이번 자료 값을 둔 {len(case.kept421)}칸: "
               + ', '.join(f"{x['label']}({x['why']})" for x in case.kept421), '대조')
