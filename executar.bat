@echo off
rem Obre l'app en aquest ordinador. Les dades no en surten.
rem Cal Python, de la versio 3.10 a la 3.13. Els paquets es guarden fora de l'OneDrive.
cd /d "%~dp0"
set "ENTORN=%LOCALAPPDATA%\planning-programada\v0.3"
if exist "%ENTORN%\llest.txt" goto obrir

set PY=
call :prova py -3.11
call :prova py -3.12
call :prova py -3.13
call :prova py -3.10
call :prova python
call :prova "%USERPROFILE%\miniconda3\python.exe"
call :prova "%USERPROFILE%\anaconda3\python.exe"
call :prova "%LOCALAPPDATA%\miniconda3\python.exe"
if not defined PY goto sense_python

echo Primera vegada: es preparen els paquets. Triga uns minuts.
%PY% -m venv "%ENTORN%"
if errorlevel 1 goto sense_python
"%ENTORN%\Scripts\python.exe" -m pip install --quiet -r requirements.txt
if errorlevel 1 goto sense_paquets
echo ok> "%ENTORN%\llest.txt"

:obrir
echo L'app s'obre al navegador. Per tancar-la, tanca aquesta finestra.
set ENTORN_INTERN=1
"%ENTORN%\Scripts\python.exe" -m streamlit run streamlit_app.py --server.address localhost
goto fi

:sense_python
echo Falta Python 3.11. Es descarrega de https://www.python.org/downloads/ o es demana a Sistemes.
goto fi

:sense_paquets
echo No s'han pogut descarregar els paquets. Comprova la connexio o demana-ho a Sistemes.

:fi
pause
goto :eof

:prova
if defined PY goto :eof
%* -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 13) else 1)" >nul 2>nul
if not errorlevel 1 set PY=%*
goto :eof
