"""Case ZIP: 작성서류 / 첨부원본 (this case's files under their original names) / 입력근거 / 서식근거."""
import hashlib
import zipfile
from pathlib import Path


def _unique(names, name):
    if name not in names:
        names.add(name)
        return name
    stem, suf = Path(name).stem, Path(name).suffix
    k = 2
    while f'{stem} ({k}){suf}' in names:
        k += 1
    out = f'{stem} ({k}){suf}'
    names.add(out)
    return out


def build(zip_path, xlsx_path, review_path, docs, basis=()):
    """docs: the in-scope evidence documents.  basis: [(path, title)] registry copies used as 서식근거."""
    listing = []
    names = set()
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(xlsx_path, '작성서류/' + Path(xlsx_path).name)
        for d in docs:
            arc = '첨부원본/' + _unique(names, Path(d.name).name)
            z.write(d.path, arc)
            listing.append(dict(arc=arc, name=d.name, sha256=d.sha256, size=d.size))
        if review_path:
            z.write(review_path, '입력근거/' + Path(review_path).name)
        for path, title in basis:
            arc = '서식근거/' + Path(path).name
            if arc[5:] in names:
                continue
            z.write(path, arc)
            listing.append(dict(arc=arc, name=title, sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(), size=Path(path).stat().st_size))
    return listing


def verify(zip_path, xlsx_path, docs):
    """ZIP's xlsx is byte-identical to the direct download; attachments match by hash and count."""
    out = {}
    with zipfile.ZipFile(zip_path) as z:
        x = z.read('작성서류/' + Path(xlsx_path).name)
        out['xlsxIdentical'] = hashlib.sha256(x).hexdigest() == hashlib.sha256(Path(xlsx_path).read_bytes()).hexdigest()
        att = [n for n in z.namelist() if n.startswith('첨부원본/')]
        hashes = sorted(hashlib.sha256(z.read(n)).hexdigest() for n in att)
        out['attachCount'] = len(att)
        out['attachExpected'] = len(docs)
        out['attachHashesMatch'] = hashes == sorted(d.sha256 for d in docs)
    return out
