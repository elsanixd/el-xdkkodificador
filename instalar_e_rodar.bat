@echo off
chcp 65001 >nul
title Tradutor de Tela - Instalacao
echo ==========================================
echo  Tradutor de Tela - EN para PT-BR
echo ==========================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo [ERRO] Python nao encontrado.
  echo Instale o Python 3.10 ou mais novo em https://www.python.org/downloads/
  echo IMPORTANTE: marque "Add Python to PATH" na instalacao.
  pause
  exit /b 1
)

where tesseract >nul 2>nul
if errorlevel 1 (
  echo [AVISO] Tesseract OCR nao encontrado no PATH.
  echo Baixe e instale em: https://github.com/UB-Mannheim/tesseract/wiki
  echo Na instalacao, marque a opcao de adicionar ao PATH.
  echo Depois de instalar, feche e rode este arquivo de novo.
  echo.
  pause
)

echo Instalando dependencias...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo [ERRO] Falha ao instalar as dependencias.
  pause
  exit /b 1
)

echo.
echo Tudo pronto! Abrindo o Tradutor de Tela...
python main.py
pause
