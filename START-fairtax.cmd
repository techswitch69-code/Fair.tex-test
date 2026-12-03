@echo off
cd /d "%~dp0"
echo Starting FairTax Solutions...
docker compose -p fairtax-solutions-fullstack up --build
pause
