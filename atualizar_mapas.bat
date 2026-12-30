@echo off
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
%PY% -c "import rasterio" 2>nul || %PY% -m pip install "rasterio>=1.4,<2" || goto erro
%PY% pipeline.py --corpus || goto erro
%PY% pipeline.py --fetch-geo || goto erro
%PY% pipeline.py --panel || goto erro
%PY% pipeline.py --figures
pause
exit /b 0
:erro
echo.
echo Algo falhou. Copie a mensagem acima.
pause
exit /b 1
