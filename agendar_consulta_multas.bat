@echo off
rem Agenda consultar_multas.bat no Windows: todo dia as 09:00.
rem Se o PC estiver desligado na hora, roda quando ele ligar. Rodar de novo refaz o agendamento.
powershell -NoProfile -ExecutionPolicy RemoteSigned -Command "$ErrorActionPreference='Stop'; $a=New-ScheduledTaskAction -Execute '%~dp0consultar_multas.bat' -Argument '/auto'; $t=New-ScheduledTaskTrigger -Daily -At '09:00'; $s=New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 15); $null=Register-ScheduledTask -TaskName 'Consulta multas Detran-DF' -Action $a -Trigger $t -Settings $s -Force; Get-ScheduledTask -TaskName 'Consulta multas Detran-DF' | Get-ScheduledTaskInfo | Format-List TaskName,NextRunTime"
if errorlevel 1 goto falhou
echo Agendado para todo dia as 09:00.
goto fim
:falhou
echo Nao consegui agendar. Veja a mensagem acima.
:fim
pause
