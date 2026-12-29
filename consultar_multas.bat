@echo off
rem Consulta as multas no Detran-DF e grava no sistema no ar.
rem Precisa rodar no Brasil: o Detran-DF bloqueia o GitHub e o Render.
cd /d "%~dp0"
.venv\Scripts\python.exe detran_df_multas.py --apply --producao
if errorlevel 1 goto falhou
echo Consulta concluida.
goto fim
:falhou
echo A consulta falhou ou ficou incompleta. Veja a mensagem acima.
:fim
pause
