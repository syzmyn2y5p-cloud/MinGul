"""공문 우선 처리. 벌채 범위와 수집 승인 범위, 원산출과 확정값을 분리한다."""
import re
from collections import defaultdict
from decimal import Decimal

from . import parcel
from .ledger import Source

_LABEL = {'acceptCount': ('벌채 본수', '본'), 'acceptVolume': ('벌채재적', '㎥'),
          'acceptCollectVolume': ('수집 승인 재적', '㎥'), 'acceptCollectT': ('수집 승인 중량', 't')}
_NUMBER = r'(?:[1-9]\d{0,2}(?:,\d{3})+|\d+)(?:\.\d+)?'
_VOLUME = r'(?:㎥|m³|m3|m\^3|세제곱미터|입방미터)'
_MASS = r'(?:kg|㎏|킬로그램|톤|ton|t)'
_UNIT = rf'(?:{_VOLUME}|{_MASS}|본)'
_LABELLED = re.compile(
    rf'(?P<label>(?:입목)?벌채(?:예정|허가|신고|대상)?(?:본수|재적|수량|량)|'
    rf'수집(?:예정|신고수리|허가|신고|승인|수리)?(?:수량|재적|중량|물량|량)|'
    rf'(?:(?<![가-힣])|(?<=증)|(?<=본)|(?<=수리))(?:본수|재적|승인량|승인수량|승인중량|승인재적))'
    rf'[:：=]?[\[(]?(?P<head>{_UNIT})?[\])]?[:：=]?(?:합계|총계|총|계)?[:：=]?'
    rf'(?P<value>{_NUMBER})(?P<unit>{_UNIT})?', re.I)
_PAIR = re.compile(rf'[,·/·•(]?(?P<value>{_NUMBER})(?P<unit>{_UNIT})', re.I)
_NEG = re.compile(r'잔존|잔류|존치|제외|미벌채|표준지|ha당|헥타르당|평균|표본|산림축적|현존|조림|벌채전|이전|참고|당초|기존|변경전|종전|신청취소', re.I)
_FORM = re.compile('신고수리|신고를수리|허가증|허가서|허가통지|수집승인|벌채수량|벌채본수|벌채재적|벌채량|승인통보')
_DESIGN = re.compile('조사야장|벌채예정수량조사서|조사결과서|표준지재적조서|벌채대상지일반현황')
_SUB = re.compile(r'(?<![\d-])(\d{1,3}-\d{1,3}-\d{1,3})(?![\d-])')


def _tight(text):
    return re.sub(r'\s+', '', text or '').replace('（', '(').replace('）', ')').replace('：', ':')


def _field(label, raw, unit, collect):
    v = Decimal(raw.replace(',', ''))
    if unit == '본':
        if collect or '재적' in label or v != int(v):
            return
        return 'acceptCount', int(v)
    if re.fullmatch(_VOLUME, unit, re.I):
        if '본수' not in label and '중량' not in label:
            return ('acceptCollectVolume' if collect else 'acceptVolume'), float(v)
    elif collect and '재적' not in label and re.fullmatch(_MASS, unit, re.I):
        if unit.lower() in ('kg', '㎏', '킬로그램'):
            v /= 1000
        return 'acceptCollectT', float(v)


def _amounts(text):
    """본문 단위 또는 표 제목 단위가 명시된 값만 뽑는다."""
    # 면허세 안내문(‘재적 500m3 미만 - 9,000원’)의 숫자는 이 현장 수량이 아니다
    text = '\n'.join(x for x in str(text).splitlines() if not re.search(r'\d(?:㎥|m3|m³)?(?:미만|이상|이하|초과).{0,12}[\d,]+원', _tight(x)))
    body = _tight(text)
    collection_page = bool(re.search('미이용산림바이오매스|수집(?:신고|수리|허가|승인)', body))
    for line in text.splitlines():
        line = _tight(line)
        if not line:
            continue
        # ㎡/m²와 ㎥를 혼동하거나 정정 전 값을 함께 쓰지 않는다.
        if '변경후' in line:
            line = line.rsplit('변경후', 1)[1]
        elif '변경전' in line or '→' in line:
            continue
        sub = _SUB.search(line)
        for m in _LABELLED.finditer(line):
            before, after = line[:m.start()], line[m.end():]
            if _NEG.search(before[-10:]) or re.match(r'(?:/ha|당|이하|이상|이내|미만|초과|내외|까지)', after, re.I):
                continue
            if re.search('소나무|참나무|편백|낙엽송|침엽수|활엽수|소계', before[-10:]) and not re.search('합계|총계', before[-6:]):
                continue
            label = m['label']
            if label.startswith('승인') and not collection_page:
                continue
            collect = label.startswith(('수집', '승인'))
            if label in ('본수', '재적') and (not _FORM.search(body) or collection_page):
                continue
            unit = m['unit'] or m['head']
            if (not m['unit'] and re.match(r'^[.,]\d',after)):
                continue
            if not unit or (m['unit'] and m['head'] and m['unit'] != m['head']):
                continue
            values = [(label, m['value'], unit)]
            pair = _PAIR.match(after)
            if pair and label.endswith(('량', '수량')):
                values.append((label, pair['value'], pair['unit']))
            for args in values:
                parsed = _field(*args, collect)
                if parsed:
                    yield (*parsed, sub[1] if sub else '', m.group() + (pair.group() if pair else ''))
    # 단위가 적힌 2열 수리증. 좌우 순서가 뒤집힌 서식도 같은 규칙으로 대조한다.
    head = re.search(rf'((?:벌채)?본수\(본\)(?:벌채)?재적\({_VOLUME}\)|'
                     rf'(?:벌채)?재적\({_VOLUME}\)(?:벌채)?본수\(본\))', body, re.I)
    if head and not collection_page and not re.search('잔존본수|표준지|ha당', body, re.I):
        for row in re.finditer(rf'^\s*(?:합계|총계|계)[:：]?\s*({_NUMBER})[ \t|]+({_NUMBER})\s*$', text, re.M):
            n, v = row[1], row[2]
            if head[1].index('본수') > head[1].index('재적'):
                n, v = v, n
            if '.' not in n:
                yield 'acceptCount', int(n.replace(',', '')), '', row.group().strip()
                yield 'acceptVolume', float(v.replace(',', '')), '', row.group().strip()


def _block(case, text):
    case.L.note(text, '충돌')
    if text not in case.blocking:
        case.blocking.append(text)


def _put(case, key, value, label, src, note='공문 우선'):
    f = case.L.fact(key, label)
    if f.value is not None and f.value != value:
        previous = (f.value, f.sources[0] if f.sources else None)
        if previous not in f.alternatives:
            f.alternatives.append(previous)
    if not f.sources or f.sources[0] != src or f.value != value or f.status != '확인':
        case.L.put(key, value, label, src, note=note, override=True)



def _review_ocr_total(doc):
    """수리증 수종별 재적의 열과 합계행이 일치할 때만 독립 확인으로 쓴다."""
    totals=set()
    for page, levels in (getattr(doc,'ocr_layout',{}) or {}).items():
        for scan in levels.values():
            if not isinstance(scan, dict):
                continue
            text=_tight(scan.get('text'))
            if not re.search(r'신고수리|신고를수리|허가증',text) or '신청수량' not in text:
                continue
            words=[w for w in scan.get('words',[]) if isinstance(w,(list,tuple)) and len(w)>=6 and isinstance(w[4],str)]
            for item in words:
                if item[4] not in ('합계','총계'):
                    continue
                x,y,w,h=item[:4]
                rows=[word for word in words if word[0]>x+w and abs(word[1]-y)<h*.6
                      and re.fullmatch(r'[\d,.]+m[³3,\x27]',word[4])]
                if len(rows)!=1:
                    continue
                cx=rows[0][0]+rows[0][2]/2
                values=defaultdict(list)
                for word in words:
                    if (abs(word[0]+word[2]/2-cx)<h*3.1 and word[1]<y-h and
                            re.fullmatch(r'[\d,.]+(?:m[³3,\x27])?',word[4])):
                        values[word[5]].append(word)
                amounts=[]
                for row in values.values():
                    t=''.join(r[4] for r in sorted(row))
                    if re.fullmatch(r'\d+\.\d+m[³3,\x27]',t):
                        amounts.append(Decimal(t[:-2]))
                total=rows[0][4][:-2].replace(',','')
                if len(amounts)>=2 and re.fullmatch(r'\d+\.\d+',total) and Decimal(total)==sum(amounts):
                    totals.add((float(total),int(page)+1))
    return totals


def _receipt_pairs(doc, index, text, original):
    """Read stacked 신청수량 cells such as 123㎥(1,234본) on a scanned 수리증.

    Windows OCR frequently renders the superscript as punctuation and commas
    as dots or bars. Use only two matching, spatially distinct printed cells
    with a legible 본 label. For a damaged volume unit, additionally require a
    corresponding design volume that agrees to the precision of the print.
    """
    if (not re.search(r'신고수리증|신고를수리|벌채허가증',text)
            or '수종' not in text or '소계' not in text
            or not re.search(r'신청수[량략]|신청수[가-힣]수[량랑랄]',text)
            or '수집허가' in text or '변경전' in text):
        return
    layouts = (getattr(doc,'ocr_layout',{}) or {}).get(str(index),{})
    for page in layouts.values():
        if not isinstance(page,dict):
            continue
        words=[(x,y+h/2,w,h,_tight(t)) for x,y,w,h,t,*_ in page.get('words',[]) if h and t]
        evidence={}
        for x,y,w,h,name in words:
            if name not in ('소계','합계','총계'):
                continue
            # Only the 신청수량 column immediately to the right of the label.
            row=''.join(t for xx,yy,ww,hh,t in sorted(words)
                        if x+w*.9 <= xx < x+w+12*h and abs(y-yy) < .55*h)
            match=re.fullmatch(rf'({_NUMBER})([^0-9(),./]{{1,4}})\((\d{{1,3}}(?:[,|.]\d{{3}})+|\d+)본\)',row)
            if not match or re.search('kg|㎏|㎡|²|톤|ha|평',match[2],re.I):
                continue
            vol=Decimal(match[1].replace(',',''))
            num=int(re.sub(r'[,|.]','',match[3]))
            if vol>0 and num>0:
                evidence.setdefault(name,[]).append((vol,num,match[2],y))
        total=evidence.get('합계',[])+evidence.get('총계',[])
        if len(total)!=1 or len(evidence.get('소계',[]))!=1:
            continue
        volume,count,unit,y=total[0]
        subtotal=evidence['소계'][0]
        if subtotal[:2]!=(volume,count) or subtotal[3]>=y:
            continue
        desc='신고수리증 신청수량 소계·합계 일치'
        yield 'acceptCount',count,'',f'{desc} · {count:,}본'
        explicit=any(re.fullmatch(_VOLUME,u,re.I) for u in (unit,subtotal[2]))
        design=original.get('fellingVolume')
        if not explicit:
            if not isinstance(design,(int,float)) or abs(volume-Decimal(str(design)))>Decimal(1).scaleb(volume.as_tuple().exponent)/2:
                continue
            desc+=' · 재적 단위는 기초자료 정밀값으로 확인'
        yield 'acceptVolume',float(volume),'',f'{desc} · {volume:,}㎥'


def _inked(crop, bounds):
    """OCR에서 글자로 읽지 못한 표시의 외곽만 있는 빈 사각형을 제외한다."""
    left, top, right, bottom = bounds
    width, height = right-left, bottom-top
    if min(width, height) < 5:
        return True
    dx, dy = max(1, width//4), max(1, height//4)
    center = crop.crop((left+dx, top+dy, right-dx, bottom-dy))
    if center.histogram()[255] >= max(2, min(width,height)//5):
        return True
    # 주석으로 그린 ○는 인정하고 네 꼭짓점이 모두 닫힌 빈 사각형은 제외한다.
    dx, dy = max(1, width//10), max(1, height//10)
    return not all(crop.crop((x, y, x+dx, y+dy)).getbbox()
                   for x in (left, right-dx) for y in (top, bottom-dy))


def _purpose_mark(case, designs):
    """체크 표시가 OCR에서 누락되는 5칸 벌채목적 서식의 보조 판독."""
    from . import readers
    for doc in designs:
        if getattr(doc,'suffix','')!='.pdf':
            continue
        for page, levels in (getattr(doc,'ocr_layout',{}) or {}).items():
            for dpi, scan in levels.items():
                if not isinstance(scan, dict) or not scan.get('w') or not scan.get('h'):
                    continue
                text=_tight(scan.get('text'))
                if '벌채목적' not in text or '예정수량조사서' not in text:
                    continue
                words=[w for w in scan.get('words',[]) if isinstance(w,(list,tuple)) and len(w)>=6 and isinstance(w[4],str)]
                first=next((w for w in words if w[4]=='수확'),None)
                if not first or not first[3]:
                    continue
                x,y,w,h=first[:4]
                row={word[4]:word for word in words if abs(word[1]-y)<h*.6}
                if not all(field in row for field in ('수종갱신','피해목','기타')):
                    continue
                left=x+w/2
                step=(row['수종갱신'][0]+row['수종갱신'][2]/2-left)/2
                if (step<5*h or step>13*h or abs(row['기타'][0]-left-step*4)>step*.4
                        or abs(row['피해목'][0]-left-step*3)>step*.4):
                    continue
                if not str(dpi).isdigit() or not 80<=int(dpi)<=400:
                    continue
                try:
                    image=readers.render_page(doc.path,int(page),int(dpi))
                except (ValueError,OSError,RuntimeError):
                    continue
                marked=[]
                with image:
                    if image.size!=(scan['w'],scan['h']):
                        continue
                    for j in range(5):
                        mid=left+step*j
                        box=(round(mid-step*.24),round(y+h*1.95),round(mid+step*.24),round(y+h*3.65))
                        crop=image.crop(box).convert('L').point(lambda v:255 if v<130 else 0)
                        bounds=crop.getbbox()
                        if bounds:
                            l,t,r,b=bounds
                            if h*.25<=r-l<=h*1.75 and h*.38<=b-t<=h*1.5 and crop.histogram()[255]>=h and _inked(crop,bounds):
                                marked.append(j)
                if len(marked)==1:
                    label=('수확','숲가꾸기','수종갱신','피해목 벌채','기타 벌채')[marked[0]]
                    src=Source(doc.name,f'{int(page)+1}쪽 벌채예정수량조사서 벌채목적 체크 위치',sha256=doc.sha256)
                    f=case.L.put('surveyPurposeMark',label,'기초자료 벌채목적 표시',src, status='판독')
                    if f.alternatives:
                        _block(case,'조사서 벌채목적 체크 표시가 서로 다릅니다. 소반별 기준을 확인하세요.')
                    break

def read_letters(case, permits, designs=()):
    L = case.L
    case.official_details = {}
    case.original_felling = {k:L.get(k) for k in ('fellingVolume','fellingCount')}
    _purpose_mark(case, designs)
    found = defaultdict(list)
    for doc in permits:
        if (getattr(doc, 'subtype', '') == 'holder_fragment' or not getattr(doc, 'in_scope', True)
                or getattr(doc, 'wrong_round', False)):
            continue
        verified=_review_ocr_total(doc)
        for index, page in enumerate(doc.all_page_texts()):
            body = _tight(page)
            if not body or _DESIGN.search(body[:150]):
                continue
            addresses = [p for row in page.splitlines() if re.search('소재지|대상지|벌채지', _tight(row))
                         for p in parcel.find_all(row)]
            if (not getattr(doc, 'user_selected', False) and case.parcel and addresses
                    and not any(parcel.same(p,case.parcel) for p in addresses)):
                continue
            def add(key, value, sub, excerpt):
                src = Source(doc.name, f'{index+1}쪽 {_LABEL[key][0]}', excerpt[:90], doc.sha256)
                found[key, sub].append((value, src))
            for item in _amounts(page):
                add(*item)
            for item in _receipt_pairs(doc,index,body,case.original_felling):
                add(*item)
            # Windows OCR의 ㎥가 m' 또는 m,로 깨질 때는 동일 재적의 독립 근거가 필수.
            for m in re.finditer(rf"벌채(?:수량|재적|량):?({_NUMBER})m[',]", body):
                v = float(m[1].replace(',', ''))
                other=next((p for value,p in verified if abs(value-v)<1e-6),None)
                if other:
                    add('acceptVolume',v,'',m[0]+f' · {other}쪽 수리증 수종별 재적합·총계 일치')
                else:
                    L.note(f'{doc.name} {index+1}쪽 벌채재적 단위 판독이 불명확합니다. 원문을 확인하세요.', '판독')
    for (key, sub), values in found.items():
        label, unit = _LABEL[key]
        if len({x for x,_ in values}) > 1:
            from .official344 import newest
            filtered = newest(permits,values)
            if len(filtered) < len(values):
                L.note(f'{label} · 변경 이전 공문과 구분해 해당 수량이 표시된 최근 시행 자료를 적용했습니다.','근거')
                values=filtered
        v, src = values[0]
        if len({x for x,_ in values}) > 1:
            record = f'{key}.{sub}' if sub else key
            for value, s in values:
                L.put(record,value,label,s)
            L.conflict(record, '현장·소반·차수와 최종 변경 공문을 확인하세요.')
            _block(case, f'공문 {sub} {label} 값이 다릅니다. ' + ' / '.join(f'{x:,}{unit} · {s.label()}' for x,s in values))
            continue
        if sub:
            case.official_details[sub,key] = (v,src)
        else:
            _put(case, key, v, label, src)
            for _, other in values[1:]:
                L.put(key,v,label,other)
    for key, (label, unit) in _LABEL.items():
        f = L.facts.get(key)
        if (key,'') not in found and f and f.alternatives:
            L.conflict(key,'공문·수리증 상이. 최종 공문 원문 확인 필요')
            _block(case,f'공문·수리증 {label} 복수 값 확인 필요')
        if key in ('acceptCount','acceptVolume') and L.get(key) is None and case.comps:
            values = [case.official_details.get((cp['label'],key)) for cp in case.comps]
            if all(values) and not L.get(key) and (not f or f.status != '충돌'):
                total = sum(Decimal(str(x[0])) for x in values)
                L.put(key,float(total),label,values[0][1],note='공문 소반별 명시값 합계',status='계산')


def apply_detail(case, cp):
    for key, attr, origin, suffix in (('acceptCount','officialCount','countFrom','count'),
                                      ('acceptVolume','officialVolume','volumeFrom','volume')):
        pair = getattr(case,'official_details',{}).get((cp['label'],key))
        if not pair:
            continue
        value, src = pair
        cp[attr], cp[origin] = value, '공문 소반별'
        _put(case, f'comp.{cp["label"]}.{suffix}', value, _LABEL[key][0], src)


def enforce(case):
    """신청서 합계에는 공문을 쓴다. 소반의 배분 근거가 없으면 불일치와 원행을 남긴다."""
    L = case.L
    for cp in case.comps:
        apply_detail(case,cp)
    for key, target, attr, origin, suffix in (
            ('acceptCount','fellingCount','officialCount','countFrom','count'),
            ('acceptVolume','fellingVolume','officialVolume','volumeFrom','volume')):
        label,unit = _LABEL[key]
        v = L.get(key)
        if v is None:
            continue
        src = L.facts[key].sources[0]
        old = getattr(case, 'original_felling', {}).get(target)
        if old is None:
            old = L.get(target)
        if isinstance(old, str):
            try:
                old=float(old.replace(',',''))
            except ValueError:
                old=None
        if isinstance(old, (int,float)) and abs(old-v)>1e-6:
            msg = f'기초자료 {old:,}{unit} · 공문 {v:,}{unit} · 차이 {Decimal(str(v))-Decimal(str(old)):+,}{unit}'
            L.note(f'{label} 공문 우선 · {msg} · {src.label()}','검산')
            row = ('공문 우선 · '+label,msg,src.label())
            if row not in case.checks:
                case.checks.append(row)
        _put(case,target,v,label,src)
        if case.comps and not case.multi:
            cp=case.comps[0]
            cp[attr],cp[origin]=v,'공문'
            if suffix=='count' and not cp.get('thin'):
                cp['standCountOfficial']=v
            _put(case,f'comp.{cp["label"]}.{suffix}',v,label,src)
        elif case.multi:
            values=[cp.get(attr) for cp in case.comps]
            if not all(isinstance(x,(int,float)) for x in values) or abs(sum(values)-v)>=.005:
                _block(case,f'{label} 공문 합계 {v:,}{unit} 우선 · 소반별 수량을 임의로 나누지 않았습니다. 세부 근거 확인 필요.')


_PINE = re.compile(r'(?:소나무)?재선충(?:병)?(?:피해(?:목|소나무|지)|감염목|방제(?:사업|벌채|공사|작업)|제거사업)')
_FIRE = re.compile(r'산불(?:로인한)?피해(?:목|지(?:복구|벌채|정리|복원)|고사목)')
_EXCLUDE = re.compile(r'(?:법률|특별법|반출금지|의거|유의사항|준수사항|이동제한|예방수칙|방제계획서|증명서발급|방지대책)')
_PLAIN = re.compile(r'(?:벌채목적|사업명|사업종류|작업명|사업구분|☑|☒|■|\[[√✔✓vV]\]):?(수확|숲가꾸기|솎아베기|일반벌채|수종갱신|산지전용)(?![가-힣]*피해목)')
_NEGATE = re.compile(r'(?:산불(?:로인한)?피해(?:목|지)?|(?:소나무)?재선충(?:병)?(?:방제(?:사업)?|피해목|감염목)?)'
                    r'(?:대상|피해|사업|해당|여부|지역|현장|지|은|는|을|를|[.():_-])*(?:제외|해당없|아님|미해당|비해당|없음|부$|아니오|[xX×])')


_BLANK = re.compile(r'\[\]|［］|【】|[□☐▢▫口]')
_CHOICE = (r'수종전환|수종갱신|갱신벌채|수확(?:벌채)?|산지전용|산지일시사용|산지개발|숲가꾸기|솎아베기|간벌|'
           r'산림병해충방제|(?:소나무)?재선충(?:병)?(?:방제(?:사업)?|피해목|감염목)?|산불(?:로인한)?피해(?:목|지)?|'
           r'도시숲(?:[·ㆍ∙]생활숲[·ㆍ∙]가로수)?|생활숲|가로수|풍해(?:[·ㆍ∙]수해[·ㆍ∙]설해피해목)?|설해|수해피해목|기타(?:벌채)?')
_UNCHECKED = re.compile(r'□(?:' + _CHOICE + ')')
_TRAILING = re.compile(r'(?:' + _CHOICE + r')□')


def purpose_text(text):
    lines=[]
    for row in text.splitlines():
        t=_tight(row)
        if _EXCLUDE.search(t) and re.search('산불|재선충',t):
            continue
        # 빈 칸이 인쇄된 선택지에 붙은 경우를 포함한다. ‘벌채목적’과 다음 단어가 붙지 않게 경계를 남긴다.
        if _BLANK.search(t):
            t=_BLANK.sub('□',t)
            if t.endswith('□') and not re.search(r'[☑☒■]|\[[√✓✔∨vV]\]',t):
                t=_TRAILING.sub('□',t)
            t=_UNCHECKED.sub('□',t)
        t=_NEGATE.sub('',t)
        lines.append(t)
    return '\n'.join(lines)


def project(case, permits, designs):
    """일반 안내문과 해제·제외 문구는 현장 구분의 근거가 되지 않는다."""
    resolved=getattr(case,'official344',{}).get('purpose')
    if resolved:
        case.fire_damage=resolved=='산불 피해목'
        case.pine_wilt=getattr(case,'_pine344',False)
        for active,key,label in ((case.fire_damage,'fireDamage','산불 피해목'),(case.pine_wilt,'pineWilt','재선충 사업')):
            if active:
                _put(case,key,'대상',label,case._sources344['purpose'],'공문의 사업 구분')
        case.main_rule=None
        return
    hits=defaultdict(list)
    for docs, rank in ((permits, 3),(designs, 2)):
        for doc in docs:
            if not getattr(doc,'in_scope',True) or getattr(doc,'subtype','')=='holder_fragment':
                continue
            entries=[(f'{i+1}쪽', t) for i,t in enumerate(doc.all_page_texts())]
            for name,sheet in (getattr(doc,'sheets',None) or {}).items():
                if re.search('집계표|수량표|계수표|대비표',name):
                    continue
                for ref, cell in sheet['cells'].items():
                    if isinstance(cell[0],str) and re.search('재선충|산불',cell[0]):
                        entries.append((f'{name}!{ref}',cell[0]))
            entries.append(('파일명',doc.name))
            for loc, raw in entries:
                body=purpose_text(raw)
                for line in body.splitlines():
                    if re.search('예시|보기용|공통사항|방제특별법|반출금지',line):
                        continue
                    where = 1 if loc=='파일명' else rank
                    mark = re.search(r'(?:사업명|사업종류|작업명|벌채목적|사업구분|☑|☒|■|\[[√✔✓vV]\]):?(?:소나무)?(재선충(?:병)?(?:방제)?|산불피해목?)',line)
                    normal=_PLAIN.search(line)
                    if normal and not re.search('수확숲가꾸기|숲가꾸기수종갱신|수종갱신피해목',line):
                        hits['none'].append((where,Source(doc.name,f'{loc} {normal[0]}',sha256=doc.sha256)))
                    for key,pat in (('pine',_PINE),('all',_FIRE)):
                        m=pat.search(line)
                        if mark and (('재선충' in mark[1])==(key=='pine')):
                            m=mark
                        if key=='pine' and loc=='파일명' and not m:
                            m=re.search(r'재선충(?:병)?(?:방제)?(?=[)._\-]|$)',line)
                        if m and not re.search('예방|확산방지|제외|아님|비해당|특별법',line[max(0,m.start()-5):m.end()+6]):
                            hits[key].append((where,Source(doc.name,f'{loc} {m[0]}',sha256=doc.sha256)))
    case.fire_damage = case.pine_wilt = False
    for rule, attr, key, title in (('pine','pine_wilt','pineWilt','재선충 사업 근거'),('all','fire_damage','fireDamage','산불 피해목 근거')):
        if not hits[rule]:
            continue
        rank,src=max(hits[rule],key=lambda x:x[0])
        normal=max((r for r,_ in hits['none']),default=0)
        if normal>=rank:
            _block(case,f'일반 벌채와 {title}가 함께 나타납니다. 사업명과 소반을 확인하세요. · {src.label()}')
            continue
        if rank==1:
            case.L.note(f'{title}가 파일명에만 있습니다. 원문 사업명을 확인하세요. · {src.label()}','판독')
        setattr(case,attr,True)
        _put(case,key,'대상',title,src,'사업명·현장 구분 확인')
    if hasattr(case,'main_rule'):
        case.main_rule=None


def update_purpose(case):
    if case.fire_damage != case.pine_wilt:
        key, purpose=('fireDamage','산불 피해목') if case.fire_damage else ('pineWilt','산림병해충 방제')
        previous = str(case.L.get('purpose') or '')
        if purpose=='산림병해충 방제' and previous=='수종갱신':
            purpose='수종갱신 · 산림병해충 방제'      # 4.0.21: 재선충 피해지를 베고 다른 수종을 심는 사업은 둘 다 표시(김제 제출본)
        if purpose not in previous:
            _put(case,'purpose',purpose,'벌채목적',case.L.facts[key].sources[0],'현장 사업명 우선')


def _approved_cell(case, sheet, ref, value, key):
    old, formula = sheet.read(ref)
    case.L.target(key, f'{sheet.name}!{ref}')
    if formula:
        case.L.note(f'{sheet.name}!{ref} · 공문값 {value:,} 적용 전 계산식 {formula}', '산식')
    sheet.set(ref,value,exact=True)


def fit(case, book, q, volume, count, label):
    """공문에 근거한 합계만 적용한다. 표준지 행·ha당 산식에 보정량을 더하지 않는다."""
    from . import formula
    from .xlsxbook import parse_ref
    result={'count':False, 'volume':False}
    ctx=formula.Context(book)
    for field,ref,target,unit,key in (('volume','K58',volume,'㎥','acceptVolume'),('count','K59',count,'본','acceptCount')):
        if target is None:
            continue
        cell=case._qref(q,ref)
        try:
            raw=ctx.value(q.name,*parse_ref(cell))
        except (ValueError,TypeError,ArithmeticError,KeyError):
            raw=None
        if field=='count' and int(target)!=target:
            continue
        # 공문에 소반별 표기가 없으면 해당 소반의 확인된 기초자료를 참조한다.
        source = key if not case.multi and case.L.get(key) is not None else ('felling'+field.title())
        if case.multi:
            cp=next((x for x in case.comps if x.get('sheet')==q.name),None)
            if cp:
                source='comp.'+cp['label']+'.'+field
        desc='공문' if source in _LABEL else '소반·기초자료'
        title='본수' if field=='count' else '재적'
        if isinstance(raw,(int,float)):
            delta=target-raw
            how=f'표준지 산출 {raw:,.4f}{unit} · {desc} {target:,}{unit} · 차이 {delta:+,.4f}{unit}'
            case.checks.append((f'{label} {title} 대조',f'{target:,}{unit}',how))
            if abs(delta)>1e-7:
                case.adjusts.append(dict(item=f'{label} {title}',raw=raw,official=target,cell=f'{q.name}!{cell}',note=how,unit=unit))
                case.L.note(f'{label} {title} 대조 · {how}', '검산')
                if raw>0 and abs(delta)>raw*.20:
                    if field=='count':
                        # 4.0.4 (밍굴 12-16 07:39 "다시 물어보지 않게"): 본수는 공문(신고수리증) 값이 기준이고 수량표 칸에도 그 값을 둔다.
                        # 표준지 추계 본수와 다른 것은 표본 조사의 성격이므로 제출 보류로 묻지 않는다. 재적 차이는 그대로 확인한다.
                        case.L.note(f'{label} 전체본수: 표준지 추계 {raw:,.0f}본과 {desc} {target:,}본이 달라 {desc} 값을 적었습니다(자동 판단).', '자동')
                    else:
                        _block(case,f'{label} {title} 표준지 산출과 차이가 큽니다. 면적과 측정행을 확인하세요. · {how}')
        if not isinstance(raw,(int,float)) or abs(raw-target)>1e-7:
            _approved_cell(case,q,cell,target,source)
        result[field]=True
        result['raw'+field.title()]=raw
        result['official'+field.title()]=target
    case.fits[q.name]=result
    return result


def write(case,book):
    """벌채 총계는 승인 근거를 따른다. 수집량은 별도의 명시값이 있을 때만 대조한다."""
    L=case.L
    s,a=book['미이용예정수량조사서'],book['허가신청서']
    for key,col,attr in (('acceptCount','H','officialCount'),('acceptVolume','K','officialVolume')):
        v=L.get(key)
        if v is None:
            continue
        if case.multi:
            vals=[cp.get(attr) for cp in case.comps]
            if None in vals or abs(sum(vals)-v)>=.005:
                _approved_cell(case,s,col+str(case.srow(20)),v,key)
        elif not case.fits.get(case.qsheets[0],{}).get('count' if col=='H' else 'volume'):
            _approved_cell(case,s,col+str(case.srow(17)),v,key)
    if case.pending_quantity or case.incomplete_species or case.ambiguous_scope:
        return
    if any(L.get(k) is not None for k in ('acceptCollectVolume','acceptCollectT')):
        book.recalc()
        for key,ref in (('acceptCollectVolume','E29'),('acceptCollectT','H29')):
            v=L.get(key)
            if v is not None:
                prior=a.read(ref)[0]
                if not isinstance(prior,(int,float)) or abs(v-prior)>.005:
                    _approved_cell(case,a,ref,v,key)


def verify(case,book,bad):
    L=case.L
    s,a=book['미이용예정수량조사서'],book['허가신청서']
    for key, col, stat in (('acceptCount','H','fellingCount'),('acceptVolume','K','fellingVolume'),
                           ('acceptCollectVolume','J','collectVolume'),('acceptCollectT','O','collectTotalT')):
        value=L.get(key)
        if value is None:
            continue
        label,unit=_LABEL[key]
        source=L.facts[key].sources[0].label()
        collect=key.startswith('acceptCollect')
        ref=col+str(case.srow(31 if collect else 20))
        cells=[(s,ref)]
        if key=='acceptCount': cells.append((a,'J24'))
        if collect:
            cells.append((a,'E29' if col=='J' else 'H29'))
            case.stats['approvedTotalT' if col=='O' else 'approvedVolume']=value
            case.stats['calculatedTotalT' if col=='O' else 'calculatedVolume']=case.stats.get(stat)
        case.stats[stat]=value
        case.checks.append((label+' · 공문 우선', f'{value:,}{unit}', source))
        for sh,where in cells:
            raw=sh.read(where)[0]
            if not isinstance(raw,(int,float)) or abs(raw-value)>(.005 if collect else .000001):
                msg=f'{sh.name}!{where} {label} {raw if raw is not None else "미확인"} · 공문 {value:,}{unit} · {source}'
                _block(case,msg)
                bad.append(msg)


def summary_warnings(sheets):
    """원본 집계표가 다른 소반 수종 행을 가리키면 셀 주소와 두 수종을 함께 반환한다."""
    from .numeric_history import find_sheet
    from . import yield_rules
    summary=find_sheet(sheets,'집계표') or '집계표'
    cells=sheets.get(summary,{}).get('cells',{})
    ref_pattern=re.compile(r"(?:'((?:[^']|'')+)'|([가-힣A-Za-z0-9_()\-]+))!\$?([QRST])\$?(\d+)",re.I)
    issues={}
    def species(value):
        if not isinstance(value,str) or not value.strip():
            return ''
        return yield_rules.canonical(value)[0] or _tight(value)
    for r in range(12,512):
        raw=cells.get(f'C{r}',(None,))[0]
        if raw in ('합계','계','수종'):
            break
        expected=species(raw)
        if not expected:
            continue
        # 재적 참조를 대표로 보여 준다. 같은 행의 kg 참조도 검사한다.
        for col in ('O','M','N','L'):
            ref=f'{col}{r}'
            formula=cells.get(ref,(None,None))[1]
            for match in ref_pattern.finditer(formula or ''):
                sheet=(match[1] or match[2]).replace("''","'")
                grid=sheets.get(sheet,{}).get('cells',{})
                if not grid:
                    continue
                species_cell='H'+match[4]
                actual=grid.get(species_cell,(None,))[0]
                if not species(actual) or species(actual)==expected or actual in ('수종','합계','계'):
                    continue
                target=match[3]+match[4]
                msg=f'{summary}!{ref} {raw} → {sheet}!{target} 참조 수종이 {actual}({species_cell})입니다.'
                issues.setdefault((r,sheet,match[4]),msg)
    return list(issues.values())


def warn_summary(sheets, ledger, checks, blocking):
    issues=summary_warnings(sheets)
    if not issues:
        return
    for msg in issues:
        checks.append(('원본 수종 참조 불일치',msg,'원본 수식 보존 · 소반별 수량표 대조 필요'))
        ledger.note(msg,'충돌')
    notice=f'원본 집계표 수종 참조 {len(issues)}건 불일치 · ' + ' / '.join(issues[:4])
    if len(issues)>4:
        notice+=' · 나머지는 수량 검산 내역 참조'
    blocking.append(notice+' 원본은 유지했습니다. 공문·기초자료로 다시 계산해 확인하세요.')

