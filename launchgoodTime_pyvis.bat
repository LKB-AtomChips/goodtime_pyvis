@echo off

echo BATCH LAUNCHER: Activating virtual environment "goodtimevis"
CALL D:\PythonProjects\_venvs\goodtimevis\Scripts\activate.bat

echo BATCH LAUNCHER: Executing Python file "goodTime_pyvis.py"
CALL python D:\PythonProjects\goodTime_pyvis\goodTime_pyvis.py %*
pause