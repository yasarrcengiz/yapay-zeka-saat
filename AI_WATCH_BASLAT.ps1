$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

Write-Host ''
Write-Host '==========================================' -ForegroundColor Cyan
Write-Host '          AI-WATCH - GERCEK AI' -ForegroundColor Cyan
Write-Host '==========================================' -ForegroundColor Cyan
Write-Host 'API anahtarin ekranda gosterilmeden alinacak.'
Write-Host 'Anahtari bu sohbete veya herhangi bir web sayfasina yapistirma.'
Write-Host ''

if (-not $env:OPENAI_API_KEY) {
    $secureKey = Read-Host 'AI-WATCH API anahtarini gir (yazdiklarin gizli)' -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
    try {
        $plainKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
        if ([string]::IsNullOrWhiteSpace($plainKey) -or -not $plainKey.StartsWith('sk-')) {
            throw 'Anahtar beklenen formatta degil. OpenAI anahtarinin tamamini yeniden kontrol et.'
        }
        $env:OPENAI_API_KEY = $plainKey
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
        $plainKey = $null
    }
}

$python = Get-Command py -ErrorAction SilentlyContinue
if (-not $python) {
    throw 'Python Launcher (py) bulunamadi. Python kurulumunu kontrol et.'
}

# Start the server as a child process. It inherits the key in memory, but the key
# is not written to a file or permanently saved in Windows environment settings.
$serverProcess = Start-Process -FilePath $python.Source -ArgumentList 'server.py' -WorkingDirectory $PSScriptRoot -PassThru
Start-Sleep -Seconds 2
if ($serverProcess.HasExited) {
    throw 'AI-WATCH sunucusu baslatilamadi. Port 8000 baska bir uygulama tarafindan kullaniliyor olabilir.'
}

Start-Process 'http://127.0.0.1:8000'
Write-Host ''
Write-Host 'AI-WATCH acildi. Sunucu penceresini kapatma.' -ForegroundColor Green
Write-Host 'Sunucuyu kapatmak icin acilan Python penceresinde CTRL+C kullan.' -ForegroundColor Yellow
