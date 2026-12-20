# -*- coding: utf-8 -*-
"""
construye.py - Compila el anfitrion del ZX-V (el Z80 en RISC-V que ejecuta el
motor de Scriba) y lo deja en zxv_host_bin.py, en la raiz del proyecto.

El exportador (zxv_nativo.py) solo necesita ese modulo: el binario va dentro,
en base64, para que exportar al ZX-V no pida una cadena de herramientas de
RISC-V (y para que PyInstaller lo meta en Scriba.exe sin mas). Esto solo hay
que correrlo al tocar zxv/*.c, y el resultado se sube al repositorio.

    python zxv/construye.py [--gcc RUTA] [--sdk CARPETA]

Hace falta un gcc de riscv64-unknown-elf (el de msys2 sirve:
C:/msys64/mingw64/bin) y las cabeceras del SDK del ZX-V (zxv.h y zxv_api.h),
de su carpeta include (la variable ZXV_SDK, o --sdk).
"""
import argparse
import base64
import hashlib
import os
import subprocess
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
SALIDA = os.path.join(RAIZ, 'zxv_host_bin.py')

GCC_DEF = r'C:\msys64\mingw64\bin\riscv64-unknown-elf-gcc.exe'
SDK_DEF = r'C:\CLAUDE\ZXV-Pi\third_party\zxv_sdk'
ARCH = ['-march=rv32imac_zicsr_zifencei_zba_zbb_zbs_zbkb_zcb', '-mabi=ilp32']
CFLAGS = ['-O2', '-ffreestanding', '-fno-builtin', '-nostdlib', '-nostartfiles',
          '-mstrict-align', '-msmall-data-limit=0', '-Wall', '-Wextra',
          '-Wno-unused-parameter', '-fno-asynchronous-unwind-tables']
FUENTES = ['crt0.S', 'z80.c', 'scriba_zxv.c']
LOAD = 0x20034000


def main():
    ap = argparse.ArgumentParser(description='Compila el anfitrion del ZX-V.')
    ap.add_argument('--gcc', default=os.environ.get('RISCV_GCC', GCC_DEF))
    ap.add_argument('--sdk', default=os.environ.get('ZXV_SDK', SDK_DEF))
    a = ap.parse_args()
    inc = os.path.join(a.sdk, 'include')
    if not os.path.isfile(os.path.join(inc, 'zxv_api.h')):
        sys.exit('no encuentro zxv_api.h en %s (--sdk o ZXV_SDK)' % inc)
    bindir = os.path.dirname(a.gcc)
    pref = os.path.basename(a.gcc)[:-len('gcc.exe')] if a.gcc.endswith('.exe') else os.path.basename(a.gcc)[:-3]
    objcopy = os.path.join(bindir, pref + 'objcopy')
    nm = os.path.join(bindir, pref + 'nm')
    env = dict(os.environ)
    env['PATH'] = bindir + os.pathsep + env.get('PATH', '')
    tmp = os.path.join(os.environ.get('TEMP', AQUI), 'scriba_zxv_build')
    os.makedirs(tmp, exist_ok=True)
    elf = os.path.join(tmp, 'scriba_zxv.elf')
    binf = os.path.join(tmp, 'scriba_zxv.bin')
    cmd = ([a.gcc] + ARCH + CFLAGS + ['-I', inc, '-I', AQUI,
            '-T', os.path.join(AQUI, 'scriba_zxv.ld'), '-Wl,--gc-sections',
            '-ffunction-sections', '-fdata-sections', '-o', elf] +
           [os.path.join(AQUI, f) for f in FUENTES] + ['-lgcc'])
    subprocess.check_call(cmd, env=env)
    subprocess.check_call([objcopy, '-O', 'binary', '-j', '.text', '-j', '.rodata',
                           '-j', '.data', elf, binf], env=env)
    sim = {}
    for linea in subprocess.check_output([nm, elf], env=env).decode().splitlines():
        p = linea.split()
        if len(p) == 3:
            sim[p[2]] = int(p[0], 16)
    imagen = open(binf, 'rb').read()
    entrada = sim['_start']
    fin_img = sim['__image_end']
    fin_bss = sim['__bss_end']
    assert entrada == LOAD, 'la entrada no esta al principio: %08X' % entrada
    assert LOAD + len(imagen) == fin_img, 'la imagen no acaba en __image_end'
    bss = fin_bss - fin_img
    b64 = base64.b64encode(imagen).decode('ascii')
    L = ['# -*- coding: utf-8 -*-',
         '"""zxv_host_bin.py - GENERADO por zxv/construye.py: no editar a mano.',
         '',
         'El anfitrion del ZX-V: un Z80 en RISC-V que ejecuta el motor de Scriba',
         '(zxv/z80.c y zxv/scriba_zxv.c), ya compilado. Lo usa zxv_nativo.py."""',
         '',
         'LOAD = 0x%08X' % LOAD,
         'ENTRADA = 0x%08X' % entrada,
         'BSS = %d' % bss,
         'SHA1 = %r' % hashlib.sha1(imagen).hexdigest(),
         'IMAGEN_B64 = (']
    for i in range(0, len(b64), 76):
        L.append('    %r' % b64[i:i + 76])
    L += [')', '', '',
          'def imagen():',
          '    import base64',
          '    return base64.b64decode(IMAGEN_B64)', '']
    with open(SALIDA, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(L))
    print('anfitrion: %d bytes de imagen, %d de BSS -> %s' % (len(imagen), bss, SALIDA))


if __name__ == '__main__':
    main()
