$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetGenericArguments().Length -eq 1 -and
    $_.GetParameters().Length -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Wait-Result($operation, [type]$resultType) {
    $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}

$languages = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages)
$engines = @($languages | Where-Object {$_.LanguageTag -match '^(zh|en)($|-)'} |
    ForEach-Object {[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($_)})
if (!$engines.Count) {$engines = @([Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages())}
if (!$engines[0]) {throw 'No Windows OCR language is available.'}
$paths = ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())
$results = foreach ($path in $paths) {
    $bitmap = $null
    $stream = $null
    try {
        $file = Wait-Result ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
        $stream = Wait-Result ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Wait-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $transform = [Windows.Graphics.Imaging.BitmapTransform, Windows.Graphics.Imaging, ContentType=WindowsRuntime]::new()
        $scale = [Math]::Min(1, [Math]::Min(2600, [Windows.Media.Ocr.OcrEngine]::MaxImageDimension) / [Math]::Max($decoder.OrientedPixelWidth,$decoder.OrientedPixelHeight))
        $transform.ScaledWidth = [Math]::Max(1, [Math]::Floor($decoder.OrientedPixelWidth*$scale))
        $transform.ScaledHeight = [Math]::Max(1, [Math]::Floor($decoder.OrientedPixelHeight*$scale))
        $bitmap = Wait-Result ($decoder.GetSoftwareBitmapAsync(
            [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,[Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore,
            $transform,[Windows.Graphics.Imaging.ExifOrientationMode]::RespectExifOrientation,
            [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage
        )) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $lines = foreach ($engine in $engines) {
            $recognized = Wait-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            $recognized.Lines | ForEach-Object Text
        }
        [pscustomobject]@{ok=$true;text=(($lines | Select-Object -Unique) -join "`n")}
    } catch {
        [pscustomobject]@{ok=$false;text="";reason=$_.Exception.Message}
    } finally {
        if ($bitmap) {$bitmap.Dispose()}
        if ($stream) {$stream.Dispose()}
    }
}
[Console]::WriteLine((ConvertTo-Json -InputObject @($results) -Compress))
