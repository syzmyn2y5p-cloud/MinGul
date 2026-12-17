# 에코에너지원 통합 OS 4.0.5 - 이 컴퓨터(통합 OS 설치 컴퓨터)에서 카스 계근 DB 연결 정보 저장
# 메인 컴퓨터 이름과 읽기 계정을 입력하면 접속을 시험한 뒤 %LOCALAPPDATA%\EcoEnergy 에 저장합니다.
# 비밀번호는 윈도우 사용자 보호(DPAPI)로 암호화돼 이 윈도우 사용자만 풀 수 있습니다. 설치 폴더에는 넣지 않습니다.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
# 예상 못 한 오류도 창이 바로 닫히지 않게 보여 주고, 같은 폴더의 '연결오류.txt'에 남긴다(비밀번호는 들어가지 않음).
trap {
  $msg = ($_ | Out-String)
  try { Set-Content -Encoding UTF8 -Path (Join-Path $PSScriptRoot '연결오류.txt') -Value ((Get-Date).ToString('yyyy-MM-dd HH:mm:ss') + "`r`n" + $msg) } catch {}
  Write-Host ''; Write-Host ('오류: ' + $msg) -ForegroundColor Yellow
  Write-Host "같은 폴더에 '연결오류.txt'로 남겼습니다."
  Read-Host '끝내려면 Enter'; exit 1
}
function Stop-With($text) { Write-Host ''; Write-Host $text -ForegroundColor Yellow; Read-Host '끝내려면 Enter'; exit 1 }
Write-Host '카스 계근 DB 연결 (에코에너지원 통합 OS 4.0.5)' -ForegroundColor Cyan
$server = Read-Host '메인 컴퓨터 이름 (메인 컴퓨터 설정 끝에 표시된 이름)'
if (-not $server) { Stop-With '메인 컴퓨터 이름이 필요합니다.' }
# 창(자격 증명 요청)이 화면 뒤나 밖에 떠서 안 보이는 경우가 있어 이 검은 창에서 바로 받는다.
$secret = Read-Host '1번에서 정한 eco_reader 비밀번호 (입력해도 글자가 보이지 않음)' -AsSecureString
if (-not $secret -or $secret.Length -eq 0) { Stop-With '비밀번호가 필요합니다.' }
$cred = New-Object System.Management.Automation.PSCredential('eco_reader', $secret)
$pw = $cred.Password; $pw.MakeReadOnly()
$sc = New-Object System.Data.SqlClient.SqlCredential($cred.UserName, $pw)
# PowerShell은 연결 문자열 도우미의 속성·색인을 사전처럼 바꿔 버려 오류가 나므로 글로 직접 만든다.
$srv = ([string]($server)).Trim(); if ($srv -match '[;="'']') { throw '컴퓨터 이름에 쓸 수 없는 글자가 있습니다.' }
$connText = 'Data Source=' + $srv + ';Initial Catalog=ECO_DB21;Encrypt=True;TrustServerCertificate=True;Connect Timeout=15;Application Name=EcoEnergy-ReadOnly'
$cn = New-Object System.Data.SqlClient.SqlConnection($connText, $sc)
try { $cn.Open() } catch { Stop-With ('접속하지 못했습니다: ' + $_.Exception.Message + "`n메인 컴퓨터가 켜져 있는지, 이름과 비밀번호가 맞는지 확인하세요.") }
try {
  $c = $cn.CreateCommand(); $c.CommandText = 'SELECT COUNT_BIG(SKey) FROM dbo.R_list_ScaleOk'
  $n = [long]$c.ExecuteScalar()
} catch { $cn.Close(); Stop-With ('접속은 됐지만 입고 표를 읽지 못했습니다: ' + $_.Exception.Message + "`n메인 컴퓨터 설정(1번)을 다시 실행하세요.") }
$cn.Close()
$dir = Join-Path $env:LOCALAPPDATA 'EcoEnergy'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$cred | Export-Clixml -Path (Join-Path $dir 'cas_db405.cred.xml')
[ordered]@{ server = $server; database = 'ECO_DB21'; login = $cred.UserName; savedAt = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss') } |
  ConvertTo-Json | Set-Content -Encoding UTF8 -Path (Join-Path $dir 'cas_db405.json')
Write-Host ''
Write-Host ('연결을 확인했습니다. 입고 전표 ' + $n.ToString('N0') + '건을 읽을 수 있습니다.') -ForegroundColor Green
Write-Host '통합 OS가 1분 안에 계근 DB를 처음 읽습니다. 자동화 센터의 계근 칸과 원재료 입고에서 상태를 볼 수 있습니다.'
Read-Host '끝내려면 Enter'
