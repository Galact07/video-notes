# Face detection with the face detector built into Windows 10/11 (Windows.Media.FaceAnalysis) - no downloads.
# Usage: powershell -ExecutionPolicy Bypass -File face_detect.ps1 <folder of .jpg> <out.json>
# Output: { "<file name>": [ {x,y,w,h} (pixels), ... ], ... , "_size": {w,h} }
param([string]$Folder, [string]$Out)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.FaceAnalysis.FaceDetector, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }

$detector = Await ([Windows.Media.FaceAnalysis.FaceDetector]::CreateAsync()) ([Windows.Media.FaceAnalysis.FaceDetector])
$fmt = [Windows.Graphics.Imaging.BitmapPixelFormat]::Gray8
$result = [ordered]@{}
foreach ($f in Get-ChildItem -Path $Folder -Filter *.jpg | Sort-Object Name) {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($f.FullName)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $gray = [Windows.Graphics.Imaging.SoftwareBitmap]::Convert($bmp, $fmt)
    $faces = Await ($detector.DetectFacesAsync($gray)) ([System.Collections.Generic.IList[Windows.Media.FaceAnalysis.DetectedFace]])
    $result[$f.Name] = @($faces | ForEach-Object { @{ x = $_.FaceBox.X; y = $_.FaceBox.Y; w = $_.FaceBox.Width; h = $_.FaceBox.Height } })
    if (-not $result.Contains("_size")) { $result["_size"] = @{ w = $bmp.PixelWidth; h = $bmp.PixelHeight } }
    $stream.Dispose()
}
$result | ConvertTo-Json -Depth 5 -Compress | Set-Content -Path $Out -Encoding UTF8
