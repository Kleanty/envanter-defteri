@echo off
rem Envanter - TEK GIRIS NOKTASI. Cift tikla: numarali menu acilir (yonetici izni sorarsa "Evet" de).
rem Menusuz: ENVANTER.bat kur ^| baslat ^| durdur ^| yeniden ^| yedek ^| geri-yukle ^| sifre ^| yazici ^| deneme ^| adres ^| drive ^| rapor ^| domain ^| kaldir
rem CMD TUZAGI: parantezli bloklarin icinde echo metninde kapanis parantezi yazma. Bu dosyada parantezli blok KULLANILMAZ (goto ile yazildi).
setlocal EnableExtensions
chcp 65001 >nul
set PYTHONUTF8=1
set "PAKET=%~dp0"
if "%PAKET:~-1%"=="\" set "PAKET=%PAKET:~0,-1%"

fltmc >nul 2>&1
if not errorlevel 1 goto :yonetici_var
if "%~1"=="elev" goto :yonetici_yok
echo Yonetici izni isteniyor...
set "BU_DOSYA=%~f0"
set "BU_ARG=elev %*"
powershell -NoProfile -Command "try { Start-Process -FilePath $env:BU_DOSYA -ArgumentList $env:BU_ARG -Verb RunAs -ErrorAction Stop } catch { exit 1 }"
if errorlevel 1 pause
exit /b

:yonetici_yok
echo Yonetici izni alinamadi. Dosyaya sag tikla - "Yonetici olarak calistir".
pause
exit /b 1

:yonetici_var
if "%~1"=="elev" shift
set "KOMUT=%~1"

:dongu
set "KOK=%PAKET%"
if exist "C:\Envanter\venv\Scripts\python.exe" set "KOK=C:\Envanter"
set "PY=%KOK%\venv\Scripts\python.exe"
if not "%KOMUT%"=="" goto :komut_calistir

:menu
echo.
echo   ===== ENVANTER =====
if exist "%PY%" echo   Kurulu: %KOK%
if not exist "%PY%" echo   UYARI: kurulum yapilmamis. Once 9 ile kur.
echo.
echo    1^) Baslat            2^) Durdur            3^) Yeniden baslat
echo    4^) Yedek al          5^) Yedekten geri yukle
echo    6^) Sifre degistir / kullanici ekle
echo    7^) Yazici sec        8^) Deneme etiketi bas
echo    9^) Kur / guncelle    10^) Kaldir
echo   11^) Adres: telefondan nasil acilir
echo   12^) Google Drive yedegi kur  ^(istege bagli^)
echo   13^) Hata raporu olustur
echo   14^) Alan adi ^(domain^) bagla  ^(istege bagli^)
echo   15^) https sertifikasi al  ^(alan adi gerekir^)
echo   16^) Bulut etiket koprusu kur ^(yazici bu bilgisayarda, uygulama bulutta^)
echo    0^) Cikis
echo.
set "SEC="
set /p "SEC=  Secim: "
if "%SEC%"=="0" exit /b 0
if "%SEC%"=="" goto :menu
set "KOMUT="
if "%SEC%"=="1" set "KOMUT=baslat"
if "%SEC%"=="2" set "KOMUT=durdur"
if "%SEC%"=="3" set "KOMUT=yeniden"
if "%SEC%"=="4" set "KOMUT=yedek"
if "%SEC%"=="5" set "KOMUT=geri-yukle"
if "%SEC%"=="6" set "KOMUT=sifre"
if "%SEC%"=="7" set "KOMUT=yazici"
if "%SEC%"=="8" set "KOMUT=deneme"
if "%SEC%"=="9" set "KOMUT=kur"
if "%SEC%"=="10" set "KOMUT=kaldir"
if "%SEC%"=="11" set "KOMUT=adres"
if "%SEC%"=="12" set "KOMUT=drive"
if "%SEC%"=="13" set "KOMUT=rapor"
if "%SEC%"=="14" set "KOMUT=domain"
if "%SEC%"=="15" set "KOMUT=sertifika"
if "%SEC%"=="16" set "KOMUT=kopru"
if "%KOMUT%"=="" echo Gecersiz secim.
if "%KOMUT%"=="" goto :menu

:komut_calistir
set "K=%KOMUT%"
set "KOMUT="
if "%K%"=="kur" goto :k_kur
if "%K%"=="kaldir" goto :k_kaldir
if not exist "%PY%" echo Kurulum yapilmamis. Once kur.
if not exist "%PY%" goto :bitti
if "%K%"=="baslat" goto :k_baslat
if "%K%"=="durdur" goto :k_durdur
if "%K%"=="yeniden" goto :k_yeniden
if "%K%"=="yedek" "%PY%" "%KOK%\scripts\yedek.py"
if "%K%"=="yedek" goto :bitti
if "%K%"=="geri-yukle" goto :k_geri
if "%K%"=="sifre" "%PY%" "%KOK%\scripts\sifre_ayarla.py"
if "%K%"=="sifre" goto :bitti
if "%K%"=="yazici" goto :k_yazici
if "%K%"=="deneme" "%PY%" "%KOK%\scripts\etiket_deneme.py"
if "%K%"=="deneme" goto :bitti
if "%K%"=="adres" goto :k_adres
if "%K%"=="drive" "%PY%" "%KOK%\scripts\drive_kur.py"
if "%K%"=="drive" goto :bitti
if "%K%"=="rapor" "%PY%" "%KOK%\scripts\hata_raporu.py"
if "%K%"=="rapor" goto :bitti
if "%K%"=="domain" goto :k_domain
if "%K%"=="sertifika" goto :k_sertifika
if "%K%"=="kopru" goto :k_kopru
echo Bilinmeyen komut: %K%
goto :bitti

:k_kur
powershell -NoProfile -ExecutionPolicy Bypass -File "%PAKET%\install\kur.ps1"
goto :bitti

:k_kaldir
echo Envanter servisi ve gorevleri kaldirilacak. VERI (data klasoru) silinmez.
set "ONAY="
set /p "ONAY=Emin misin? [e/H]: "
if /i not "%ONAY%"=="e" goto :bitti
schtasks /End /TN "Envanter" >nul 2>&1
schtasks /Delete /TN "Envanter" /F >nul 2>&1
schtasks /Delete /TN "Envanter yedek" /F >nul 2>&1
schtasks /Delete /TN "Envanter usb" /F >nul 2>&1
powershell -NoProfile -Command "Get-NetFirewallRule -DisplayName 'Envanter' -ErrorAction SilentlyContinue | Remove-NetFirewallRule"
echo Kaldirildi. Veri: %KOK%\data  (silmek istersen klasoru kendin sil)
goto :bitti

:k_baslat
schtasks /Run /TN "Envanter" >nul 2>&1
if errorlevel 1 start "Envanter" "%PY%" "%KOK%\scripts\calistir.py"
echo Baslatildi. Birkac saniye sonra acilir.
goto :bitti

:durdur_yap
schtasks /End /TN "Envanter" >nul 2>&1
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*scripts*calistir.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
exit /b 0

:k_durdur
call :durdur_yap
echo Durduruldu.
goto :bitti

:k_yeniden
call :durdur_yap
timeout /t 2 /nobreak >nul
goto :k_baslat

:k_geri
echo Geri yuklemeden once uygulama durdurulur.
call :durdur_yap
"%PY%" "%KOK%\scripts\geri_yukle.py"
echo Geri yukleme bitti. Baslatmak icin menuden 1.
goto :bitti

:k_yazici
"%PY%" "%KOK%\scripts\yazicilari_listele.py" --sec
if errorlevel 10 echo Secim kaydedildi. Uygulama yeniden baslatiliyor.
if errorlevel 10 goto :k_yeniden
goto :bitti

:k_adres
powershell -NoProfile -Command "Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notmatch '^(127|169)' } | ForEach-Object { 'Telefondan: http://' + $_.IPAddress + ':8000' }"
echo QR etiketleri icin bu adresi uygulamada Ayarlar sayfasina yaz (sabit IP onerilir).
goto :bitti

:k_domain
"%PY%" "%KOK%\scripts\domain_bagla.py"
if errorlevel 1 goto :bitti
echo Adres yazildi. Uygulama yeniden baslatiliyor.
goto :k_yeniden

:k_kopru
"%PY%" "%KOK%\scripts\kopru.py" kur
if errorlevel 1 goto :bitti
schtasks /Create /F /TN "Envanter kopru" /SC ONLOGON /RL LIMITED /TR "\"%KOK%\KOPRU.bat\"" >nul
if errorlevel 1 echo Otomatik baslatma gorevi olusturulamadi. Elle: KOPRU.bat
schtasks /Run /TN "Envanter kopru" >nul
echo Kopru calisiyor. Bilgisayar acilinca kendiliginden baslar.
goto :bitti

:k_sertifika
set /p "ALAN=  Alan adi (ornek: alanadiniz.com): "
"%PY%" "%KOK%\scripts\sertifika_al.py" %ALAN%
if errorlevel 1 goto :bitti
echo Sertifika hazir. Uygulama yeniden baslatiliyor.
goto :k_yeniden

:bitti
echo.
if not "%~1"=="" if not "%~1"=="elev" exit /b 0
pause
goto :dongu
