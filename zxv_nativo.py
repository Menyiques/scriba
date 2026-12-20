# -*- coding: utf-8 -*-
"""
zxv_nativo.py - Capa de plataforma ZX-V para el motor nativo Z80.

El ZX-V (C:/CLAUDE/ZXV-Pi) es un ordenador de inspiracion Spectrum con un
RISC-V (RV32IMAC a 144 MHz), no un Z80. Para no mantener dos motores, el
.zxv lleva un anfitrion en C (zxv/scriba_zxv.c, ya compilado en
zxv_host_bin.py) con un Z80 dentro (zxv/z80.c), y ese Z80 ejecuta el mismo
motor (game_engine.ENGINE_ASM) y la misma base de datos que el Spectrum, el
Next, el CPC, el MSX2 y el PCW.

Lo que en las otras maquinas es hardware, aqui son LLAMADAS AL ANFITRION:
la instruccion ED FE n (en un Z80 de verdad, un NOP de dos bytes). La capa de
plataforma es PLAT_ASM del Next con sus rutinas de maquina cambiadas por
`_cambia_rutina()` (la de msx2_nativo), y cada una llama al anfitrion:

     1 PLOT     HL = glifo, B = fila, C = columna, D = atributo, E = INVERSE
     2 CLS      A = primera fila (hasta la 23, a todo lo ancho), D = atributo
     3 SCROLL   B = fila de arriba, C = de abajo, D = atributo
     4 BORDER   A = color (0-7)
     5 SNDREG   A = registro del AY, C = valor
     6 KMREAD   CF = 1 y A = tecla, o CF = 0 (no espera)
     7 KSCAN    A <> 0 si hay alguna tecla pulsada
     8 KCLICK   el clic de una tecla (beeper)
     9 KFLUSH   vacia la cola de teclas
    10 TXTPAGE  A = banco para la ventana de &C000
    11 INIT     A = borde: paletas, tabla por linea, pantalla limpia
    12 PIC      A = sala: pinta su imagen (CF = 1) o CF = 0 si no tiene
    13 NOPIC    la imagen de la sala ya no esta
    14 SCR      A = pantalla del SCR: la pinta
    15 TITLE    la portada (CF = 0 si no hay)
    HALT        espera el siguiente cincuentavo de segundo (y ensena la
                pantalla si ha cambiado); el EI/HALT del motor, tal cual

MAPA DEL Z80 (el de 128K/Next): &0000-&BFFF fijo (motor y base de datos
plana desde ORG, pila en &BFF0) y &C000-&FFFF la ventana de paginacion pura
por la que se leen el texto, los FX y la musica, cada uno de su banco. Las
imagenes no pasan por el Z80: van en el fichero y el anfitrion las lee
cuando hacen falta.

PANTALLA: modo 0 (256 x 192 a 16 colores). Texto de 42 x 24 con la fuente
de 6 pixeles, en los colores de siempre del ZX-V, que son los del Spectrum
con BRIGHT en el bit 3. Las imagenes llevan su propia paleta de 16 colores
(RGB565) en otra tabla, que la tabla por linea pone en sus lineas: la de
sala, la franja de arriba (256 x 64); las del SCR, tira o pantalla entera
(esta con los 8 colores del texto delante, para que lo que se escriba
encima se lea); la portada, a pantalla entera, que es ademas la pantalla de
carga del .zxv.

Uso:
    python zxv_nativo.py juego.yaml [salida.zxv]
"""
import os
import struct
import zlib

import game_engine as ge
import msx2_nativo as mx
import next_nativo as nx
import spectrum48_nativo as s48
import z80asm

ORG = 0x0200            # el motor, abajo del todo: el Z80 es todo nuestro
SP = 0xBFF0             # bajo la ventana de &C000: paginar no la toca
VENTANA = 0xC000
BANCO = 16384
PILA_MIN = 256
MAX_BANCOS = 16         # 6 en la pagina 1 de la VRAM y 10 en la RAM de usuario
COLS = nx.COLS          # 42
FILA_TEXTO = nx.FILA_TEXTO   # 8: la imagen ocupa las filas 0..7
PUERTO_TRAZA = 0x2F
NINGUNA = 0xFFFFFFFF
F_PRUEBA = 1

# Los colores normales de siempre (los de las paletas al empezar, §4.1): el
# nivel normal es D7.
FIJOS = [(0, 0, 0), (0, 0, 215), (215, 0, 0), (215, 0, 215),
         (0, 215, 0), (0, 215, 215), (215, 215, 0), (215, 215, 215)]


def _a565(r, g, b):
    """RGB de 8 bits -> RGB565 con la curva del ZX-V (ZXV_RGB de zxv.h)."""
    def to5(v):
        return (v * 27 + 107) // 215 if v <= 215 else 27 + ((v - 215) * 4 + 20) // 40

    def to6(v):
        return (v * 54 + 107) // 215 if v <= 215 else 54 + ((v - 215) * 9 + 20) // 40
    return (to5(r) << 11) | (to6(g) << 5) | to5(b)


def _pal565(rgbs):
    rgbs = list(rgbs) + [(0, 0, 0)] * (16 - len(rgbs))
    return b''.join(struct.pack('<H', _a565(*c)) for c in rgbs[:16])


def hc(n, comentario=''):
    """Una llamada al anfitrion."""
    return '        defb  &ED,&FE,%d%s\n' % (n, ('        ; ' + comentario) if comentario else '')


# ---------------------------------------------------------------------------
#  La capa de plataforma: PLAT_ASM del Next con sus rutinas de maquina
#  cambiadas por llamadas al anfitrion
# ---------------------------------------------------------------------------
NXPLOT_ZXV = ('''; ---------------------------------------------------------------------------
; nxplot: pinta la matriz de HL en (nxrow,nxcol). Lo hace el anfitrion, que
; lee los 8 bytes del glifo de la RAM del Z80.
; ---------------------------------------------------------------------------
nxplot:
        ld    a,(nxrow)
        ld    b,a
        ld    a,(nxcol)
        ld    c,a
        ld    a,(nxattr)
        ld    d,a
        ld    a,(nxinv)
        ld    e,a
''' + hc(1, 'PLOT') + '''        ret

''')

NXCLS_ZXV = ('''; ---------------------------------------------------------------------------
; nxcls: borra con el papel la ventana de texto (de la fila nxwt hasta abajo,
; a todo lo ancho) y sube el cursor. Lo de encima de nxwt -- la imagen de la
; sala -- se queda.
; ---------------------------------------------------------------------------
nxcls:
        ld    a,(nxattr)
        ld    d,a
        ld    a,(nxwt)
''' + hc(2, 'CLS') + '''zxc_cur:
        ld    a,(nxwt)
        ld    (nxrow),a
        ld    a,(nxwl)
        ld    (nxcol),a
        xor   a
        ld    (nxpcnt),a       ; pantalla limpia: la cuenta de pagina, a cero
        ret

; zxcls0: la pantalla entera (SCRMODE), y el cursor arriba de la ventana
zxcls0:
        ld    a,(nxattr)
        ld    d,a
        xor   a
''' + hc(2, 'CLS') + '''        jr    zxc_cur

''')

NXSCROLL_ZXV = ('''; ---------------------------------------------------------------------------
; nxscroll: sube una fila la ventana de texto (de nxwt a nxwb) y deja la de
; abajo con el papel.
; ---------------------------------------------------------------------------
nxscroll:
        push  af
        push  bc
        push  de
        ld    a,(nxwt)
        ld    b,a
        ld    a,(nxwb)
        ld    c,a
        ld    a,(nxattr)
        ld    d,a
''' + hc(3, 'SCROLL') + '''        pop   de
        pop   bc
        pop   af
        ret

''')

SCRBORDER_ZXV = ('''SCRBORDER:
        call  nxcolor
        and   7
        ld    (nxbrd),a
''' + hc(4, 'BORDER') + '''        ret

''')

NXINIT_ZXV = ('''; ---------------------------------------------------------------------------
; NXINIT: la pantalla al arrancar (y en cada partida nueva): paletas de
; siempre, ninguna imagen, todo borrado con papel 7 y tinta 0, y la ventana
; de texto a pantalla completa.
; ---------------------------------------------------------------------------
NXINIT:
        ld    a,NXBORDE
        ld    (nxbrd),a
''' + hc(11, 'INIT') + '''        ld    a,56             ; papel 7, tinta 0
        ld    (nxattr),a
        ld    h,0
        ld    l,0
        ld    d,41
        ld    e,23
        call  TXTWIN
        jp    NXL2INIT

''')

SNDREG_ZXV = ('''; ---------------------------------------------------------------------------
; SNDREG: A = registro del AY, C = valor (el primer AY del ZX-V es el del 128K).
; ---------------------------------------------------------------------------
SNDREG:
''' + hc(5, 'SNDREG') + '''        ret

''')

KMREAD_ZXV = ('''; ---------------------------------------------------------------------------
; KMREAD: lee el teclado SIN bloquear.  CF=1 y A=tecla si hay una.
; KMW:    espera a que haya tecla (bloqueante).
; El anfitrion lee la cola de teclas del ZX-V (Unicode) y lo deja como lo
; espera el motor: las letras con tilde, la Ñ y la Ç sin nada, Retroceso a
; 127 y Enter a 13. Antes ensena la pantalla, si ha cambiado.
; ---------------------------------------------------------------------------
KMREAD:
''' + hc(6, 'KMREAD') + '''        ret

KMW:    call  KMREAD
        jr    nc,KMW
        ret

; nxscan: A <> 0 si hay alguna tecla pulsada ahora mismo (las esperas de la
; portada, que no deben gastar la cola).
nxscan:
''' + hc(7, 'KSCAN') + '''        ret

; KCLICK: el clic al aceptar una tecla de la linea de ordenes. Conserva los
; registros.
KCLICK:
''' + hc(8, 'KCLICK') + '''        ret

''')

TXTPAGE_ZXV = hc(10, 'TXTPAGE: A = banco a la ventana de &C000') + '        ret\n'


def plat_asm():
    """PLAT_ASM del Next con lo que depende de la maquina cambiado. Todo lo
    demas -- el cursor, la ventana, el salto de linea diferido, la pausa de
    pagina, el ritmo de escritura, INVERSE, los colores del guion -- es el
    mismo codigo que en Spectrum, Next y MSX2."""
    cambia = mx._cambia_rutina
    src = nx.PLAT_ASM
    src = cambia(src, 'nxglyph', 'nxplot', mx.NXGLYPH_MSX)
    src = cambia(src, 'nxplot', 'nxcls', NXPLOT_ZXV)
    src = cambia(src, 'nxcls', 'nxscroll', NXCLS_ZXV)
    src = cambia(src, 'nxscroll', 'TXTWIN', NXSCROLL_ZXV)
    src = cambia(src, 'SCRBORDER', 'nxcolor', SCRBORDER_ZXV)
    src = cambia(src, 'nxcolor', 'NXCOLT', mx.NXCOLOR_MSX)
    src = cambia(src, 'NXINIT', 'SCRMODE', NXINIT_ZXV)
    src = cambia(src, 'SNDREG', 'KMREAD', SNDREG_ZXV)
    src = cambia(src, 'KMREAD', 'CASOPEN', KMREAD_ZXV)
    viejo = 'SCRMODE:\n        push  af\n        push  bc\n        push  de\n        push  hl\n        call  nxcls\n'
    if src.count(viejo) != 1:
        raise RuntimeError('zxv: no encuentro SCRMODE en PLAT_ASM')
    src = src.replace(viejo, viejo.replace('call  nxcls', 'call  zxcls0'))
    src = nx.con_txtpage(src, TXTPAGE_ZXV)
    # Nada de Z80N ni de puertos del Spectrum/Next
    import re
    sobra = re.search(r'(?mi)^[ \t]*(pixelad|pixeldn|nextreg|ldirx|mul)\b', src)
    if sobra:
        raise RuntimeError('zxv: queda Z80N: %r' % sobra.group(0).strip())
    sobra = re.search(r'(?mi)^[ \t]*add[ \t]+(hl|de|bc),[ \t]*(a\b|&|[0-9]|[A-Za-z_]+[ \t]*(;|$))', src)
    if sobra and not re.search(r'(?i),[ \t]*(bc|de|hl|sp)\b', sobra.group(0)):
        raise RuntimeError('zxv: queda ADD rr,A/nn: %r' % sobra.group(0).strip())
    codigo = '\n'.join(l.split(';', 1)[0] for l in src.split('\n'))
    if re.search(r'(?i)&(FFFD|BFFD|7FFD|243B|253B)\b', codigo) or \
            re.search(r'(?i)\b(out|in)[ \t]*\(', codigo):
        raise RuntimeError('zxv: queda un puerto en PLAT_ASM')
    return src


# ---------------------------------------------------------------------------
#  Imagenes de sala, pantallas del SCR y portada
# ---------------------------------------------------------------------------
IMG_ASM = ('''
; ===========================================================================
;  Imagenes de sala: la franja de arriba (filas 0..7 = 64 lineas). Las pinta
;  el anfitrion desde el fichero, con su paleta.
; ===========================================================================
NXL2INIT:
        ret
; ZXPIC: A = localizacion. CF=1 si tiene imagen (y queda puesta).
ZXPIC:
''' + hc(12, 'PIC') + '''        ret
; ZXNOPIC: la sala no tiene imagen (o esta a oscuras)
ZXNOPIC:
''' + hc(13, 'NOPIC') + '''        ret
''')

# SCRT: las filas de cada pantalla del SCR (0 = no esta en esta maquina, 8 =
# tira, 24 = entera), para decidir antes de borrar nada; las pinta el
# anfitrion. Entra con A = indice y C = 1 si hay que borrar el texto antes.
SCR_ASM = ('''
SHOWSCR:
        cp    NSCR
        jr    nc,ss_no
        ld    (ss_i),a
        ld    e,a
        ld    d,0
        ld    hl,SCRT
        add   hl,de
        ld    a,(hl)
        or    a
        jr    z,ss_no          ; esta pantalla no esta en esta maquina
        ld    a,c
        or    a
        jr    z,ss_pinta
        ld    h,0
        ld    l,0
        ld    d,41
        ld    e,23
        call  TXTWIN
        ld    a,12
        call  TXTO             ; como al describir una sala: todo limpio antes
ss_pinta:
        ld    a,(ss_i)
''' + hc(14, 'SCR: A = filas') + '''        cp    24
        jr    z,ss_ent
        ; La ventana de texto pasa a empezar debajo de la tira, pero SIN mover
        ; el cursor si ya cae dentro (como en el 48K): al cambiar la imagen en
        ; mitad de una respuesta, el texto sigue donde iba.
        ld    a,FILATXT
        ld    (nxwt),a
        ld    a,(nxrow)
        cp    FILATXT
        jr    nc,ss_8
        ld    a,FILATXT
        ld    (nxrow),a
        xor   a
        ld    (nxcol),a
        ld    (col),a
ss_8:   xor   a
        ret                    ; A = 0: 8 filas
ss_ent: xor   a
        ld    (nxwt),a         ; ventana entera: lo que se imprima ira encima
        inc   a
        ret                    ; A = 1: 24 filas; se queda hasta CLS o DESC
ss_no:  ld    a,255
        ret
; La pantalla entera se va con el propio CLS: no hay modo ni paleta que
; devolver (las lineas que se borran vuelven a la paleta de siempre).
SCRREST:
        ret
ss_i:   defb 0
''')

TITULO_ASM = ('''
; ===========================================================================
;  Portada: 256x192 a pantalla entera con su paleta (la pinta el anfitrion).
;  Suena la musica mientras no toquen tecla.
; ===========================================================================
ZXTIT:
''' + hc(15, 'TITLE') + '''        ret   nc
        call  zxespera
        ld    a,(nxbrd)
''' + hc(4, 'BORDER: el de antes') + '''        jp    SCRMODE
''')

ESPERA_ASM = ('''
; zxespera: espera a que SUELTEN cualquier tecla y luego a que pulsen otra,
; con la musica sonando. Al final se vacia la cola de teclas: la tecla de la
; portada no es la primera letra de la primera orden.
zxespera:
        call  psginit
zxe_1:  ei
        halt
        call  psgframe
        call  nxscan
        or    a
        jr    nz,zxe_1
zxe_2:  ei
        halt
        call  psgframe
        call  nxscan
        or    a
        jr    z,zxe_2
        call  psgoff
''' + hc(9, 'KFLUSH') + '''        ret
''')

PSG_ASM = r'''
; Musica del titulo: el stream de registros del AY de 128K y Next. Vive en un
; banco (psgbnk) y psgini es su direccion dentro de la ventana.
psginit:
        ld    a,(psgbnk)
        call  TXTPAGE
        ld    hl,(psgini)
        ld    (psgpos),hl
        ret

psgframe:
        ld    a,(psgbnk)
        call  TXTPAGE
        ld    hl,(psgpos)
        inc   hl               ; saltar el marcador de frame (&FF)
pf_rp:  ld    a,(hl)
        cp    &FF
        jr    z,pf_done
        cp    &FD
        jr    z,pf_loop        ; fin de la musica: rebobinar
        inc   hl
        ld    c,(hl)
        inc   hl
        call  SNDREG
        jr    pf_rp
pf_loop:
        ld    hl,(psgini)
        ld    (psgpos),hl
        ret
pf_done:
        ld    (psgpos),hl
        ret
psgpos: defw 0

psgoff:
        ld    a,7
        ld    c,&3F
        call  SNDREG           ; mezclador: los tres canales cerrados
        ld    a,8
        ld    c,0
        call  SNDREG
        ld    a,9
        call  SNDREG
        ld    a,10
        jp    SNDREG
'''


def _engine_zxv(con_imagenes, con_titulo):
    """El motor con los parches del 48K (sin imagen, show_title -> ret, la
    pila al arrancar) y, si hace falta, las imagenes y la portada (como el
    MSX2, con las rutinas del anfitrion)."""
    src = s48._engine_48()
    if con_imagenes:
        viejo = ('show_loc_image:\n'
                 '        ld    h,0\n'
                 '        ld    l,0\n'
                 '        ld    d,41\n'
                 '        ld    e,23\n'
                 '        call  TXTWIN\n')
        if src.count(viejo) != 1:
            raise RuntimeError('zxv: no encuentro show_loc_image en el motor')
        nuevo = ('show_loc_image:\n'
                 '        call  is_dark\n'
                 '        or    a\n'
                 '        jr    nz,zxli_no       ; a oscuras no se ve nada\n'
                 '        ld    a,(curloc)\n'
                 '        call  ZXPIC\n'
                 '        jr    nc,zxli_no\n'
                 '        ld    h,0\n'
                 '        ld    l,FILATXT        ; el texto, debajo de la imagen\n'
                 '        ld    d,41\n'
                 '        ld    e,23\n'
                 '        call  TXTWIN\n'
                 '        jr    zxli_cls\n'
                 'zxli_no:\n'
                 '        call  ZXNOPIC\n' + viejo[len('show_loc_image:\n'):] +
                 'zxli_cls:\n')
        src = src.replace(viejo, nuevo)
    if con_titulo:
        viejo_t = 'show_title:\n        ret\n'
        if src.count(viejo_t) != 1:
            raise RuntimeError('zxv: no encuentro show_title en el motor')
        src = src.replace(viejo_t, 'show_title:\n        jp    ZXTIT\n')
    return src


def prefijo(org, db_base, sp, borde=7, nloc=256, nscr=0, nobj=ge.NRAM, nvar=ge.NRAM):
    return (nx.prefijo(org, db_base, nimg=0, titulo=False, borde=borde,
                       nloc=nloc, nobj=nobj, nvar=nvar) +
            'S48SP equ &%04X\n' % sp +
            'FILATXT equ %d\n' % FILA_TEXTO +
            'NSCR equ %d\n' % nscr)


def ensambla(org=ORG, db_base=None, sp=SP, idioma='es', borde=7, nloc=256,
             imagenes=False, titulo=False, psg_pos=None, guion_bk=None,
             pantallas=None, nobj=ge.NRAM, nvar=ge.NRAM):
    """Motor + capa ZX-V. Devuelve (bytes, simbolos).
    imagenes:  si alguna sala tiene imagen.
    titulo:    si hay portada.
    psg_pos:   (direccion en la ventana, banco) de la musica, o None.
    guion_bk:  banco del guion de la bateria (modo prueba) o None.
    pantallas: las filas de cada pantalla del SCR (0, 8 o 24), en el orden
               de spec['pantallas']."""
    if db_base is None:
        db_base = org
    plat = plat_asm()
    if pantallas:
        plat = nx.con_showscr(plat, SCR_ASM)
    partes = [plat]
    if pantallas:
        partes.append('SCRT:   defb ' + ','.join(str(f) for f in pantallas))
    partes.append(IMG_ASM if imagenes else nx.IMG_ASM_VACIO)
    if titulo:
        partes.append(TITULO_ASM)
        partes.append(ESPERA_ASM)
        if psg_pos:
            partes.append(PSG_ASM)
            partes.append('psgini: defw &%04X\npsgbnk: defb %d\n' % psg_pos)
        else:
            partes.append(nx.PSG_ASM_VACIO)
    partes.append(nx.SMP_ASM_VACIO)
    fuente = (prefijo(org, db_base, sp, borde, nloc=nloc, nscr=len(pantallas or ()),
                      nobj=nobj, nvar=nvar) +
              _engine_zxv(imagenes, titulo) +
              chr(10).join(partes) + chr(10) +
              nx._font_asm(idioma) + chr(10))
    if guion_bk is not None:
        fuente = _modo_prueba(fuente, guion_bk)
    return z80asm.assemble(fuente, org=org)


# ---------------------------------------------------------------------------
#  Modo prueba: el .zxv se juega solo y cuenta lo que hace
# ---------------------------------------------------------------------------
# Lo mismo que msx2_nativo._modo_prueba: el guion va en bancos de la ventana
# de &C000 (detras del texto), la traza sale por OUT (&2F) y un OUT (&2D)
# acaba. El anfitrion, con la marca F_PRUEBA en "cfg", los pasa a la salida
# estandar y a exit() del emulador en modo --test (ECALL 64 y 93).
PRUEBA_ZXV_ASM = r'''
; --- modo prueba ZX-V --------------------------------------------------------
mgbk:   defb  ZXGUIONBK        ; banco del guion que toca leer
mgp:    defw  &C000            ; y por donde va

ZXFIN:
        ld    hl,NXT_FIN
        call  nxtrs
        call  NXDUMP
        out   (&2D),a          ; el anfitrion cierra el emulador aqui
zxf_l:  halt
        jr    zxf_l
'''


def _modo_prueba(src, guion_bk):
    def cambia(viejo, nuevo):
        if src.count(viejo) != 1:
            raise ValueError('zxv modo prueba: %r aparece %d veces'
                             % (viejo[:40], src.count(viejo)))
        return src.replace(viejo, nuevo, 1)

    # 1. traza de cada caracter impreso
    src = cambia('TXTO:\n        push  af\n',
                 'TXTO:\n        out   (&2F),a       ; modo prueba: traza\n'
                 '        push  af\n')
    # 2. el teclado sale del guion
    i = src.index('\nKMREAD:\n')
    j = src.index('\nKMW:', i)
    src = src[:i + 1] + r'''KMREAD:
        push  hl
mg_l:   ld    a,(mgbk)
        call  TXTPAGE
        ld    hl,(mgp)
        ld    a,(hl)
        or    a
        jr    z,mg_fin
        inc   hl
        push  af
        ld    a,h
        or    l
        jr    nz,mg_ok         ; sigue dentro de la ventana
        ld    hl,mgbk
        inc   (hl)
        ld    hl,&C000
mg_ok:  ld    (mgp),hl
        pop   af
        cp    1
        jr    z,mg_vol         ; 1 = foto del estado, no es tecla
        cp    2
        jr    z,mg_res         ; 2 = volver a empezar la partida
        pop   hl
        scf
        ret
mg_vol: call  NXDUMP
        jr    mg_l
mg_res: ld    hl,NXT_RES
        call  nxtrs
        ld    sp,S48SP
        jp    start
mg_fin: pop   hl
        jp    ZXFIN
''' + src[j + 1:]
    # 3. la espera bloqueante no gasta guion
    src = cambia('KMW:    call  KMREAD\n        jr    nc,KMW\n        ret\n',
                 'KMW:    ld    a,32          ; modo prueba: ni espera ni gasta\n'
                 '        ret\n')
    # 3b. tras un FIN, la partida se queda acabada hasta la prueba siguiente
    #     (como en el MSX2: ver bateria_msx2.Relator)
    src = cambia('        ld    de,SOTRA\n        call  print_msg\n        call  KMW\n',
                 '        ld    de,SOTRA\n        call  print_msg\n'
                 'mgo_l:  call  KMREAD         ; modo prueba: hasta el #RESET\n'
                 '        jr    mgo_l\n')
    # 4. fuera la espera de barrido del ritmo de escritura
    src = cambia('        ei\n        halt\n        xor   a\nnxr_g:',
                 '        xor   a\nnxr_g:')
    if '\nzxespera:\n' in src:
        i = src.index('\nzxespera:\n')
        j = src.index(hc(9, 'KFLUSH'), i)
        j = src.index('ret\n', j) + 4
        src = src[:i + 1] + 'zxespera:\n        ret\n' + src[j:]
    return ('NXTRAZA equ &%04X\nNXGUION equ &C000\n'
            'ZXGUIONBK equ %d\n' % (PUERTO_TRAZA, guion_bk) +
            src + nx.PRUEBA_ASM + PRUEBA_ZXV_ASM + '\n')


# ---------------------------------------------------------------------------
#  Conversion de imagenes
# ---------------------------------------------------------------------------
def convierte(path, alto, fijos=(), auto=True, usables=None):
    """Imagen -> (bytes de 256 x alto a 4 bits como la VRAM del ZX-V: el
    pixel par en el nibble bajo, paleta de 32 bytes RGB565). `fijos` son los
    colores que van delante y no se tocan (los 8 del texto en las pantallas
    enteras del SCR; el negro del borde en la portada); `usables`, cuales de
    ellos puede usar la imagen (None = todos: en las pantallas del SCR, solo
    el negro y el blanco, que los demas son colores puros y al difuminar
    salen como motas). `auto`: autocontraste, como hacen las demas maquinas
    con los masteres de img/Original; lo de img/ZXV no se toca."""
    from PIL import Image, ImageOps
    im = Image.open(path).convert('RGB')
    im = im.resize((256, alto), Image.LANCZOS)
    if auto:
        im = ImageOps.autocontrast(im, cutoff=2)
    fijos = list(fijos)
    nlibres = 16 - len(fijos)
    q = im.quantize(colors=nlibres, method=Image.MEDIANCUT)
    pal = q.getpalette()[:nlibres * 3]
    libres = [tuple(pal[3 * k:3 * k + 3]) for k in range(nlibres)]
    libres += [(0, 0, 0)] * (nlibres - len(libres))
    if usables is None:
        usables = list(range(len(fijos)))
    indices = list(usables) + list(range(len(fijos), 16))
    colores = [fijos[i] for i in usables] + libres
    pim = Image.new('P', (1, 1))
    flat = []
    for c in colores:
        flat += list(c)
    pim.putpalette(flat + flat[:3] * (256 - len(colores)))
    idx = im.quantize(palette=pim, dither=Image.FLOYDSTEINBERG)
    px = [indices[p] for p in idx.tobytes()]
    out = bytearray(256 * alto // 2)
    for i in range(0, len(px), 2):
        out[i // 2] = (px[i] & 15) | ((px[i + 1] & 15) << 4)
    return bytes(out), _pal565(fijos + libres)


def _es_original(path):
    return os.path.basename(os.path.dirname(path)).lower() == 'original'


def busca_imagen(game_dir, nombre):
    """img/ZXV/<id> manda (ya es la version definitiva); si no, el master de
    img/Original. El nombre vale con arroba y sin ella."""
    if not game_dir:
        return None
    cands = [nombre, nombre.lstrip('@'), '@' + nombre.lstrip('@')]
    for sub in ('ZXV', 'Original'):
        d = os.path.join(game_dir, 'img', sub)
        if not os.path.isdir(d):
            continue
        ficheros = {f.lower(): f for f in os.listdir(d)}
        for c in cands:
            for ext in ('.png', '.jpg', '.jpeg', '.bmp', '.gif'):
                f = ficheros.get((c + ext).lower())
                if f:
                    return os.path.join(d, f)
    return None


# ---------------------------------------------------------------------------
#  El fichero .zxv
# ---------------------------------------------------------------------------
def empaqueta(nombre, bancos, pantalla=None):
    """Cabecera + pantalla de carga + el anfitrion + los bancos (formato
    ZXVBANK1). `bancos`: [(nombre, datos)]. `pantalla`: (paleta de 32 bytes,
    24576 bytes de pixeles) o None."""
    import zxv_host_bin as hb
    imagen = hb.imagen()
    crc = zlib.crc32(imagen) & 0xFFFFFFFF
    carga = b''
    if pantalla:
        carga = bytes([0, 0, 1, 0]) + pantalla[0] + pantalla[1]   # modo 0, borde 0, con paleta
        assert len(carga) == 4 + 32 + 24576
    nom = ''.join(c if 32 <= ord(c) < 127 else '?' for c in nombre)[:27].encode('ascii')
    cab = (b'ZXV1' + struct.pack('<HHIIIIIBBH', 72, 1, hb.LOAD, hb.ENTRADA,
                                 len(imagen), hb.BSS, 0, 0, 0, 0) +
           struct.pack('<I', crc) + nom.ljust(28, b'\0') +
           struct.pack('<II', len(carga), 0))
    assert len(cab) == 72
    out = bytearray(cab + carga + imagen)
    entradas = []
    for n, datos in bancos:
        datos = bytes(datos)
        e = bytearray(48)
        e[:len(n)] = n.encode('ascii')
        struct.pack_into('<IIIII', e, 20, len(out), len(datos), len(datos),
                         zlib.crc32(datos) & 0xFFFFFFFF, 0)
        entradas.append(bytes(e))
        out += datos
    ent = b''.join(entradas)
    indice = struct.pack('<IIII', len(entradas), crc, len(imagen),
                         zlib.crc32(ent) & 0xFFFFFFFF) + ent
    ioff = len(out)
    out += indice
    out += b'ZXVBANK1' + struct.pack('<II', ioff, len(indice))
    return bytes(out)


def compila(game, game_dir=None, ancho=COLS, guion=None, imagenes=True):
    """Devuelve (bytes del .zxv, info)."""
    import capabilities
    import cpc_nativo
    import nativecc as nc
    import presupuesto
    import scriba_info
    import spectrum_export as sx

    c = sx.recolecta(game)
    sysm, _sal = cpc_nativo._sys_msgs_y_salidas(game.get('metadata') or {})
    while len(sysm) < ge.NSYS:
        sysm.append('')

    fx_blob = b''
    try:
        import fx_engine
        usados = capabilities.used_fx(game)
        if usados:
            fx_blob = fx_engine.pack_ay_fx(game.get('fx', []) or [], usados)
    except Exception:
        fx_blob = b''

    avisos = []
    salas = []
    if imagenes and game_dir:
        for i, lid in enumerate(c.locids):
            p = busca_imagen(game_dir, lid)
            if p:
                salas.append((i, lid, p))
    portada = busca_imagen(game_dir, 'screen') if (imagenes and game_dir) else None

    p_intro = busca_imagen(game_dir, capabilities.INTRO) if (salas and game_dir) else None
    intro_tira = False
    if p_intro:
        try:
            from PIL import Image
            w, h = Image.open(p_intro).size
            intro_tira = w >= 3 * h
        except Exception as e:
            avisos.append('intro: %s' % e)
        if not intro_tira:
            avisos.append('intro: es de pantalla entera; la presentacion usa la '
                          'imagen de la sala inicial')

    ficha = scriba_info.ficha(game, 'zxv', scriba_info.ahora())
    spec, _ = nc.compile_game(c, sysm[:ge.NSYS], width=ancho, filas=0,
                              ficha=ficha, imagen_intro=bool(salas),
                              intro_scr=intro_tira)
    meta = game.get('metadata') or {}
    idioma = str(meta.get('language', '') or 'es')
    borde = nx.borde_inicial(game)
    nlocs = len(spec['locations'])

    texto = dict(ventana=VENTANA, tam=BANCO, ids=list(range(1, MAX_BANCOS + 1)))

    def _db(dbaddr):
        return ge.build_game_db(
            spec['messages'], spec['locations'], spec['vocab'], spec['objects'],
            spec['responses'], spec['startloc'], spec['sysverbs'], spec['width'],
            load=dbaddr, proc_before=spec['proc_before'],
            proc_after=spec['proc_after'], proc_onstart=spec['proc_onstart'],
            subs=spec.get('subs', ()), plantillas=spec.get('plantillas', ()),
            proc_onenter=spec.get('proc_onenter', b''), pesoact=spec.get('pesoact', 0),
            hdrbuf=0, imgbuf=0, loc_slot=b'', vall=spec['vall'],
            font_acc=spec['font_acc'], timers=spec['timers'],
            llevarmax=spec['llevarmax'], fx=fx_blob, texto=texto,
            exit_names=_sal)

    bancos = [bytearray(b) for b in _db(ORG)[1]['bancos_texto']]
    ntxt = len(bancos)
    texto_bytes = sum(len(b) for b in bancos) - len(fx_blob)

    # Las imagenes van en el banco "img" del fichero: [paleta][pixeles]
    img = bytearray()

    def pon_img(pal, raw):
        off = len(img)
        img.extend(pal + raw)
        return off

    pics = {}
    for i, lid, p in salas:
        try:
            raw, pal = convierte(p, 64, auto=_es_original(p))
        except Exception as e:
            avisos.append('imagen de %s: %s' % (lid, e))
            continue
        pics[i] = pon_img(pal, raw)

    # Pantallas sueltas (SCR): 4:1 es una tira de 8 filas, como la de una
    # sala (16 colores suyos); lo demas, pantalla entera de 24 filas con los 8
    # colores del texto delante, para que el texto se lea encima.
    pant = []          # (filas, desplazamiento en img)
    for nombre in (spec.get('pantallas') or []):
        p = busca_imagen(game_dir, nombre) if (imagenes and game_dir) else None
        if not p:
            avisos.append('SCR %s: no hay imagen en img/ZXV ni img/Original; '
                          'no pintara nada' % nombre)
            pant.append((0, NINGUNA))
            continue
        try:
            from PIL import Image
            w, h = Image.open(p).size
            if w >= 3 * h:
                raw, pal = convierte(p, 64, auto=_es_original(p))
                pant.append((8, pon_img(pal, raw)))
            else:
                raw, pal = convierte(p, 192, FIJOS, _es_original(p), usables=(0, 7))
                pant.append((24, pon_img(pal, raw)))
        except Exception as e:
            avisos.append('SCR %s: %s' % (nombre, e))
            pant.append((0, NINGUNA))

    pantalla_carga = None
    titulo_off = NINGUNA
    if portada:
        try:
            raw, pal = convierte(portada, 192, [(0, 0, 0)], _es_original(portada))
            titulo_off = pon_img(pal, raw)
            pantalla_carga = (pal, raw)
        except Exception as e:
            avisos.append('portada: %s' % e)

    # musica del titulo, detras del texto (solo si hay portada)
    psg_pos = None
    psg = b''
    if pantalla_carga:
        psg_bruto, _nom = nx._musica(os.path.join(game_dir, 'music'))
        if psg_bruto:
            psg = nx._trunca_psg(psg_bruto, BANCO)
            if len(psg) < len(psg_bruto):
                avisos.append('musica recortada de %d a %d bytes y en bucle'
                              % (len(psg_bruto), len(psg)))
            bancos, donde = ge.empaqueta_en_bancos([psg], bancos=bancos)
            psg_pos = (VENTANA + donde[0][1], 1 + donde[0][0])

    filas_scr = [f for f, _o in pant]

    def _asm(base, sp, gbk=None):
        return ensambla(org=ORG, db_base=base, sp=sp, idioma=idioma, borde=borde,
                        nloc=nlocs, imagenes=bool(pics), titulo=bool(pantalla_carga),
                        psg_pos=psg_pos, guion_bk=gbk, pantallas=filas_scr,
                        nobj=len(spec['objects']), nvar=spec['nvars'])

    gbk = len(bancos) + 1 if guion is not None else None
    code, _s = _asm(ORG, SP, gbk)
    dbaddr = ORG + len(code)
    db, info_db = _db(dbaddr)
    fin = dbaddr + len(db)
    code, sym = _asm(dbaddr, SP, gbk)
    assert ORG + len(code) == dbaddr, 'el motor cambio de tamano entre pasadas'
    for j, b in enumerate(info_db['bancos_texto']):
        assert bytes(bancos[j][:len(b)]) == bytes(b), 'el texto se movio de banco'
    ram = code + db
    tope = SP - PILA_MIN

    presupuesto.comprueba(
        'ZX-V',
        [('motor + plataforma', len(code)),
         ('base de datos (sin el texto)', len(db))],
        tope - ORG,
        'la RAM del Z80 de &%04X a &%04X (menos la pila)' % (ORG, tope),
        presupuesto.RECORTA_PLANO, primero=True)

    if guion is not None:
        g = bytes(guion) + b'\x00'
        for k in range(0, len(g), BANCO):
            bancos.append(bytearray(g[k:k + BANCO]))
    if len(bancos) > MAX_BANCOS:
        raise ValueError('el juego necesita %d bancos de 16K y el ZX-V tiene '
                         'sitio para %d' % (len(bancos), MAX_BANCOS))
    presupuesto.comprueba(
        'ZX-V',
        [('texto del juego', texto_bytes),
         ('efectos FX', len(fx_blob)),
         ('musica del titulo', len(psg))],
        MAX_BANCOS * BANCO, 'los %d bancos de 16K del ZX-V' % MAX_BANCOS,
        presupuesto.RECORTA_BANCOS)
    txt = b''.join(bytes(b).ljust(BANCO, b'\0') for b in bancos)

    cfg = (b'SCRB' + struct.pack('<HHHHHHHH', 1, F_PRUEBA if guion is not None else 0,
                                 ORG, sym['start'], SP, len(bancos), nlocs, len(pant)) +
           struct.pack('<I', titulo_off) + bytes(8))
    assert len(cfg) == 32
    for i in range(nlocs):
        cfg += struct.pack('<I', pics.get(i, NINGUNA))
    for filas, off in pant:
        cfg += struct.pack('<IB3x', off, filas)
    entradas = [('cfg', cfg), ('ram', ram)]
    if bancos:
        entradas.append(('txt', txt))
    if img:
        entradas.append(('img', img))
    titulo = str(meta.get('title') or 'Scriba')
    zxv = empaqueta(titulo, entradas, pantalla_carga)
    info = {'codigo': len(code), 'datos': len(db), 'org': ORG, 'db': dbaddr,
            'fin': fin, 'sp': SP, 'libre': tope - fin, 'zxv': len(zxv),
            'bancos_texto': ntxt, 'bancos': len(bancos),
            'imagenes': sorted(pics), 'imagen_bytes': len(img),
            'portada': bool(pantalla_carga), 'musica': bool(psg_pos),
            'pantallas': [n for n, e in zip(spec.get('pantallas') or [], pant) if e[0]],
            'localizaciones': nlocs, 'objetos': len(spec['objects']),
            'avisos': avisos, 'sym': sym, 'guion_bk': gbk}
    return zxv, info


def export_zxv(game, path, game_dir=None, ancho=COLS, imagenes=True):
    import presupuesto
    presupuesto.empieza()
    zxv, info = compila(game, game_dir=game_dir, ancho=ancho, imagenes=imagenes)
    with open(path, 'wb') as f:
        f.write(zxv)
    info['presupuesto'] = presupuesto.informe()
    return info


def main():
    import argparse
    import yaml
    ap = argparse.ArgumentParser(description='Compila un juego de Scriba para el ZX-V (.zxv).')
    ap.add_argument('yaml')
    ap.add_argument('zxv', nargs='?')
    ap.add_argument('--sin-imagenes', action='store_true')
    a = ap.parse_args()
    game = yaml.safe_load(open(a.yaml, encoding='utf-8'))
    salida = a.zxv or (a.yaml.rsplit('.', 1)[0] + '.zxv')
    info = export_zxv(game, salida, game_dir=os.path.dirname(os.path.abspath(a.yaml)),
                      imagenes=not a.sin_imagenes)
    print('ZX-V: %s (%d KB)' % (salida, info['zxv'] // 1024))
    print('  motor+plataforma : %6d bytes  (&%04X-&%04X)'
          % (info['codigo'], info['org'], info['db'] - 1))
    print('  base de datos    : %6d bytes  (&%04X-&%04X)'
          % (info['datos'], info['db'], info['fin'] - 1))
    print('  libre bajo la pila: %d bytes; %d bancos de 16K (%d de texto)'
          % (info['libre'], info['bancos'], info['bancos_texto']))
    print('  %d localizaciones, %d objetos, %d imagenes (%d KB)%s%s'
          % (info['localizaciones'], info['objetos'], len(info['imagenes']),
             info['imagen_bytes'] // 1024,
             ', portada' if info['portada'] else '',
             ', musica' if info['musica'] else ''))
    if info['pantallas']:
        print('  pantallas SCR: %s' % ', '.join(info['pantallas']))
    for av in info['avisos']:
        print('  AVISO: %s' % av)


if __name__ == '__main__':
    main()
