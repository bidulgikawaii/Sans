@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import pygame" >nul 2>&1
    if not errorlevel 1 (
        ".venv\Scripts\python.exe" LeaderboardClient.py
        goto done
    )
)
py -3 -c "import pygame" >nul 2>&1
if not errorlevel 1 (
    py -3 LeaderboardClient.py
    goto done
)
for /d %%P in ("%LOCALAPPDATA%\Python\pythoncore-*" "%LOCALAPPDATA%\Programs\Python\Python*") do (
    if exist "%%~fP\python.exe" (
        "%%~fP\python.exe" -c "import pygame" >nul 2>&1
        if not errorlevel 1 (
            "%%~fP\python.exe" LeaderboardClient.py
            goto done
        )
    )
)
if exist "LAN-Release\Leaderboard-fixed\TheBattlesLeaderboard\TheBattlesLeaderboard.exe" (
    "LAN-Release\Leaderboard-fixed\TheBattlesLeaderboard\TheBattlesLeaderboard.exe"
    goto done
)
if exist "dist\TheBattlesLeaderboard\TheBattlesLeaderboard.exe" (
    "dist\TheBattlesLeaderboard\TheBattlesLeaderboard.exe"
    goto done
)
python LeaderboardClient.py
:done
if errorlevel 1 (
    echo Check Python and pygame, or run TheBattlesLeaderboard.exe.
    pause
    exit /b 1
)
