@echo off
chcp 65001 >nul
title Tradutor de Tela - Gerar .exe
echo Gerando o arquivo .exe...
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo [ERRO] Python nao encontrado. Instale em https://www.python.org/downloads/ marcando "Add Python to PATH".
  pause
  exit /b 1
)

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install pyinstaller
if errorlevel 1 (
  echo [ERRO] Falha ao instalar o PyInstaller.
  pause
  exit /b 1
)

pyinstaller --onefile --windowed --name TradutorDeTela --clean ^
  --add-data "handwriting_black_draft\handwriting-black-draft_DEMO.otf;handwriting_black_draft" main.py

echo.
echo Pronto! O executavel esta em:
echo   dist\TradutorDeTela.exe
echo.
echo OBS: o Tesseract OCR ainda precisa estar instalado no
echo computador onde o .exe for rodar.
pause
