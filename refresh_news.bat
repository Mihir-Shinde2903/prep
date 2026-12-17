@echo off
cd /d "%~dp0.."
python -X utf8 -I roadmap_site\news_refresh.py
pause
