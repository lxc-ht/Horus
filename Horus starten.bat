@echo off
rem Texte ohne Umlaute: cmd zeigt sie je nach Codepage falsch an.
setlocal
cd /d "%~dp0"

if not exist pyproject.toml (
    echo Horus liegt noch im ZIP. Bitte zuerst entpacken: Rechtsklick auf das ZIP, dann "Alle extrahieren".
    pause
    exit /b 1
)

rem PyTorch braucht diese Laufzeit, auf frischen Windows-PCs fehlt sie manchmal.
if not exist "%SystemRoot%\System32\msvcp140.dll" (
    echo Horus braucht die "Visual C++ Redistributable" von Microsoft. Bitte installieren und Horus danach erneut starten:
    echo https://aka.ms/vs/17/release/vc_redist.x64.exe
    pause
    exit /b 1
)

rem Das Download-Paket bringt uv mit, sonst zaehlt das installierte.
set "PATH=%PATH%;%USERPROFILE%\.local\bin;%LOCALAPPDATA%\Microsoft\WinGet\Links"
set "UV=uv"
if exist ".horus\uv.exe" (
    set "UV=.horus\uv.exe"
    set "UV_MANAGED_PYTHON=1"
)
"%UV%" --version >nul 2>&1
if errorlevel 1 (
    echo Horus braucht das Werkzeug uv. Installieren mit: winget install --id=astral-sh.uv -e
    echo Danach Horus erneut starten.
    pause
    exit /b 1
)

if not defined HORUS_PORT set "HORUS_PORT=8000"
set "URL=http://127.0.0.1:%HORUS_PORT%"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"

rem Ohne Proxy: Auch die Statusabfrage bleibt auf diesem Rechner.
curl.exe --noproxy * -s --max-time 2 "%URL%/api/status" 2>nul | findstr "fake" >nul
if not errorlevel 1 (
    echo Horus ist schon gestartet. Der Browser geht auf.
    if not "%HORUS_NO_BROWSER%"=="1" start "" "%URL%"
    exit /b 0
)

echo Horus startet. Alles bleibt auf diesem Rechner.
echo Beim ersten Start werden Pakete und das Erkennungsmodell geladen, zusammen mehrere GB. Das kann einige Minuten dauern.
echo Der Browser geht von selbst auf. Dieses Fenster bitte offen lassen.
echo Zum Beenden: Strg+C oder das Fenster zumachen.

"%UV%" sync --locked --extra web
if errorlevel 1 (
    echo Die Pakete konnten nicht geladen werden. Bitte Internet und freien Speicher kontrollieren und erneut starten.
    pause
    exit /b 1
)

if not "%HORUS_NO_BROWSER%"=="1" start "" /b powershell -NoProfile -Command "1..90 | ForEach-Object { if ((curl.exe --noproxy '*' -s --max-time 1 '%URL%/api/status') -match 'fake') { Start-Process '%URL%'; exit }; Start-Sleep 1 }; Write-Host 'Horus antwortet noch nicht. Bitte selbst im Browser aufrufen: %URL%'"

"%UV%" run --locked --extra web uvicorn web.app:app --host 127.0.0.1 --port %HORUS_PORT%

echo.
echo Horus ist beendet. Falls der Port %HORUS_PORT% belegt war: in der Eingabeaufforderung "set HORUS_PORT=8010" eingeben und Horus von dort starten.
pause
