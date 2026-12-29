@echo off
rem Consulta as multas no Detran-DF e grava no sistema no ar.
rem Roda daqui porque o firewall do Detran-DF recusa o GitHub.
rem Com /auto (Agendador de Tarefas) nao espera tecla e grava em instance\consulta_multas.log.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if /i "%~1"=="/auto" goto auto

.venv\Scripts\python.exe detran_df_multas.py --apply --producao
if errorlevel 1 goto falhou
echo Consulta concluida.
goto fim
:falhou
echo A consulta falhou ou ficou incompleta. Veja a mensagem acima.
:fim
pause
exit /b

:auto
if not exist instance mkdir instance
echo ==== %date% %time% >> instance\consulta_multas.log
.venv\Scripts\python.exe detran_df_multas.py --apply --producao >> instance\consulta_multas.log 2>&1
exit /b %errorlevel%
