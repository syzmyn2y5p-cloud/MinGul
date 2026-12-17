"""증명서는 14번 폴더의 엑셀 원본을 선택하고 같은 원본에서 변환된 파일만 재사용한다."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading

from .xlsxbook import Book

_LOCK = threading.Lock()
SAMPLE_DIR = Path(__file__).resolve().parents[2] / '양식원본' / '증명'
# 키는 14번 XLS 원본의 내용 해시, 값은 대응하는 기존 XLSX 양식과 해시다.
CONVERTED = {
    '87eabc52b63fe5b59e2521c40eec6ea8ef0f43b6ef0015382e01ab41b3bb461a': ('미이용산림바이오매스 증명 발급신청서 - (주)대현개발 샘플.xlsx', 'b3bcc8ce322b2e0ae6ed98681e2c08edb0e78ac972f945d3ab2d474a172a5b42'),
    'd60b30e2b4e51d0d86c84757a883d265040a97c591c7f9539bc70d96c0462611': ('미이용산림바이오매스 증명 발급신청서 - 강현우드 샘플.xlsx', 'ed2b6c97ddf61ab64a93d9cb7ffd1ced4f58a9c92605cf30a5e3294171208bfc'),
    '3dc7b4fd1e3351aa9b61c7f72f4e3b4c55fd34d01f63e2fd7256219e4c97f133': ('미이용산림바이오매스 증명 발급신청서 - 대한이앤이 샘플.xlsx', 'cbd811bba1827389f8cd82a59ccbb10f12435bc793f68483e6ec90d9649f12b2'),
    'd8175d5b29d8d9b21c12fed7210a2536d6a1ac081022fc5b0eae659d026edde2': ('미이용산림바이오매스 증명 발급신청서 - 디에스 샘플.xlsx', '544324156454f6b8230d0081b84ec3a35d724c314229178717fd8c7225485486'),
    'ba4700cc14938159a5943a697b7dcc5bc54eb60099a8bf2498063380b4b021a5': ('미이용산림바이오매스 증명 발급신청서 - 삼정임산 샘플.xlsx', 'fd99186eef50a30fdba5f905962cd3b42e01422ce82223e9855ff918809f2f3c'),
    '39493ffa23c9fe0c851bd35ad620d686bd3938075734c90a0217a2eb90904dd5': ('미이용산림바이오매스 증명 발급신청서 - 송촌원목 샘플.xlsx', '35925e1e6033c3125da2beba619b9893d762b41de355164a2f8253776625e011'),
    'fdd51c75995f64c691a4f678f94185f2eae8ae0bf186a9b59f679e9985b98559': ('미이용산림바이오매스 증명 발급신청서 - 에스제이임업 샘플.xlsx', 'ec68d1b211f904e72e625bd088b29d6585b712ea8e7df996e236473eb684e834'),
    'd4e1a82bf54ddb6833b718e158b8833bedb020826260ef2327b5da4628dd8362': ('미이용산림바이오매스 증명 발급신청서 - 유로특장(주) 샘플.xlsx', '341395958cb0c4462c201ed6063d4e10e5d785f79799c98d824513d277106301'),
    '83283afa44c8b8551a1aba9197adb78ee65c85b4f2ba588854ad21f5fab0ce6f': ('미이용산림바이오매스 증명 발급신청서 - 으뜸산업 샘플.xlsx', 'f59defb42f94228b90e23df8f9e5e90aaeb5f24347bd12c189c315e0e5618354'),
    '2a14034c489fc3dd9e3be6a5147b28a043392036c9df417a879d80be476aa40d': ('미이용산림바이오매스 증명 발급신청서 - 장원목재 샘플.xlsx', 'ac5ac8de768156222f3ba83d90ff029176c4555044ff90288f0c0fae93b075b4'),
    'e052cbdbd769f8efc45b8302128e36abeea0273120c38972325a383c2ddeb203': ('미이용산림바이오매스 증명 발급신청서 - 전주원목 샘플.xlsx', 'ac16a89d07f1fde436df39aaa9e3965fbca41eed11ff10093c4aa5685515cc89'),
    '77f94cb84eec633e8c502d7cb502d32fc78bf6c1a32321dbb4d84b82815b6a5a': ('미이용산림바이오매스 증명 발급신청서 - 지멧 샘플.xlsx', 'a085df3b42fd7b80d9e3ef3dfb0fbae8206b5aac4418cb63cd7340f1846e4898'),
    # 현장 폴더의 지멧 XLS도 보관 양식과 Workbook 스트림이 동일하다. 두 해시로만 사본을 허용한다.
    '9f5103e377d48a04c703e73192e479e5103ec42ecd3955f0979e20ea644d2821': ('미이용산림바이오매스 증명 발급신청서 - 지멧 샘플.xlsx', 'a085df3b42fd7b80d9e3ef3dfb0fbae8206b5aac4418cb63cd7340f1846e4898'),
    'd8c5fb9fb7fdcca8e4fc9541f32bbd86cefc0a41d72bab411682b47629b52e82': ('미이용산림바이오매스 증명 발급신청서 - 코시플러스 샘플.xlsx', '7b7795bc6655813d6696bbf3a58eed38fe436e6843842b7837d4c48293620ac7'),
}


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def validate(path):
    book = Book(str(path))
    for name in ('1.발급신청서', '6.계측증명서'):
        if not book.has_sheet(name):
            raise ValueError(f'{path.name}에 {name} 시트가 없습니다.')


def vendor_name(label):
    label = re.sub(r'\.xlsx?$', '', str(label), flags=re.I)
    label = re.sub(r'^.*?발급\s*신청서\s*[-_·]?\s*', '', label)
    return re.sub(r'주식회사|유한회사|[㈜㈲]|\([주유]\)|[\s()（）_·]|샘플', '', label)


def sample_list():
    from .templates333 import originals, source_dir
    files, actual = originals('cert')
    result = []
    for f, stamp in files:
        m = re.search(r'발급\s*신청서\s*[-_·]?\s*(.+?)\s*(?:\(?샘플\)?)?$', f.stem)
        label = m.group(1).strip() if m else f.stem
        # 신규 양식 이름 뒤의 갱신일과 차례는 업체 매칭에만 제외한다.
        clean = re.sub(r'\s*(?:[-_. ]*20\d{2}[-_. ]?\d{2}[-_. ]?\d{2}|\(\d+\)|[ _-]+[vV]\d+(?:\.\d+)*)\s*$', '', label)
        clean = re.sub(r'\s*\(?샘플\)?$', '',clean).strip() or label
        result.append(dict(stamp=stamp[0], id=f.stem.replace('(샘플)', ' 샘플'), label=clean, path=str(f),
                           source='14.미이용 증명서 샘플' if actual else '양식원본 사본'))
    duplicate_ids = {x['id'] for x in result if sum(i['id'] == x['id'] for i in result) > 1}
    for item in result:
        if item['id'] in duplicate_ids:
            item['id'] = Path(item['path']).relative_to(source_dir('cert')[0]).as_posix()
    # 최신순은 자동 선택 시 유지하고, 직접 선택 시에도 파일명으로 구별한다.
    seen = set()
    for item in result:
        key=vendor_name(item['label'])
        item['newest']=key not in seen
        seen.add(key)
    return result


def convert_to_xlsx(src, dst_dir):
    """XLS는 읽기 전용으로 열고 매크로·외부 참조 갱신을 끈 채 별도 임시 파일에 저장한다."""
    src = Path(src).resolve()
    dst_dir = Path(dst_dir).resolve()
    dst_dir.mkdir(parents=True, exist_ok=True)
    final = dst_dir / (src.stem + '.xlsx')
    original = digest(src)
    with tempfile.TemporaryDirectory(dir=dst_dir, prefix='cert-') as td:
        dst = Path(td) / final.name
        source = CONVERTED.get(original)
        if source:
            cached = SAMPLE_DIR / source[0]
            if cached.is_file() and digest(cached) == source[1]:
                shutil.copyfile(cached, dst)
        if not dst.exists() and sys.platform == 'win32':
            script = """
$ErrorActionPreference = 'Stop'
$excel = $null
$book = $null
try {
    $excel = New-Object -ComObject Excel.Application
    $excel.Visible = $false
    $excel.DisplayAlerts = $false
    $excel.EnableEvents = $false
    $excel.AskToUpdateLinks = $false
    $excel.AutomationSecurity = 3
    $book = $excel.Workbooks.Open($env:MUI_XLS_SOURCE, 0, $true)
    $book.SaveAs($env:MUI_XLS_DEST, 51)
}
finally {
    if ($null -ne $book) { $book.Close($false) }
    if ($null -ne $excel) { $excel.Quit() }
}
"""
            try:
                subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
                               env=dict(os.environ, MUI_XLS_SOURCE=str(src), MUI_XLS_DEST=str(dst)),
                               timeout=180, capture_output=True, check=True,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            except (OSError, subprocess.SubprocessError):
                if dst.exists():
                    raise ValueError('엑셀 변환 중 오류가 발생했습니다. XLSX 사본을 선택하세요.')
        if not dst.is_file():
            office = shutil.which('soffice') or shutil.which('libreoffice')
            if office:
                subprocess.run([office, '--headless', '--convert-to', 'xlsx', '--outdir', td, str(src)],
                               timeout=300, capture_output=True, check=True)
        if not dst.is_file():
            raise ValueError(f'{src.name} 변환에 실패했습니다. Excel에서 .xlsx 사본을 만들어 거래처별 양식 폴더에 넣으세요.')
        validate(dst)
        if original != digest(src):
            raise ValueError('작업 중 원본이 바뀌었습니다. 새 양식을 다시 선택하세요.')
        dst.replace(final)
    return final


def resolve(path):
    src = Path(path)
    sha = digest(src)
    if src.suffix.lower() == '.xlsx':
        validate(src)
        return src, sha
    if src.suffix.lower() != '.xls':
        raise ValueError('증명서 양식은 XLS·XLSX만 사용할 수 있습니다.')
    pair = CONVERTED.get(sha)
    if pair:
        cached = SAMPLE_DIR / pair[0]
        if cached.is_file() and digest(cached) == pair[1]:
            return cached, sha
    cache = SAMPLE_DIR / '변환본' / sha
    with _LOCK:
        output = cache / (src.stem + '.xlsx')
        check = output.with_suffix('.sha256')
        if check.exists() and output.exists() and digest(output) == check.read_text('ascii').strip():
            validate(output)
            return output, sha
        output = convert_to_xlsx(src, cache)
        if digest(src) != sha:
            raise ValueError('작업 중 원본이 바뀌었습니다. 새 양식을 다시 선택하세요.')
        check.write_text(digest(output), 'ascii')
        return output, sha
