"""3.3 업무 점검. 원장끼리 합산하지 않고 비교 가능한 근거만 계산한다."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
import threading

from . import records, intake, field_data

_KST = timezone(timedelta(hours=9))
_CENT = Decimal("0.01")
_READ = threading.Lock()


def _num(x):
    if isinstance(x, bool) or not isinstance(x, (Decimal, int, float)):
        return None
    n = Decimal(str(x))
    return n if n.is_finite() else None


def _qty(x):
    return None if x is None else float(x)


def _tons(grams):
    n = _num(grams)
    return None if n is None else n / 1000000


def _show(x):
    return "미확인" if x is None else f"{x.quantize(_CENT, rounding=ROUND_HALF_UP):,.2f} t"


def _day(text):
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def _period(text):
    # 같은 해라는 근거가 없으면 월·일만으로 올해를 가정하지 않는다.
    m = re.fullmatch(r"(\d{4})[.-](\d{1,2})[.-](\d{1,2})\s*[~∼]\s*(?:(\d{4})[.-])?(\d{1,2})[.-](\d{1,2})",
                     str(text or "").strip())
    if m:
        try:
            start = date(int(m[1]), int(m[2]), int(m[3]))
            end = date(int(m[4] or m[1]), int(m[5]), int(m[6]))
            if start <= end:
                return start, end
        except ValueError:
            pass
    return None, None


def linked_balance(approved, amounts):
    """이미 한 허가에 연결된 원장 차감량만 받는다. 빈 목록은 연결 미확인."""
    values = [_num(q) for q in amounts]
    cap = _num(approved)
    if cap is None or cap < 0 or not values or any(n is None or n < 0 for n in values):
        return None
    return cap - sum(values)


def settlement(accepted_t, billed_t, rate, received=None):
    """동일 단가·동일 과세 기준의 산술 비교. 세액이나 선금을 임의로 더하지 않는다."""
    a, b, p = map(_num, (accepted_t, billed_t, rate))
    if any(v is None or v < 0 for v in (a, b, p)):
        return None
    accepted, billed = a*p, b*p
    return dict(accepted=accepted, billed=billed, difference=billed-accepted,
                payment="입금 확인 필요" if received is None else "입금 내역 있음")


def _flag(out, group, level, title, reason, source, ref=""):
    out["alerts"].append(dict(group=group, level=level, title=str(title or "확인 필요"),
                              reason=str(reason), source=Path(str(source)).name if source else "",
                              ref=str(ref or "")))


def _balance(out, data):
    permits = data.get("permits", [])
    issued = [x for x in data.get("rows", []) if not x.get("external")]
    indexes = Counter(p.get("id") for p in permits)
    certs = Counter(x.get("id") for x in issued)
    by_permit = defaultdict(list)
    claims = Counter()
    for c in issued:
        if c.get("permitId"):
            by_permit[c["permitId"]].append(c)
    for p in permits:
        claims.update(p.get("certIds") or [])
    pending = [c for c in issued if not c.get("matched") or not c.get("permitId") or indexes[c.get("permitId")] != 1]
    weights = [_tons(c.get("qtyG")) for c in pending]
    pending_t = sum(weights, Decimal(0)) if all(x is not None and x>=0 for x in weights) else None
    out["metrics"].update(unlinkedIssues=len(pending), unlinkedT=_qty(pending_t))
    if pending:
        out["notes"].append(f"허가 미연결 당사 발급 {len(pending):,}행 · {_show(pending_t)}. 다른 대상과 전체 입고량을 허가에서 일괄 차감하지 않습니다.")
    known = []
    for p in permits:
        key = p.get("id")
        linked = by_permit[key]
        cap = _tons(p.get("permitG"))
        title = " · ".join(filter(None, (p.get("collector"), p.get("site"))))
        ref = " · ".join(filter(None, (p.get("permitNo"), p.get("location"))))
        def warn(level, reason):
            _flag(out, "허가 잔량", level, title, reason, p.get("source"), ref)
        ids = [x.get("id") for x in linked]
        if not key or indexes[key] != 1 or Counter(ids) != Counter(p.get("certIds") or []) or any(
                not c.get("matched") or not c.get("id") or certs[c["id"]] != 1 or claims[c["id"]] != 1 for c in linked):
            warn("의심", "허가와 발급의 양방향 연결 또는 중복 여부 확인")
            continue
        left = linked_balance(cap, [_tons(c.get("qtyG")) for c in linked])
        if left is None:
            warn("확인", "연결 발급 없음 · 신청 및 처리 여부 확인" if not linked else "승인량 또는 발급량 근거 미확인")
            continue
        if p.get("remainingG") is None:
            warn("확인", "잔량 연결 보류 · 허가번호·선행 차수 등 확인")
        elif left != _tons(p.get("remainingG")) or cap-left != _tons(p.get("issuedG")):
            warn("차이", f"연결 발급 합계와 저장값 비교 필요 · 계산 잔량 {_show(left)}")
        elif left < 0:
            warn("차이", f"허가 {_show(cap)} · 연결 발급 {_show(cap-left)} · 초과 {_show(-left)} · 변경 허가 및 필지 확인")
        else:
            known.append(left)
    out["metrics"]["balances"] = len(known)
    out["summary"]["remainingT"] = _qty(sum(known)) if known else None
    out["notes"].append(f"허가 잔량은 허가 {len(permits):,}행 중 당사 발급과 차감이 맞는 {len(known):,}행 합계입니다. 미연결·초과·차이는 별도입니다.")


def _forms(out, kind, rows):
    years = Counter()
    for row in rows:
        if kind == "cert" and not row.get("counted"):
            continue
        d = row.get("details") or {}
        title = " · ".join(filter(None, (row.get("company"), row.get("title"))))
        src = row.get("path")
        if kind == "collect":
            approval = _num(d.get("승인 수량(t)"))
            calculated = _num(row.get("tons"))
            if approval is not None and calculated is not None and approval != calculated.quantize(_CENT, rounding=ROUND_HALF_UP):
                year = str(row.get("sourceYear") or "연도 미확인")
                years[year] += 1
                _flag(out, "수집신청", "차이", title, f"{year} · 공문 {_show(approval)} · 재산출 {_show(calculated)} · 소반 및 합산 범위 확인",
                      src, " · ".join(filter(None, (d.get("승인 공문"), d.get("중량 출처")))))
            continue
        spot = d.get("수량 근거") or d.get("근거 셀") or d.get("수집 승인번호")
        qty = _num(row.get("tons"))
        limit = _num(d.get("예정량 (t)"))
        if limit is not None and limit > 0 and qty is not None:
            formula_cap = limit * Decimal("1.3")
            if qty > formula_cap:
                _flag(out, "증명 신청", "차이", title, f"신청 {_show(qty)} · 양식 예정량 × 1.3은 {_show(formula_cap)} · 허가 변경 확인", src, spot)
        approval = _day(d.get("수집 승인일"))
        first = _day(d.get("기간"))
        if approval and first and first < approval:
            _flag(out, "증명 기간", "확인", title, f"신청서 기간 시작 {first} · 승인 {approval} · 실제 첫 계량일과 연장 공문 확인",
                  src, d.get("수집 승인번호"))
        measured = next((_num(d.get(k)) for k in ("계근 합계(t)", "계측 합계 (t)", "별도 계근표 (t)")
                         if _num(d.get(k)) is not None and _num(d.get(k)) != qty), None)
        if measured is not None and qty is not None:
            external = measured in (_num(d.get("별도 계근표 (t)")), _num(d.get("계근 합계(t)"))) and d.get("검산 계근표")
            label = "별도 계근표" if external else "계측 합계"
            _flag(out, "증명 신청", "차이", title, f"신청 {_show(qty)} · {label} {_show(measured)} · 차이 {_show(qty-measured)}",
                  src, Path(external).name if external else spot)
        if row.get("auditStatus") == "재검산 필요":
            _flag(out, "증명 신청", "확인", title, d.get("사유") or "원본 재검산 필요", src, spot)
        if d.get("원계근 자료") and not d.get("검산 계근표") and d.get("별도 계근표 (t)") is None:
            _flag(out, "증명 신청", "확인", title, "별도 계근표의 원본 연결 및 수량 확인", src, spot)
    if years:
        marks = ", ".join(f"{year} {n}건" for year,n in sorted(years.items(),reverse=True))
        out["notes"].append("수집신청은 연결 공문과 소수 둘째 자리에서 비교합니다. 연도별 차이 " + marks)
    if kind == "cert":
        out["notes"].append(f"증명 신청은 연결 원장의 집계 대상 {sum(bool(r.get('counted')) for r in rows):,}건 기준입니다. 1.3배는 양식의 계산 기준입니다.")


def _contract(out, company, title, code, qty, done, start, end, today, status, src, proof, ref):
    remaining = progress = daily = None
    if qty is not None and qty > 0 and done is not None and done >= 0:
        gap = qty-done
        remaining = max(gap, Decimal(0))
        progress = (done*100/qty).quantize(_CENT, rounding=ROUND_HALF_UP)
        if gap > 0 and end and status not in ("납품완료", "중지", "완료", "연장 요청"):
            if start and end >= max(today, start):
                days = (end-max(today, start)).days+1
                daily = gap/days
            elif end < today:
                _flag(out, "계약 기한", "확인", title, "원기한 경과 · 연장 여부와 추가 납품 자료 확인", src, ref)
    origin = " · ".join(filter(None, [Path(src).name if src else "", ref, proof, status]))
    out["contracts"].append(dict(id=str(code or ""), company=company, name=title,
        qtyT=_qty(qty), deliveredT=_qty(done), remainingT=_qty(remaining), progress=_qty(progress),
        start=start.isoformat() if start else "", end=end.isoformat() if end else "",
        dailyT=_qty(daily), source=origin, status=status))


# 표지 표기와 산출내역서는 별개다. 파일 변경 시 기존 단가를 적용하지 않는다.
_KOEN_PRICE = {
    "R062600009": ("6.알디엠산업개발/제출용/KOEN.YD-WOOD PELLET-2026-SP01-(알디엠산업개발)산출내역서.pdf",
        "57cda637774aff719ea584491b2254c01309cc75586da4d0db0a217b17ec7ac2",
        "6adca9cac83903821b0c722b5bd6549231e967c992b6db0664508cdd2e657270",366000),
    "R062600402": ("5.이맥스시스템,이맥스파워/1.이맥스파워/KOEN.YD-WOOD PELLET-2026-SP17(이맥스파워)/[Attachments]_[Fwd_ [2026-SP17] 산출내역서_표준 미연동 계약서 양식 송부 및 낙찰관련 절차 안내]/제KOEN.YD-WOOD PELLET-2026-SP17-2호(이맥스파워)산출내역서.pdf",
        "0c531a3c0d7bafd1a12f620755ad6f07115de28b73084b7655cab20f95a11d97",
        "f52c35d1aec52e6a7e03024fb5758fe3a151f9c9c4667200b3e728788fa8435e",381068),
}

@lru_cache(maxsize=8)
def _pdf_digest(path, size, mtime):
    if size<=0 or size>128*1024**2:return None
    h=sha256()
    with path.open("rb") as reader:
        for chunk in iter(lambda:reader.read(131072),b""):h.update(chunk)
    current=path.stat()
    return h.hexdigest() if (current.st_size,current.st_mtime_ns)==(size,mtime) else None

def _koen_basis(code,contract,qty,amount):
    if code not in _KOEN_PRICE:return
    path,estimate_hash,contract_hash,price=_KOEN_PRICE[code]
    if qty*price!=amount:return
    try:
        for name,expected in ((contract,contract_hash),(path,estimate_hash)):
            p=records.original(name)
            st=p.stat()
            if getattr(st,'st_file_attributes',0)&0x00441000:return
            if _pdf_digest(p,st.st_size,st.st_mtime_ns)!=expected:return
    except (OSError,ValueError):return
    return price,path


def _archives(out, today):
    archived = records.records("contracts")
    for row in archived:
        if not row.get("counted"):
            continue
        d = row["details"]
        title = row.get("title")
        begin, end = _period(d.get("계약·공급기간"))
        start2, end2 = _period(d.get("납품기간"))
        if begin and not start2:
            start2, end2 = _period(str(begin.year)+"."+str(d.get("납품기간")))
        src, ref = row.get("path"), d.get("문서", "")
        done = _num(d.get("진행 물량(t)"))
        qty = _num(row.get("tons"))
        state = row.get("status", "")
        proof = d.get("수량 근거", "")
        code = d.get("번호")
        _contract(out, d.get("발주처") or row.get("company"), title, code, qty, done, start2 or begin, end2 or end,
                  today, state, src, proof, ref)
        unit, amount = _num(d.get("VAT 포함 단가(원/t)")), _num(d.get("VAT 포함 계약액(원)"))
        if None not in (qty, unit, amount):
            price = (qty*unit).quantize(Decimal(1), rounding=ROUND_HALF_UP)
            if price != amount:
                basis=_koen_basis(code,src,qty,amount) if d.get("발주처")=="한국남동발전" else None
                if basis:
                    rate,path=basis
                    msg=(f"계약서 표지 {unit:,}원/t · 산출내역서 {rate:,}원/t × {_show(qty)} = "
                         f"{amount:,.0f}원으로 추정 계약액 일치 · 부가세 포함 · 월별 정산은 날인 인보이스 기준")
                    _flag(out,"계약 금액","확인",title,msg,src,f"{ref} · {Path(path).name} 1쪽")
                    out["contracts"][-1]["source"]+=" · "+msg
                else:
                    _flag(out, "계약 금액", "차이", title, f"원장 총액 − 수량 × 표기 단가 {amount-price:+,.0f}원 · 부가세 포함 · 날인 산출내역 확인",
                          src, ref)
        if state in ("연장 요청", "정산 대조"):
            reason = "연장 요청과 확정 구분 · 원기한 " + str(end or "확인 필요") if state=="연장 요청" else "정산 근거의 단가·반입량 확인"
            _flag(out, "계약", "확인", title, reason, src, ref)
    out["metrics"]["contractSource"] = "기존 원계약"
    out["notes"].append("원계약별 진행 물량은 기재된 누계·입고·청구 등 서로 다른 기준입니다. 일 필요량은 오늘과 납품 시작일 중 늦은 날부터 만료일까지 달력일 기준 참고치입니다.")
    out["notes"].append("계약 허용 범위와 최종 인정량은 별도입니다. 계약 기재량을 넘으면 잔여 0과 실제 이행률을 표시합니다.")


def _cash_plan(out, today):
    for r in records.records("cash"):
        when = _day(r.get("date"))
        if not when or r.get("status") != "수금 예정":
            continue
        d = r.get("details") or {}
        title = f"{r.get('company','')} · {r.get('title','')}"
        amount = _num(d.get("부가세 포함(원)"))
        ref = " · ".join(filter(None, (d.get("근거"), d.get("기준"))))
        out["cashPlan"].append(dict(date=when.isoformat(), title=title, amount=_qty(amount),
            source=Path(r["path"]).name, ref=ref, days=(when-today).days))
        if when < today:
            _flag(out, "수금 예정", "확인", title, f"예정일 {when} 경과 · 실제 입금 기록 확인 필요", r.get("path"), ref)
    if out["cashPlan"]:
        out["notes"].append("수금표의 예정액은 부가세 포함 기재값입니다. 조건부·예상 건을 포함하며 은행 입금이나 실제 미수금으로 합산하지 않습니다.")


@lru_cache(maxsize=3)
def _sheet(file, modified, size):
    """보관 원장 형식의 실제 계량표를 1회 판독한다. 원장에 지정된 행만 입고 대상."""
    from xlrd import open_workbook
    if size > 96*1024**2 or file.suffix.lower() != ".xls":
        raise ValueError("원본 전표 형식")
    data = file.read_bytes()
    st = file.stat()
    if size != len(data) or size != st.st_size or modified != st.st_mtime_ns:
        raise ValueError("원본 전표 변경")
    book = open_workbook(file_contents=data, on_demand=True)
    try:
        tab = book.sheet_by_name("Sheet1")
        cols = tab.row_values(0)
        names = ("계량일자","차량번호","1차시간","2차시간","1차중량","2차중량","감량","실중량","납품업체","대분류","납품품목")
        if any(cols.count(c) != 1 for c in names):
            raise ValueError("원본 전표 머리글")
        idx = [cols.index(c) for c in names]
        rows = [tuple(tab.cell_value(i,j) for j in idx) for i in range(1,tab.nrows)]
        return sha256(data).hexdigest(), rows
    finally:
        book.release_resources()


def _tickets(out, items, today):
    from .quantity_evidence import _numbers
    files = defaultdict(list)
    for r in items:
        if r.get("counted"):
            files[r["path"]].append(r)
    seen = {}
    copies = set()
    current = []
    suspect = False
    for filename, refs in files.items():
        file = records.original(filename)
        st = file.stat()
        digest, rows = _sheet(file, st.st_mtime_ns, st.st_size)
        if digest in copies:
            _flag(out, "계근", "의심", "동일한 원본 파일", "파일 내용이 일치해 중복 합산하지 않았습니다.", filename)
            continue
        copies.add(digest)
        claims = set()
        for ref in refs:
            d = ref["details"]
            grouped = Decimal(0)
            invalid = False
            ids = _numbers(d["근거"], len(rows)+1)
            for i in ids:
                if i in claims:
                    _flag(out, "계근", "의심", "계량 원장 중복 행", "같은 전표가 여러 집계에 연결됨", filename, f"Sheet1 {i}행")
                    invalid = True
                    continue
                claims.add(i)
                day, plate, at, leave, gross, tare, deduction, net, vendor, label, product = rows[i-2]
                g, t, cut, mass = map(_num, (gross,tare,deduction,net))
                spot = f"Sheet1 {i}행"
                name = f"{day} · {vendor}"
                if _day(day) is None or not str(day).startswith(ref["date"]) or label != ref["title"].split("·")[0].strip() or vendor != ref["company"] or "반품" in str(product):
                    _flag(out, "계근", "차이", name, "집계 월·거래처·대분류·반품 상태 확인", filename, spot)
                    invalid = True
                    continue
                if (None in (g, t, cut, mass) or min(g, t, mass) <= 0 or cut < 0 or g-t-cut != mass):
                    _flag(out, "계근", "차이", name, "1차중량 − 2차중량 − 감량과 실중량 또는 공차 확인", filename, spot)
                    invalid = True
                    continue
                grouped += mass
                if plate and at and leave:
                    key = (day, str(plate).replace(" ",""), at, leave, g, t)
                    if key in seen:
                        _flag(out, "계근", "의심", name, f"{seen[key]} 전표와 차량·두 시각·중량 일치 · 회차 확인", filename, spot)
                        invalid = True
                    else:
                        seen[key] = file.name+" "+spot
                if _day(day) == today:
                    current.append(mass/1000)
            if not invalid and (d.get("전표(건)") != len(ids) or grouped != _num(d.get("실중량(kg)")) or grouped/1000 != _num(ref.get("tons"))):
                _flag(out, "계근", "차이", ref["title"]+" · "+ref["company"], "입고 전표 건수·kg 원합계와 원장 물량 비교 필요", filename, d["근거"])
                invalid = True
            if invalid and ref["date"] == today.isoformat()[:7]:
                suspect = True
        out["metrics"]["tickets"] += len(claims)
    if out["summary"]["inboundT"] is None and current and not suspect:
        out["summary"]["inboundT"] = _qty(sum(current))
        out["notes"].append("오늘 입고는 기존 계량표에 연결된 실중량 기준입니다.")


def _quality(out):
    # 첫 화면 때문에 대형 PDF 전수 스캔을 추가하지 않는다.
    from . import pellet29, limits30
    with pellet29._LOCK:
        snapshot = pellet29._DB
        stale = pellet29._ACTIVE or pellet29._FAILED
    if not snapshot or stale:
        out["notes"].append("성적서 비교 화면에서 판독을 완료한 뒤 새로 읽으면 기재 하한을 비교합니다.")
        return
    total = 0
    for r in snapshot.get("rows",[]):
        if r.get("status") != "확인":
            continue
        for name, unit, value, limit, _, state, page in limits30.compare(r):
            if name in (r.get("omitAvg") or ()):
                continue
            total += 1
            if state == "하한 미만":
                _flag(out, "품질", "확인", f"{r['lab']} · {r['no']}", f"{name} {limits30.whole(value)}{unit} · 기재 하한 {limits30.whole(limit)}{unit} · 원값 기준 하한 미만 (표시 반올림)", r.get("filename"), f"{page}쪽")
    out["metrics"]["quality"] = total
    out["notes"].append(f"시험서 기재 하한 {total}항목 비교 · 판독 보류 {len(snapshot.get('pending',[]))}개 · {snapshot.get('updated','')} 기준. 계약상 가감액은 별도입니다.")


def _db(out, root, today):
    path = intake.Ledger(root).db_path
    if not path.is_file():
        out["notes"].append("직접 등록한 입고·생산·출하 원장이 없습니다.")
        return
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=1.5)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        now = today.isoformat()
        for field, sql in (
           ("inboundT", "SELECT SUM(accept_g) FROM weigh_ticket WHERE business_date=? AND status='확정' AND ticket_kind='원료입고'"),
           ("productionT", "SELECT SUM(output_g) FROM prod_lot WHERE prod_date=? AND voided_at IS NULL"),
           ("shippedT", "SELECT SUM(net_g) FROM shipment WHERE ship_date=? AND voided_at IS NULL")):
            out["summary"][field] = _qty(_tons(db.execute(sql, (now,)).fetchone()[0]))
        if out["summary"]["inboundT"] is not None:
            out["notes"].append("오늘 입고는 운영 원장의 확정 전표의 감량 후 인정량 기준입니다. 기존 계량표와 합산하지 않습니다.")
        active = "status='확정' AND ticket_kind='원료입고'"
        for t in db.execute(f"""SELECT site,business_date,MIN(id) first_id, MAX(id) last_id, COUNT(*) n
            FROM weigh_ticket WHERE {active} AND plate_no<>'' AND gross_at<>'' AND tare_at<>''
            GROUP BY site,business_date,plate_no,trip,gross_at,tare_at,gross_g,tare_g HAVING COUNT(*)>1"""):
            _flag(out, "계근", "의심", f"{t['site']} · {t['business_date']}", f"같은 차량·회차·시각·총중량 및 공차 {t['n']}건", "입고원장", f"전표 ID {t['first_id']} ~ {t['last_id']}")
        for t in db.execute(f"""SELECT site, business_date, id FROM weigh_ticket WHERE {active} AND
             (tare_g IS NULL OR tare_g<=0 OR net_g<>gross_g-tare_g OR accept_g<>net_g-COALESCE(deduct_g,0))"""):
            _flag(out, "계근", "차이", f"{t['site']} · {t['business_date']}", "실중량·공차·감량과 인정량 확인", "입고원장", f"전표 ID {t['id']}")
        for row in db.execute("""SELECT s.id,s.ship_no,s.customer FROM shipment s
                                    WHERE voided_at IS NULL AND contract_id IS NULL AND ship_date<=?""",(now,)):
            _flag(out, "출하", "확인", row["customer"], "출하 전표의 계약 연결 확인", "운영 원장", row["ship_no"])
        _live_contracts(out, db, today)


def _live_contracts(out, db, today):
    now = today.isoformat()
    ships = {r["contract_id"]:r for r in db.execute("""SELECT contract_id,SUM(net_g) shipped,
        SUM(CASE WHEN arrive_date<=? THEN arrive_g END) arrived,
        SUM(CASE WHEN arrive_date<=? AND arrive_g IS NOT NULL THEN 0 ELSE 1 END) pending
        FROM shipment WHERE voided_at IS NULL AND ship_date<=? GROUP BY contract_id""",(now, now, now))}
    paid = {r["billing_id"]:r for r in db.execute("""SELECT billing_id, SUM(amount) received FROM receipt
        WHERE voided_at IS NULL AND kind<>'선금' AND recv_date<=? GROUP BY billing_id""", (now,))}
    bills = defaultdict(list)
    for b in db.execute("""SELECT b.*,d.due_date,d.mode,d.doc_progress,d.doc_invoice,d.unit_price FROM billing b LEFT JOIN billing_detail d ON d.billing_id=b.id
      WHERE b.voided_at IS NULL AND (b.bill_date<=? OR (b.bill_date IS NULL AND b.bill_month<=?))""",(now,now[:7])):
        bills[b["contract_id"]].append(b)
    balances = []
    for row in db.execute("SELECT * FROM customer_contract ORDER BY id"):
        cid, code, title = row["id"], row["code"], row["customer"]+" · "+row["code"]
        ship = ships.get(cid)
        delivered = _tons(ship["arrived"]) if ship and not ship["pending"] else None
        if ship and ship["pending"]:
            _flag(out, "출하", "확인", title, f"도착량 미연결 {ship['pending']}건 · 이행률 보류", "출하 원장", code)
        local_bills = bills[cid]
        if delivered is not None:
            if not local_bills:
                _flag(out, "정산", "확인", title, f"도착 {_show(delivered)} · 등록된 청구 없음", "출하 원장", code)
            elif all(b["qty_g"] is not None for b in local_bills):
                ordered = sum(_tons(b["qty_g"]) for b in local_bills)
                if ordered != delivered:
                    _flag(out,"정산","차이",title,f"도착 {_show(delivered)} · 청구 {_show(ordered)} · 인정량과 마감 기간 확인", "청구 원장", code)
        for b in local_bills:
            due = b["supply_amount"] + b["vat"] - b["offset_amount"]
            when = _day(b["due_date"])
            origin = b["invoice_no"] or f"청구 ID {b['id']}"
            if b["qty_g"] is not None and b["unit_price"] is not None:
                expected = b["qty_g"] * b["unit_price"] // 1_000_000
                if expected != b["supply_amount"]:
                    _flag(out, "정산", "차이", title, f"공급가액 {b['supply_amount']:,}원 · 청구량 × 단가 {expected:,}원 · 원 미만 절사 · 조정 내역 확인", "청구 원장", origin)
            checks = [("doc_report","성적서"),("doc_cert","증명서"),("doc_statement","거래명세서")]
            if b["mode"] == "기성":
                checks.append(("doc_progress","기성서"))
            if b["mode"]:
                checks.append(("doc_invoice","세금계산서"))
            missing = [name for key,name in checks if b[key] == 0]
            if missing:
                _flag(out, "청구 서류", "확인", title, "제출 표시 없음 · " + " · ".join(missing) + " · 계약별 제출 대상 확인", "청구 원장", origin)
            if b["id"] in paid:
                balance = due - paid[b["id"]]["received"]
                balances.append(max(0, balance))
                if balance != 0:
                    _flag(out, "수금", "확인", title, f"청구 − 연결 입금 {balance:+,}원 · 선금 상계 후", "청구 원장", origin)
            elif due > 0:
                msg = "기한 경과 · " if when and when < today else ""
                _flag(out, "수금", "확인", title, msg + f"{due:,}원 청구 · 연결 입금 기록 없음", "청구 원장", origin)
        _contract(out, row["customer"], title, code, _tons(row["qty_g"]), delivered, _day(row["start_date"]),
                  _day(row["end_date"]), today, row["status"], "운영 원장", "도착 전표", code)
    if balances:
        out["summary"]["receivable"] = sum(balances)
        out["notes"].append("미수 잔액은 입금 연결이 있는 청구만 합산했습니다. 미연결 입금과 실제 은행 잔액은 별도입니다.")


def _run(out, label, method, *args):
    try:
        method(out, *args)
    except Exception as error:
        # 예외 텍스트에는 경로·업체·업무값이 포함될 수 있다.
        out["errors"].append(f"{label} 확인 중단 · {type(error).__name__}")


def _combine_contracts(out, live):
    # 운영 계약이 같은 번호로 등록된 경우 기존 진행표와 합치지 않는다.
    if not live:
        return
    codes = {r["id"].strip().upper() for r in live}
    archive = [r for r in out["contracts"] if r["id"].strip().upper() not in codes]
    out["contracts"] = live + archive
    out["metrics"]["contractSource"] = "운영 등록 및 기존 원계약" if archive else "운영 등록"
    out["notes"].append("운영 등록 계약은 실제 도착 전표를 사용합니다. 같은 계약번호는 운영 등록을 우선하며 다른 번호의 계약은 별도로 표시합니다.")


def snapshot(root=None):
    """현재 운영 DB와 화면이 참조하는 원장 사본을 읽는다. 네트워크, 생성 AI, DB 쓰기 없음."""
    with _READ:
        ts = datetime.now(_KST)
        today = ts.date()
        result = dict(asOf=today.isoformat(), updated=ts.strftime("%Y-%m-%d %H:%M:%S"),
            summary=dict(alerts=0, contracts=0, remainingT=None, receivable=None,
                         inboundT=None, productionT=None, shippedT=None),
            alerts=[], contracts=[], cashPlan=[], notes=[], errors=[],
            metrics=dict(tickets=0,ticketIssues=0,balances=0,quality=None,contractSource=""))
        if root is not None:
            _run(result, "운영 원장", _db, root, today)
        live, result["contracts"] = result["contracts"], []
        _run(result, "계약 현황", _archives, today)
        _combine_contracts(result, live)
        _run(result, "수금 계획", _cash_plan, today)
        _run(result, "계량 전표", lambda out: _tickets(out, records.records("inbound"), today))
        _run(result, "허가 잔량", lambda out: _balance(out, field_data.snapshot()))
        for kind, name in (("collect","수집신청"),("cert","증명 신청")):
            _run(result, name, lambda out: _forms(out,kind,records.records(kind)))
        _run(result, "성적서", _quality)
        result["alerts"].sort(key=lambda x: ("차이","누락","의심","확인").index(x["level"]))
        result["summary"].update(alerts=len(result["alerts"]), contracts=len(result["contracts"]))
        result["metrics"]["ticketIssues"] = sum(a["group"]=="계근" for a in result["alerts"])
        result["notes"].append("비어 있는 지표는 근거 미확인입니다. 표시된 시각은 점검 시점이며 자료별 기준일은 서로 다릅니다.")
        return result

