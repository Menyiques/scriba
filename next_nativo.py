# -*- coding: utf-8 -*-
"""
next_nativo.py - Capa de plataforma ZX Spectrum Next para el motor nativo Z80.

El motor (game_engine.ENGINE_ASM) es codigo Z80 independiente de maquina: parser,
VM de condacts, evaluador de expresiones, tablas, temporizadores y word-wrap. Toda
su dependencia del CPC esta en ~20 simbolos externos que en el CPC se resuelven a
llamadas al firmware (&BBxx/&BCxx). Aqui esos mismos simbolos se resuelven a
rutinas propias escritas para el Next, y NO se toca game_engine.py: el export CPC
sigue funcionando igual.

No usa la ROM para nada (ni fuente ni teclado ni impresion), asi que el mapa de
memoria puede llevar RAM sobre &0000-&3FFF y dejar los 64 KB planos.

Simbolos de plataforma que consume el motor:
    TXTO TXTWIN SCRINK SCRBORDER SCRMODE KMREAD KMW SNDREG MCWAIT
    CASOPEN CASDIR CASCLOSE MTABLE TXTMATRIX TXTMTABLE
    KLINIT KLADDF KLDELF MUSINIT MUSPLAY MUSSTOP

Usa instrucciones Z80N (PIXELAD, ADD HL,A, ADD HL,nn).
Fase 1 (esto): texto 8x8 en 32 columnas sobre la pantalla ULA, teclado por
matriz, AY por &FFFD/&BFFD, sin imagenes ni musica. La geometria del impresor
esta aislada en NXPLOT/NXGLYPH: un impresor de 42 columnas entra ahi sin tocar
el resto.
"""
import os
import re

import font42
import game_engine as ge
import z80asm

ORG = 0x6000        # motor: por encima de la pantalla ULA (&4000-&5AFF)
MTABLE = 0x5B00     # tabla de matrices de usuario (RAM libre bajo el motor)
PANT = 0x4000       # pantalla ULA
ATTR = 0x5800       # atributos
COLS = 42           # columnas de texto (fuente de 6 pixeles)
BANK_IMG = 16       # primer banco de 16K para imagenes
FILA_TEXTO = 8      # la imagen ocupa las filas 0..7; el texto empieza aqui
PSG_MAX = 16384     # la musica va en un banco: como mucho, un banco entero
VENTANA = 0xC000    # la ventana de paginacion: MMU 6 y 7 (&C000-&FFFF)
REVELADO_PASO = 4   # lineas por barrido al descubrir la imagen (64/4 = 16 frames)
TEXTO_RITMO = 4     # caracteres por barrido al escribir (~2 s una descripcion)
FILAS = 24


# ---------------------------------------------------------------------------
# Fuente de 6 pixeles: 112 glifos (codigos 32..127 y 224..239), con la tinta
# dentro de los 6 bits altos. La genera genera_font42.py a partir de la fuente
# de la ROM del Spectrum y de las tablas de print42_es/pt.bas, o sea que el
# motor nativo saca los mismos pixeles que los builds BASIC de 128K y Next.
# Los acentos van en la tabla, no en (faccp): la plataforma ya no depende de
# que el juego traiga sus bitmaps.
# ---------------------------------------------------------------------------
def _font_asm(idioma='es'):
    datos = font42.tabla(idioma)
    L = ['NXFONT:']
    for i in range(0, len(datos), 8):
        L.append('        defb ' + ','.join(str(b) for b in datos[i:i + 8]))
    return chr(10).join(L)


IMG_ASM = r'''
; ===========================================================================
;  Imagenes: Layer 2 con conmutacion de banco
; ===========================================================================
; Cada imagen (256x64, un byte por pixel) ocupa exactamente un banco de 16K, y
; el .nex la carga ahi. Mostrarla es apuntar NextReg $12 a ese banco y subir su
; paleta: no se copia ni un byte de pixeles. El clip ($18) deja ver solo las
; lineas 0..63 de Layer 2, o sea el tercio superior, y el texto va debajo sobre
; la pantalla ULA de siempre.

; nxreg: D = registro del Next, E = valor. Por puerto, sin NextLib.
nxreg:  ld    bc,&243B
        out   (c),d
        ld    bc,&253B
        out   (c),e
        ret

; NXL2INIT deja Layer 2 CONFIGURADO pero APAGADO. Si se dejara visible con el
; banco negro, ese negro taparia las ocho primeras filas de texto: es lo que
; pasaba mientras se lee la presentacion, antes de que haya ninguna sala que
; describir. Se enciende en NXPIC, cuando hay imagen de verdad que poner, y se
; vuelve a apagar en NXNOPIC para que el texto recupere la pantalla entera.
NXL2INIT:
        ld    d,&70
        ld    e,0
        call  nxreg            ; Layer 2 a 256x192, 8 bits por pixel
        ld    d,&1C
        ld    e,2
        call  nxreg            ; reinicia el indice de clip de Layer 2
        ld    d,&18
        ld    e,0
        call  nxreg
        ld    e,255
        call  nxreg
        ld    e,0
        call  nxreg
        ld    e,63
        call  nxreg            ; clip = lineas 0..63
        jp    nxl2off

; nxl2on / nxl2off: encienden y apagan Layer 2 (registro $69 bit 7 y el bit 1
; del puerto $123B).
nxl2on: ld    d,&69
        ld    e,128
        call  nxreg
        ld    bc,&123B
        ld    a,2
        out   (c),a
        ret
nxl2off:
        ld    a,255            ; Layer 2 apagado = ninguna imagen puesta. Si
        ld    (nxultimo),a     ; no, al volver a empezar la partida (EXIT, FIN)
                               ; NXPIC veia la sala inicial como "ya puesta" y
                               ; no encendia Layer 2: partida nueva sin imagenes
        ld    d,&69
        ld    e,0
        call  nxreg
        ld    bc,&123B
        xor   a
        out   (c),a
        ret

; nxclip: E = ultima linea visible de Layer 2. El clip se programa escribiendo
; cuatro veces el registro $18 (x1, x2, y1, y2) tras reiniciar su indice en $1C.
nxclip191:
        ld    e,191
        jr    nxclip
nxclip63:
        ld    e,63
nxclip: push  de
        ld    d,&1C
        ld    e,2
        call  nxreg
        ld    d,&18
        ld    e,0
        call  nxreg
        ld    e,255
        call  nxreg
        ld    e,0
        call  nxreg
        pop   de
        ld    d,&18
        jp    nxreg

; nxrframe: un barrido de pantalla, para el revelado.
nxrframe:
        ei
        halt
        ret

; nxrevela: descubre la imagen de arriba abajo subiendo la linea de corte del
; clip unas cuantas lineas por barrido. En el .nex la imagen ya esta en su banco
; desde que arranca, o sea que sin esto aparece de golpe; los builds BASIC la
; pintaban poco a poco y quedaba mejor. Aqui no se pinta nada: solo se va
; dejando ver, que sale gratis.
nxrevela:
        ld    b,NXREVPASO      ; la linea 0 ya la dejo puesta quien nos llama
nxrev_l:
        ld    e,b
        push  bc
        call  nxclip
        call  nxrframe
        pop   bc
        ld    a,b
        add   a,NXREVPASO
        ld    b,a
        cp    64
        jr    c,nxrev_l
        jp    nxclip63

; NXNOPIC: sin imagen (sala que no tiene, u oscuridad). Basta con apagar Layer 2
; y el texto vuelve a disponer de las 24 filas. Ya no hace falta un banco de 16K
; en negro al que apuntar: cuando Layer 2 esta apagado no se ve nada, y ese banco
; eran 16 KB de .nex que no pintaban nada.
NXNOPIC:
        ld    a,255
        ld    (nxultimo),a     ; al volver hay que revelarla de nuevo
        jp    nxl2off

; NXPIC: A = slot de imagen. Apunta Layer 2 a su banco, sube su paleta y lo
; enciende.
NXPIC:
        ld    b,a
        ld    a,(nxultimo)
        cp    b
        ret   z                ; ya esta esa misma imagen puesta: no tocar nada.
                               ; Al acabar la intro se describe la sala inicial,
                               ; que es la que ya se estaba viendo, y volver a
                               ; revelarla canta mucho.
        ld    a,b
        ld    (nxultimo),a
        push  af
        ld    d,&12
        add   a,NXIMG
        ld    e,a
        call  nxreg
        pop   af
        call  nxsubepal        ; A = slot: su paleta esta en el banco de paletas
        ld    e,0
        call  nxclip           ; empezar con una sola linea a la vista
        call  nxl2on
        jp    nxrevela         ; y descubrirla de arriba abajo

; nxsubepal: A = slot de paleta -> los 256 colores a la paleta de Layer 2.
;
; Las paletas NO van en el binario plano: 24 paletas son 6 KB, y plano no sobra
; ni eso. Viven en su propio banco de 16K, que se pagina un instante sobre la
; ROM (&0000-&1FFF, pagina de 8K del MMU), se leen y se devuelve la ROM a su
; sitio escribiendo 255 en el registro $50. Con interrupciones inhibidas, que
; mientras la ROM no esta no hay gestor en &0038.
;
; El registro $41 autoincrementa el indice de color, asi que basta seleccionarlo
; una vez y soltar los 256 bytes seguidos.
nxsubepal:
        push  af
        ld    d,&43
        ld    e,&10
        call  nxreg            ; paleta de Layer 2
        ld    d,&40
        ld    e,0
        call  nxreg            ; empezando por el indice 0
        pop   af
        di
        ld    h,a
        ld    l,0              ; HL = slot*256, dentro de &0000-&1FFF
        ld    d,&50
        ld    e,NXPALPG
        call  nxreg            ; banco de paletas sobre la ROM
        ld    bc,&243B
        ld    a,&41
        out   (c),a
        ld    bc,&253B
        ld    d,0              ; 256 colores
nxpal_l:
        ld    a,(hl)
        out   (c),a
        inc   hl
        dec   d
        jr    nz,nxpal_l
        ld    d,&50
        ld    e,255
        call  nxreg            ; la ROM, de vuelta
        ei
        ret
'''

TITULO_ASM = r'''
; ===========================================================================
;  Pantalla de titulo (Layer 2 a pantalla completa) y musica del AY
; ===========================================================================
; La portada son 256x192 a un byte por pixel: 49152 bytes, o sea tres bancos
; seguidos a partir de NXTITLE. Se enseña poniendo el clip a pantalla completa;
; al pulsar una tecla el clip vuelve al tercio superior y empieza el juego.
NXTIT:
        ld    d,&12
        ld    e,NXTITLE
        call  nxreg            ; banco activo = el primero de los tres
        call  nxclip191
        ld    a,NXPALTIT       ; la paleta de la portada va detras de las de imagen
        call  nxsubepal
        call  nxl2on
        call  nxespera         ; suena la musica mientras no toquen tecla
        call  nxl2off
        jp    nxclip63         ; clip de vuelta al tercio superior

; nxespera: espera a que SUELTEN cualquier tecla y luego a que pulsen una nueva.
; Sin lo primero, la tecla con la que se arranco saldria del bucle al instante.
nxespera:
        call  psginit
nxe_1:  call  nxframe
        call  psgframe
        call  nxscan
        or    a
        jr    nz,nxe_1
nxe_2:  call  nxframe
        call  psgframe
        call  nxscan
        or    a
        jr    z,nxe_2
        jp    psgoff

; nxframe: un barrido de pantalla. La ROM sigue paginada y NextZXOS arranca el
; .nex en IM1, asi que HALT da los 50 Hz sin montar nada.
nxframe:
        ei
        halt
        ret
'''

# Musica: reproductor de stream PSG (volcado de registros del AY por frame).
# Portado tal cual del que ya usan los builds BASIC (spectrum_export._PSG_PLAYER).
PSG_ASM = r'''
; La musica vive en un banco (psgbnk) y psgini es su direccion dentro de la
; ventana de &C000. Se pagina al arrancar la cancion y no se toca mas: durante
; la portada nadie mas pagina, y la pila esta por debajo de la ventana.
psginit:
        ld    a,(psgbnk)
        or    a
        call  nz,TXTPAGE
        ld    hl,(psgini)
        ld    (psgpos),hl
        ret

psgframe:
        ld    hl,(psgpos)
        inc   hl               ; saltar el marcador de frame (&FF)
pf_rp:  ld    a,(hl)
        cp    &FF
        jr    z,pf_done        ; empieza el frame siguiente
        cp    &FD
        jr    z,pf_loop        ; fin de la musica: rebobinar
        inc   hl
        ld    d,a              ; registro del AY
        ld    e,(hl)           ; valor
        inc   hl
        ld    bc,&FFFD
        out   (c),d
        ld    bc,&BFFD
        out   (c),e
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
        ld    bc,&FFFD
        ld    a,7
        out   (c),a
        ld    bc,&BFFD
        ld    a,&3F
        out   (c),a            ; mezclador: los tres canales cerrados
        ld    d,8
psgo_l: ld    bc,&FFFD
        out   (c),d
        ld    bc,&BFFD
        xor   a
        out   (c),a            ; volumen 0 en los canales 8, 9 y 10
        inc   d
        ld    a,d
        cp    11
        jr    nz,psgo_l
        ret
'''

# Sin musica: el reproductor no existe y la espera solo mira el teclado.
PSG_ASM_VACIO = r'''
psginit:
psgframe:
psgoff:
        ret
'''

# El juego no trae imagenes: nada de Layer 2, y ni un byte de mas.
IMG_ASM_VACIO = r'''
NXL2INIT:
        ret
'''

# Sin muestras digitalizadas: el condact SAMPLE existe igual en las cuatro
# maquinas -- la base de datos es la misma -- y aqui no hace nada.
SMP_ASM_VACIO = r'''
SMPPLAY: ret
'''

SMP_NEXT_ASM = r'''
; ===========================================================================
;  Muestras digitalizadas en el Next (SAMPLE n)
; ===========================================================================
; Cada muestra vive en los bancos de NXSMP en adelante y se lee por una ventana
; de 16K sobre la ROM, &0000-&3FFF, paginando las dos mitades con NextReg $50 y
; $51. Tapar la ROM entera parece temerario y no lo es: el unico sitio que hace
; falta de ella es el gestor de interrupcion de &0038, y el reproductor corre
; con las interrupciones quitadas de principio a fin -- si no, cada barrido se
; oiria como un chasquido en mitad de la muestra.
;
; Aqui, a diferencia del 128K, la pila no estorba: vive en &FFF0 y eso no se
; pagina. Por eso no hay pila de emergencia.
;
; SMPT: por muestra, desplazamiento/2 y longitud. &FFFF = ranura vacia.
SMPPLAY:
        or    a
        ret   z
        dec   a
        ld    l,a
        ld    h,0
        add   hl,hl
        add   hl,hl            ; 4 bytes por entrada
        ld    de,SMPT
        add   hl,de
        ld    e,(hl)
        inc   hl
        ld    d,(hl)
        inc   hl
        ld    a,d
        and   e
        inc   a
        ret   z                ; &FFFF -> esa muestra no existe
        ld    (nxsmo),de
        ld    e,(hl)
        inc   hl
        ld    d,(hl)
        ld    (nxsml),de
        di
        ld    hl,(nxsmo)
        add   hl,hl            ; desplazamiento real; el bit 16, al acarreo
        ld    a,0
        adc   a,a
        rlca
        rlca
        ld    c,a
        ld    a,h
        rlca
        rlca
        and   3
        add   a,c              ; A = par de paginas (banco relativo)
        add   a,a
        add   a,NXSMPPG        ; pagina de 8K de la mitad baja
        ld    e,a
        ld    a,h
        and   &3F
        ld    h,a              ; HL = &0000 + desplazamiento dentro del banco
        push  hl
        ld    d,&50
        call  nxreg            ; mitad baja sobre &0000-&1FFF
        inc   d
        inc   e
        call  nxreg            ; mitad alta sobre &2000-&3FFF
        pop   hl
        ld    de,(nxsml)
        call  SMPLAY
        ld    d,&50
        ld    e,255
        call  nxreg            ; la ROM, de vuelta
        ld    d,&51
        ld    e,255
        call  nxreg
        ei
        ret
nxsmo:  defw 0
nxsml:  defw 0
'''


PLAT_ASM = r'''
; ===========================================================================
;  Capa de plataforma ZX Spectrum Next
; ===========================================================================

; --- estado del impresor ---
nxrow:   defb 0            ; fila del cursor
nxcol:   defb 0            ; columna del cursor
nxwl:    defb 0            ; ventana: izquierda
nxwt:    defb 0            ; ventana: arriba
nxwr:    defb 41           ; ventana: derecha
nxwb:    defb 23           ; ventana: abajo
nxattr:  defb 56           ; atributo actual (papel 7, tinta 0)
nxlast:  defb 0            ; ultima tecla devuelta (antirrebote)
nxsh:    defb 0            ; desplazamiento del glifo dentro del byte (0..7)
nxmh:    defb 0            ; mascara AND del primer byte de pantalla
nxml:    defb 0            ; mascara AND del segundo
nxfil:   defb 0            ; contador de lineas de pixeles
nxpcnt:  defb 0            ; lineas desplazadas desde la ultima pausa
nxbrd:   defb 0            ; el color del borde puesto (KCLICK lo repone)
nxritmo: defb 0            ; caracteres impresos en el barrido actual
nxultimo: defb 255         ; slot de imagen que hay puesta (255 = ninguna)
nxcaps:  defb 0            ; CAPS SHIFT pulsado en el ultimo escaneo
nxsym:   defb 0            ; SYMBOL SHIFT pulsado en el ultimo escaneo
nxinv:   defb 0            ; INVERSE: 1 = el glifo se imprime complementado

; ---------------------------------------------------------------------------
; TXTO: imprime el caracter de A. Equivale a TXT OUTPUT del CPC.
;   codigos de control:  8 = izquierda   10 = abajo   12 = borrar   13 = margen
; Preserva todos los registros (el motor cuenta con ello).
; ---------------------------------------------------------------------------
TXTO:
        push  af
        push  bc
        push  de
        push  hl
        call  nxchar
        pop   hl
        pop   de
        pop   bc
        pop   af
        ret

nxchar:
        cp    13
        jr    z,nx_cr
        cp    10
        jr    z,nx_lf
        cp    12
        jp    z,nxcls
        cp    8
        jr    z,nx_bs
        cp    32
        ret   c                ; otros codigos de control: se ignoran
        ; Salto de linea DIFERIDO. El motor lleva su propia cuenta de columna y
        ; llama a newline cuando toca, asi que si aqui saltaramos nada mas pasar
        ; el margen, una linea que llenara el ancho exacto saltaria dos veces y
        ; dejaria un hueco en blanco. Se deja el cursor fuera de margen y solo se
        ; salta al llegar el siguiente caracter imprimible; si el motor manda un
        ; retorno antes, el salto pendiente se cancela solo.
        ld    b,a
        ld    a,(nxcol)
        ld    c,a
        ld    a,(nxwr)
        cp    c
        ld    a,b
        jr    nc,nx_pr         ; el cursor aun esta dentro
        push  af
        call  nx_cr
        call  nx_lf
        pop   af
nx_pr:  call  nxglyph          ; HL -> 8 bytes de la matriz del caracter
        call  nxplot
        ld    a,(nxcol)
        inc   a
        ld    (nxcol),a
        ret

nx_cr:  ld    a,(nxwl)
        ld    (nxcol),a
        ret

nx_lf:  ld    a,(nxpcnt)       ; cuenta TODAS las lineas, no solo las que
        inc   a                ; desplazan: si no, la primera pausa no llega
        ld    (nxpcnt),a       ; hasta haber escrito dos pantallas
        ld    a,(nxrow)
        inc   a
        ld    b,a
        ld    a,(nxwb)
        cp    b
        jr    c,nx_scr         ; se sale de la ventana: hay que desplazar
        ld    a,b
        ld    (nxrow),a
        ret
nx_scr: call  nxmas            ; antes de tirar una linea, dejar leer
        ld    a,(nxwb)
        ld    (nxrow),a
        jp    nxscroll

; ---------------------------------------------------------------------------
; nxmas: si desde la ultima pausa (o desde el ultimo borrado) se ha escrito una
; ventana entera de texto, espera una tecla antes de dejar que la primera linea
; se vaya por arriba sin leer. Es lo mismo que hacen los builds BASIC con
; pcnt/pmas, y como alli sin imprimir ningun aviso: el texto se para y ya.
; ---------------------------------------------------------------------------
nxmas:
        push  af
        push  bc
        ld    a,(nxwb)
        ld    b,a
        ld    a,(nxwt)
        neg
        add   a,b
        inc   a                ; A = alto de la ventana (nxwb - nxwt + 1)
        ld    b,a
        ld    a,(nxpcnt)
        cp    b
        jr    c,nxm_fin        ; aun no se ha escrito una pantalla entera
        call  KMW              ; pausa hasta que pulsen
        xor   a
        ld    (nxpcnt),a
nxm_fin:
        pop   bc
        pop   af
        ret

nx_bs:  ld    a,(nxcol)
        ld    b,a
        ld    a,(nxwl)
        cp    b
        ret   nc               ; ya esta en el margen izquierdo
        dec   b
        ld    a,b
        ld    (nxcol),a
        ret

; ---------------------------------------------------------------------------
; nxpreset: pone a cero la cuenta de pagina. Se llama nada mas leer una orden:
; todo lo que hay por encima del prompt ya lo ha leido el jugador, asi que las
; 16 lineas vuelven a contar desde ahi. Es lo que hace el export de 128K con
; pcnt justo despues de leeLinea$().
; ---------------------------------------------------------------------------
nxpreset:
        xor   a
        ld    (nxpcnt),a
        ret

; ---------------------------------------------------------------------------
; char_lento: imprime un caracter y marca el paso. Cada NXLENTO caracteres se
; espera un barrido, asi que el texto se dibuja a un ritmo fijo en lugar de
; aparecer entero de golpe: una descripcion de sala tarda un par de segundos y
; una respuesta corta sigue siendo instantanea. El eco de lo que teclea el
; jugador NO pasa por aqui (usa char_raw), faltaria mas.
; ---------------------------------------------------------------------------
char_lento:
        call  char_raw
        ld    a,(nxritmo)
        inc   a
        cp    NXLENTO
        jr    c,nxr_g
        ei
        halt
        xor   a
nxr_g:  ld    (nxritmo),a
        ret

; ---------------------------------------------------------------------------
; nxglyph: A = codigo -> HL = matriz de 8 bytes.
;   32..127  -> indices 0..95 de la tabla
;   224..239 -> indices 96..111 (acentos)
; ---------------------------------------------------------------------------
nxglyph:
        cp    224
        jr    nc,nxg_acc
        cp    128
        jr    nc,nxg_sp
        sub   32
        jr    nxg_tab
nxg_acc:
        cp    240
        jr    nc,nxg_sp
        sub   128              ; 224 -> 96
        jr    nxg_tab
nxg_sp: xor   a                ; desconocido -> espacio
nxg_tab:
        ld    l,a
        ld    h,0
        add   hl,hl
        add   hl,hl
        add   hl,hl
        add   hl,NXFONT        ; Z80N: ADD HL,nn
        ret

; ---------------------------------------------------------------------------
; nxplot: pinta la matriz de HL en (nxrow,nxcol) con paso de 6 pixeles.
; El glifo lleva la tinta en los bits 7..2, o sea que al desplazarlo n bits a la
; derecha ocupa 6 pixeles a partir del pixel n del byte. Como puede caer a
; caballo de dos bytes, se escriben los dos, cada uno con su mascara.
; ---------------------------------------------------------------------------
nxplot:
        ld    (nxtmp),hl       ; guarda la matriz
        ld    a,(nxcol)
        ld    b,a
        add   a,a
        add   a,b
        add   a,a              ; X = col*6   (41*6 = 246, cabe en un byte)
        ld    e,a
        and   7
        ld    (nxsh),a
        add   a,a              ; *2: la tabla lleva dos bytes por entrada
        ld    c,a
        ld    b,0
        ld    hl,NXMASK
        add   hl,bc
        ld    a,(hl)
        ld    (nxmh),a
        inc   hl
        ld    a,(hl)
        ld    (nxml),a
        ld    a,(nxrow)
        add   a,a
        add   a,a
        add   a,a              ; Y = fila*8
        ld    d,a
        pixelad                ; Z80N: HL = direccion de pantalla de (D,E)
        ld    a,8
        ld    (nxfil),a
        ld    de,(nxtmp)       ; DE = matriz
nxp_l:  ld    a,(de)
        inc   de
        ld    c,0
        ld    b,a
        ld    a,(nxinv)
        or    a
        jr    z,nxp_ni
        ld    a,b
        cpl                    ; INVERSE: tinta y papel al reves. Se complementa
        and   &FC              ; SOLO los 6 pixeles del glifo; los dos de abajo
        ld    b,a              ; son del vecino y tienen que quedarse a cero
nxp_ni: ld    a,(nxsh)
        or    a
        jr    z,nxp_ya
nxp_sh: srl   b                ; desplaza el glifo a su sitio; lo que sale
        rr    c                ; por la derecha cae en C (segundo byte)
        dec   a
        jr    nz,nxp_sh
nxp_ya: ld    a,(nxmh)
        and   (hl)
        or    b
        ld    (hl),a
        inc   l
        ld    a,(nxml)
        and   (hl)
        or    c
        ld    (hl),a
        dec   l
        pixeldn                ; Z80N: siguiente linea de pixeles
        ld    a,(nxfil)
        dec   a
        ld    (nxfil),a
        jr    nz,nxp_l
        ld    a,(nxrow)        ; atributo: &5800 + fila*32 + X/8
        ld    l,a
        ld    h,0
        add   hl,hl
        add   hl,hl
        add   hl,hl
        add   hl,hl
        add   hl,hl
        ld    a,(nxcol)
        ld    b,a
        add   a,a
        add   a,b
        add   a,a
        srl   a
        srl   a
        srl   a                ; X/8
        add   hl,a             ; Z80N
        add   hl,&5800         ; Z80N
        ld    a,(nxattr)
        ld    (hl),a
        ld    a,(nxsh)
        cp    3
        ret   c                ; el glifo cabe entero en una celda de atributo
        inc   hl
        ld    a,(nxattr)
        ld    (hl),a
        ret
nxtmp:  defw 0

; mascaras AND por desplazamiento (byte alto, byte bajo): dejan a cero los 6
; pixeles que va a ocupar el glifo y conservan los vecinos.
NXMASK: defb &03,&FF
        defb &81,&FF
        defb &C0,&FF
        defb &E0,&7F
        defb &F0,&3F
        defb &F8,&1F
        defb &FC,&0F
        defb &FE,&07

; ---------------------------------------------------------------------------
; nxcls: borra la pantalla entera con el atributo actual y sube el cursor al
; margen de la ventana.
; ---------------------------------------------------------------------------
nxcls:
        ld    hl,&4000
        ld    de,&4001
        ld    bc,6143
        ld    (hl),0
        ldir
        ld    a,(nxattr)
        ld    hl,&5800
        ld    de,&5801
        ld    bc,767
        ld    (hl),a
        ldir
        ld    a,(nxwt)
        ld    (nxrow),a
        ld    a,(nxwl)
        ld    (nxcol),a
        xor   a
        ld    (nxpcnt),a       ; pantalla limpia: la cuenta de pagina, a cero
        ret

; ---------------------------------------------------------------------------
; nxscroll: sube una linea de caracteres toda la ventana de texto y deja la
; ultima fila en blanco. Fase 1: desplaza la pantalla completa.
; ---------------------------------------------------------------------------
nxscroll:
        push  af
        push  bc
        push  de
        push  hl
        ld    a,(nxwb)         ; se desplaza SOLO la ventana de texto, no la
        ld    b,a              ; pantalla entera: por encima de nxwt esta la
        ld    a,(nxwt)         ; imagen, y meterle texto ahi (aunque Layer 2 lo
        neg                    ; tape) esta mal y ademas cuesta el doble
        add   a,b              ; A = nxwb - nxwt = filas que suben
        jr    z,nxs_fin        ; ventana de una sola fila: nada que subir
        ld    b,a
        ld    a,(nxwt)
        ld    c,a              ; C = primera fila destino
nxs_f:  push  bc
        ld    a,c
        call  nxrowadr         ; HL = inicio de la fila destino
        push  hl
        ld    a,c
        inc   a
        call  nxrowadr         ; HL = inicio de la fila origen
        pop   de
        ex    de,hl            ; HL = destino, DE = origen
        push  bc
        ld    b,8              ; 8 lineas de pixeles por fila
nxs_pl: push  bc
        push  hl
        push  de
        ld    bc,32
        ex    de,hl
        ldir                   ; copia 32 bytes de origen a destino
        pop   de
        pop   hl
        inc   h                ; siguiente linea de pixeles (destino)
        inc   d                ; siguiente linea de pixeles (origen)
        pop   bc
        djnz  nxs_pl
        pop   bc
        pop   bc
        inc   c
        djnz  nxs_f
        ; ultima fila de la ventana, en blanco
nxs_fin:
        ld    a,(nxwb)
        call  nxrowadr
        ld    b,8
nxs_bl: push  bc
        push  hl
        ld    d,h
        ld    e,l
        inc   de
        ld    bc,31
        ld    (hl),0
        ldir
        pop   hl
        inc   h
        pop   bc
        djnz  nxs_bl
        pop   hl
        pop   de
        pop   bc
        pop   af
        ret

; nxrowadr: A = fila (0..23) -> HL = direccion del primer byte de esa fila
nxrowadr:
        add   a,a
        add   a,a
        add   a,a
        ld    d,a
        ld    e,0
        pixelad                ; Z80N
        ret

; ---------------------------------------------------------------------------
; TXTWIN: H=izquierda L=arriba D=derecha E=abajo (convenio TXT WIN ENABLE).
; El motor pide ventanas de 80 columnas (CPC modo 2); aqui se recortan a 42.
; ---------------------------------------------------------------------------
TXTWIN:
        ld    a,h
        cp    42
        jr    c,nxw_l
        xor   a
nxw_l:  ld    (nxwl),a
        ld    a,l
        cp    24
        jr    c,nxw_t
        xor   a
nxw_t:  ld    (nxwt),a
        ld    a,d
        cp    42
        jr    c,nxw_r
        ld    a,41
nxw_r:  ld    (nxwr),a
        ld    a,e
        cp    24
        jr    c,nxw_b
        ld    a,23
nxw_b:  ld    (nxwb),a
        ld    a,(nxwt)
        ld    (nxrow),a
        ld    a,(nxwl)
        ld    (nxcol),a
        ret

; ---------------------------------------------------------------------------
; SCRATTR: A = 0 BRIGHT, 1 FLASH, 2 INVERSE.  C = valor (0/1).
; BRIGHT y FLASH son bits del atributo; INVERSE no lo es -- en el Spectrum
; invierte los PIXELES del caracter, no sus colores -- asi que se guarda para
; que nxplot complemente el glifo.
; ---------------------------------------------------------------------------
SCRATTR:
        push  af
        push  bc
        push  hl
        or    a
        jr    z,scra_br
        dec   a
        jr    z,scra_fl
        ld    a,c              ; INVERSE
        and   1
        ld    (nxinv),a
        jr    scra_fin
scra_br:
        ld    b,&40            ; bit 6 del atributo
        jr    scra_bit
scra_fl:
        ld    b,&80            ; bit 7
scra_bit:
        ld    a,(nxattr)
        ld    l,a
        ld    a,b
        cpl
        and   l                ; fuera el bit...
        ld    l,a
        ld    a,c
        or    a
        jr    z,scra_pon
        ld    a,l
        or    b                ; ...y dentro si el valor es 1
        ld    l,a
scra_pon:
        ld    a,l
        ld    (nxattr),a
scra_fin:
        pop   hl
        pop   bc
        pop   af
        ret

; ---------------------------------------------------------------------------
; SCRINK: A = pluma (0 = papel, 1 = tinta), C = color. Ajusta el atributo.
; ---------------------------------------------------------------------------
SCRINK:
        push  af
        ld    a,c
        call  nxcolor          ; el guion trae colores de firmware del CPC
        ld    c,a
        pop   af
        or    a
        jr    nz,nxi_ink
        ld    a,(nxattr)
        and   &C7
        ld    b,a
        ld    a,c
        and   7
        rlca
        rlca
        rlca
        or    b
        ld    (nxattr),a
        ret
nxi_ink:
        ld    a,(nxattr)
        and   &F8
        ld    b,a
        ld    a,c
        and   7
        or    b
        ld    (nxattr),a
        ret

; SCRBORDER: A = color de borde
SCRBORDER:
        call  nxcolor
        and   7
        ld    (nxbrd),a
        out   (254),a
        ret

; ---------------------------------------------------------------------------
; nxcolor: A = color de firmware del CPC (0..26) -> A = color del Spectrum (0..7)
; nativecc compila los colores del guion (0..7, estilo Spectrum) a numeros de
; firmware del CPC con la tabla _ZX2CPC, porque el motor nativo nacio para el
; CPC. Aqui hay que deshacerlo: sin esto el blanco (26) se quedaba en 26 AND 7
; = 2, que es rojo.
; ---------------------------------------------------------------------------
nxcolor:
        push  hl
        cp    27
        jr    c,nxc_ok
        ld    a,26             ; fuera de rango: blanco
nxc_ok: ld    l,a
        ld    h,0
        add   hl,NXCOLT        ; Z80N
        ld    a,(hl)
        pop   hl
        ret

; La tabla NO puede llamarse NXCOL: z80asm no distingue mayusculas y
; chocaria con nxcol (la columna del cursor).
NXCOLT: defb 0,0,1,1,1,2,2,2,3,3,3,3,3,3,4,4,4,4,4,4,5,5,5,6,6,6,7

; ---------------------------------------------------------------------------
; NXINIT: estado de pantalla al arrancar, igual que el export Next en BASIC
; (borde 7, papel 7, tinta 0), y luego Layer 2 si el juego trae imagenes.
; ---------------------------------------------------------------------------
NXINIT:
        ld    a,NXBORDE
        ld    (nxbrd),a
        out   (254),a
        ld    a,56             ; papel 7, tinta 0
        ld    (nxattr),a
        jp    NXL2INIT

; SCRMODE: en el CPC cambia de modo y borra. Aqui solo borra.
SCRMODE:
        push  af
        push  bc
        push  de
        push  hl
        call  nxcls
        pop   hl
        pop   de
        pop   bc
        pop   af
        ret

; ---------------------------------------------------------------------------
; SNDREG: A = registro del AY, C = valor.  Puertos 128K/Next.
; ---------------------------------------------------------------------------
SNDREG:
        push  bc
        push  de
        ld    e,c
        ld    bc,&FFFD
        out   (c),a
        ld    bc,&BFFD
        out   (c),e
        pop   de
        pop   bc
        ret

; ---------------------------------------------------------------------------
; KMREAD: lee el teclado SIN bloquear.  CF=1 y A=tecla si hay una nueva.
; KMW:    espera a que haya tecla (bloqueante).
; ---------------------------------------------------------------------------
KMREAD:
        push  bc
        push  de
        push  hl
        call  nxscan
        ld    hl,nxlast
        or    a
        jr    nz,nxk_hay
        ld    (hl),0           ; nada pulsado: rearma el antirrebote
        pop   hl
        pop   de
        pop   bc
        or    a                ; CF=0
        ret
nxk_hay:
        cp    (hl)
        jr    z,nxk_rep
        ld    (hl),a
        pop   hl
        pop   de
        pop   bc
        scf
        ret
nxk_rep:
        pop   hl
        pop   de
        pop   bc
        or    a
        ret

KMW:    call  KMREAD
        jr    nc,KMW
        ret

; nxscan: recorre la matriz; A = tecla pulsada o 0.
nxscan:
        ld    bc,&FEFE
        in    a,(c)
        cpl
        and   1
        ld    (nxcaps),a       ; CAPS SHIFT
        ld    bc,&7FFE
        in    a,(c)
        cpl
        and   2
        ld    (nxsym),a        ; SYMBOL SHIFT
        ld    hl,NXKTAB
        ld    de,NXKPORT
        ld    b,8
nxs_row:
        push  bc
        ld    a,(de)
        ld    b,a
        ld    c,&FE
        in    a,(c)
        cpl
        and   &1F
        jr    z,nxs_nada
        ld    c,a
        ld    b,5
nxs_bit:
        srl   c
        jr    nc,nxs_otra      ; ese bit no esta pulsado
        ld    a,(hl)
        or    a
        jr    nz,nxs_hall      ; tecla de verdad
        ; entrada 0 = tecla modificadora (CAPS o SYMBOL SHIFT). NO se devuelve,
        ; pero tampoco puede cortar el escaneo: si cortara, teniendo CAPS pulsada
        ; nunca se llegaria a la fila del 0 y CAPS+0 (borrar) no existiria.
nxs_otra:
        inc   hl
        djnz  nxs_bit
        jr    nxs_sig
nxs_hall:
        ld    c,a
        ld    a,(nxsym)
        or    a
        ld    a,c
        jr    z,nxs_cap
        ; SYMBOL SHIFT: el simbolo rojo de la tecla, solo los que sirven para
        ; escribir una orden (JUAN, COGE LA LLAVE / DI A JUAN "VETE"); con
        ; cualquier otra tecla no se escribe nada
        ld    hl,NXSYMT
nxs_sy: ld    a,(hl)
        or    a
        jr    z,nxs_ok         ; no esta: A = 0, nada
        inc   hl
        cp    c
        ld    a,(hl)
        inc   hl
        jr    nz,nxs_sy
        jr    nxs_ok
nxs_cap:
        cp    48
        jr    nz,nxs_ok
        ld    a,(nxcaps)
        or    a
        ld    a,48
        jr    z,nxs_ok
        ld    a,127            ; CAPS + 0 = borrar
nxs_ok: pop   bc
        ret
nxs_nada:
        ld    bc,5
        add   hl,bc
nxs_sig:
        pop   bc
        inc   de
        djnz  nxs_row
        xor   a
        ret

NXKPORT: defb &FE,&FD,&FB,&F7,&EF,&DF,&BF,&7F
; tecla -> su simbolo con SYMBOL SHIFT (los que se escriben en una orden)
; (en numeros: 'n' ',' 'p' '"' 'm' '.' '7' "'" 'j' '-' 'c' '?' '1' '!' 'z' ':' 'o' ';')
NXSYMT: defb 110,44,112,34,109,46,55,39,106,45,99,63,49,33,122,58,111,59,0
NXKTAB:
        defb 0,'z','x','c','v'
        defb 'a','s','d','f','g'
        defb 'q','w','e','r','t'
        defb '1','2','3','4','5'
        defb '0','9','8','7','6'
        defb 'p','o','i','u','y'
        defb 13,'l','k','j','h'
        defb ' ',0,'m','n','b'

; ---------------------------------------------------------------------------
; KCLICK: un clic corto al aceptar una tecla de la linea de ordenes. La ROM del
; Spectrum lo hace al teclear y este motor no usa la ROM: dos ciclos de unos
; 2 kHz por el altavoz (bit 4 del puerto &FE), con el borde tal como esta
; (nxbrd: en &FE el borde va en los mismos ocho bits). Conserva los registros.
; ---------------------------------------------------------------------------
KCLICK:
        push  af
        push  bc
        push  de
        ld    a,(nxbrd)
        ld    e,a              ; E = borde
        ld    d,2              ; dos ciclos
kcl_c:  ld    a,e
        or    16
        out   (254),a          ; altavoz puesto
        ld    b,60
kcl_a:  djnz  kcl_a
        ld    a,e
        out   (254),a          ; y quitado: el borde, como estaba
        ld    b,60
kcl_b:  djnz  kcl_b
        dec   d
        jr    nz,kcl_c
        pop   de
        pop   bc
        pop   af
        ret

; ---------------------------------------------------------------------------
; Sin equivalente util en fase 1.
;   CASOPEN/CASDIR/CASCLOSE devuelven CF=0 (no hay fichero) sin tocar A.
;   Los acentos no pasan por TXTMATRIX: NXGLYPH los lee de (faccp).
; ---------------------------------------------------------------------------
CASOPEN:
CASDIR:
CASCLOSE:
        scf
        ccf                    ; CF=0, A intacto
        ret

; ---------------------------------------------------------------------------
; MCWAIT: espera un barrido de pantalla (~1/50 s). En el CPC es MC WAIT FLYBACK
; del firmware (&BD19); aqui es un HALT, que con IM1 da exactamente eso.
;
; NO es decorativo, y estuvo en el grupo de stubs de abajo hasta la v2.53. El
; motor lo llama en dos sitios: c_pause, entre frame y frame de PAUSE, y c_play,
; entre frame y frame de un efecto de sonido. Con un RET, PAUSE no esperaba nada
; y los FX se reproducian enteros en microsegundos, o sea mudos. En el CPC
; siempre funcionaron, porque alli MCWAIT es la rutina de verdad; en Spectrum,
; 128K y Next no ha sonado un FX nunca.
; ---------------------------------------------------------------------------
MCWAIT: ei
        halt
        ret

; TXTPAGE: A = banco donde vive el texto (o los FX, o la musica) que se va a
; leer; lo trae a la ventana de &C000 conservando HL, DE y BC. En el 48K no hay
; bancos y todo es plano: no hace nada. El 128K (puerto &7FFD) y el Next (MMU
; $56/$57) sustituyen esta rutina por la suya con `con_txtpage`.
TXTPAGE:
        ret

; SHOWSCR / SCRREST: las pantallas sueltas del condact SCR (ver c_scr en el
; motor). Por defecto no hay ninguna: SHOWSCR dice 255 y SCRREST no hace nada.
; Cada maquina pone las suyas con `con_showscr`.
SHOWSCR:
        ld    a,255
        ret
SCRREST:
        ret

TXTMATRIX:
TXTMTABLE:
KLINIT:
KLADDF:
KLDELF:
MUSINIT:
MUSPLAY:
MUSSTOP:
        ret
'''


def _engine_next(con_imagenes, con_titulo=False):
    """ENGINE_ASM con las rutinas irreproducibles del CPC sustituidas.

    detect128       sondea los bancos del CPC escribiendo en &4000 (que en el
                    Spectrum es la pantalla) por el puerto &7Fxx. Aqui solo
                    apaga la cache de imagenes en banco -- el Next no la
                    necesita, porque no copia imagenes -- y arranca Layer 2.

    show_loc_image  en el CPC carga la imagen de disco, la cachea en un banco y
                    la desempaqueta a la pantalla. En el Next la imagen ya esta
                    en su banco desde que arranca el .nex, asi que basta con
                    apuntar Layer 2 ahi.

    show_title      en el CPC cambia a Modo 0, engancha el reproductor de musica
                    a la interrupcion del firmware y restaura el Modo 2. Aqui la
                    portada es Layer 2 a pantalla completa y la musica se mueve
                    en el propio bucle de espera.
    """
    src = ge.ENGINE_ASM

    i = src.index(chr(10) + 'detect128:') + 1      # la etiqueta, no el comentario
    j = src.index('ret', src.index('ld    (has128),a', i)) + 3
    src = src[:i] + ('detect128:\n'
                     '        xor   a\n'
                     '        ld    (has128),a      ; sin cache de imagenes en banco\n'
                     '        jp    NXINIT') + src[j:]

    # La cuenta de pagina se reinicia al leer cada orden.
    k = src.index('call  read_line')
    k = src.index(chr(10), k) + 1
    src = (src[:k] +
           '        call  nxpreset        ; lo de arriba del prompt ya esta leido\n' +
           src[k:])

    # Solo wrap_print pasa a char_lento: es el camino por el que salen los
    # mensajes. char_raw lo siguen usando el eco del teclado y print_dec.
    a = src.index(chr(10) + 'wrap_print:')
    b = src.index(chr(10) + 'char_raw:', a)
    src = (src[:a] + src[a:b].replace('call  char_raw', 'call  char_lento') +
           src[b:])

    i = src.index(chr(10) + 'show_title:') + 1
    j = src.index(chr(10) + 'set_title_pal:', i) + 1
    src = src[:i] + ('show_title:\n        jp    NXTIT\n\n' if con_titulo
                     else 'show_title:\n        ret\n\n') + src[j:]

    i = src.index(chr(10) + 'show_loc_image:') + 1
    j = src.index(chr(10) + '; sli_loadfile:', i) + 1
    if con_imagenes:
        nuevo = '''show_loc_image:
        ld    hl,(locslotp)
        ld    a,h
        or    l
        jr    z,sli_noimg      ; el juego no trae tabla de imagenes
        ld    a,(curloc)
        ld    e,a
        ld    d,0
        add   hl,de
        ld    a,(hl)           ; slot de imagen de esta sala
        cp    255
        jr    z,sli_noimg      ; esta sala no tiene
        ld    (curslot),a
        push  af
        call  is_dark
        or    a
        pop   bc               ; B = slot (is_dark se lleva A)
        jr    nz,sli_noimg     ; a oscuras no se ve nada
        ld    a,b
        call  NXPIC            ; Layer 2 -> banco del slot, y su paleta
        ld    h,0
        ld    l,8              ; la imagen ocupa las filas 0..7
        ld    d,41
        ld    e,23
        call  TXTWIN
        jr    sli_cls
sli_noimg:
        call  NXNOPIC
        ld    h,0
        ld    l,0
        ld    d,41
        ld    e,23
        call  TXTWIN
sli_cls:
        ld    a,12
        call  TXTO
        xor   a
        ld    (col),a
        ret

'''
    else:
        nuevo = '''show_loc_image:
        ld    h,0
        ld    l,0
        ld    d,41
        ld    e,23
        call  TXTWIN
        ld    a,12
        call  TXTO
        xor   a
        ld    (col),a
        ret

'''
    return src[:i] + nuevo + src[j:]


# ---------------------------------------------------------------------------
#  Modo prueba: el .nex se juega solo y cuenta lo que hace
# ---------------------------------------------------------------------------
#  Un .nex compilado en modo prueba lleva dentro el guion de la partida y se
#  teclea solo, y copia cada caracter que imprime a un puerto de E/S que el
#  emulador (jnext --magic-port) vuelca a su salida de error. Asi una partida
#  entera sale como texto plano, sin leer la pantalla pixel a pixel y sin
#  depender de cuantos barridos tarde cada cosa.
#
#  El .nex que se distribuye NO lleva nada de esto: son parches que solo se
#  aplican cuando compila() recibe un guion.
# ---------------------------------------------------------------------------
PUERTO_TRAZA = 0xCAFE      # el mismo que usa el demo del propio jnext

PRUEBA_ASM = r"""
; --- modo prueba: teclado de guion y traza por puerto ----------------------
nxgp:    defw NXGUION          ; siguiente tecla del guion
nxgpg:   defb NXGUIONPG        ; pagina de 8K del guion que hay puesta

; nxgpag: trae la siguiente pagina de 8K del guion a &2000. Una bateria larga
; no cabe en una sola pagina -- tifon.pru pasa de 8 KB -- y partirla en el .pru
; seria trasladar al autor de las pruebas un problema del arnes.
nxgpag:
        push  af
        push  bc
        push  de
        ld    a,(nxgpg)
        inc   a
        ld    (nxgpg),a
        ld    e,a
        ld    bc,&243B
        ld    a,&51
        out   (c),a
        ld    b,&25
        ld    a,e
        out   (c),a
        ld    hl,NXGUION
        ld    (nxgp),hl
        pop   de
        pop   bc
        pop   af
        ret

; nxtrc: manda el caracter de A al puerto de traza.
nxtrc:
        push  bc
        ld    bc,NXTRAZA
        out   (c),a
        pop   bc
        ret

; nxtrs: manda al puerto la cadena de HL, terminada en 0.
nxtrs:
        ld    a,(hl)
        or    a
        ret   z
        call  nxtrc
        inc   hl
        jr    nxtrs

; nxtrhex: manda al puerto B bytes desde HL, en hexadecimal y separados por
; espacios. Asi el guion puede comprobar variables y posiciones de objeto sin
; tener que deducirlas de lo que se ve en pantalla.
nxtrhex:
        ld    a,(hl)
        push  hl
        push  bc
        rrca
        rrca
        rrca
        rrca
        call  nxtrnib
        pop   bc
        pop   hl
        ld    a,(hl)
        push  hl
        push  bc
        call  nxtrnib
        ld    a,32
        call  nxtrc
        pop   bc
        pop   hl
        inc   hl
        djnz  nxtrhex
        ld    a,10
        jp    nxtrc
nxtrnib:
        and   15
        cp    10
        jr    c,nxtrn_d
        add   a,55
        jp    nxtrc
nxtrn_d:
        add   a,48
        jp    nxtrc

; NXDUMP: vuelca el estado del motor por el puerto de traza. Lo dispara el
; byte 1 del guion, asi que el que escribe la bateria pide una foto justo
; donde la quiere comprobar y luego la lee del texto.
NXDUMP:
        push  af
        push  bc
        push  de
        push  hl
        ld    hl,NXT_VAR
        call  nxtrs
        ld    hl,FLAGS
        ld    b,NVARB
        call  nxtrhex
        ld    hl,NXT_OBJ
        call  nxtrs
        ld    hl,OBJLOC
        ld    b,NOBJB
        call  nxtrhex
        ld    hl,NXT_IN
        call  nxtrs
        ld    hl,OBJIN
        ld    b,NOBJB
        call  nxtrhex
        ld    hl,NXT_LOC
        call  nxtrs
        ld    a,(curloc)
        ld    (nxtmp1),a
        ld    hl,nxtmp1
        ld    b,1
        call  nxtrhex
        pop   hl
        pop   de
        pop   bc
        pop   af
        ret

; NXFIN: se acabo el guion. Ultimo volcado y se para la CPU; el emulador sale
; solo al llegar a su tope de barridos.
NXFIN:
        di
        ld    hl,NXT_FIN
        call  nxtrs
        call  NXDUMP
nxfin_p:
        halt
        jr    nxfin_p
nxtmp1:  defb 0
NXT_FIN: defb 10,"#FIN",10,0
NXT_RES: defb 10,"#RESET",10,0
NXT_VAR: defb 10,"#VARS ",0
NXT_OBJ: defb "#OBJLOC ",0
NXT_IN:  defb "#OBJIN ",0
NXT_LOC: defb "#LOC ",0
"""


def _modo_prueba(src, guion, maquina='next', sp=None):
    """Devuelve el fuente con los parches del modo prueba aplicados.

    KMREAD  pasa a sacar las teclas del guion embebido en vez de la matriz.
            Es el unico sitio por donde el motor lee teclas de verdad
            (read_line), asi que con cambiarlo la partida se teclea sola. El
            byte 1 no es una tecla: pide un volcado del estado y sigue.

    KMW     (espera bloqueante) devuelve al instante SIN gastar guion. Lo usan
            la pausa de pagina y PAUSE 0, que no son ordenes del jugador: si
            gastaran guion, cada pausa se comeria una letra de la orden
            siguiente y todo lo de detras iria descolocado.

    TXTO    copia al puerto de traza cada caracter que imprime, antes de
            pintarlo. Es el unico punto de salida de texto del motor.

    Ademas se pone la CPU a 28 MHz y se quitan las esperas de barrido que solo
    estan por estetica (el ritmo de escritura, el revelado de la imagen y la
    espera de la portada): no cambian nada de la partida, y entre unas cosas y
    otras la bateria tarda cerca de dos ordenes de magnitud menos.
    """
    faltan = []

    def cambia(viejo, nuevo, obligatorio=True):
        n = src.count(viejo)
        if n == 0:
            if obligatorio:
                faltan.append(viejo[:40])
            return src
        if n != 1:
            raise ValueError('modo prueba: %r aparece %d veces' % (viejo[:40], n))
        return src.replace(viejo, nuevo, 1)

    # 1. traza de cada caracter impreso
    src = cambia('TXTO:\n        push  af\n',
                 'TXTO:\n'
                 '        push  bc\n'
                 '        ld    bc,NXTRAZA\n'
                 '        out   (c),a         ; modo prueba: copia al puerto\n'
                 '        pop   bc\n'
                 '        push  af\n')

    # 2. el teclado sale del guion
    i = src.index('\nKMREAD:\n')
    j = src.index('\nKMW:', i)
    src = src[:i + 1] + ('KMREAD:\n'
                         '        push  hl\n'
                         'nxg_l:  ld    hl,(nxgp)\n'
                         '        ld    a,h\n'
                         '        cp    &40          ; fin de la ventana: pagina siguiente\n'
                         '        call  z,nxgpag\n'
                         '        ld    hl,(nxgp)\n'
                         '        ld    a,(hl)\n'
                         '        or    a\n'
                         '        jr    z,nxg_fin\n'
                         '        inc   hl\n'
                         '        ld    (nxgp),hl\n'
                         '        cp    1\n'
                         '        jr    z,nxg_vol    ; 1 = foto del estado, no es tecla\n'
                         '        cp    2\n'
                         '        jr    z,nxg_res    ; 2 = volver a empezar la partida\n'
                         '        pop   hl\n'
                         '        scf\n'
                         '        ret\n'
                         'nxg_vol:\n'
                         '        call  NXDUMP\n'
                         '        jr    nxg_l\n'
                         'nxg_res:\n'
                         '        ld    hl,NXT_RES\n'
                         '        call  nxtrs\n'
                         '        ld    sp,NXSP      ; la pila de la partida anterior se tira\n'
                         '        jp    start\n'
                         'nxg_fin:\n'
                         '        pop   hl\n'
                         '        jp    NXFIN\n') + src[j + 1:]

    # 3. la espera bloqueante no gasta guion
    src = cambia('KMW:    call  KMREAD\n        jr    nc,KMW\n        ret\n',
                 'KMW:    ld    a,32          ; modo prueba: ni espera ni gasta\n'
                 '        ret\n')

    # 4. la CPU, a 28 MHz (NextREG 7 = 3): ocho veces mas partida por barrido
    #    En 48K/128K no hay detect128 que parchear -- la capa de esas maquinas
    #    ya lo sustituye -- asi que el mismo arranque lo pone ZXPRINI.
    if maquina != 'next':
        # se engancha en 'call init', que no depende del comentario que
        # lleve la linea de la pila en cada capa
        src = cambia('\n        call  init\n',
                     '\n        call  ZXPRINI       ; modo prueba: guion y turbo\n'
                     '        call  init\n')
        if maquina == '128':
            # la espera de portada (con su musica) no pinta nada en una bateria
            i = src.index(chr(10) + 'S128ESP:')
            j = src.index('        jp    psgoff', i) + len('        jp    psgoff\n')
            src = src[:i + 1] + 'S128ESP:\n        ret\n' + src[j:]
    else:
        src = cambia('detect128:\n        xor   a\n',
                 'detect128:\n'
                 '        ld    bc,&243B      ; modo prueba: el guion, sobre la ROM\n'
                 '        ld    a,&51\n'
                 '        out   (c),a\n'
                 '        ld    b,&25\n'
                 '        ld    a,NXGUIONPG\n'
                 '        out   (c),a\n'
                 '        ld    bc,&243B      ; y la CPU a 28 MHz\n'
                 '        ld    a,7\n'
                 '        out   (c),a\n'
                 '        ld    b,&25\n'
                 '        ld    a,3\n'
                 '        out   (c),a\n'
                 '        xor   a\n')

    # 5. fuera las esperas de barrido decorativas
    src = cambia('        ei\n        halt\n        xor   a\nnxr_g:',
                 '        xor   a\nnxr_g:')
    src = cambia('nxrframe:\n        ei\n        halt\n        ret\n',
                 'nxrframe:\n        ret\n', obligatorio=False)
    if '\nnxespera:\n' in src:
        i = src.index('\nnxespera:\n')
        j = src.index('        jp    psgoff\n', i) + len('        jp    psgoff\n')
        src = src[:i + 1] + 'nxespera:\n        ret\n' + src[j:]

    if faltan:
        raise ValueError('modo prueba: no encuentro ' + '; '.join(faltan))
    # El guion NO va en el mapa plano: una bateria larga son varios KB y ahi no
    # sobran. Va en su propio banco, paginado sobre la ROM en &2000, que en modo
    # prueba no hace falta para nada.
    cola = PRUEBA_ASM + ('\n' if maquina == 'next' else chr(10) + ZXPRUEBA_ASM)
    return (('NXTRAZA equ &%04X\nNXSP equ &%04X\nNXGUION equ &2000\n'
             % (PUERTO_TRAZA, sp or SP_NEX)) + src + cola + '\n')


ZXPRUEBA_ASM = r'''
; ---------------------------------------------------------------------------
; ZXPRINI: arranque del modo prueba en Spectrum 48K y 128K.
;
; El guion de la bateria no cabe en el mapa plano de estas maquinas (el de
; tifon.pru son casi 9 KB y en 48K sobran 7), asi que se pagina por la misma
; ventana que usa el Next: RAM sobre la ROM en &2000-&3FFF, con el MMU del
; Next. Es andamiaje del emulador, no del juego: el binario que se distribuye
; -- el .tap -- no lleva ni una de estas instrucciones, y el motor y la base de
; datos son byte a byte los mismos.
;
; Se pagina SOLO el slot 1 (&2000-&3FFF). El slot 0 se deja con la ROM porque
; ahi esta el gestor de interrupcion de &0038, y MCWAIT lo necesita: sin el,
; el HALT de PAUSE y el de los efectos no volverian nunca.
; ---------------------------------------------------------------------------
ZXPRINI:
        ld    bc,&243B
        ld    a,&51
        out   (c),a
        ld    b,&25
        ld    a,NXGUIONPG
        out   (c),a
        ld    bc,&243B      ; y la CPU a 28 MHz, que la bateria no tiene prisa
        ld    a,7           ; por ser fiel al reloj: lo que mide es el texto
        out   (c),a
        ld    b,&25
        ld    a,3
        out   (c),a
        ret
'''


def banco_texto(nimg, titulo):
    """Primer banco de 16K del texto del juego (mensajes, FX y musica del
    titulo): el siguiente al de las paletas. Se leen por la ventana de &C000
    con TXTPAGE, que es para lo unico que se usa esa ventana: la parte fija del
    juego -motor, tablas, pila- vive entera por debajo."""
    return BANK_IMG + nimg + (3 if titulo else 0) + 1


def banco_muestras(nimg, titulo, ntxt=0):
    """Primer banco de 16K de las muestras digitalizadas: detras del texto."""
    return banco_texto(nimg, titulo) + ntxt


def banco_guion(nimg, titulo, nsmp=0, ntxt=0):
    """Banco de 16K donde viaja el guion del modo prueba: detras de las
    muestras. Su primera mitad se pagina sobre la ROM en &2000-&3FFF, que es
    sitio que el motor no usa para nada -- la ranura de abajo, &0000-&1FFF, si
    la usa un instante nxsubepal para leer las paletas."""
    return banco_muestras(nimg, titulo, ntxt) + nsmp


def prefijo(org, db_base, nimg=0, titulo=False, borde=7, nsmp=0, ntxt=0,
            nloc=256, nobj=ge.NRAM, nvar=ge.NRAM):
    """Constantes que el motor espera resueltas. A diferencia del CPC, aqui NO
    se declaran TXTO/KMW/... como equ: son etiquetas de PLAT_ASM."""
    L = ['ORIGIN equ &%04X' % org,          # el motor lleva dentro 'org ORIGIN'
         'DBB equ &%04X' % db_base,
         'LOCSCRN equ %d' % max(1, nloc),   # tamano de LOCSCR (una entrada por sala)
         'MTABLE equ &%04X' % MTABLE,
         'NXIMG equ %d' % BANK_IMG,         # primer banco de imagen
         'NXTITLE equ %d' % (BANK_IMG + nimg),   # portada: 3 bancos seguidos
         'NXPALPG equ %d' % (2 * (BANK_IMG + nimg + (3 if titulo else 0))),
         'NXGUIONPG equ %d' % (2 * banco_guion(nimg, titulo, nsmp, ntxt)),
         'NXSMPPG equ %d' % (2 * banco_muestras(nimg, titulo, ntxt)),
         'NXPALTIT equ %d' % nimg,              # slot de la paleta de la portada
         'NXREVPASO equ %d' % REVELADO_PASO,    # lineas por barrido al revelar
         'NXLENTO equ %d' % TEXTO_RITMO,        # caracteres por barrido al escribir
         'NXBORDE equ %d' % borde]              # color de borde al arrancar
    L += ge.tamanos_equ(nobj, nvar)            # FLAGS y las de objetos, al tamano del juego
    for n in ('SCANTGO', 'SEXITS', 'SNOUND', 'SSEE', 'STAKE', 'SDROP',
              'SNOTHERE', 'SNOTCARR', 'SINVEN', 'SEMPTY', 'SNOTAKE', 'SDARK',
              'SSCORE', 'SHEAVY', 'SSCOREP', 'SSCORES', 'SFIN', 'SOTRA',
              'SNADAC', 'SNADAD', 'SOSCHAY', 'SVACIO', 'SNOEXIT',
              'CARRIED', 'NOWHERE', 'WORN', 'CONTAINED'):
        L.append('%s equ %d' % (n, getattr(ge, n)))
    return chr(10).join(L) + chr(10)


def assemble_engine_next(org=ORG, db_base=None, idioma='es', paletas=b'',
                         titulo_pal=b'', psg=b'', borde=7, guion=None,
                         smptab=None, nsmp=0, smphz=11025, nsmpbanco=0,
                         ntxt=0, psg_pos=None, nloc=256, pantallas=None,
                         nobj=ge.NRAM, nvar=ge.NRAM):
    """Ensambla motor + plataforma Next. Devuelve (bytes, tabla_de_simbolos).
    paletas:    256 bytes por imagen (un byte por color), en orden de slot
    titulo_pal: 256 bytes de la paleta de la portada (b'' = sin portada)
    psg:        stream PSG de la musica del titulo (b'' = sin musica)
    psg_pos:    (direccion en la ventana, banco) donde esta la musica
    ntxt:       cuantos bancos de 16K ocupa el texto (mensajes, FX, musica)"""
    if db_base is None:
        db_base = org
    nimg = len(paletas) // 256
    titulo = bool(titulo_pal)
    partes = []
    if nimg or titulo or pantallas:
        partes.append(IMG_ASM)             # nxreg, paletas, clip, Layer 2
    else:
        partes.append(IMG_ASM_VACIO)
    if pantallas:
        partes.append(tabla_scr_next_asm(pantallas))
    if titulo:
        partes.append(TITULO_ASM)
        partes.append(PSG_ASM + chr(10) + _psg_pos_asm(psg_pos)
                      if psg else PSG_ASM_VACIO)
    if smptab:
        import sample_ay
        if not (nimg or titulo):
            partes.append(IMG_ASM)        # las muestras usan nxreg
        partes.append(SMP_NEXT_ASM)
        partes.append('SMPT:' + chr(10) + chr(10).join(
            '        defw %d,%d' % (smptab[i][0] // 2, smptab[i][1])
            if i in smptab else '        defw &FFFF,0'
            for i in range(1, nsmp + 1)))
        partes.append(sample_ay.asm(smphz, con_di=False))
    else:
        partes.append(SMP_ASM_VACIO)
    plat = con_txtpage(PLAT_ASM, TXTPAGE_NEXT)
    if pantallas:
        plat = con_showscr(plat, SCR_NEXT_ASM)
    fuente = (prefijo(org, db_base, nimg, titulo, borde, nsmpbanco, ntxt,
                      nloc=nloc, nobj=nobj, nvar=nvar) +'NSCR equ %d\n' % len(pantallas or ()) +
              _engine_next(nimg > 0, titulo) +
              plat + chr(10) +
              chr(10).join(partes) + chr(10) +
              _font_asm(idioma) + chr(10))
    if guion is not None:
        fuente = _modo_prueba(fuente, guion)
    return z80asm.assemble(fuente, org=org)


TXTPAGE_STUB = 'TXTPAGE:\n        ret\n'


SHOWSCR_STUB = 'SHOWSCR:\n        ld    a,255\n        ret\nSCRREST:\n        ret\n'


def con_showscr(src, cuerpo):
    """Sustituye los SHOWSCR/SCRREST vacios de PLAT_ASM por los de una maquina.
    `cuerpo` trae las dos rutinas enteras, con sus etiquetas."""
    if src.count(SHOWSCR_STUB) != 1:
        raise RuntimeError('no encuentro el SHOWSCR de PLAT_ASM')
    return src.replace(SHOWSCR_STUB, cuerpo.rstrip('\n') + '\n')


def con_txtpage(src, cuerpo):
    """Sustituye el TXTPAGE vacio de PLAT_ASM por el de una maquina con bancos.
    `cuerpo` son las lineas de la rutina, sin la etiqueta."""
    if src.count(TXTPAGE_STUB) != 1:
        raise RuntimeError('no encuentro el TXTPAGE de PLAT_ASM')
    return src.replace(TXTPAGE_STUB, 'TXTPAGE:\n' + cuerpo.rstrip('\n') + '\n')


# El TXTPAGE del Next: banco de 16K -> sus dos paginas de 8K en las ranuras 6 y
# 7 del MMU (&C000-&DFFF y &E000-&FFFF). Sin pasar por nxreg, que solo existe
# cuando hay imagenes; esto tiene que existir siempre.
# Las pantallas sueltas (SCR) en el Next: cada una es Layer 2, como las de sala,
# en su banco (uno para 8 filas, tres seguidos para las 24) con su paleta en el
# banco de paletas. SCRT: 3 bytes por pantalla: banco (0 = no esta), ranura de
# paleta y filas. Entra con A = indice, C = 1 si hay que borrar el texto antes.
SCR_NEXT_ASM = '''
SHOWSCR:
        cp    NSCR
        jr    nc,ss_no
        ld    b,c
        ld    e,a
        ld    d,0
        ld    l,a
        ld    h,0
        add   hl,hl
        add   hl,de            ; 3 bytes por entrada
        ld    de,SCRT
        add   hl,de
        ld    a,(hl)
        or    a
        jr    z,ss_no          ; esta pantalla no esta en esta maquina
        ld    (ss_bank),a
        inc   hl
        ld    a,(hl)
        ld    (ss_pal),a
        inc   hl
        ld    a,(hl)
        ld    (ss_filas),a
        ld    a,b
        or    a
        jr    z,ss_pinta
        ld    h,0
        ld    l,0
        ld    d,41
        ld    e,23
        call  TXTWIN
        ld    a,12
        call  TXTO             ; como al describir una sala: el texto, fuera
ss_pinta:
        ld    a,255
        ld    (nxultimo),a     ; la imagen de la sala tendra que volver a salir
        ld    d,&12
        ld    a,(ss_bank)
        ld    e,a
        call  nxreg            ; Layer 2 -> el banco de la pantalla
        ld    a,(ss_pal)
        call  nxsubepal
        ld    a,(ss_filas)
        cp    24
        jr    z,ss_ent
        call  nxclip63
        call  nxl2on
        ; la ventana de texto empieza debajo de la tira, sin mover el cursor si
        ; ya cae dentro (al cambiar la imagen de la sala en mitad de una
        ; respuesta, el texto sigue donde iba)
        ld    a,8
        ld    (nxwt),a
        ld    a,(nxrow)
        cp    8
        jr    nc,ss_8
        ld    a,8
        ld    (nxrow),a
        xor   a
        ld    (nxcol),a
        ld    (col),a
ss_8:   xor   a
        ret                    ; A = 0: 8 filas
ss_ent: call  nxclip191
        call  nxl2on
        xor   a
        ld    (nxwt),a         ; ventana entera; el texto ira detras de Layer 2
        inc   a
        ret                    ; A = 1: 24 filas; se queda hasta CLS o DESC
ss_no:  ld    a,255
        ret
; SCRREST: fuera la pantalla entera: Layer 2 apagada y el clip de vuelta al
; tercio superior, que es como lo espera la imagen de sala.
SCRREST:
        ld    a,255
        ld    (nxultimo),a
        call  nxl2off
        jp    nxclip63
ss_bank: defb 0
ss_pal:  defb 0
ss_filas: defb 0
'''


def tabla_scr_next_asm(entradas):
    """SCRT del Next a partir de [(banco, ranura de paleta, filas)]."""
    L = ['SCRT:']
    for b, pal, filas in entradas:
        L.append('        defb %d,%d,%d' % (b, pal, filas))
    return chr(10).join(L)


TXTPAGE_NEXT = '''        push  bc
        push  de
        add   a,a              ; pagina de 8K = 2 * banco
        ld    e,a
        ld    bc,&243B
        ld    a,&56
        out   (c),a
        ld    bc,&253B
        out   (c),e            ; MMU 6 <- mitad baja
        inc   e
        ld    bc,&243B
        ld    a,&57
        out   (c),a
        ld    bc,&253B
        out   (c),e            ; MMU 7 <- mitad alta
        pop   de
        pop   bc
        ret
'''


def _psg_pos_asm(psg_pos):
    """psgini/psgbnk: donde esta la musica del titulo (ver PSG_ASM)."""
    addr, banco = psg_pos
    return 'psgini: defw &%04X\npsgbnk: defb %d\n' % (addr, banco)


def _datos_asm(etiqueta, datos):
    L = [etiqueta + ':']
    for i in range(0, len(datos), 16):
        L.append('        defb ' + ','.join(str(b) for b in datos[i:i + 16]))
    return chr(10).join(L)


def borde_metadata(game):
    """El color de borde (0-7) que el autor elige en el editor (metadata
    'border'), o None si el juego no lo trae."""
    b = (game.get('metadata') or {}).get('border')
    try:
        return None if b is None or b == '' else int(b) & 7
    except (TypeError, ValueError):
        return None


def borde_inicial(game, por_defecto=7):
    """Color de borde con el que arrancar: el de la metadata (el combo Borde del
    editor) y, si no lo hay, el del BORDER que el on_start del autor pone (si lo
    pone). Se usa para el cargador, la cabecera del .nex y el arranque del
    motor, de modo que la portada salga ya con SU borde: si no, se ve blanco
    durante el titulo y cambia de golpe en cuanto corre on_start. Un BORDER en
    el on_start sigue mandando despues: es codigo del autor y se ejecuta."""
    b = borde_metadata(game)
    if b is not None:
        return b
    guion = str(((game.get('condacts') or {}).get('on_start') or ''))
    m = re.search(r'(?mi)^\s*BORDER\s+(\d+)', guion)
    return (int(m.group(1)) & 7) if m else por_defecto


def _titulo(datadir):
    """Portada de 256x192 (49152 bytes = 3 bancos) y su paleta, o (None, None)."""
    if not datadir:
        return None, None
    nxi = os.path.join(datadir, 'screen.nxi')
    nxp = os.path.join(datadir, 'screen.nxp')
    if not (os.path.isfile(nxi) and os.path.getsize(nxi) == 49152
            and os.path.isfile(nxp)):
        return None, None
    return open(nxi, 'rb').read(), _paleta256(nxp)


def _trunca_psg(stream, tope):
    """Recorta el stream en un limite de frame (&FF) y lo cierra con &FD para que
    haga bucle. Asi una cancion larga que no cabe suena igual, solo que su primer
    tramo y repitiendose."""
    if len(stream) <= tope:
        return stream            # cabe entera: ni se toca ni se cierra en bucle
    corte = tope
    while corte > 0 and stream[corte] != 0xFF:
        corte -= 1
    if corte <= 0:
        return stream
    return stream[:corte] + b'\xfd'


def _musica(musicdir):
    """Stream PSG entero de <juego>/music/ (un .psg a mano, o un .mid convertido),
    o b''. Del recorte se encarga compila(), que es quien sabe cuanto sitio queda."""
    try:
        import spectrum_export as sx
        stream, nombre = sx._leer_psg(musicdir)
    except Exception:
        return b'', None
    if not stream:
        return b'', None
    return bytes(stream), nombre


# ===========================================================================
#  Exportacion a .nex
# ===========================================================================
#
# Mapa de memoria (plano, sin paginar):
#
#   &0000-&3FFF   ROM de NextZXOS  (no la usamos, pero la dejamos puesta: asi
#                 la interrupcion IM1 sigue teniendo su gestor en &0038)
#   &4000-&5AFF   pantalla ULA + atributos
#   &5B00-&5FFF   libre
#   &6000-...     motor + capa de plataforma  (ORG)
#   ...           base de datos del juego, a continuacion
#   ...-&FFEF     libre
#   &FFF0         pila
#
# En bancos de 16K del .nex: &4000-&7FFF = banco 5, &8000-&BFFF = banco 2,
# &C000-&FFFF = banco 0. De repartirlo se encarga empaqueta_nex.bin_a_bancos.
#
# No mapeamos RAM sobre la ROM todavia. Se puede (la capa de plataforma no toca
# la ROM para nada), pero implica quedarse sin el gestor de interrupcion de
# &0038, o sea hacerse cargo del modo de interrupcion. Mientras quepa asi, no
# compensa. Cuando haga falta: nextreg &50 y &51 con dos paginas de 8K libres.

SP_NEX = 0xBFF0     # bajo la ventana de &C000: paginar no la toca nunca
# Margen reservado bajo la pila. Medido en el simulador sobre un arranque
# completo (portada + musica + presentacion) mas media docena de ordenes, el
# motor no baja de 50 bytes de pila; 128 es 2,5 veces eso.
PILA_MIN = 128


def datadir_por_defecto(yaml_path):
    """Donde deja el editor los .nxi/.nxp de cada localizacion."""
    return os.path.join(os.path.dirname(os.path.abspath(yaml_path)),
                        'temp', 'Next', 'data')


def musicdir_por_defecto(yaml_path):
    """Los assets de musica viven en la raiz del juego, no en temp/."""
    return os.path.join(os.path.dirname(os.path.abspath(yaml_path)), 'music')


def nombre_imagen(datadir, lid):
    """Nombre base del .nxi/.nxp de una localizacion, o None si no esta listo.

    Se prueban las dos grafias del id, con y sin la arroba, porque las hay de
    las dos epocas: el editor las escribe con ella desde que existe la
    convencion de prefijos, y antes no. Cuando estan las dos manda la de la
    arroba, que es la que el editor mantiene al dia; la otra es un resto de
    antes y dejarla ganar es como acabo la version portuguesa de Tifon Negro
    sacando las imagenes de junio, con su borde blanco.
    """
    pelado = lid.lstrip('@')
    for nombre in ('@' + pelado, pelado):
        nxi = os.path.join(datadir, nombre + '.nxi')
        nxp = os.path.join(datadir, nombre + '.nxp')
        if (os.path.isfile(nxi) and os.path.getsize(nxi) == 16384
                and os.path.isfile(nxp)):
            return nombre
    return None


def _pantalla_next(datadir, nombre):
    """Una pantalla suelta (SCR) ya convertida: <nombre>.nxi de 16K (8 filas) o
    de 48K (las 24) y su .nxp, en temp/Next/data. (bytes, paleta, filas), o
    (b'', b'', 0) si no esta: el condact existe igual y no pinta."""
    if not datadir or not nombre:
        return b'', b'', 0
    for base in (nombre, '@' + nombre.lstrip('@'), nombre.lstrip('@')):
        nxi = os.path.join(datadir, base + '.nxi')
        nxp = os.path.join(datadir, base + '.nxp')
        if os.path.isfile(nxi) and os.path.isfile(nxp):
            tam = os.path.getsize(nxi)
            if tam in (16384, 49152):
                return (open(nxi, 'rb').read(), _paleta256(nxp),
                        8 if tam == 16384 else 24)
    return b'', b'', 0


def _imagenes(c, datadir):
    """Localizaciones con imagen lista: <id>.nxi de 16K (un banco exacto) y su
    paleta <id>.nxp. Mismo criterio que el export Next en BASIC."""
    if not datadir or not os.path.isdir(datadir):
        return []
    return [lid for lid in c.locids if nombre_imagen(datadir, lid)]


def _paleta256(path):
    """El .nxp trae 256 colores de 2 bytes; Layer 2 usa el primero de cada par."""
    d = open(path, 'rb').read()
    return bytes(d[0::2][:256]).ljust(256, b'\x00')


def compila(game, ancho=COLS, org=ORG, datadir=None, musicdir=None,
            guion=None):
    """Ensambla motor+plataforma y construye la base de datos del juego.
    Devuelve (codigo, base_de_datos, simbolos, spec, dir_db, extras)."""
    import cpc_nativo
    import nativecc as nc
    import spectrum_export as sx

    c = sx.recolecta(game)
    sysm, _sal = cpc_nativo._sys_msgs_y_salidas(game.get('metadata') or {})
    while len(sysm) < ge.NSYS:
        sysm.append('')

    # imagenes: una por localizacion, cada una en su banco de 16K
    imgs = _imagenes(c, datadir)
    paletas = b''.join(
        _paleta256(os.path.join(datadir, nombre_imagen(datadir, lid) + '.nxp'))
        for lid in imgs)

    # Efectos de sonido por AY: se embeben SOLO los que dispara algun PLAY. El
    # reloj del AY del Next es el del Spectrum, 1,7734 MHz, que es el valor por
    # defecto de pack_ay_fx (el CPC va a 1 MHz y por eso alli se reescalan).
    fx_blob = b''
    try:
        import capabilities
        import fx_engine
        _used = capabilities.used_fx(game)
        if _used:
            fx_blob = fx_engine.pack_ay_fx(game.get('fx', []) or [], _used)
    except Exception:
        fx_blob = b''

    # Portada de 256x192 (3 bancos) y musica del AY. La musica solo tiene sentido
    # con portada: es lo que suena mientras se mira, igual que en el export BASIC.
    # Muestras digitalizadas: van en sus propios bancos, entre las paletas y
    # (en modo prueba) el guion de la bateria.
    import sample_ay
    smp_blob, smptab = sample_ay.muestras(game, 0)
    nsmp = len(game.get('samples') or [])
    smphz = int(((game.get('samples') or [{}])[0] or {}).get('hz', 11025))
    nsmpbanco = (len(smp_blob) + 16383) // 16384

    titulo_bin, titulo_pal = _titulo(datadir)
    psg_bruto, psg_nom = (b'', None)
    if titulo_bin is not None:
        psg_bruto, psg_nom = _musica(musicdir)

    # filas=0: la presentacion NO se corta aqui. La plataforma ya cuenta lineas y
    # espera tecla al desplazar, asi que el texto sube seguido como en 128K.
    import scriba_info
    ficha = scriba_info.ficha(game, 'next', scriba_info.ahora())
    # La imagen de la presentacion (intro.nxi, la convierte el editor), si la
    # hay y es una tira; una de pantalla entera se ignora con aviso.
    import capabilities
    f_intro = _pantalla_next(datadir, capabilities.INTRO)[2]
    aviso_intro = ('intro es de pantalla entera; la presentacion usa la imagen '
                   'de la sala inicial' if f_intro == 24 else None)
    spec, _ = nc.compile_game(c, sysm[:ge.NSYS], width=ancho, filas=0,
                              ficha=ficha, imagen_intro=True,
                              intro_scr=(f_intro == 8))

    idioma = str((game.get('metadata') or {}).get('language', '') or 'es')
    # la tabla loc_slot dice, por localizacion, que slot de imagen le toca (255 =
    # ninguna). El indice es la POSICION de la localizacion, no su id del editor.
    orden = [n for n, _ in sorted(c.locidx.items(), key=lambda kv: kv[1])]
    pos = {lid: i for i, lid in enumerate(orden)}
    loc_slot = bytearray([255] * len(spec['locations']))
    for k, lid in enumerate(imgs):
        loc_slot[pos[lid]] = k

    borde = borde_inicial(game)

    # El texto, los FX y la musica van a BANCOS, y se leen por la ventana de
    # &C000 con TXTPAGE (MMU 6 y 7). En el mapa plano solo queda lo que el motor
    # necesita siempre: codigo, indices, tablas y la pila, todo bajo &C000.
    # Los bancos de texto van detras del de las paletas; cuantos son se sabe al
    # construir la DB, y de ahi salen los numeros de los de muestras y guion.
    con_titulo = titulo_bin is not None
    ids_texto = [banco_texto(len(imgs), con_titulo) + j for j in range(96)]
    texto = dict(ventana=VENTANA, tam=16384, ids=ids_texto)

    def _db(dbaddr):
        return ge.build_game_db(
            spec['messages'], spec['locations'], spec['vocab'], spec['objects'],
            spec['responses'], spec['startloc'], spec['sysverbs'], spec['width'],
            load=dbaddr, proc_before=spec['proc_before'],
            proc_after=spec['proc_after'], proc_onstart=spec['proc_onstart'], subs=spec.get('subs', ()), plantillas=spec.get('plantillas', ()), proc_onenter=spec.get('proc_onenter', b''), pesoact=spec.get('pesoact', 0),
            hdrbuf=0, imgbuf=0, loc_slot=bytes(loc_slot), vall=spec['vall'],
            font_acc=spec['font_acc'], timers=spec['timers'],
            llevarmax=spec['llevarmax'], fx=fx_blob, texto=texto,
            exit_names=_sal)

    # Los bancos de texto no dependen de donde caiga la DB: se sacan de una
    # primera construccion y la musica se pone detras, en el hueco que dejen.
    bancos_texto = [bytearray(b) for b in _db(org)[1]['bancos_texto']]
    psg = b''
    psg_pos = None
    aviso_psg = None
    if psg_bruto:
        psg = _trunca_psg(psg_bruto, PSG_MAX)
        if len(psg) < len(psg_bruto):
            aviso_psg = ('musica recortada de %d a %d bytes (~%d s) y en bucle'
                         % (len(psg_bruto), len(psg), psg.count(0xFF) // 50))
        bancos_texto, donde = ge.empaqueta_en_bancos([psg], bancos=bancos_texto)
        psg_pos = (VENTANA + donde[0][1], ids_texto[donde[0][0]])
    ntxt = len(bancos_texto)
    if ntxt > len(ids_texto):
        raise ValueError('el texto ocupa %d bancos' % ntxt)

    # Las pantallas sueltas del SCR: <nombre>.nxi de 16K (8 filas) o 48K (las
    # 24) con su .nxp, en bancos seguidos detras del texto; su paleta va al
    # banco de paletas, detras de la de la portada.
    pant = []                     # [(nombre, bytes del .nxi, paleta, filas)]
    pant_tabla = []               # SCRT: (banco, ranura de paleta, filas)
    pant_banco = banco_texto(len(imgs), con_titulo) + ntxt
    pant_slot = len(imgs) + (1 if con_titulo else 0)
    for nombre in spec.get('pantallas') or []:
        datos, pal, filas = _pantalla_next(datadir, nombre)
        if not filas:
            pant.append((nombre, b'', b'', 0))
            pant_tabla.append((0, 0, 0))
            continue
        pant.append((nombre, datos, pal, filas))
        pant_tabla.append((pant_banco, pant_slot, filas))
        pant_banco += len(datos) // 16384
        pant_slot += 1
    npant = pant_banco - (banco_texto(len(imgs), con_titulo) + ntxt)
    # el banco de la imagen de la presentacion, si la lleva (para las pruebas)
    intro_banco = None
    if f_intro == 8:
        _bajas = [str(n).lower() for n in (spec.get('pantallas') or [])]
        if capabilities.INTRO in _bajas:
            _t = pant_tabla[_bajas.index(capabilities.INTRO)]
            intro_banco = _t[0] if _t[2] else None

    def _ensambla(base):
        return assemble_engine_next(org=org, db_base=base, idioma=idioma,
                                    paletas=paletas,
                                    titulo_pal=titulo_pal or b'', psg=psg,
                                    borde=borde, guion=guion,
                                    smptab=smptab, nsmp=nsmp, smphz=smphz,
                                    nsmpbanco=nsmpbanco, ntxt=ntxt + npant,
                                    psg_pos=psg_pos,
                                    nloc=len(spec['locations']),
                                    nobj=len(spec['objects']), nvar=spec['nvars'],
                                    pantallas=pant_tabla)

    code, sym = _ensambla(org)
    dbaddr = org + len(code)
    code, sym = _ensambla(dbaddr)
    db, info_db = _db(dbaddr)
    # la DB definitiva tiene que haber colocado el texto exactamente igual
    for j, b in enumerate(info_db['bancos_texto']):
        assert bytes(bancos_texto[j][:len(b)]) == bytes(b), 'el texto se movio de banco'
    extras = {'imgs': imgs, 'datadir': datadir, 'fx': fx_blob, 'borde': borde,
              'titulo': titulo_bin, 'titulo_pal': titulo_pal, 'paletas': paletas,
              'psg': psg, 'psg_nom': psg_nom, 'aviso_psg': aviso_psg,
              'aviso_intro': aviso_intro, 'intro_banco': intro_banco,
              'guion': None if guion is None else bytes(guion) + b'\x00',
              'muestras': smp_blob, 'nsmpbanco': nsmpbanco,
              'smptab': smptab,
              'texto': [bytes(b) for b in bancos_texto], 'ids_texto': ids_texto,
              'pantallas': pant, 'pant_tabla': pant_tabla, 'npant': npant,
              'texto_bytes': sum(len(b) for b in bancos_texto) - len(psg) - len(fx_blob)}
    return code, db, sym, spec, dbaddr, extras


def export_nex(game, salida, ancho=COLS, org=ORG, borde=None, datadir=None,
               musicdir=None, guion=None):
    """Compila el juego al motor nativo y lo empaqueta en un .nex arrancable.
    Sin zxbc, sin Boriel, sin NextBuild: todo en Python."""
    import empaqueta_nex
    import presupuesto
    presupuesto.empieza()

    code, db, sym, spec, dbaddr, ex = compila(
        game, ancho=ancho, org=org, datadir=datadir, musicdir=musicdir,
        guion=guion)
    imgs, datadir, fx_blob = ex['imgs'], ex['datadir'], ex['fx']
    plano = bytes(code) + bytes(db)
    fin = org + len(plano)
    presupuesto.comprueba(
        'ZX Spectrum Next',
        [('motor + plataforma', len(code)),
         ('base de datos (sin el texto)', len(db))],
        SP_NEX - PILA_MIN - org,
        'el mapa plano &%04X-&%04X, bajo la pila de &%04X'
        % (org, SP_NEX - PILA_MIN, SP_NEX),
        presupuesto.RECORTA_PLANO + (
            'para mas sitio habria que mapear RAM sobre la ROM y ganar los '
            '16K de &0000-&3FFF',))

    bancos = {}
    for i, b in enumerate(plano):
        a = org + i
        slot = a & 0xC000
        bk = {0x4000: 5, 0x8000: 2, 0xC000: 0}[slot]
        bancos.setdefault(bk, bytearray(16384))
        bancos[bk][a - slot] = b
    bancos = {k: bytes(v) for k, v in bancos.items()}

    # una imagen por banco, a partir de NXIMG, y detras el banco negro
    for k, lid in enumerate(imgs):
        bancos[BANK_IMG + k] = open(
            os.path.join(datadir, nombre_imagen(datadir, lid) + '.nxi'), 'rb').read()
    if ex['titulo'] is not None:                             # portada: 3 bancos
        base = BANK_IMG + len(imgs)
        for k in range(3):
            bancos[base + k] = ex['titulo'][k * 16384:(k + 1) * 16384]
    # texto, FX y musica: sus bancos, detras del de las paletas
    ntxt = len(ex['texto'])
    for k, b in enumerate(ex['texto']):
        bancos[ex['ids_texto'][k]] = bytes(b).ljust(16384, b'\x00')
    # pantallas sueltas (SCR): detras del texto, un banco por cada 16K
    for (nombre, datos, pal, filas), (b0, _slot, _f) in zip(ex['pantallas'],
                                                              ex['pant_tabla']):
        for k in range(len(datos) // 16384):
            bancos[b0 + k] = datos[k * 16384:(k + 1) * 16384]
    ntxt += ex['npant']                    # lo de detras cuenta con ellas
    if ex['muestras']:                     # muestras: un banco por cada 16K
        base = banco_muestras(len(imgs), ex['titulo'] is not None, ntxt)
        for k in range(ex['nsmpbanco']):
            bancos[base + k] = ex['muestras'][k * 16384:(k + 1) * 16384] \
                .ljust(16384, b'\x00')
    if ex['guion'] is not None:            # modo prueba: el guion, en sus bancos
        # El guion se lee por una ventana de 8K sobre la ROM, y el motor salta a
        # la pagina siguiente al agotarla (nxgpag). Asi que va troceado en
        # paginas de 8K consecutivas, dos por banco.
        g = ex['guion']
        paginas = [g[i:i + 8192].ljust(8192, b'\x00')
                   for i in range(0, max(1, len(g)), 8192)]
        base = banco_guion(len(imgs), ex['titulo'] is not None,
                           ex['nsmpbanco'], ntxt)
        for k in range(0, len(paginas), 2):
            par = paginas[k] + (paginas[k + 1] if k + 1 < len(paginas)
                                else b'\x00' * 8192)
            bancos[base + k // 2] = par
    if ex['paletas'] or ex['titulo'] is not None or ex['npant']:   # banco de paletas
        pal = (ex['paletas'] + (ex['titulo_pal'] or b'')
               + b''.join(p for _n, _d, p, _f in ex['pantallas']))
        if len(pal) > 16384:
            raise ValueError('demasiadas paletas para un banco: %d bytes' % len(pal))
        bancos[BANK_IMG + len(imgs) + (3 if ex['titulo'] is not None else 0)] = \
            pal.ljust(16384, b'\x00')

    import presupuesto
    # Un .nex admite bancos 0..111. Con una imagen por sala, la portada (3), las
    # paletas, las muestras y -- en modo prueba -- el guion, un juego grande
    # puede pasarse sin que nadie lo diga hasta que el emulador no arranca.
    alto = max(bancos) if bancos else 0
    presupuesto.comprueba(
        'ZX Spectrum Next',
        [('imagenes de sala', len(imgs)),
         ('portada', 3 if ex['titulo'] is not None else 0),
         ('paletas', 1 if (ex['paletas'] or ex['titulo'] is not None) else 0),
         ('texto, FX y musica', ntxt - ex['npant']),
         ('pantallas SCR', ex['npant']),
         ('muestras digitalizadas', ex['nsmpbanco']),
         ('guion de la bateria', 0 if ex['guion'] is None
          else (len(ex['guion']) + 16383) // 16384)],
        112 - BANK_IMG, 'bancos de 16K disponibles en el .nex, del 16 al 111',
        ('quita imagenes de localizacion: en Next cada una ocupa un banco entero',
         'acorta la bateria de pruebas si estas en modo prueba'),
        unidad='bancos')
    if alto > 111:
        raise ValueError('banco %d fuera del rango del formato .nex (0..111)' % alto)

    empaqueta_nex.build_nex(salida, bancos, pc=sym['start'], sp=SP_NEX,
                            border=ex['borde'] if borde is None else borde)
    return {'codigo': len(code), 'datos': len(db), 'total': len(plano),
            'org': org, 'fin': fin, 'pc': sym['start'], 'sp': SP_NEX,
            'bancos': sorted(bancos), 'simbolos': sym, 'imagenes': imgs,
            'inicio': spec['startloc'], 'fx': len(fx_blob),
            'muestras': len(ex['smptab']),
            'muestras_bytes': len(ex['muestras']),
            'titulo': ex['titulo'] is not None,
            'psg': len(ex['psg']), 'psg_nom': ex['psg_nom'],
            'aviso_psg': ex['aviso_psg'],
            'aviso_intro': ex['aviso_intro'],
            'intro_banco': ex['intro_banco'],
            'localizaciones': len(spec['locations']),
            'objetos': len(spec['objects']),
            'presupuesto': presupuesto.informe()}


def carga_nex(path):
    """Reconstruye el mapa de 64K de un .nex como lo hace NextZXOS.
    Devuelve (memoria, pc, sp, bancos_presentes, contenido_de_los_bancos).
    El contenido hace falta para emular la paginacion del MMU: el banco de
    paletas no esta en el mapa de 64K, se pagina sobre la ROM al leerlo."""
    import struct
    datos = open(path, 'rb').read()
    if datos[:4] != b'Next':
        raise ValueError('no es un .nex')
    sp = struct.unpack_from('<H', datos, 12)[0]
    pc = struct.unpack_from('<H', datos, 14)[0]
    presentes = [b for b in range(112) if datos[18 + b]]
    orden = [b for b in ([5, 2, 0, 1, 3, 4] + list(range(6, 112))) if b in presentes]
    mem = bytearray(65536)
    ranura = {5: 0x4000, 2: 0x8000, 0: 0xC000}
    off = 512
    contenido = {}
    for b in orden:
        trozo = datos[off:off + 16384]
        off += 16384
        contenido[b] = trozo
        if b in ranura:
            mem[ranura[b]:ranura[b] + 16384] = trozo
    return mem, pc, sp, presentes, contenido


def main():
    import argparse
    import yaml
    ap = argparse.ArgumentParser(
        description='Compila un juego de Scriba a .nex con el motor nativo Z80.')
    ap.add_argument('yaml')
    ap.add_argument('nex', nargs='?')
    ap.add_argument('--ancho', type=int, default=COLS)
    ap.add_argument('--org', default=hex(ORG))
    ap.add_argument('--data', default=None,
                    help='carpeta con los .nxi/.nxp (por defecto temp/Next/data)')
    ap.add_argument('--music', default=None,
                    help='carpeta con la musica (por defecto music/ del juego)')
    a = ap.parse_args()
    game = yaml.safe_load(open(a.yaml, encoding='utf-8'))
    salida = a.nex or (a.yaml.rsplit('.', 1)[0] + '.nex')
    info = export_nex(game, salida, ancho=a.ancho, org=int(a.org, 0),
                      datadir=a.data or datadir_por_defecto(a.yaml),
                      musicdir=a.music or musicdir_por_defecto(a.yaml))
    print('NEX: %s' % salida)
    print('  motor+plataforma : %6d bytes' % info['codigo'])
    print('  base de datos    : %6d bytes' % info['datos'])
    print('  total            : %6d bytes  (&%04X-&%04X)'
          % (info['total'], info['org'], info['fin']))
    print('  bancos           : %s   PC=&%04X  SP=&%04X'
          % (info['bancos'], info['pc'], info['sp']))
    print('  %d localizaciones, %d objetos, %d imagenes, %d bytes de FX'
          % (info['localizaciones'], info['objetos'], len(info['imagenes']),
             info['fx']))
    if info['aviso_psg']:
        print('  aviso: ' + info['aviso_psg'])
    if info['aviso_intro']:
        print('  aviso: ' + info['aviso_intro'])
    print('  portada: %s   musica: %s'
          % ('si (3 bancos)' if info['titulo'] else 'no',
             ('%s, %d bytes' % (info['psg_nom'], info['psg'])) if info['psg'] else 'no'))


if __name__ == '__main__':
    main()
