@echo off
rem FTK_PYTHON must be a Python with GDAL, NumPy and SciPy, for example python-qgis.bat of a QGIS installation.
if "%FTK_PYTHON%"=="" set "FTK_PYTHON=python"
"%FTK_PYTHON%" "%~dp0main.py"
