@echo off
chcp 65001 >nul
rem AI RADAR Latvija — palaišana (Windows). Vide atrodas ārpus OneDrive, lai sinhronizācija netraucētu.
set "VENV=%USERPROFILE%\.venvs\airadar"
if not exist "%VENV%\Scripts\python.exe" (
  echo [AI RADAR] Pirmā palaišana: veido Python vidi...
  python -m venv "%VENV%" || (echo Nepieciešams Python 3.11+ & pause & exit /b 1)
  "%VENV%\Scripts\python.exe" -m pip install --upgrade pip
  rem NVIDIA GPU (RTX 50xx → cu128). Bez GPU strādās uz CPU, bet lēnāk.
  "%VENV%\Scripts\python.exe" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
  "%VENV%\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
)
rem Atkarību atjaunināšana, ja requirements.txt mainījies kopš pēdējās instalācijas
fc /b "%~dp0requirements.txt" "%VENV%\requirements.installed" >nul 2>&1 || (
  "%VENV%\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt" && copy /y "%~dp0requirements.txt" "%VENV%\requirements.installed" >nul
)
start "" http://localhost:8080
"%VENV%\Scripts\python.exe" "%~dp0run.py" %*
pause
