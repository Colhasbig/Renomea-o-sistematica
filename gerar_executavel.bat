@echo off
REM Gera o executavel do Renomeador de Pedidos (Windows).
REM O resultado fica em dist\RenomeadorPedidos\
cd /d "%~dp0"

python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --windowed --name RenomeadorPedidos ^
  --collect-all rapidocr_onnxruntime ^
  --collect-all tkinterdnd2 ^
  app.py

copy /Y marcas.json dist\RenomeadorPedidos\marcas.json
echo.
echo Pronto! O programa esta em: dist\RenomeadorPedidos\
pause
