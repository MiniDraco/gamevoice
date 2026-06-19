@echo off
REM GameVoice launcher -- double-click to set up / check / run the universal voice engine.
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Could not find the Python venv at "%PY%".
  echo Make sure this .bat sits in the gamevoice project folder.
  pause
  exit /b 1
)
set "GAME=wow"

:menu
cls
echo ==================================================
echo    GameVoice          current game: %GAME%
echo ==================================================
echo    1   Setup       - drag a box over the DIALOGUE text
echo    2   Setup+name  - also drag a box over the SPEAKER name
echo    3   Check       - show what the box reads RIGHT NOW (no audio)
echo    4   Learn UI    - record static UI to ignore (dialogue CLOSED)
echo    5   Run         - speak dialogue as it appears (verbose)
echo    6   Change game name
echo    0   Quit
echo.
set /p "CH=Choose: "

if "%CH%"=="1" ( "%PY%" gamevoice.py --game "%GAME%" --setup & pause & goto menu )
if "%CH%"=="2" ( "%PY%" gamevoice.py --game "%GAME%" --setup --name-region & pause & goto menu )
if "%CH%"=="3" ( "%PY%" gamevoice.py --game "%GAME%" --check & pause & goto menu )
if "%CH%"=="4" ( "%PY%" gamevoice.py --game "%GAME%" --learn-ui & pause & goto menu )
if "%CH%"=="5" ( "%PY%" gamevoice.py --game "%GAME%" --verbose & pause & goto menu )
if "%CH%"=="6" goto changegame
if "%CH%"=="0" exit /b 0
goto menu

:changegame
set /p "GAME=Game name (e.g. wow, skyrim): "
if "%GAME%"=="" set "GAME=wow"
goto menu
