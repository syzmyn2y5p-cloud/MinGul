"""지정 수집 서식의 신청인·수임인 법인 직인만 원본 그림 자리에 연결한다."""
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import posixpath
import re
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from lxml import etree as ET

from print_layout import X, R, P, DR, dump, rels, target, xml


ASSETS = Path(__file__).with_name("verified_seals")
DRAW_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
PARTY_NAMES = {
    "forest": {"포레스트", "김보미포레스트", "포레스트김보미"},
    "jeonju": {"전주원목", "김점석전주원목", "전주원목김점석"},
}
REPRESENTATIVE = {"forest":"김보미", "jeonju":"김점석"}
PLACEHOLDER_SHA = "e497ca2f599a68685b917011c3b77b12b5d5da7fc2b6dcbd43d49517cf409706"
ROLES = {
    "허가신청서": ("applicant", "D8", "H38", {(36,10), (36,11)}),
    "위임장": ("delegate", "J19", "V44", {(41,26)}),
}


def _text(value):
    return re.sub(r"\s+", "", str(value or ""))


def _party(value):
    simplified = re.sub(r"\(주\)|\(유\)|주식회사|유한회사|㈜|㈲|[（）()]|대표이사|대표자", "", _text(value))
    return next((key for key, names in PARTY_NAMES.items() if simplified in names), None)


@lru_cache(maxsize=1)
def _manifest():
    return json.loads((ASSETS/"manifest.json").read_text(encoding="utf-8"))


def _strings(archive):
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    return ["".join(t.text or "" for t in s.iter(X+"t"))
            for s in xml(archive.read("xl/sharedStrings.xml")).findall(X+"si")]


def _value(sheet, address, strings):
    node = sheet.find(".//"+X+f"c[@r='{address}']")
    if node is None:
        return ""
    if node.get("t") == "inlineStr":
        return "".join(t.text or "" for t in node.iter(X+"t"))
    v = node.findtext(X+"v", "")
    if node.get("t") == "s":
        return strings[int(v)] if v.isdigit() and int(v)<len(strings) else ""
    return v


def _relationships(archive, part):
    return {r.get("Id"):target(part,r.get("Target")) for r in xml(archive.read(rels(part)))
            if r.get("TargetMode") != "External"}


def _coordinates(anchor):
    loc = anchor.find(DR+"from")
    return None if loc is None else (int(loc.findtext(DR+"row","-1")),int(loc.findtext(DR+"col","-1")))


def _restore_role(archive, title, part, company, strings, updates):
    role, party_cell, signature_cell, positions = ROLES[title.strip()]
    sheet = xml(archive.read(part))
    actor = _party(_value(sheet,party_cell,strings))
    signer = _value(sheet,signature_cell,strings)
    eligible = bool(company and actor == company and
                    (_party(signer) == company or _text(signer) == REPRESENTATIVE.get(company)))
    dest = "xl/media/eco13_"+role+".png"
    if not eligible and dest not in archive.namelist():
        return None
    node = sheet.find(X+"drawing")
    if node is None:
        raise ValueError(title.strip()+"의 원본 직인 그림 자리가 없습니다.")
    drawing = _relationships(archive,part)[node.get(R+"id")]
    root = xml(archive.read(drawing))
    targets = [a for a in root if _coordinates(a) in positions and a.find(DR+"pic") is not None]
    if len(targets) != 1:
        raise ValueError(title.strip()+"의 원본 직인 그림 자리를 확인할 수 없습니다.")
    anchor = targets[0]
    image = anchor.find(".//"+DRAW_A+"blip")
    if image is None:
        raise ValueError(title.strip()+"의 직인 그림 연결을 확인할 수 없습니다.")
    current_id = image.get(R+"embed")
    current_part = _relationships(archive,drawing).get(current_id)
    if not current_part or not current_part.startswith("xl/media/"):
        raise ValueError(title.strip()+"의 직인 그림이 통합문서 안에 없습니다.")
    current_digest = sha256(archive.read(current_part)).hexdigest()
    relation_id = "ecoApplicantMark" if role=="applicant" else "ecoDelegateMark"
    if not eligible:
        if current_id != relation_id:
            return None
        linked = _relationships(archive,drawing)
        prior = next((key for key,part in linked.items() if key != relation_id and part.startswith("xl/media/")
                     and sha256(archive.read(part)).hexdigest()==PLACEHOLDER_SHA),None)
        if not prior:
            raise ValueError("이전 신청인 직인을 지울 원본 빈 그림 자리를 확인할 수 없습니다.")
        rel_tree = xml(archive.read(rels(drawing)))
        rel_tree.remove(next(e for e in rel_tree if e.get("Id")==relation_id))
        image.set(R+"embed",prior)
        updates.update({drawing:dump(root),rels(drawing):dump(rel_tree),dest:None})
        return None
    record = _manifest()[company][role]
    data = (ASSETS/record["asset"]).read_bytes()
    if sha256(data).hexdigest() != record["sha256"]:
        raise ValueError("원본 직인 그림의 해시가 일치하지 않습니다.")
    if current_digest != record["sha256"] or current_id != relation_id:
        valid = {rec["sha256"] for pair in _manifest().values() for rec in pair.values()}
        if current_digest != PLACEHOLDER_SHA and current_digest not in valid:
            raise ValueError(title.strip()+"에 원본과 다른 인영이 있어 기존 그림을 보존했습니다.")
        rel_tree = xml(archive.read(rels(drawing)))
        edge = next((e for e in rel_tree if e.get("Id")==relation_id),None)
        # Only this picture receives the restored mark; the old media can be
        # shared with an owner's redacted mark elsewhere in the workbook.
        if edge is None:
            edge = ET.SubElement(rel_tree,P+"Relationship",Id=relation_id)
        edge.set("Type",R[1:-1]+"/image")
        edge.set("Target",posixpath.relpath(dest,posixpath.dirname(drawing)))
        image.set(R+"embed",relation_id)
        updates[drawing] = dump(root)
        updates[rels(drawing)] = dump(rel_tree)
        updates[dest] = data
    return {"role":role, "sheet":title.strip(), "cell":party_cell, "company":record["displayName"],
            "sourceFile":record["sourcePath"], "sourceSha256":record["sourceSha256"],
            "sourceAnchor":record["sheet"]+"!"+record["anchor"], "imageSha256":record["sha256"]}


def apply(workbook_path, kind, applicant, delegate=None, template_id=None):
    """완성된 수집허가 양식에만 적용하고 사용된 법인·역할·근거를 돌려준다."""
    if kind != "collect":
        return []
    requested = {"applicant":_party(applicant), "delegate":_party(delegate if delegate is not None else applicant)}
    path = Path(workbook_path)
    updates, evidence = {}, []
    pending = None
    try:
        with ZipFile(path) as archive:
            wb = "xl/workbook.xml"
            parts = _relationships(archive,wb)
            strings = _strings(archive)
            for entry in xml(archive.read(wb)).iter(X+"sheet"):
                title = entry.get("name","")
                role = ROLES.get(title.strip())
                if role and entry.get("state","visible")=="visible":
                    result = _restore_role(archive,title,parts[entry.get(R+"id")],
                                           requested[role[0]],strings,updates)
                    if result:
                        evidence.append(result)
            if updates:
                fd, tmp = tempfile.mkstemp(prefix=path.stem+"_seals_",suffix=".xlsx",dir=path.parent)
                os.close(fd)
                pending = Path(tmp)
                with ZipFile(pending,"w",compression=ZIP_DEFLATED) as out:
                    for member in archive.infolist():
                        if member.filename in updates:
                            updated=updates.pop(member.filename)
                            if updated is not None:
                                out.writestr(member,updated)
                        else:
                            out.writestr(member,archive.read(member))
                    for name,data in updates.items():
                        if data is not None:
                            out.writestr(name,data)
        if pending:
            os.replace(pending,path)
        return evidence
    finally:
        if pending:
            pending.unlink(missing_ok=True)
