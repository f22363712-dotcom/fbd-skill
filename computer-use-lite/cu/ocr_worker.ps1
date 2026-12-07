[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and
    $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRT($op, $type) {
    $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $t.Wait()
    return $t.Result
}

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('zh-Hans-CN'))
if ($null -eq $engine) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $imgPath = $line.Trim()
    if ($imgPath -eq '') { continue }
    if ($imgPath -eq '__QUIT__') { break }

    if ($null -eq $engine) {
        $errJson = @{ ok = $false; error = 'winrt_ocr_engine_unavailable'; ms = 0; lines = @() } | ConvertTo-Json -Compress
        [Console]::Out.WriteLine($errJson)
        [Console]::Out.Flush()
        continue
    }

    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $stream = $null
    $bmp = $null
    try {
        $file = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imgPath)) ([Windows.Storage.StorageFile])
        $stream = Await-WinRT ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bmp = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = Await-WinRT ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
        $sw.Stop()

        $outLines = @()
        foreach ($ocrLine in $res.Lines) {
            $wordsOut = @()
            foreach ($w in $ocrLine.Words) {
                $r = $w.BoundingRect
                $wordsOut += @{
                    text = [string]$w.Text
                    x = [int][Math]::Round($r.X)
                    y = [int][Math]::Round($r.Y)
                    w = [int][Math]::Round($r.Width)
                    h = [int][Math]::Round($r.Height)
                }
            }
            if ($wordsOut.Count -gt 0) {
                $outLines += @{ words = $wordsOut }
            }
        }
        $payload = @{
            ok = $true
            ms = [int]$sw.ElapsedMilliseconds
            lines = $outLines
        } | ConvertTo-Json -Depth 5 -Compress
        [Console]::Out.WriteLine($payload)
        [Console]::Out.Flush()
    } catch {
        $sw.Stop()
        $errPayload = @{
            ok = $false
            error = $_.Exception.Message
            ms = [int]$sw.ElapsedMilliseconds
            lines = @()
        } | ConvertTo-Json -Compress
        [Console]::Out.WriteLine($errPayload)
        [Console]::Out.Flush()
    } finally {
        if ($null -ne $bmp) {
            try { $bmp.Dispose() } catch {}
        }
        if ($null -ne $stream) {
            try { $stream.Dispose() } catch {}
        }
    }
}
