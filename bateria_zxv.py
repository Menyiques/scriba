# -*- coding: utf-8 -*-
"""
bateria_zxv.py - Bateria de pruebas sobre el .zxv REAL, en el emulador del ZX-V.

Hermana de bateria_msx2.py, con el mismo formato de pruebas (.pru) y el mismo
juez; solo cambia el emulador. El juego se compila en MODO PRUEBA
(zxv_nativo._modo_prueba): el .zxv lleva el guion en sus ultimos bancos, se
teclea solo, y el anfitrion manda cada caracter impreso a la salida estandar
de zxv-cli en modo --test (ECALL write) y lo cierra al acabar (ECALL exit).
Lo que se prueba es lo que se distribuye: el formato .zxv y sus bancos, el
anfitrion en RISC-V, el Z80 que lleva dentro y el motor.

USO
    python bateria_zxv.py juego.yaml pruebas.pru [opciones]

    -v / -vv          como en bateria_next.py
    --zxv RUTA        el emulador, zxv-cli (si no, la variable ZXV_CLI o el PATH)
    --frames N        tope de frames (por defecto se estima)
    --traza FILE      guarda la traza cruda
    --bmp FICHERO     al acabar, la pantalla (de lo ultimo que se ensenara)

El emulador es el de https://github.com/cronomantic/ZX-V (zxv-cli.exe, en el
paquete de Windows); corre sin ventana y a toda velocidad (--turbo).
"""
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import yaml

import bateria_msx2 as bm
import bateria_next as bn
import zxv_nativo as zv


def busca_zxv(ruta=None):
    cands = [ruta, os.environ.get('ZXV_CLI'), 'zxv-cli', 'zxv-cli.exe']
    for cand in cands:
        if not cand:
            continue
        if os.path.isfile(cand):
            return cand
        hallado = shutil.which(cand)
        if hallado:
            return hallado
    raise RuntimeError('no encuentro zxv-cli. Pasa --zxv RUTA, pon la variable '
                       'de entorno ZXV_CLI o metelo en el PATH. Viene en el '
                       'paquete del emulador del ZX-V.')


def ejecuta(cli, zxv, frames, bmp=None, paciencia=900):
    """Corre el .zxv y devuelve (bytes de la traza, lo demas que dijo, codigo)."""
    tmp = tempfile.mkdtemp(prefix='scriba_zxv_')
    try:
        with open(os.path.join(tmp, 'juego.zxv'), 'wb') as f:
            f.write(zxv)
        cmd = [cli, '--sd', tmp, '--test', '--turbo', '--type', 'LOAD "juego"\\n',
               '--frames', str(frames)]
        if bmp:
            cmd += ['--screenshot', os.path.abspath(bmp)]
        try:
            p = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=paciencia, cwd=tmp)
            return p.stdout, p.stderr.decode('utf-8', 'replace'), p.returncode
        except subprocess.TimeoutExpired as e:
            return (e.stdout or b''), 'zxv-cli no termino en %ds' % paciencia, -1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    argv = sys.argv[1:]
    conval = ('--zxv', '--frames', '--traza', '--bmp')
    sueltos, salta = [], False
    for a in argv:
        if salta:
            salta = False
            continue
        if a in conval:
            salta = True
        elif not a.startswith('-'):
            sueltos.append(a)
    if len(sueltos) < 2:
        print(__doc__)
        sys.exit(2)
    yaml_path, pru_path = sueltos[0], sueltos[1]
    nivel = 2 if '-vv' in argv else (1 if '-v' in argv else 0)
    cli = busca_zxv(bn._opcion(argv, '--zxv'))
    raiz = os.path.dirname(os.path.abspath(yaml_path))
    game = yaml.safe_load(io.open(yaml_path, encoding='utf-8'))
    pruebas, saltadas = [], 0
    for nombre, pasos in bn.lee_pru(pru_path):
        # "=== [128 next pc] nombre": solo en esas maquinas, como en probar_juego
        m = re.match(r'\[([^\]]+)\]\s*(.*)', nombre)
        if m and not set(m.group(1).lower().split()) & {'zxv', 'zx-v'}:
            saltadas += 1
            continue
        pruebas.append((nombre, pasos))
    guion = bm.guion_de(pruebas)
    nordenes = sum(1 for _, p in pruebas for t, _d in p if t == 'orden')
    nchecks = sum(1 for _, p in pruebas for t, _d in p if t != 'orden')
    print('emulador   %s' % cli)
    print('juego      %s' % os.path.basename(yaml_path))
    print('bateria    %s: %d prueba(s), %d orden(es), %d comprobacion(es)'
          % (os.path.basename(pru_path), len(pruebas), nordenes, nchecks)
          + ('; %d de otras maquinas, saltadas' % saltadas if saltadas else ''))
    sys.stdout.flush()

    t0 = time.time()
    import presupuesto
    presupuesto.empieza()
    zxv, info = zv.compila(game, game_dir=raiz, guion=guion)
    print('compilado  %d loc, %d obj, %d imagenes; %d bytes de motor + %d de '
          'datos; .zxv de %d KB; guion de %d bytes (%.1fs)'
          % (info['localizaciones'], info['objetos'], len(info['imagenes']),
             info['codigo'], info['datos'], len(zxv) // 1024, len(guion),
             time.time() - t0))
    frames = int(bn._opcion(argv, '--frames', 0)) or 60 * (120 + 3 * nordenes +
                                                          10 * len(pruebas))
    print('jugando    %d frames como mucho\n' % frames)
    sys.stdout.flush()

    ref = bn.Referencias(game)
    rel = bm.Relator(bn.plan_de(pruebas), ref, nivel)
    acc = bn._mapa_acentos(ref.pt)
    t0 = time.time()
    datos, salida, codigo = ejecuta(cli, zxv, frames, bmp=bn._opcion(argv, '--bmp'))
    texto = bn.descodifica(datos, acc)
    if bn._opcion(argv, '--traza'):
        io.open(bn._opcion(argv, '--traza'), 'w', encoding='utf-8').write(texto)
    rel.come(texto)
    tardado = time.time() - t0
    if rel.t < 0:
        print('Ninguna partida llego a empezar (%.0fs, codigo %s). El emulador dijo:\n'
              % (tardado, codigo))
        print(salida.strip()[-2000:] or '(nada)')
        print('\nY por la traza:\n%s' % (texto.strip()[:2000] or '(nada)'))
        sys.exit(1)
    rel.cierra()
    print()
    if not nivel:
        anterior = None
        for nombre, detalle in rel.fallos:
            if nombre != anterior:
                print('=== %s' % nombre)
                anterior = nombre
            print('        FALLA %s' % detalle)
        if rel.fallos:
            print()
    if not bn.FIN_RE.search(texto):
        print('AVISO: el guion no llego al final en %d frames (%s); reintenta con '
              '--frames %d' % (frames, salida.strip()[-300:], frames * 2))
    print('%d comprobacion(es) en %d prueba(s), %s  (%.0fs de emulador)'
          % (rel.hechas, len(pruebas),
             '%d fallo(s)' % len(rel.fallos) if rel.fallos else 'todo correcto',
             tardado))
    sys.exit(1 if rel.fallos else 0)


if __name__ == '__main__':
    main()
