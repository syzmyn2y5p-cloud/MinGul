# 에코에너지원 · 카스 SQL Server 연결 및 조회 점검
# 현재 Windows 계정으로만 실행합니다. DB 변경, 비밀번호 입력, 결과 파일 저장 기능이 없습니다.
[CmdletBinding()]
param(
    [string]$ServerName = '',
    [ValidateRange(1,65535)][int]$Port = 1433
)
$ErrorActionPreference = 'Stop'
function Get-CasEndpoint {
    param([string]$Requested)
    if ($Requested) { return $Requested.Trim() }
    $ini = 'C:\Eco_TS2001\Bin\BscData.Ini'
    if (-not (Test-Path -LiteralPath $ini -PathType Leaf)) { throw 'CAS_CONFIG' }
    $source = @()
    $catalog = @()
    foreach ($line in [IO.File]::ReadLines($ini, [Text.Encoding]::Default)) {
        if ($line -match '^\s*SOURCE\s*=\s*(\S+)\s*$') { $source += $Matches[1] }
        if ($line -match '^\s*DBNAME\s*=\s*(\S+)\s*$') { $catalog += $Matches[1] }
    }
    if ($source.Count -ne 1 -or $catalog.Count -ne 1 -or $catalog[0] -ne 'ECO_DB21') { throw 'CAS_CONFIG' }
    return $source[0]
}
function Get-CasFailure {
    param([Exception]$Problem)
    $codes = @()
    while ($null -ne $Problem) {
        if ($Problem -is [Data.SqlClient.SqlException]) {
            $codes += $Problem.Number
            foreach ($err in $Problem.Errors) { $codes += $err.Number }
        }
        if ($Problem -is [ComponentModel.Win32Exception]) { $codes += $Problem.NativeErrorCode }
        $Problem = $Problem.InnerException
    }
    if (!$codes.Count) {return '세부 코드를 확인할 수 없습니다.'}
    $summary = ($codes | Select-Object -Unique) -join ', '
    return "오류 코드 $summary"
}
function Show-CasShape {
    param($Reader,[string]$Label)
    # 값은 출력하지 않고 열 구조와 값의 형태만 표시합니다.
    $shapeCols = @('SKey','Scale_1_Date','Scale_1_Time','Scale_2_Date','Scale_2_Time','UpDt')
    $types = @()
    $empty = @()
    $shapes = @()
    for ($i = 0; $i -lt $Reader.FieldCount; $i++) {
        $name = $Reader.GetName($i)
        $types += ($name + ':' + $Reader.GetDataTypeName($i))
        $isNull = $Reader.IsDBNull($i)
        $text = ''
        if (-not $isNull) {
            $v = $Reader.GetValue($i)
            if ($v -is [DateTime]) { $text = $v.ToString('yyyy-MM-dd HH:mm:ss') } else { $text = [string]$v }
        }
        if ($isNull) { $empty += ($name + '(NULL)') }
        elseif ($text.Trim().Length -eq 0) { $empty += ($name + '(빈 문자열)') }
        if ($shapeCols -contains $name) {
            if ($isNull) { $shapes += ($name + '=NULL') }
            else {
                $shape = [regex]::Replace($text, '\p{L}', 'A')
                $shape = [regex]::Replace($shape, '\d', '9')
                $shapes += ($name + '=[' + $shape + '] 길이 ' + $text.Length)
            }
        }
    }
    $emptyText = '없음'
    if ($empty.Count) { $emptyText = $empty -join ', ' }
    Write-Host ($Label + ' 열 구조 · ' + ($types -join ', '))
    Write-Host ($Label + ' NULL/빈 문자열 열 · ' + $emptyText)
    Write-Host ($Label + ' 값 형태 · ' + ($shapes -join ', '))
}
function Test-CasTable {
    param($Connection,[string]$Label,[string]$Statement)
    $cmd = $null
    $reader = $null
    try {
        $cmd = $Connection.CreateCommand()
        $cmd.CommandTimeout = 6
        $cmd.CommandText = $Statement
        $reader = $cmd.ExecuteReader()
        if ($reader.Read()) { Show-CasShape $reader $Label; return 0 }
        return 2
    } catch {
        Write-Host "$Label 조회 실패 · $(Get-CasFailure $_.Exception)"
        return 1
    } finally {
        if ($null -ne $reader) { $reader.Dispose() }
        if ($null -ne $cmd) { $cmd.Dispose() }
    }
}
function Invoke-CasCheck {
    $conn = $null
    $verify = $null
    $step = '카스 대상 설정'
    try {
        $target = Get-CasEndpoint $ServerName
        if ($target -notmatch '^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$' -or $target.Contains('..')) { throw 'CAS_CONFIG' }
        $b = New-Object System.Data.SqlClient.SqlConnectionStringBuilder
        $b['Data Source'] = "tcp:$target,$Port"
        $b['Initial Catalog'] = 'ECO_DB21'
        $b['Integrated Security'] = $true
        $b['Application Name'] = 'LumiOS CAS read check'
        $b['Connect Timeout'] = 5
        $b['Pooling'] = $false
        $b['ApplicationIntent'] = 'ReadOnly'
        $b['Encrypt'] = $true
        $b['TrustServerCertificate'] = $true
        $conn = New-Object System.Data.SqlClient.SqlConnection($b.ConnectionString)
        $step = '서버 연결 및 Windows 인증'
        $conn.Open()
        $step = '대상 DB 확인'
        $verify = $conn.CreateCommand()
        $verify.CommandTimeout = 6
        $verify.CommandText = 'SELECT DB_NAME()'
        if ($verify.ExecuteScalar() -ne 'ECO_DB21') { throw 'CAS_DB' }
        Write-Host 'ECO_DB21 로그인 확인'
        $step = '조회 확인'
        $tests = @(
            @{label='원료 입고 R';sql='SELECT TOP (1) SKey, StGubun, Scale_1_Date, Scale_1_Time, Scale_2_Date, Scale_2_Time, InOutGubun, ReduWeight, RealWeight, WCompCd, WCompNm, StageCd, GoodCd, GubunCd, DMark, UpDt FROM R_list_ScaleOk'},
            @{label='제품 출고 P';sql='SELECT TOP (1) SKey, StGubun, Scale_1_Date, Scale_1_Time, Scale_2_Date, Scale_2_Time, InOutGubun, ReduWeight, FinalWeight, CustomCd, CustomNm, WCompCd, GoodCd, DMark, UpDt FROM P_list_ScaleOk'}
        )
        $result = 0
        foreach ($test in $tests) {
            $state = Test-CasTable $conn $test.label $test.sql
            if ($state -eq 0) { Write-Host "$($test.label) · 1행 읽기 성공" }
            elseif ($state -eq 2) { Write-Host "$($test.label) · 조회 성공, 반환 행 없음"; if ($result -eq 0) { $result = 3 } }
            else { $result = 2 }
        }
        return $result
    } catch {
        Write-Host "$step 실패 · $(Get-CasFailure $_.Exception)"
        return 1
    } finally {
        if ($null -ne $verify) { $verify.Dispose() }
        if ($null -ne $conn) { $conn.Dispose() }
    }
}
$kst = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow, 'Korea Standard Time')
Write-Host ('카스 읽기 점검 · 한국 시간 ' + $kst.ToString('yyyy-MM-dd HH:mm:ss'))
$rc = Invoke-CasCheck
if ($rc -eq 0) { Write-Host '입고와 출고 조회 확인 완료. 동기화는 실행하지 않았습니다.' }
else { Write-Host '접속 또는 자료 확인이 필요합니다. 오류 단계와 코드만 담당자에게 전달해 주세요.' }
exit $rc
