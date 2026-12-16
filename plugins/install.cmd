@echo off
setlocal
pushd "%~dp0"
where node >nul 2>nul || (echo Install Node.js 18+ first. & pause & exit /b 1)
node install.cjs
set "result=%errorlevel%"
popd
if not "%result%"=="0" pause
exit /b %result%
