@echo off
rem Atalho para iniciar.ps1 (dispensa alterar a politica de execucao do PowerShell).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0iniciar.ps1" %*
