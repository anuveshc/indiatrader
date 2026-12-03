@echo off
REM For Windows Task Scheduler: generates today's top-10 report in the reports folder.
cd /d "%~dp0"
.venv\Scripts\python daily_report.py --exchange NSE --capital 500000 --risk 1
