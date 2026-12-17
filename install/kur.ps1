# Envanter - Windows kurulum / guncelleme (ENVANTER.bat > Kur). Yonetici PowerShell gerekir; bat kendisi ister.
# Idempotent: tekrar calistirmak veriyi (data\), .env'i ve sifreleri KORUR.
# NOT: Bu betik Windows'ta henuz denenmedi (gelistirme ortami Linux). Ilk kurulumda hata olursa ekrandaki metni gonder.
param([string]$Hedef = 'C:\Envanter')
$ErrorActionPreference = 'Stop'
$Paket = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$env:PYTHONUTF8 = '1'

function Adim($m) { Write-Host ''; Write-Host ('>> ' + $m) -ForegroundColor Cyan }
# Soru sormadan once klavye tamponunu bosalt: onceki adimlardan (winget vb.) kalan Enter/tus yanlislikla cevap sayilmasin.
function Sor([string]$Soru, [switch]$Gizli) {
  try { while ([Console]::KeyAvailable) { [void][Console]::ReadKey($true) } } catch {}
  if ($Gizli) { Read-Host $Soru -AsSecureString } else { Read-Host $Soru }
}
function Tamam($m) { Write-Host ('   OK  ' + $m) -ForegroundColor Green }
function Uyari($m) { Write-Host ('   !!  ' + $m) -ForegroundColor Yellow }
function Native([string]$Exe, [string[]]$Arg) {
  $eski = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try { $c = & $Exe @Arg 2>&1 | ForEach-Object { "$_" }; $kod = $LASTEXITCODE } finally { $ErrorActionPreference = $eski }
  [pscustomobject]@{ Cikti = ($c -join "`n"); Kod = $kod }
}

try {
  Adim '1/7 Dosyalar yerlestiriliyor'
  $paketYol = (Resolve-Path $Paket).Path
  $hedefYol = ''; if (Test-Path $Hedef) { $hedefYol = (Resolve-Path $Hedef).Path }
  if ($paketYol -ne $hedefYol) {
    New-Item -ItemType Directory -Force -Path $Hedef | Out-Null
    # data, .env ve venv KORUNUR (guncellemede veri silinmez)
    robocopy $Paket $Hedef /E /XD data venv __pycache__ .git /XF .env *.pyc /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw 'Dosyalar kopyalanamadi (robocopy ' + $LASTEXITCODE + ')' }
    $global:LASTEXITCODE = 0
  }
  Tamam ('Klasor: ' + $Hedef)

  Adim '2/7 Python araniyor (3.10 - 3.13)'
  $py = $null
  foreach ($a in @('py -3.12', 'py -3.13', 'py -3.11', 'py -3.10', 'python')) {
    $p = $a.Split(' ')
    try {
      $s = Native $p[0] (@($p | Select-Object -Skip 1) + @('-c', 'import sys;print("%d.%d"%sys.version_info[:2])'))
      if ($s.Kod -eq 0 -and $s.Cikti -match '^3\.(1[0-3])$') { $py = $a; break }
    } catch {}
  }
  if (-not $py) {
    Uyari 'Uygun Python bulunamadi; winget ile kuruluyor...'
    $w = Native 'winget' @('install', '-e', '--id', 'Python.Python.3.12', '--silent', '--accept-package-agreements', '--accept-source-agreements')
    if ($w.Kod -ne 0) { throw 'Python kurulamadi. https://www.python.org/downloads adresinden Python 3.12 kur ("Add to PATH" isaretli), sonra bu kurulumu tekrar calistir.' }
    Write-Host ''
    $py = 'py -3.12'
  }
  Tamam ('Python: ' + $py)

  Adim '3/7 Sanal ortam ve paketler'
  $vpy = Join-Path $Hedef 'venv\Scripts\python.exe'
  if (-not (Test-Path $vpy)) {
    $p = $py.Split(' ')
    $r = Native $p[0] (@($p | Select-Object -Skip 1) + @('-m', 'venv', (Join-Path $Hedef 'venv')))
    if ($r.Kod -ne 0) { throw ('Sanal ortam kurulamadi: ' + $r.Cikti) }
  }
  $r = Native $vpy @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', (Join-Path $Hedef 'requirements.txt'))
  if ($r.Kod -ne 0) { throw ('Paketler kurulamadi (internet var mi?): ' + $r.Cikti) }
  Tamam 'Paketler hazir'

  Adim '4/7 Ayar dosyasi (.env) ve yonetici sifresi'
  $env_ = Join-Path $Hedef '.env'
  if (-not (Test-Path $env_)) { Copy-Item (Join-Path $Hedef '.env.example') $env_; Tamam '.env olusturuldu' } else { Tamam '.env korundu' }
  $db = Join-Path $Hedef 'data\envanter.db'
  $kullaniciVar = $false
  if (-not (Test-Path $db)) {
    # Eski yedek var mi? (format sonrasi / yeni bilgisayar): bu klasor, C:\Envanter, 'envanteryedek' USB, YEDEK_KLASORU
    $yb = Native $vpy @((Join-Path $Hedef 'scripts\yedek_bul.py'))
    $yd = @($yb.Cikti -split "`n" | Where-Object { $_.Trim() })
    if ($yd.Count -gt 0) {
      Write-Host '   Eski yedek bulundu (veritabani yok):' -ForegroundColor Yellow
      for ($i = 0; $i -lt $yd.Count; $i++) { $p = $yd[$i] -split "`t"; Write-Host ('     ' + ($i + 1) + ') ' + $p[1] + '  ' + $p[2] + ' MB  (' + $p[0] + ')') }
      $c = (Sor '   Geri yuklensin mi? Numara yaz [Enter = hayir, sifirdan kur]').Trim()
      if ($c -match '^\d+$' -and [int]$c -ge 1 -and [int]$c -le $yd.Count) {
        $r = Native $vpy @((Join-Path $Hedef 'scripts\geri_yukle.py'), (($yd[[int]$c - 1] -split "`t")[0]))
        if ($r.Kod -eq 0) { Tamam 'Eski veri geri yuklendi' } else { Uyari ('Geri yukleme olmadi: ' + $r.Cikti) }
      }
    }
  }
  if (Test-Path $db) { $kullaniciVar = $false }
  if (Test-Path $db) {
    $q = Native $vpy @('-c', "import sqlite3,sys;c=sqlite3.connect(sys.argv[1]);print(c.execute('select count(*) from users').fetchone()[0])", $db)
    if ($q.Kod -eq 0 -and $q.Cikti.Trim() -match '^[1-9]') { $kullaniciVar = $true }
  }
  if (-not $kullaniciVar) {
    Write-Host '   Yonetici hesabi olusturulacak. Hazir oldugunuzda Enter tusuna basin (bundan sonra yazdiklariniz cevap sayilir).'
    [void](Sor '   Enter')
    while ($true) {
      $ad = (Sor '   Yonetici kullanici adini yazin ve Enter [bos birakirsaniz: yonetici]').Trim(); if (-not $ad) { $ad = 'yonetici' }
      Write-Host ('   Kullanici adi: ' + $ad) -ForegroundColor Cyan
      $o = (Sor '   Dogruysa Enter, degistirmek icin d yazin').Trim()
      if ($o -notmatch '^(d|D)') { break }
    }
    while ($true) {
      $s1 = Sor '   Sifre (en az 6 karakter)' -Gizli
      $s2 = Sor '   Sifre (tekrar)' -Gizli
      $b1 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s1))
      $b2 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s2))
      if ($b1.Length -ge 6 -and $b1 -eq $b2) { break }
      Uyari 'Sifreler uyusmadi veya 6 karakterden kisa; tekrar dene.'
    }
    $env:ENVANTER_YENI_SIFRE = $b1
    $env:ENVANTER_DATA = ''
    Push-Location $Hedef
    $r = Native $vpy @((Join-Path $Hedef 'scripts\sifre_ayarla.py'), $ad)
    Pop-Location
    Remove-Item Env:\ENVANTER_YENI_SIFRE -ErrorAction SilentlyContinue
    if ($r.Kod -ne 0) { throw ('Sifre ayarlanamadi: ' + $r.Cikti) }
    Tamam ('Yonetici hazir: ' + $ad)
  } else { Tamam 'Kullanicilar mevcut (sifrelere dokunulmadi)' }

  Adim '5/7 Etiket yazicisi'
  $mevcut = ''
  if ((Get-Content $env_ -Raw) -match '(?m)^\s*ETIKET_YAZICI_ADI\s*=\s*(\S.*)$') { $mevcut = $Matches[1].Trim() }
  if ($mevcut) { Tamam ('Secili yazici (.env): ' + $mevcut) }
  else {
    $l = Native $vpy @((Join-Path $Hedef 'scripts\yazicilari_listele.py'), '--satirlar')
    $yz = @($l.Cikti -split "`n" | Where-Object { $_.Trim() } | ForEach-Object { ($_ -split "`t")[0].Trim() })
    if ($yz.Count -eq 0) { Uyari 'Kurulu yazici gorunmuyor. XP-DT325B surucusunu kur, USB ile tak; sonra ENVANTER.bat > Yazici sec.' }
    else {
      $oner = 0
      for ($i = 0; $i -lt $yz.Count; $i++) {
        Write-Host ('     ' + ($i + 1) + ') ' + $yz[$i])
        if (-not $oner -and $yz[$i] -match '(?i)xprinter|xp-|etiket|label|barkod|barcode') { $oner = $i + 1 }
      }
      $soru = '   Etiket yazicisinin numarasi' + $(if ($oner) { " [Enter = $oner]" } else { ' [Enter = simdilik gec]' })
      $c = (Sor $soru).Trim(); if (-not $c -and $oner) { $c = "$oner" }
      if ($c -match '^\d+$' -and [int]$c -ge 1 -and [int]$c -le $yz.Count) {
        Push-Location $Hedef
        Native $vpy @('-c', "import sys;sys.path.insert(0,'app');import ortam;ortam.env_yaz('ETIKET_YAZICI_ADI',sys.argv[1])", $yz[[int]$c - 1]) | Out-Null
        Pop-Location
        Tamam ('Etiket yazicisi secildi: ' + $yz[[int]$c - 1])
      } else { Uyari 'Yazici secilmedi (etiket cikmaz). Sonra: ENVANTER.bat > Yazici sec.' }
    }
  }

  Adim '6/7 Otomatik baslatma, yedek ve guvenlik duvari'
  $pyw = Join-Path $Hedef 'venv\Scripts\pythonw.exe'
  $calistir = Join-Path $Hedef 'scripts\calistir.py'
  $aksiyon = New-ScheduledTaskAction -Execute $pyw -Argument ('"' + $calistir + '"') -WorkingDirectory $Hedef
  $tetik = New-ScheduledTaskTrigger -AtStartup
  $ayar = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
  Register-ScheduledTask -TaskName 'Envanter' -Action $aksiyon -Trigger $tetik -Settings $ayar -User 'SYSTEM' -RunLevel Highest -Force | Out-Null
  $yaks = New-ScheduledTaskAction -Execute $vpy -Argument ('"' + (Join-Path $Hedef 'scripts\yedek.py') + '" --duzenli') -WorkingDirectory $Hedef
  $ytet = New-ScheduledTaskTrigger -Daily -At '02:00'
  Register-ScheduledTask -TaskName 'Envanter yedek' -Action $yaks -Trigger $ytet -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable) -User 'SYSTEM' -RunLevel Highest -Force | Out-Null
  # USB yedek bellegi (birim adi envanteryedek) takilinca en gec 15 dk icinde yedek ona da kopyalanir
  $uk = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 15)
  Register-ScheduledTask -TaskName 'Envanter usb' -Action $yaks -Trigger $uk -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable) -User 'SYSTEM' -RunLevel Highest -Force | Out-Null
  Tamam 'Bilgisayar acilinca Envanter kendiliginden baslar; her gece 02:00 yedek alinir; yedek USB belleginiz takilinca 15 dk icinde kopyalanir'
  $port = 8000
  if ((Get-Content $env_ -Raw) -match '(?m)^\s*DINLE_PORT\s*=\s*(\d+)') { $port = [int]$Matches[1] }
  try {
    Get-NetFirewallRule -DisplayName 'Envanter' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName 'Envanter' -Direction Inbound -Protocol TCP -LocalPort $port -Action Allow -Profile Private | Out-Null
    Tamam ('Guvenlik duvari: ' + $port + ' portu ozel agdan acildi')
  } catch { Uyari ('Guvenlik duvari kurali eklenemedi: ' + $_.Exception.Message) }
  try { powercfg /change standby-timeout-ac 0 | Out-Null; powercfg /change hibernate-timeout-ac 0 | Out-Null; Tamam 'Uyku kapatildi (bilgisayar sunucu gibi acik kalir)' } catch {}

  Adim '7/7 Baslatiliyor'
  Start-ScheduledTask -TaskName 'Envanter'
  $ok = $false
  for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    try { if ((Invoke-WebRequest -UseBasicParsing -Uri ('http://127.0.0.1:' + $port + '/saglik') -TimeoutSec 2).Content -eq 'ok') { $ok = $true; break } } catch {}
  }
  if (-not $ok) { throw ('Uygulama acilmadi. Kayit: ' + (Join-Path $Hedef 'data\sunucu.log') + ' ve data\hatalar.log') }
  Tamam ('Calisiyor: http://127.0.0.1:' + $port)
  $ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notmatch '^(127|169\.254)' -and $_.PrefixOrigin -ne 'WellKnown' } | Select-Object -First 1).IPAddress
  if ($ip) { Write-Host ('   Telefondan: http://' + $ip + ':' + $port + '  (ayni Wi-Fi). QR icin bu adresi Ayarlar sayfasina da yaz.') -ForegroundColor Green }
  Set-Content -Path (Join-Path ([Environment]::GetFolderPath('CommonDesktopDirectory')) 'Envanter.url') -Value ("[InternetShortcut]`r`nURL=http://127.0.0.1:" + $port + "/") -Encoding ASCII
  Write-Host ''
  Write-Host 'KURULUM TAMAM. Gunluk kullanim: ENVANTER.bat' -ForegroundColor Green
}
catch {
  Write-Host ''
  Write-Host ('KURULUM DURDU: ' + $_.Exception.Message) -ForegroundColor Red
  Write-Host 'Bu ekranin metnini gonder; kaldigi yerden tekrar calistirabilirsin (veri korunur).' -ForegroundColor Yellow
  exit 1
}
