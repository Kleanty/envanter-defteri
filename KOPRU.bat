@echo off
setlocal
rem Etiket koprusu: yazici bu bilgisayarda, Envanter bulutta. Pencereyi kapatmayin (kucultebilirsiniz).
set "KOK=%~dp0"
if exist "C:\Envanter\venv\Scripts\python.exe" set "KOK=C:\Envanter\"
set "PY=%KOK%venv\Scripts\python.exe"
title Envanter etiket koprusu
:dongu
"%PY%" "%KOK%scripts\kopru.py" calistir
rem Hata ile dusurse 10 sn sonra yeniden dene
timeout /t 10 /nobreak >nul
goto :dongu
