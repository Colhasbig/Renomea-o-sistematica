@echo off
REM Gera o executavel do Renomeador de Pedidos (Windows).
REM O resultado fica em dist\RenomeadorPedidos.exe
cd /d "%~dp0"

python -m pip install -r requirements.txt pyinstaller pillow
python ferramentas\gerar_icones.py
python -m PyInstaller --noconfirm --onefile --windowed --name RenomeadorPedidos ^
  --icon assets\icone.ico --add-data "assets;assets" ^
  --collect-all rapidocr_onnxruntime ^
  --collect-all tkinterdnd2 ^
  app.py

copy /Y marcas.json dist\marcas.json
echo.
echo Pronto! O programa esta em: dist\RenomeadorPedidos.exe
pause
