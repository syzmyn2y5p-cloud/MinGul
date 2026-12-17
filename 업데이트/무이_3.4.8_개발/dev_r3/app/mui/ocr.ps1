param([Parameter(Mandatory=$true)][string]$Folder)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$script:asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1' } | Select-Object -First 1
function Wait-ObjectResult($Async, [Type]$ReturnType) {
    $task = $script:asTask.MakeGenericMethod($ReturnType).Invoke($null, @($Async))
    if (-not $task.Wait(45000)) { throw 'OCR operation timed out' }
    return $task.Result
}
$lang = [Windows.Globalization.Language]::new('ko')
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
if ($null -eq $engine) {
    [Console]::Write('{"error":"KOREAN_OCR_UNAVAILABLE","rows":[]}')
    exit 0
}
$result = @()
foreach ($item in (Get-ChildItem -LiteralPath $Folder -File -Filter '*.png' | Sort-Object Name)) {
    $bitmap=$null
    $stream=$null
    try {
        $buffer = [IO.MemoryStream]::new([IO.File]::ReadAllBytes($item.FullName))
        $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($buffer)
        $decoder = Wait-ObjectResult ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Wait-ObjectResult ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $out = Wait-ObjectResult ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $words = New-Object System.Collections.ArrayList
        $li = 0
        foreach ($ln in $out.Lines) {
            foreach ($w in $ln.Words) {
                $r = $w.BoundingRect
                [void]$words.Add(@([math]::Round($r.X, 1), [math]::Round($r.Y, 1), [math]::Round($r.Width, 1), [math]::Round($r.Height, 1), $w.Text, $li))
            }
            $li++
        }
        $angle = 0
        if ($null -ne $out.TextAngle) { $angle = [math]::Round([double]$out.TextAngle, 2) }
        $result += [pscustomobject]@{name=$item.Name; text=(($out.Lines | ForEach-Object {$_.Text}) -join [Environment]::NewLine); angle=$angle; w=$bitmap.PixelWidth; h=$bitmap.PixelHeight; words=$words}
    } catch {
        $result += [pscustomobject]@{name=$item.Name; text=''; error='OCR_PAGE_FAILED'}
    } finally {
        if ($bitmap) { $bitmap.Dispose() }
        if ($stream) { $stream.Dispose() }
    }
}
[Console]::Write((ConvertTo-Json -InputObject @{rows=@($result)} -Depth 6 -Compress))

