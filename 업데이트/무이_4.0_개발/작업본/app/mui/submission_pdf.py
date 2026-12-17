"""인쇄용 신청서. 별도 Excel 인스턴스가 임시 사본을 인쇄하고 원본은 저장하지 않는다."""
from hashlib import file_digest
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading

PRINT_REVISION = '3.4.6'
_RENDER_LOCK = threading.Lock()
_ERROR = re.compile(r'#(?:REF!|DIV/0!|VALUE!|N/A\b|NAME\?|NUM!|NULL!|SPILL!|CALC!|BLOCKED!|CONNECT!)', re.I)


class PrintProblem(ValueError):
    """화면에서 안내할 수 있는 인쇄 문제."""


class Overflow(PrintProblem):
    pass


def digest(path):
    with Path(path).open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


# 파일명과 입력값은 명령문에 삽입하지 않는다. Excel 인쇄의 자동 열기, 매크로,
# 링크 갱신을 끈다. 기존 Excel이 연결된 경우 사용자 세션을 제어하거나 닫지 않는다.
_EXCEL = r"""
$ErrorActionPreference = 'Stop'
function Test-MuiReferenceSheet([string]$name) {
    # 파일별 번호, 복사본 접미사, 공백, 숨은 구분자가 달라도 거래처 탭은 참고용이다.
    $compact = $name.Normalize() -replace '[\s\p{Cf}\p{P}]', ''
    return ($compact.Contains('거래처') -or $compact -match '^(?:입력근거|검토표|수량역산표)')
}
$missing = [Type]::Missing
$excel = $null
$book = $null
$own = $false
$stage = 'start'
try {
    $excel = New-Object -ComObject Excel.Application
    if ($excel.Visible -or $excel.Workbooks.Count -ne 0) { throw 'busy' }
    $own = $true
    $excel.Visible = $false
    $excel.DisplayAlerts = $false
    $excel.EnableEvents = $false
    $excel.AskToUpdateLinks = $false
    $excel.AutomationSecurity = 3
    $excel.ScreenUpdating = $false
    $stage = 'open'
    $book = $excel.Workbooks.Open($env:MUI_PRINT_SOURCE, 0, $true, $missing, '', '', $true, $missing, $missing, $false, $false, $missing, $false)
    $stage = 'calc'
    $excel.CalculateFull()
    $stage = 'layout'
    $count = 0
    foreach ($sheet in $book.Sheets) {
        if ($sheet.Visible -ne -1) { continue }
        if ($sheet.Type -ne -4167 -or (Test-MuiReferenceSheet $sheet.Name)) {
            $sheet.Visible = 0
            continue
        }
        $area = $sheet.PageSetup.PrintArea
        if (-not $area) {
            $any = $excel.WorksheetFunction.CountA($sheet.UsedRange)
            if ($any -eq 0) {
                if ($sheet.Shapes.Count -eq 0) {
                    $sheet.Visible = 0
                    continue
                }
                # 셀은 비어 있고 등록증 그림만 들어 있는 구형 원목생산업 시트
                $lastRow = 1
                $lastCol = 1
                foreach ($shape in $sheet.Shapes) {
                    $last = $shape.BottomRightCell
                    $lastRow = [Math]::Max([int]$lastRow, [int]$last.Row)
                    $lastCol = [Math]::Max([int]$lastCol, [int]$last.Column)
                }
                $area = $sheet.Range($sheet.Cells.Item(1,1),$sheet.Cells.Item($lastRow,$lastCol)).Address()
                $sheet.PageSetup.PrintArea = $area
                $sheet.PageSetup.Zoom = $false
                $sheet.PageSetup.FitToPagesWide = 1
                $sheet.PageSetup.FitToPagesTall = 1
            }
        }
        if ($env:MUI_PRINT_FIT -eq '1') {
            if ($area) { $scope = $sheet.Range($area) } else { $scope = $sheet.UsedRange }
            foreach ($kind in 2,-4123) {
                $numbers = $null
                try { $numbers = $scope.SpecialCells($kind,1) } catch {}
                if ($null -eq $numbers) { continue }
                foreach ($cell in $numbers.Cells) {
                    if ([string]$cell.Text -match '^#+$') {
                        $range = $cell.MergeArea
                        $range.WrapText = $false
                        $range.ShrinkToFit = $true
                    }
                }
            }
        }
        $count++
    }
    if ($count -eq 0) { throw 'empty' }
    # 사본의 거래처 탭이 실제 숨겨졌는지 다시 확인한다. 원본의 연결 수식은 그대로 둔다.
    foreach ($sheet in $book.Sheets) {
        if ($sheet.Visible -eq -1 -and (Test-MuiReferenceSheet $sheet.Name)) { throw 'reference' }
    }
    $stage = 'print'
    $book.ExportAsFixedFormat(0,$env:MUI_PRINT_OUT,0,$false,$false,$missing,$missing,$false)
    Write-Output ("MUI-SHEETS:" + $count)
}
catch {
    Write-Output ("MUI-ERROR:" + $stage)
    throw
}
finally {
    if ($null -ne $book) { try { $book.Close($false) } catch {} }
    if ($own) { try { $excel.Quit() } catch {} }
    if ($null -ne $book) { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($book) }
    if ($null -ne $excel) { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($excel) }
}
"""


def _excel(source, output, fit):
    if sys.platform != 'win32':
        raise PrintProblem('신청서 PDF는 Microsoft Excel이 설치된 Windows에서 만들 수 있습니다.')
    host = (Path(os.environ.get('SystemRoot', r'C:\Windows')) /
            'System32/WindowsPowerShell/v1.0/powershell.exe')
    env = dict(os.environ, MUI_PRINT_SOURCE=str(source), MUI_PRINT_OUT=str(output),
               MUI_PRINT_FIT='1' if fit else '0')
    try:
        run = subprocess.run(
            [str(host), '-NoProfile', '-NonInteractive', '-STA', '-Command', _EXCEL],
            env=env, capture_output=True, timeout=140,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired as e:
        raise PrintProblem('Excel 인쇄 대기 시간이 길어졌습니다. Excel 알림 창을 확인하고 PDF를 다시 받으세요.') from e
    except OSError as e:
        raise PrintProblem('Excel 인쇄 도구를 시작할 수 없습니다. Windows PowerShell과 Excel을 확인하세요.') from e
    ok = re.search(rb'MUI-SHEETS:(\d+)', run.stdout)
    if run.returncode or not ok or not output.is_file():
        reasons = {
            b'start': 'Microsoft Excel을 실행할 수 없습니다. Excel 설치 상태와 실행 권한을 확인하세요.',
            b'open': 'Excel에서 신청서를 열 수 없습니다. 암호나 파일 차단 여부를 확인하세요.',
            b'calc': 'Excel에서 수식을 계산할 수 없습니다. 신청서의 참조와 입력값을 확인하세요.',
            b'layout': 'Excel 인쇄 범위를 확인할 수 없습니다. 시트 보호와 기본 프린터를 확인하세요.',
            b'print': 'Excel에서 PDF를 인쇄할 수 없습니다. 인쇄 영역과 기본 프린터를 확인하세요.',
        }
        stage = re.search(rb'MUI-ERROR:(\w+)', run.stdout)
        raise PrintProblem(reasons.get(stage[1] if stage else b'', 'Excel 인쇄 오류입니다. PDF를 다시 받으세요.'))
    return int(ok[1])


def _verify(output, expected):
    from pypdf import PdfReader
    with output.open('rb') as f:
        doc = PdfReader(f)
        count = len(doc.pages)
        if not count or count < expected:
            raise PrintProblem('인쇄에서 빠진 시트가 있습니다. Excel의 인쇄 영역을 확인하세요.')
        for i, page in enumerate(doc.pages, 1):
            content = page.get_contents()
            if content is None or not content.get_data().strip():
                raise PrintProblem(f'PDF {i}쪽이 비어 있습니다. Excel의 인쇄 영역을 확인하세요.')
            text = page.extract_text() or ''
            if not text.strip() and not re.search(rb'\b(?:Do|BI)\b', content.get_data()):
                raise PrintProblem(f'PDF {i}쪽에 인쇄할 내용이 없습니다. Excel의 인쇄 영역을 확인하세요.')
            if re.search(r'#(?:[ \t]*#)+', text):
                raise Overflow(f'PDF {i}쪽에 너비가 부족한 값(##)이 있습니다. Excel의 열 너비와 날짜를 확인하세요.')
            err = _ERROR.search(text)
            if err:
                raise PrintProblem(f'PDF {i}쪽에서 수식 오류({err[0]})를 발견했습니다. Excel 입력값을 확인하세요.')
        return count


def render(source, output):
    """정상적으로 검증한 인쇄본만 지정 위치로 옮긴다. 이전 결과물은 실패 시 유지한다."""
    source, output = Path(source).resolve(), Path(output).absolute()
    if source.suffix.lower() not in ('.xlsx', '.xlsm', '.xls') or output.suffix.lower() != '.pdf':
        raise PrintProblem('Excel 신청서와 PDF 저장 경로를 확인하세요.')
    if output.is_symlink():
        raise PrintProblem('PDF 저장 경로를 확인하세요.')
    with _RENDER_LOCK, tempfile.TemporaryDirectory(prefix='mui-print-', ignore_cleanup_errors=True) as td:
        copy = Path(td) / ('form' + source.suffix.lower())
        shutil.copyfile(source, copy)
        src_hash = digest(copy)
        for fit in (False, True):
            tmp = Path(td) / ('adjusted.pdf' if fit else 'form.pdf')
            sheets = _excel(copy, tmp, fit)
            try:
                pages = _verify(tmp, sheets)
                break
            except Overflow:
                if fit:
                    raise
        result = dict(pdfSourceSha256=src_hash, pdfSha256=digest(tmp), pdfPages=pages,
                      pdfSheets=sheets, pdfAutoFit=fit, pdfPrintRevision=PRINT_REVISION)
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix='mui-print-', delete=False) as f:
            stage = Path(f.name)
        try:
            shutil.copyfile(tmp, stage)
            if digest(source) != src_hash:
                raise PrintProblem('인쇄 중에 Excel 파일이 변경됐습니다. 저장한 뒤 PDF를 다시 받으세요.')
            os.replace(stage, output)
        finally:
            stage.unlink(missing_ok=True)
    return result
