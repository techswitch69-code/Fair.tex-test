@echo off
cd /d "%~dp0"
echo ================================================
echo  RESET: this will ERASE the local database and
echo  rebuild fresh. Services + admin are reseeded.
echo ================================================
set /p ok="Type Y then Enter to continue: "
if /I not "%ok%"=="Y" goto :eof
docker compose -p fairtax-solutions-fullstack down -v
docker compose -p fairtax-solutions-fullstack up --build
pause
