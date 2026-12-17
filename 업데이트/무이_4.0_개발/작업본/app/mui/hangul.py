"""한글 파일은 확장자가 달라도 내부 서명으로 HWP 5와 HWPX를 구분한다."""
import io
import re
import struct
import zipfile
import zlib
from xml.etree import ElementTree as ET


def _paragraphs(raw):
    pos = 0
    while pos + 4 <= len(raw):
        head, = struct.unpack_from('<I', raw, pos)
        pos += 4
        length = head >> 20
        if length == 4095:
            length, = struct.unpack_from('<I', raw, pos)
            pos += 4
        if pos + length > len(raw):
            raise ValueError('한글 문단 길이 오류')
        if head & 1023 == 67:
            chars = raw[pos:pos + length].decode('utf-16le', 'replace')
            # 내장·확장 제어문자는 총 8 코드 단위이며 글자 데이터가 아니다.
            chars = re.sub(r'[\x01-\x09\x0b\x0c\x0e-\x17].{7}', ' ', chars, flags=re.S)
            yield re.sub(r'[\x00-\x1f]+', ' ', chars).strip()
        pos += length


def sections(path, note=None):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if re.fullmatch(r'Contents/section\d+\.xml', n)]
            for name in sorted(names, key=lambda s:int(re.search(r'\d+', s).group())):
                if z.getinfo(name).file_size > 67108864:
                    raise ValueError('한글 문서 구역 크기 확인 필요')
                tree = ET.fromstring(z.read(name))
                yield '\n'.join(el.text for el in tree.iter() if el.tag.endswith('}t') and el.text)
        return
    from xlrd.compdoc import CompDoc
    ole = CompDoc(path.read_bytes(), logfile=io.StringIO())
    header = ole.get_named_stream('FileHeader') or b''
    if not header.startswith(b'HWP Document File'):
        raise ValueError('한글 문서 서명 확인 필요')
    flags, = struct.unpack_from('<I', header, 36)
    if flags & 4 and not flags & 2:
        preview = ole.get_named_stream('PrvText')
        if preview:
            if note is not None:
                note.append('배포용 한글 문서 · 미리보기 텍스트만 판독')
            yield preview.decode('utf-16le', 'replace').replace('\x00','').strip()
            return
    if flags & 6:
        raise ValueError('보호된 한글 문서')
    for i in range(2048):
        section = ole.get_named_stream('BodyText/Section%d' % i)
        if section is None:
            break
        if flags & 1:
            parser = zlib.decompressobj(-15)
            section = parser.decompress(section, 67108864)
            if not parser.eof:
                raise ValueError('한글 문서 압축 확인 필요')
        yield '\n'.join(_paragraphs(section))
