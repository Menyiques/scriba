@echo off
REM ============================================================
REM  Construye Scriba.exe (Windows) con PyInstaller
REM ============================================================
REM  Requisitos (solo la primera vez):
REM      pip install pyinstaller pyyaml
REM  Ejecuta este .bat en la carpeta del proyecto (donde esta editor.py).
REM  El ejecutable final queda en  dist\Scriba.exe
REM ============================================================

REM  Nombre del .exe derivado de SCRIBA_VERSION en editor.py (1.2 -> Scriba_v_1_2)
for /f "usebackq tokens=2 delims='" %%v in (`findstr /b "SCRIBA_VERSION" scriba_info.py`) do set SVER=%%v
set SNAME=Scriba_v_%SVER:.=_%

REM  Pone al dia NOVEDADES_distribucion.md (las novedades que van en el zip de
REM  Scriba): la version del titulo y la lista de "Ultimos cambios", sacada de
REM  NOVEDADES.md. Si falla, se avisa y se compila igual.
python novedades_distribucion.py
if errorlevel 1 echo  AVISO: no se pudo poner al dia NOVEDADES_distribucion.md.

python -m PyInstaller --noconfirm --onefile --windowed --name %SNAME% ^
  --add-data "scriba_logo.png;." ^
  --add-data "Scriba_Manual.pdf;." ^
  --add-data "Scriba_Referencia_Sintaxis.md;." ^
  --add-data "player.py;." ^
  --add-data "scriba_info.py;." ^
  --add-data "build_game_exe.py;." ^
  --add-data "interpreter.py;." ^
  --add-data "paws_lang.py;." ^
  --hidden-import spectrum_export ^
  --hidden-import compiler ^
  --hidden-import paws_lang ^
  --hidden-import interpreter ^
  --hidden-import yaml ^
  --hidden-import mensajes ^
  --hidden-import traduccion ^
  --hidden-import png2next ^
  --hidden-import png2spectrum ^
  --hidden-import png2cpc ^
  --hidden-import mid2psg ^
  --hidden-import txtpack ^
  --hidden-import z80asm ^
  --hidden-import game_engine ^
  --hidden-import nativecc ^
  --hidden-import cpc_font ^
  --hidden-import dsk ^
  --hidden-import cpc_nativo ^
  --hidden-import paws_lang ^
  --hidden-import capabilities ^
  --hidden-import fx_engine ^
  --hidden-import afx ^
  --hidden-import vocab_base ^
  --hidden-import scriba_info ^
  --hidden-import next_nativo ^
  --hidden-import spectrum48_nativo ^
  --hidden-import spectrum128_nativo ^
  --hidden-import font42 ^
  --hidden-import empaqueta_nex ^
  --hidden-import z80 ^
  --hidden-import wav2ay ^
  --hidden-import sample_ay ^
  --hidden-import presupuesto ^
  --hidden-import scriba_pack ^
  --hidden-import player ^
  --hidden-import PIL.Image ^
  --hidden-import PIL.ImageTk ^
  --hidden-import PIL._tkinter_finder ^
  --hidden-import msx2_nativo ^
  --hidden-import ddb2scriba ^
  --hidden-import daad_ddb ^
  --hidden-import pcw_nativo ^
  --hidden-import zxv_nativo ^
  --hidden-import zxv_host_bin ^
  editor.py
set PYIERR=%ERRORLEVEL%

REM  Copia el .exe versionado a Scriba.exe para que Scriba.exe sea SIEMPRE la
REM  ultima version compilada.
if exist "dist\%SNAME%.exe" (
  copy /Y "dist\%SNAME%.exe" "dist\Scriba.exe" >nul
  echo  Actualizado dist\Scriba.exe a la version %SVER%.
) else (
  echo  AVISO: no se genero dist\%SNAME%.exe; no se actualizo Scriba.exe.
)

REM  Monta el paquete de distribucion "Scriba v%SVER%.zip": Scriba.exe, el
REM  manual, NOVEDADES_distribucion.md y los ejemplos. Solo si PyInstaller ha
REM  terminado bien, para no empaquetar un .exe viejo.
if "%PYIERR%"=="0" (
  python paquete_distribucion.py
  if errorlevel 1 echo  AVISO: no se pudo montar el paquete de distribucion.
) else (
  echo  AVISO: PyInstaller ha fallado; no se monta el paquete de distribucion.
)

echo.
echo ------------------------------------------------------------
echo  Listo. Ejecutables en:
echo     dist\%SNAME%.exe   (versionado)
echo     dist\Scriba.exe    (siempre la ultima version)
echo     Scriba v%SVER%.zip  (paquete de distribucion)
echo  (scriba_build.json se creara junto al .exe la primera vez.)
echo ------------------------------------------------------------
pause
