# 에코에너지원 통합 OS 4.0.5 - 카스 계근 DB 읽기 전용 계정 만들기 (메인 컴퓨터에서 한 번만 실행)
# 하는 일: 이 컴퓨터 SQL Server의 ECO_DB21에 읽기 전용 로그인 eco_reader 를 만들고,
#          입고(R_list_ScaleOk)·출고(P_list_ScaleOk)의 필요한 열에만 읽기(SELECT) 권한을 줍니다.
# 하지 않는 일: 관리자(sa) 계정 사용, 계근 자료 변경·삭제, 방화벽·인증 방식 변경, 차량번호·기사 정보 열 권한.
# 비밀번호는 이 화면에서 직접 입력하며 파일이나 채팅에 남기지 않습니다.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$Database = 'ECO_DB21'
$Login = 'eco_reader'
$Want = [ordered]@{
  'R_list_ScaleOk' = @('SKey','StGubun','Scale_1_Date','Scale_1_Time','Scale_1_Weight','Scale_2_Date','Scale_2_Time','Scale_2_Weight','InOutGubun','ReduWeight','RealWeight','StageNm','WCompNm','GubunNm','GroupNm','GoodNm','DMark','UpDt')
  'P_list_ScaleOk' = @('SKey','StGubun','Scale_1_Date','Scale_1_Time','Scale_1_Weight','Scale_2_Date','Scale_2_Time','Scale_2_Weight','InOutGubun','ReduWeight','ReduRate','RealWeight','FinalWeight','CustomNm','AreaNm','GoodNm','DMark','UpDt')
}
function Stop-With($text) { Write-Host ''; Write-Host $text -ForegroundColor Yellow; Read-Host '끝내려면 Enter'; exit 1 }
Write-Host '카스 계근 DB 읽기 전용 계정 만들기 (에코에너지원 통합 OS 4.0.5)' -ForegroundColor Cyan
Write-Host '이 컴퓨터(메인 컴퓨터)의 SQL Server에 "읽기만 가능한 계정"을 하나 만듭니다. 계근 자료는 바꾸지 않습니다.'
$instance = Read-Host 'SQL 서버 인스턴스 (보통 그냥 Enter)'
if (-not $instance) { $instance = '.' }
# PowerShell은 연결 문자열 도우미의 속성·색인을 사전처럼 바꿔 버려 오류가 나므로 글로 직접 만든다.
$srv = ([string]($instance)).Trim(); if ($srv -match '[;="'']') { throw '컴퓨터 이름에 쓸 수 없는 글자가 있습니다.' }
$connText = 'Data Source=' + $srv + ';Initial Catalog=master;Integrated Security=True;Encrypt=True;TrustServerCertificate=True;Connect Timeout=15;Application Name=EcoEnergy-Setup'
$cn = New-Object System.Data.SqlClient.SqlConnection $connText
try { $cn.Open() } catch { Stop-With ('지금 윈도우 계정으로 SQL에 들어가지 못했습니다: ' + $_.Exception.Message + "`n카스 업체에 'ECO_DB21 읽기 전용 계정 만들기'를 요청하거나, SQL 관리 권한이 있는 윈도우 계정으로 다시 실행하세요. (sa 계정은 쓰지 않습니다)") }
function New-Cmd($sql, $params) {
  $c = $cn.CreateCommand(); $c.CommandText = $sql
  if ($params) { foreach ($k in $params.Keys) { [void]$c.Parameters.AddWithValue($k, $params[$k]) } }
  return $c
}
function Scalar($sql, $params) { return (New-Cmd $sql $params).ExecuteScalar() }
function Run($sql, $params) { [void](New-Cmd $sql $params).ExecuteNonQuery() }
if ((Scalar "SELECT IS_SRVROLEMEMBER('sysadmin') + IS_SRVROLEMEMBER('securityadmin')") -lt 1) {
  Stop-With '이 윈도우 계정에는 SQL 계정을 만들 권한이 없습니다. 카스 업체에 읽기 전용 계정 생성을 요청하세요.'
}
if ([int](Scalar "SELECT CONVERT(int, SERVERPROPERTY('IsIntegratedSecurityOnly'))") -eq 1) {
  Stop-With 'SQL이 윈도우 인증만 받도록 되어 있어 읽기 계정으로 접속할 수 없습니다. 인증 방식 변경은 카스 업체와 상의하세요. (이 파일은 바꾸지 않습니다)'
}
if (-not (Scalar 'SELECT DB_ID(@d)' @{ '@d' = $Database })) { Stop-With ($Database + ' DB를 찾지 못했습니다. 메인 컴퓨터가 맞는지 확인하세요.') }
Write-Host ''
Write-Host ('읽기 계정 이름: ' + $Login)
$p1 = Read-Host '새 비밀번호 (12자 이상, 이 화면에만 입력)' -AsSecureString
$p2 = Read-Host '한 번 더 입력' -AsSecureString
$t1 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($p1))
$t2 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($p2))
if ($t1 -ne $t2) { Stop-With '두 비밀번호가 다릅니다. 다시 실행하세요.' }
if ($t1.Length -lt 12) { Stop-With '비밀번호는 12자 이상으로 해 주세요.' }
$exists = [int](Scalar 'SELECT COUNT(*) FROM sys.server_principals WHERE name = @n' @{ '@n' = $Login })
# CREATE/ALTER LOGIN은 비밀번호를 매개변수로 받지 않아, SQL 안에서 QUOTENAME으로 감싼 문장을 만들어 실행한다.
$q = [char]39
if ($exists) {
  $sql = 'DECLARE @s nvarchar(max) = N' + $q + 'ALTER LOGIN [' + $Login + '] WITH PASSWORD = ' + $q + ' + QUOTENAME(@p, ' + $q + $q + $q + $q + '); EXEC (@s);'
} else {
  $sql = 'DECLARE @s nvarchar(max) = N' + $q + 'CREATE LOGIN [' + $Login + '] WITH PASSWORD = ' + $q + ' + QUOTENAME(@p, ' + $q + $q + $q + $q + ') + N' + $q + ', CHECK_POLICY = ON, DEFAULT_DATABASE = [' + $Database + ']' + $q + '; EXEC (@s);'
}
Run $sql @{ '@p' = $t1 }
$t1 = $null; $t2 = $null
$cn.ChangeDatabase($Database)
if (-not [int](Scalar 'SELECT COUNT(*) FROM sys.database_principals WHERE name = @n' @{ '@n' = $Login })) {
  Run ('CREATE USER [' + $Login + '] FOR LOGIN [' + $Login + ']')
}
foreach ($t in $Want.Keys) {
  $have = @{}
  $c = New-Cmd "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = @t" @{ '@t' = $t }
  $r = $c.ExecuteReader(); while ($r.Read()) { $have[$r.GetString(0)] = 1 }; $r.Close()
  # 4.0.8: 단가·금액 열이 있으면 같이 읽는다(통계용, 밍굴 12-16). 차량·기사 열은 넣지 않는다.
  $price = @($have.Keys | Where-Object { $_ -match '(?i)danga|price|amt|amount|money|cost|kumak|gumak|단가|금액' -and $_ -notmatch '(?i)car|driver|tel|phone|hp' })
  $cols = @(@($Want[$t]) + $price | Where-Object { $have.ContainsKey($_) } | Select-Object -Unique)
  if (-not $cols) { Write-Host ($t + ' 표가 없어 건너뜁니다.') -ForegroundColor Yellow; continue }
  Run ('GRANT SELECT ON dbo.[' + $t + '] (' + (($cols | ForEach-Object { '[' + $_ + ']' }) -join ', ') + ') TO [' + $Login + ']')
  Write-Host ($t + ' 읽기 권한: ' + ($cols -join ', '))
  if ($price) { Write-Host ($t + ' 단가·금액 열: ' + ($price -join ', ')) -ForegroundColor Green } else { Write-Host ($t + ' 단가·금액 열: 없음') }
}
$cn.Close()
Write-Host ''
Write-Host '완료했습니다. 이 계정은 위 열을 읽기만 할 수 있습니다.' -ForegroundColor Green
Write-Host ('통합 OS가 있는 컴퓨터에서 2_이컴퓨터_계근DB_연결.cmd를 실행하고, 메인 컴퓨터 이름에 ' + $env:COMPUTERNAME + ' 을(를) 입력하세요.')
Read-Host '끝내려면 Enter'
