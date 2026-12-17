"""첨부한 현장 사진만 세션 안에서 미리 본다. 경로나 파일명은 입력받지 않는다."""
import io
import re
import threading
from PIL import Image, ImageOps

_LIMIT = threading.BoundedSemaphore(2)
TYPES = ('satellite', 'drone')
STAGES = ('before', 'after', 'unknown')
IMAGES = ('.jpg', '.jpeg', '.png', '.tif', '.tiff', '.bmp', '.webp')


def assigned(doc, options):
    """현재 첨부한 이미지 중 직접 역할을 지정한 것만 사진으로 우선 배치한다."""
    if doc.suffix not in IMAGES or not doc.sha256:
        return False
    return ((options.get('photoTypes') or {}).get(doc.sha256) in TYPES or
            (options.get('photoStages') or {}).get(doc.sha256) in STAGES)


def selections(j):
    result = {}
    for key, choices in (('photoTypes', TYPES), ('photoStages', STAGES)):
        selected = j.get(key)
        if isinstance(selected, dict):
            result[key] = {k: v for k, v in selected.items()
                           if isinstance(k, str) and re.fullmatch('[a-f0-9]{64}', k) and v in choices}
    return result


def describe(doc):
    from .cert_media import photo_info
    if doc.suffix not in IMAGES:
        return None
    try:
        return photo_info(doc)
    except (OSError, ValueError, RuntimeError, Image.DecompressionBombError):
        return dict(stage='unknown', reason='원본 판독 필요', fit='cover', type='general')


def thumbnail(analysis, query):
    if not analysis or analysis.get('mode') != 'cert':
        return None
    doc = next((d for d in analysis['docs'] if d.in_scope and d.group == 'photo'
                and d.suffix in IMAGES and d.sha256 and d.sha256 == query.get('id')), None)
    if not doc:
        return None
    size = 1400 if query.get('large') == '1' else 400
    kind = query.get('type')
    if kind not in TYPES:
        kind = (describe(doc) or {}).get('type')
    with _LIMIT:
        try:
            with Image.open(doc.path) as im:
                im.thumbnail((size, size), Image.Resampling.LANCZOS)
                shown = im if kind == 'satellite' else ImageOps.exif_transpose(im)
                buffer = io.BytesIO()
                shown.convert('RGB').save(buffer, format='JPEG', quality=89)
                return buffer.getvalue()
        except (OSError, ValueError, RuntimeError, Image.DecompressionBombError):
            return None

