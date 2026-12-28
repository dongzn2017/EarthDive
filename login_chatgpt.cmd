@echo off
chcp 65001 >nul
set "PROFILE=%LOCALAPPDATA%\EarthDive\profiles\chatgpt"
if not exist "%PROFILE%" mkdir "%PROFILE%"

set "BROWSER="
if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" set "BROWSER=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not defined BROWSER if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" set "BROWSER=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
if not defined BROWSER if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set "BROWSER=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not defined BROWSER if exist "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe" set "BROWSER=%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"

if not defined BROWSER (
    echo [EarthDive] No Microsoft Edge or Google Chrome installation found.
    exit /b 1
)

echo [EarthDive] Opening isolated ChatGPT profile (%PROFILE%) for ONE-TIME manual sign-in...
echo Sign in to your account, then CLOSE this window completely before calling EarthDive MCP with app="chatgpt".
start "" "%BROWSER%" --app=https://chatgpt.com --user-data-dir="%PROFILE%" --no-first-run --no-default-browser-check
