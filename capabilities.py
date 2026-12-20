# -*- coding: utf-8 -*-
"""
capabilities.py — Contrato canónico de funcionalidad de Scriba y comprobación de
compatibilidad por plataforma (fuente única de verdad).

Define qué condacts, predicados y funciones de juego soporta cada intérprete/target
y permite avisar, ANTES o AL exportar, de lo que un target NO soporta (en vez de
omitirlo en silencio). El intérprete de PC (interpreter.py) es la referencia: lo
soporta todo. Lo "particular de hardware" (color, sonido, imágenes) se exime de los
avisos de paridad porque puede variar por máquina.

Uso:
    import capabilities
    aviso = capabilities.report(game, 'cpc')   # '' si todo está soportado
    # o por línea de comandos:
    python capabilities.py juego.yaml
"""

import re

try:
    from paws_lang import PREDICATES
except Exception:                       # por si se usa aislado
    PREDICATES = {
        'AT', 'NOTAT', 'CARRIED', 'NOTCARR', 'PRESENT', 'ABSENT', 'WORN',
        'NOTWORN', 'ISAT', 'DARK', 'CHANCE', 'TIMER', 'HASOBJOPEN', 'ZERO',
        'NOTZERO', 'EQ', 'GT', 'LT', 'VERB', 'NOUN1', 'NOUN2',
    }

# ─── Universo de condacts (palabra inicial de cada sentencia) ────────────────
# Condacts "de autor" comprobables. Se excluyen los estructurales (IF/ELSE/...)
# y los internos del compilador (JMP).
CONDACTS = {
    # OJO: aqui estuvieron MESSAGE, INVEN, LOOK y PLACE hasta la v2.53. No las
    # implementa NADIE, ni siquiera el interprete de PC, que es la referencia:
    # MESSAGE y PLACE son opcodes internos del motor y LOOK e INVEN son VERBOS
    # que teclea el jugador, no condacts. Tenerlas aqui hacia que el contrato
    # prometiera cosas que no existen en el lenguaje.
    'PRINT', 'PRINTLN', 'NEWLINE', 'LET',
    'GOTO', 'GET', 'DROP', 'CREATE', 'DESTROY', 'PUT',
    'PUTIN', 'TAKEOUT', 'OPEN', 'CLOSE', 'LOCK', 'UNLOCK', 'WEAR', 'REMOVE',
    'LIT', 'UNLIT', 'ADDSCORE', 'SCORE', 'DESC',
    'TIMER_START', 'TIMER_STOP', 'TIMER_RESET',
    'PLAY', 'SAMPLE',
    'END', 'MATCH', 'QUIT',
    'CALL', 'RETURN', 'PARSE',
    # particulares de hardware (pantalla/sonido): no rompen la paridad lógica
    'INK', 'PAPER', 'BORDER', 'PAUSE', 'CLS', 'BRIGHT', 'BEEP', 'SOUND',
    'FLASH', 'INVERSE', 'SCR',
}
STRUCTURAL = {'IF', 'ELSE', 'ENDIF', 'ON', 'ENDON', 'THEN', 'REM', 'JMP',
              'SUB', 'ENDSUB', 'DOALL', 'ENDDOALL'}

# Condacts particulares de hardware: si un target no los tiene, NO se avisa como
# rotura de paridad (es una diferencia de máquina esperada).
HARDWARE_CONDACTS = {'INK', 'PAPER', 'BORDER', 'PAUSE', 'CLS', 'BRIGHT',
                     'BEEP', 'SOUND', 'FLASH', 'INVERSE', 'SCR', 'SAMPLE'}

# Funciones de juego detectables en el modelo de datos (no son palabras clave).
FEATURES = {'weight', 'containers', 'wearables', 'lightsource', 'timers'}
FEATURE_LABEL = {
    'weight':      'límite de peso (LLEVAR_MAX / peso por objeto)',
    'containers':  'contenedores (abrir/cerrar/meter/sacar)',
    'wearables':   'objetos vestibles (WEAR/WORN)',
    'lightsource': 'fuentes de luz (lámpara que ilumina la oscuridad)',
    'timers':      'temporizadores (TIMER_START/STOP/RESET, on_expire)',
}

TARGET_LABEL = {
    'pc': 'PC (intérprete)', 'spectrum': 'ZX Spectrum 48K/128K (BASIC)',
    'spectrum48': 'ZX Spectrum 48K (motor nativo)',
    'spectrum128': 'ZX Spectrum 128K (motor nativo)',
    'next': 'ZX Spectrum Next', 'cpc': 'Amstrad CPC',
    'msx2': 'MSX2', 'pcw': 'Amstrad PCW', 'zxv': 'ZX-V',
}

# ─── Contrato: qué soporta cada target ───────────────────────────────────────
# Se define lo SOPORTADO. La referencia (pc) soporta todo.
_NONHW = CONDACTS - HARDWARE_CONDACTS

CAPS = {
    'pc': {
        'condacts': set(CONDACTS),
        'predicates': set(PREDICATES),
        'features': set(FEATURES),
    },
    'spectrum': {
        # PLAY (FX por AY): funciona en 128K. En 48K no hay chip AY y en Next está
        # desactivado (pendiente de rediseño con datos en banco) -> ahí queda mudo.
        'condacts': set(CONDACTS),
        'predicates': set(PREDICATES),
        'features': set(FEATURES),     # incluye peso desde v2.0
    },
}

# El MOTOR NATIVO Z80 (game_engine.py) es el mismo en las cuatro maquinas que lo
# usan, asi que su contrato se define UNA vez. Paridad de logica completa
# (incluido NOUN2 con parser de dos nombres); lo que le falta es de hardware:
# sonido por beeper (BEEP/SOUND) y atributos de pantalla no portados
# (BRIGHT/FLASH/INVERSE).
CAPS_NATIVO = {
    'condacts': set(CONDACTS) - {'BEEP', 'SOUND'},
    'predicates': set(PREDICATES),
    'features': set(FEATURES),
}
# El CPC no tiene atributos de brillo/parpadeo ni impresion inversa: ahi los
# tres condacts existen pero no hacen nada (SCRATTR es un RET).
CAPS['cpc'] = dict(CAPS_NATIVO,
                   condacts=CAPS_NATIVO['condacts'] - {'BRIGHT', 'FLASH',
                                                       'INVERSE'})
CAPS['spectrum128'] = CAPS_NATIVO
# El 48K no lleva AY: los efectos de PLAY se quedan mudos. En 128K, Next y CPC
# suenan (desde la v2.53: hasta entonces MCWAIT era un RET en la capa de
# Spectrum/Next y los efectos se reproducian en microsegundos).
CAPS['spectrum48'] = dict(CAPS_NATIVO,
                          condacts=CAPS_NATIVO['condacts'] - {'PLAY', 'SAMPLE'})
# Las muestras digitalizadas van por el AY: en el CPC el condact existe y no
# hace nada (SMPPLAY es un RET).
CAPS['cpc']['condacts'] = CAPS['cpc']['condacts'] - {'SAMPLE'}
# Next dejo de ir en BASIC en la v2.0: lleva el mismo motor nativo que el CPC.
# Hasta la v2.53 esta linea decia CAPS['next'] = CAPS['spectrum'], o sea que
# daba via libre a un BEEP que en el .nex no suena.
CAPS['next'] = CAPS_NATIVO
# MSX2 (msx2_nativo): el mismo motor. En SCREEN 5 los colores del texto son
# los 8 del Spectrum, sin brillo, y no hay parpadeo: BRIGHT y FLASH existen
# y no hacen nada; INVERSE si funciona. Las muestras digitalizadas aun no
# estan portadas al PSG del MSX (SMPPLAY es un RET).
# Amstrad PCW (pcw_nativo): monocromo y sin AY. INK/PAPER solo deciden si
# la pantalla va en inverso; BORDER, BRIGHT y FLASH no hacen nada, y PLAY
# y SAMPLE guardan su tiempo pero no suenan (como en el 48K).
CAPS['pcw'] = dict(CAPS_NATIVO,
                   condacts=CAPS_NATIVO['condacts'] - {'BORDER', 'BRIGHT',
                                                       'FLASH', 'PLAY',
                                                       'SAMPLE'})
CAPS['msx2'] = dict(CAPS_NATIVO,
                    condacts=CAPS_NATIVO['condacts'] - {'BRIGHT', 'FLASH',
                                                        'SAMPLE'})
# ZX-V (zxv_nativo): el mismo motor, en un Z80 que ejecuta el anfitrion en
# RISC-V. Los colores del texto son los del Spectrum con BRIGHT (la paleta de
# siempre del ZX-V), INVERSE va, y el AY es el del 128K. No hay parpadeo
# (FLASH no hace nada) y las muestras aun no van por los canales de muestras
# del ZX-V (SMPPLAY es un RET).
CAPS['zxv'] = dict(CAPS_NATIVO,
                   condacts=CAPS_NATIVO['condacts'] - {'FLASH', 'SAMPLE'})


# ─── Escaneo del juego ───────────────────────────────────────────────────────

_STR = re.compile(r'"[^"]*"|\'[^\']*\'')
_WORD = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')


def _scripts(game):
    """Devuelve todos los textos de condacts del juego (str)."""
    out = []

    def add(s):
        if isinstance(s, str):
            out.append(s)
        elif isinstance(s, (list, tuple)):
            for x in s:
                add(x)

    cond = game.get('condacts', {}) or {}
    if isinstance(cond, dict):
        for v in cond.values():
            add(v)
    for loc in (game.get('locations', {}) or {}).values():
        if isinstance(loc, dict):
            add(loc.get('on_enter'))
    for tim in (game.get('timers', {}) or {}).values():
        if isinstance(tim, dict):
            add(tim.get('on_expire'))
    resp = game.get('responses', {}) or {}
    for e in (resp.get('entries', []) if isinstance(resp, dict) else []):
        if isinstance(e, dict):
            for k in ('actions', 'conditions', 'message', 'condition', 'action'):
                add(e.get(k))
    return out


def scan_game(game):
    """Devuelve {'condacts','predicates','features'} REALMENTE usados por el juego."""
    used_c, used_p = set(), set()
    for sc in _scripts(game):
        for line in str(sc).split('\n'):
            line = _STR.sub('', line)              # fuera literales de texto
            toks = [t.upper() for t in _WORD.findall(line)]
            if not toks:
                continue
            for t in toks:                          # predicados en cualquier sitio
                if t in PREDICATES:
                    used_p.add(t)
            # condact = primera palabra no estructural de la línea
            first = toks[0]
            if first not in STRUCTURAL and first in CONDACTS:
                used_c.add(first)
            # tras THEN puede venir un condact en la misma línea
            if 'THEN' in toks:
                k = toks.index('THEN')
                if k + 1 < len(toks) and toks[k + 1] in CONDACTS:
                    used_c.add(toks[k + 1])

    feats = set()
    objs = (game.get('objects', {}) or {}).values()
    for o in objs:
        if not isinstance(o, dict):
            continue
        try:
            if float(o.get('weight', 0) or 0) > 0:
                feats.add('weight')
        except (TypeError, ValueError):
            pass
        if o.get('container') or o.get('openable'):
            feats.add('containers')
        if o.get('wearable'):
            feats.add('wearables')
        if o.get('lit') or o.get('light') or o.get('lightsource'):
            feats.add('lightsource')
    if game.get('timers'):
        feats.add('timers')
    return {'condacts': used_c, 'predicates': used_p, 'features': feats}


# PLAY como condact (inicio de línea o tras THEN), con nombre entre comillas
# (PLAY "explosion") o número (PLAY 1). Se exige que sea condact para no casar un
# PLAY que aparezca DENTRO de un texto (p. ej. MESSAGE "...PLAY 9...").
_PLAY = re.compile(r'(?:^|\bTHEN\s+)PLAY\s+("[^"]*"|\'[^\']*\'|\d+)', re.I)
_SCR = re.compile(r'(?:^|\bTHEN\s+)SCR\s+(\S+)(?:\s+("[^"]*"|\'[^\']*\'|\S+))?', re.I)


def nombre_pantalla(arg):
    """Lo que escribe el autor tras SCR -> nombre base del fichero: sin comillas
    y sin extension. 'final.scr', '"final.png"' y 'final' son la misma pantalla,
    y cada maquina la busca con la extension que le toque."""
    n = str(arg).strip().strip('"').strip("'").strip()
    base = n.rsplit('.', 1)
    if len(base) == 2 and base[1].lower() in ('scr', 'png', 'jpg', 'jpeg',
                                                'bmp', 'nxi', 'gif'):
        n = base[0]
    return n


def partes_scr(arg1, arg2):
    """Los dos argumentos posibles de SCR -> (sala o None, nombre de pantalla).
    `SCR pantalla` pinta una pantalla suelta; `SCR @sala pantalla` se la
    asigna a esa sala (y la repinta si el jugador esta en ella)."""
    if arg2:
        return arg1.strip(), nombre_pantalla(arg2)
    return None, nombre_pantalla(arg1)


# La imagen de la presentacion. Es una pantalla suelta con este nombre, en las
# carpetas de siempre (img/Original/intro.jpg, o la de cada maquina). Si existe
# y es una tira como la de una sala (4:1), la presentacion la pinta con el
# mensaje inicial en vez de la imagen de la sala inicial. Cada exportador
# comprueba si la tiene (con su forma de buscar y de medir) y se lo dice a
# nativecc.compile_game(intro_scr=...), que la pone al final de la lista de
# pantallas. Una intro de pantalla entera se ignora, con aviso.
INTRO = 'intro'


def used_scr(game):
    """Las pantallas sueltas que pide algun SCR (en cualquiera de sus dos
    formas), por orden de primera aparicion y sin repetir. Ese orden es el
    indice que compila nativecc y el que usan las cuatro maquinas para
    empaquetarlas: tiene que salir de un solo sitio."""
    out = []
    for sc in _scripts(game):
        for line in str(sc).split('\n'):
            for m in _SCR.finditer(line.strip()):
                _sala, n = partes_scr(m.group(1), m.group(2))
                if n and n.lower() not in [o.lower() for o in out]:
                    out.append(n)
    return out


def scr_de_sala(game):
    """Las pantallas que algun SCR asigna a una sala (SCR @sala nombre), en
    minusculas. Cuentan como imagen de esa sala desde ese momento, asi que
    donde falta sitio (48K) son lo ultimo que se quita."""
    out = set()
    for sc in _scripts(game):
        for line in str(sc).split('\n'):
            for m in _SCR.finditer(line.strip()):
                sala, n = partes_scr(m.group(1), m.group(2))
                if sala and n:
                    out.add(n.lower())
    return out


def used_fx(game):
    """Devuelve el conjunto de números de efecto (1-based) referenciados por
    PLAY (por nombre o número) en cualquier script. La exportación retro embebe
    SOLO estos (los demás no se suben al TAP/DSK; ocupar RAM con FX que nadie
    dispara no tiene sentido)."""
    try:
        import fx_engine
    except Exception:
        fx_engine = None
    fx = game.get('fx', []) or []
    used = set()
    for sc in _scripts(game):
        for line in str(sc).split('\n'):
            for m in _PLAY.finditer(line.strip()):
                arg = m.group(1)
                idx = fx_engine.fx_index(fx, arg) if fx_engine else (
                    int(arg) if arg.isdigit() else 0)
                if idx:
                    used.add(idx)
    return used


def unsupported(game, target):
    """Lo que el juego USA pero el target NO soporta (avisos de paridad).
    Los condacts de hardware se eximen."""
    target = target.lower()
    cap = CAPS.get(target, CAPS['pc'])
    used = scan_game(game)
    return {
        'condacts': sorted((used['condacts'] - cap['condacts']) - HARDWARE_CONDACTS),
        'predicates': sorted(used['predicates'] - cap['predicates']),
        'features': sorted(used['features'] - cap['features']),
    }


def report(game, target):
    """Aviso legible (str) de lo no soportado por el target, o '' si todo va."""
    u = unsupported(game, target)
    if not (u['condacts'] or u['predicates'] or u['features']):
        return ''
    lbl = TARGET_LABEL.get(target.lower(), target)
    out = ['AVISO de compatibilidad — %s no soporta lo siguiente que usa el juego'
           % lbl,
           '(se comportará distinto que en el PC u otras máquinas):']
    if u['condacts']:
        out.append('  · Comandos: ' + ', '.join(u['condacts']))
    if u['predicates']:
        out.append('  · Predicados: ' + ', '.join(u['predicates']))
    if u['features']:
        out.append('  · Funciones: '
                   + '; '.join(FEATURE_LABEL.get(f, f) for f in u['features']))
    return '\n'.join(out)


if __name__ == '__main__':
    import sys
    import yaml
    if len(sys.argv) < 2:
        raise SystemExit('uso: python capabilities.py juego.yaml')
    g = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
    used = scan_game(g)
    print('Usados -> condacts:', ', '.join(sorted(used['condacts'])) or '(ninguno)')
    print('         predicados:', ', '.join(sorted(used['predicates'])) or '(ninguno)')
    print('         funciones:', ', '.join(sorted(used['features'])) or '(ninguna)')
    for t in ('spectrum', 'spectrum48', 'spectrum128', 'next', 'cpc', 'msx2', 'pcw', 'zxv'):
        r = report(g, t)
        print('\n=== %s ===' % TARGET_LABEL[t])
        print(r if r else '  OK: todo soportado.')
