@echo off
rem Consulta as multas no Detran-DF e grava no sistema no ar.
rem Roda daqui porque o firewall do Detran-DF recusa o GitHub.
cd /d "%~dp0"
.venv\Scripts\python.exe detran_df_multas.py --apply --producao
if errorlevel 1 goto falhou
echo Consulta concluida.
goto fim
:falhou
echo A consulta falhou ou ficou incompleta. Veja a mensagem acima.
:fim
pause
