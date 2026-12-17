"""지정된 신청·위임·공급 서식에서 확인한 당사자별 고정 정보."""

import json
import re
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _catalog():
    path = Path(__file__).with_name("forest_profile.json")
    return json.loads(path.read_text(encoding="utf-8"))


def _company_key(vendor):
    if isinstance(vendor, dict):
        vendor = vendor.get("id") or vendor.get("label")
    return re.sub(r"\(주\)|\(유\)|㈜|㈲|주식회사|유한회사|[\s.,·\-]+", "", str(vendor or "")).casefold()


def _keyed(fields, aliases):
    return {key:fields[source] for key, source in aliases.items() if source in fields}


def _vendor_collection(catalog, vendor_key, collector):
    # 업체 양식이 있으면 신청인 칸의 표기·주소·연락처를 해당 양식 그대로 쓴다.
    fields = _keyed(collector, {
        "applicant":"collectorCompany", "representative":"collectorRep",
        "address":"collectorAddress", "delegateCompany":"collectorCompany",
        "delegateRep":"collectorRep", "delegateReg":"collectorReg",
        "delegateAddress":"collectorAddress",
    })
    fields.update(catalog["vendorCollection"].get(vendor_key, {}))
    return fields


def defaults(kind, vendor=None, sample_id=None, basis="forest"):
    """현재 건에 적용할 역할별 값과 원본 근거. 반환 객체는 호출마다 독립적이다.

    vendor는 사용자가 선택한 현장업체 ID다. sample_id는 출력 서식만 선택하며,
    샘플의 과거 현장·상대방을 현재 건으로 가져오지 않는다. basis='vendor'일
    때는 해당 업체 자료에서 확인된 신청인만 적용한다.
    """
    if kind not in {"collect", "cert"} or basis not in {"forest", "vendor"}:
        raise ValueError("지원하지 않는 신청 종류 또는 신청인 기준입니다.")
    catalog = _catalog()
    key = _company_key(vendor)
    collector = catalog["companies"].get(key, {})
    vendor_fields = _vendor_collection(catalog, key, collector)
    forest = basis == "forest" or key == "포레스트"
    if kind == "collect":
        fields = dict(catalog["collection"] if forest else vendor_fields)
    else:
        # 업체별 제출 샘플의 전화와 주소 표기가 서로 다를 수 있다.
        all_forms = catalog["certificates"]
        fixed = all_forms.get(sample_id) or all_forms["cert-3"]
        fields = {field:record for field, record in fixed.items() if field.startswith("supply")}
        if forest:
            fields.update({field:record for field, record in fixed.items() if field.startswith("cert")})
        else:
            fields.update(_keyed(vendor_fields, {
                "certApplicant":"applicant", "certRepresentative":"representative",
                "certAddress":"address", "certPhone":"phone",
            }))
        fields.update(collector)

    result = {}
    for field, (source_id, sheet, position, value) in fields.items():
        source = catalog["sources"][source_id]
        location = f"{sheet}!{position}"
        result[field] = {
            "value":value, "file":source["file"], "loc":location,
            "sourcePath":source["path"], "sha256":source["sha256"],
            "origin":"확인한 원본 서식", "excerpt":f"{location} 원문 · {value}",
        }
    return result
