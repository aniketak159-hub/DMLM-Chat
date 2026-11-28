@echo off
title DMLM Server
cd /d "D:\AKP\Kiraai AI"
echo Starting DMLM Server...
start python kira_server.py
timeout /t 3 >nul
start http://localhost:5000
pause