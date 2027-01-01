@echo off
rem Acha o Python do QGIS e repassa o comando para padrao.py. Ex.: padrao.bat resumo --plano C:\trabalho\plano
setlocal
if not defined QGIS_PYTHON for /d %%D in ("C:\OSGeo4W*" "%LOCALAPPDATA%\Programs\OSGeo4W*" "%LOCALAPPDATA%\Programs\QGIS*" "%ProgramFiles%\QGIS*") do for %%F in ("%%~D\bin\python-qgis*.bat") do if exist "%%~F" set "QGIS_PYTHON=%%~F"
if not defined QGIS_PYTHON (
  echo Nao achei o QGIS. Defina QGIS_PYTHON com o caminho do python-qgis.bat, na pasta bin do QGIS.
  exit /b 1
)
set PYTHONUTF8=1
rem o python-qgis.bat troca o PATH; o comando claude esta no PATH de antes
set "VIA_PATH=%PATH%"
call "%QGIS_PYTHON%" "%~dp0padrao.py" %*
exit /b %ERRORLEVEL%
