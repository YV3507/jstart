# webui-mobile/scripts/generate_icons.ps1
# Phase 5 (1): generate Android app icons & splash screens from public/For_Login.png.
# Run on Windows:  powershell -ExecutionPolicy Bypass -File scripts/generate_icons.ps1
#
# Generates:
#   - mipmap-*/ic_launcher.png + ic_launcher_round.png (square + round launcher icons)
#   - mipmap-*/ic_launcher_foreground.png (adaptive icon foreground, full-bleed logo with 6% safe margin)
#   - drawable/splash.png + drawable-port-*/ + drawable-land-*/splash.png (logo on brand gradient)
# Depends on .NET System.Drawing (built into Windows). ASCII-only to avoid PS5.1 encoding issues.

param(
    [string]$Source = (Join-Path $PSScriptRoot '..\public\For_Login.png'),
    [string]$ResDir = (Join-Path $PSScriptRoot '..\android\app\src\main\res')
)

Add-Type -AssemblyName System.Drawing

if (-not (Test-Path $Source)) {
    Write-Error "Source image not found: $Source"
    exit 1
}

$src = [System.Drawing.Image]::FromFile((Resolve-Path $Source).Path)
Write-Output "Source image: $($src.Width)x$($src.Height)"

# Brand gradient background (matches login page #302b63 -> #24243e)
$brandTop = [System.Drawing.Color]::FromArgb(255, 48, 43, 99)
$brandBottom = [System.Drawing.Color]::FromArgb(255, 36, 36, 62)

function Save-Png([System.Drawing.Bitmap]$bmp, [string]$path) {
    $dir = Split-Path $path -Parent
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    $bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
}

function New-SquareImage([int]$size, [bool]$round) {
    $bmp = New-Object System.Drawing.Bitmap($size, $size, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    if ($round) {
        $path = New-Object System.Drawing.Drawing2D.GraphicsPath
        $path.AddEllipse(0, 0, $size, $size)
        $g.SetClip($path)
    }
    $g.DrawImage($src, 0, 0, $size, $size)
    if ($round) { $g.ResetClip() }
    $g.Dispose()
    return $bmp
}

# 1. Launcher icons (square + round)
$iconSizes = @{
    'mipmap-mdpi' = 48; 'mipmap-hdpi' = 72; 'mipmap-xhdpi' = 96
    'mipmap-xxhdpi' = 144; 'mipmap-xxxhdpi' = 192
}
foreach ($dir in $iconSizes.Keys) {
    $s = $iconSizes[$dir]
    Save-Png (New-SquareImage $s $false) (Join-Path (Join-Path $ResDir $dir) 'ic_launcher.png')
    Save-Png (New-SquareImage $s $true) (Join-Path (Join-Path $ResDir $dir) 'ic_launcher_round.png')
}
Write-Output 'Launcher icons: mipmap-*/ic_launcher*.png generated'

# 2. Adaptive icon foreground (full-bleed logo with 6% safe margin)
$fgSizes = @{
    'mipmap-mdpi' = 108; 'mipmap-hdpi' = 162; 'mipmap-xhdpi' = 216
    'mipmap-xxhdpi' = 324; 'mipmap-xxxhdpi' = 432
}
foreach ($dir in $fgSizes.Keys) {
    $s = $fgSizes[$dir]
    $bmp = New-Object System.Drawing.Bitmap($s, $s, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $pad = [int]($s * 0.06)
    $g.DrawImage($src, $pad, $pad, $s - 2 * $pad, $s - 2 * $pad)
    $g.Dispose()
    Save-Png $bmp (Join-Path (Join-Path $ResDir $dir) 'ic_launcher_foreground.png')
}
Write-Output 'Adaptive foreground: mipmap-*/ic_launcher_foreground.png generated'

# 3. Splash screens (logo centered on brand gradient)
function New-Splash([int]$w, [int]$h) {
    $bmp = New-Object System.Drawing.Bitmap($w, $h, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $rect = New-Object System.Drawing.Rectangle(0, 0, $w, $h)
    $brush = New-Object System.Drawing.Drawing2D.LinearGradientBrush($rect, $brandTop, $brandBottom, 135)
    $g.FillRectangle($brush, $rect)
    $brush.Dispose()
    $logoSize = [int]($h * 0.25)
    if ($logoSize -gt [int]($w * 0.35)) { $logoSize = [int]($w * 0.35) }
    $g.DrawImage($src, [int](($w - $logoSize) / 2), [int](($h - $logoSize) / 2), $logoSize, $logoSize)
    $g.Dispose()
    return $bmp
}

$splashSizes = @(
    @{ Dir = 'drawable'; W = 480; H = 800 }
    @{ Dir = 'drawable-port-mdpi'; W = 320; H = 480 }
    @{ Dir = 'drawable-port-hdpi'; W = 480; H = 800 }
    @{ Dir = 'drawable-port-xhdpi'; W = 720; H = 1280 }
    @{ Dir = 'drawable-port-xxhdpi'; W = 960; H = 1600 }
    @{ Dir = 'drawable-port-xxxhdpi'; W = 1280; H = 1920 }
    @{ Dir = 'drawable-land-mdpi'; W = 480; H = 320 }
    @{ Dir = 'drawable-land-hdpi'; W = 800; H = 480 }
    @{ Dir = 'drawable-land-xhdpi'; W = 1280; H = 720 }
    @{ Dir = 'drawable-land-xxhdpi'; W = 1600; H = 960 }
    @{ Dir = 'drawable-land-xxxhdpi'; W = 1920; H = 1280 }
)
foreach ($item in $splashSizes) {
    Save-Png (New-Splash $item.W $item.H) (Join-Path (Join-Path $ResDir $item.Dir) 'splash.png')
}
Write-Output 'Splash screens: drawable*/splash.png generated'

$src.Dispose()
Write-Output 'All done'
