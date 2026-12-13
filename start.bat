@echo off
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py
%PY% -m pip install -q -r requirements.txt
if not exist frontend\dist\index.html (where npm >nul 2>nul && (pushd frontend && call npm install --no-audit --no-fund && call npm run build && popd))
echo Starting MCP Evaluator. A browser tab will open. Close this window to stop it.
%PY% app.py
pause
