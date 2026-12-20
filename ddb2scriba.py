# -*- coding: utf-8 -*-
"""
ddb2scriba.py - Importa una base de datos DAAD (.ddb) a un juego de Scriba.

    python ddb2scriba.py juego.ddb juego.yaml [--base 0x8400] [--sin-textos]

Lo que se traduce solo:
  vocabulario, localizaciones y sus salidas, objetos (nombre, nombre de
  vocabulario, sitio inicial, peso, prenda, contenedor), mensajes, y los
  procesos: el 0 como tabla de respuestas (ON verbo nombre), el 1 como
  before_turn y el 2 como after_turn (el orden de PAWS y DAAD 1). Los
  subprocesos (PROCESS n) se copian en linea donde se llaman, con una
  variable de "hecho" por nivel para respetar DONE.
  Los flags de sistema que en Scriba no son una variable: el 1 (los objetos
  que se llevan) se cuenta antes de leerlo, el 33, el 34 y el 44 (verbo y
  nombres de la frase) pasan a VERB/NOUN1/NOUN2 y el 38 (la sala) a AT.
  MOVE 38 y los AUTO* los hace el motor de Scriba, y las entradas de DAAD
  para "no puedes ir por ahi" que van detras de MOVE 38 se quitan: lo dice
  el motor. Como en DAAD, si alguna entrada ha hecho algo al acabar la tabla
  de respuestas, no se dice "No puedes hacerlo" (la variable _HECHO).

Lo que no tiene equivalente en Scriba (ventanas, graficos, PARSE, DOALL,
indireccion @flag, SAVE/LOAD...) queda como REM en el sitio, y el informe
dice cuantos hay y de que tipo, para rematarlo a mano.

--sin-textos sustituye todos los textos por marcadores ([LOC 3], [MSG 12]...):
sirve para probar la traduccion de la logica sin copiar el contenido.
"""
import io
import sys

import yaml

import daad_ddb

# Nombres convertibles: en una frase sin verbo, DAAD toma el nombre de verbo y
# lo deja tambien de nombre (los dos con el mismo numero), asi que "I" sola casa
# con la entrada "_ I". Son los nombres hasta el 39 en los interpretes de DAAD
# de Uto (LAST_CONVERTIBLE_NOUN en PCDAAD y jDAAD); el 20 era el de PAWS. Se
# importan como verbo y como nombre con la misma clave, que es como Scriba los
# reconoce (vocab_base.convertibles).
ULTIMO_CONVERTIBLE = 39

DIRS = {'N': ('NORTE', 'N'), 'S': ('SUR', 'S'), 'E': ('ESTE', 'E'),
        'O': ('OESTE', 'O', 'W', 'WEST'), 'U': ('SUBIR', 'ARRIB', 'SUBE', 'U', 'SUBO'),
        'D': ('BAJAR', 'ABAJO', 'BAJA', 'D', 'BAJO')}
VERBO_DIR = {'N': 'NORTE', 'S': 'SUR', 'E': 'ESTE', 'O': 'OESTE', 'U': 'ARRIB',
             'D': 'ABAJO'}
# Mensajes de sistema DAAD estandar sin huecos -> catalogo de Scriba
SISTEMA = {0: 'oscuro_ver', 6: 'no_entiendo', 7: 'no_direccion', 8: 'no_hacer',
           9: 'llevas_cab', 26: 'no_ves_eso', 28: 'no_llevas_eso',
           23: 'no_puesto'}
FLAG_PUNTOS, FLAG_TURNOS, FLAG_LOC, FLAG_OSCURO = 30, 31, 38, 0
# Flags de sistema que Scriba no guarda en una variable. El 1 son los objetos
# que se llevan (los puestos no cuentan): se cuentan en _F1 (la SUB SUB_LLEVA)
# justo antes de leerlo. El 33, el 34 y el 44 son el verbo y los dos nombres de
# la frase (255 = ninguno): sus condiciones pasan a VERB/NOUN1/NOUN2, y lo que
# los cambia no tiene equivalente (en Scriba no se cambia la frase del turno).
FLAG_LLEVA, FLAG_VERBO, FLAG_NOMBRE, FLAG_NOMBRE2 = 1, 33, 34, 44
FLAGS_PALABRA = {FLAG_VERBO: ('VERB', 0), FLAG_NOMBRE: ('NOUN1', 2),
                 FLAG_NOMBRE2: ('NOUN2', 2)}
NINGUNA = 255
SUB_LLEVA = 'DAAD_LLEVA'
# DAAD dice "No puedes hacer eso" si ninguna entrada de la tabla de respuestas
# ha hecho nada; Scriba, si ninguna ha llegado a MATCH. _HECHO apunta lo
# primero: se pone a 1 antes de la primera accion de cada entrada y un ON del
# final hace MATCH si vale 1.
HECHO = '_HECHO'
FALSO = 'NOT AT @l0 AND AT @l0'
CONDS_FLAG = ('ZERO', 'NOTZERO', 'EQ', 'NOTEQ', 'GT', 'LT')
# Que parametros de cada condact son flags que se leen
LEE_FLAG = {'ZERO': (0,), 'NOTZERO': (0,), 'EQ': (0,), 'NOTEQ': (0,), 'GT': (0,),
            'LT': (0,), 'SAME': (0, 1), 'NOTSAME': (0, 1), 'BIGGER': (0, 1),
            'SMALLER': (0, 1), 'PRINT': (0,), 'DPRINT': (0,), 'PLUS': (0,),
            'MINUS': (0,), 'ADD': (0, 1), 'SUB': (0, 1)}
# ...y cuales los cambian
ESCRIBE_FLAG = {'SET': 0, 'CLEAR': 0, 'LET': 0, 'PLUS': 0, 'MINUS': 0,
                'ADD': 1, 'SUB': 1}
# Palabras de movimiento ademas de las de DIRS (y de las que salen en las
# conexiones): para saber que entradas son las de "no puedes ir por ahi"
OTRAS_DIRS = {'NE', 'NORES', 'NO', 'NOROE', 'NW', 'SE', 'SURES', 'SO', 'SUROE',
              'SW', 'ENTRA', 'DENTR', 'IN', 'SAL', 'SALIR', 'FUERA', 'OUT',
              'NORTH', 'SOUTH', 'EAST', 'UP', 'DOWN'}
# Las claves de las direcciones de Scriba: un verbo con una de ellas es el de
# moverse en esa direccion
DIR_SCRIBA = ('N', 'S', 'E', 'O', 'U', 'D')
# Los verbos de serie a los que DAAD pasa el trabajo con AUTOG, AUTOD, AUTOW y
# AUTOR: el verbo de esas entradas toma su clave, que es como el motor sabe
# que es el suyo (en La aventura original COGE era AGARR, y no cogia nada)
AUTO_SERIE = {'AUTOG': 'COGER', 'AUTOD': 'DEJAR', 'AUTOW': 'PONER', 'AUTOR': 'QUITA'}


def _es_direccion(pals):
    """Las palabras de un numero de vocabulario son las de una direccion:
    alguna lo es, y no solo por ser una letra suelta si hay otras que no lo
    son (en La aventura original, D es D, DESCR, M y MIRAR: es MIRAR)."""
    up = [p.upper() for p in pals]
    dirs = set(OTRAS_DIRS).union(*DIRS.values())
    largas = [p for p in up if len(p) > 1]
    return any(p in dirs for p in (largas or up))


def _q(s):
    return '"%s"' % s.replace('\\', '\\\\').replace('"', "'")


def _prints(texto):
    """Un texto de DAAD como PRINTs. Un PRINT de Scriba no puede llevar saltos
    de linea dentro (el guion se lee linea a linea: lo que va detras del salto
    sale como ordenes desconocidas) y acaba siempre en salto: cada linea es un
    PRINT, una linea en blanco es un NEWLINE, y los saltos del principio y del
    final sobran."""
    if not texto:
        return []
    return ['PRINT %s' % _q(s) if s else 'NEWLINE'
            for s in texto.strip('\n').split('\n')]


class Traductor:
    def __init__(self, ddb, textos=True):
        self.x = ddb
        self.textos = textos
        self.vars = set()
        self.sin_equivalente = {}       # condact -> veces
        self.aproximados = {}
        self.ok = {}
        self.usa_lleva = False          # alguna condicion lee el flag 1
        # numero de verbo -> clave de un verbo de serie (ver AUTO_SERIE)
        self.serie = {}
        for v, _n, cs in (ddb.procesos[0] if ddb.procesos else []):
            auto = self._autos(cs, {0})
            if auto and v != 255:
                self.serie.setdefault(v, AUTO_SERIE[auto])
        self.respuestas = False         # traduciendo la tabla de respuestas
        self.niv = 0                    # profundidad de PROCESS en linea

    # ---- nombres ----
    def loc(self, n):
        return {252: '@NOWHERE', 253: '@ONME', 254: '@INVEN'}.get(n, '@l%d' % n)

    def obj(self, n):
        return '#o%d' % n

    def flag(self, f):
        if f == FLAG_PUNTOS:
            return '_PUNTOS'
        if f == FLAG_TURNOS:
            return '_TURNOS'
        self.vars.add(f)
        return '_F%d' % f

    def _autos(self, cs, vistos):
        """El primer AUTOG/AUTOD/AUTOW/AUTOR de una entrada, mirando tambien
        dentro de los PROCESS a los que llama (que se copian en linea)."""
        for c, ind, p in cs:
            if c in AUTO_SERIE and not ind:
                return c
            if (c == 'PROCESS' and not ind and p and p[0] < len(self.x.procesos)
                    and p[0] not in vistos):
                vistos.add(p[0])
                for _v, _n, sub in self.x.procesos[p[0]]:
                    a = self._autos(sub, vistos)
                    if a:
                        return a
        return None

    def palabra(self, tipo, n):
        if n == 255:
            return '_'
        k = self._clave(tipo, n)
        return k if k else ('V%d' % n if tipo == 0 else 'N%d' % n)

    def _clave(self, tipo, n):
        """La clave de un numero de vocabulario, en el vocabulario del YAML y
        en ON, VERB, NOUN1...: su primera palabra, salvo en un verbo de serie
        (AUTO_SERIE) y en una letra que en Scriba es una direccion (DIR_SCRIBA)
        sin serlo aqui, que toma la primera palabra que no sea una de ellas."""
        p = [w.upper() for w in self.x.palabras(tipo, n)]
        if not p and tipo == 0 and n <= ULTIMO_CONVERTIBLE:   # convertibles
            p = [w.upper() for w in self.x.palabras(2, n)]
        if not p:
            return None
        if tipo == 0 and n in self.serie:
            return self.serie[n]
        if p[0] in DIR_SCRIBA and not _es_direccion(p):
            return next((w for w in p if w not in DIR_SCRIBA), p[0])
        return p[0]

    def txt(self, tipo, n):
        if not self.textos:
            return '[%s %d]' % (tipo, n)
        tabla = {'LOC': self.x.localizaciones, 'MSG': self.x.mensajes,
                 'SYS': self.x.sistema, 'OBJ': self.x.objetos_txt}[tipo]
        return tabla[n] if n < len(tabla) else ''

    def _cuenta(self, d, k):
        d[k] = d.get(k, 0) + 1

    # ---- condiciones: devuelve texto o None si no hay equivalente ----
    def cond(self, c, p):
        x = self.x
        if c == 'AT':
            return 'AT %s' % self.loc(p[0])
        if c == 'NOTAT':
            return 'NOTAT %s' % self.loc(p[0])
        if c in ('ATGT', 'ATLT'):
            return self._en_salas([i for i in range(x.nloc)
                                   if (i > p[0] if c == 'ATGT' else i < p[0])])
        if c in ('PRESENT', 'ABSENT', 'WORN', 'NOTWORN', 'CARRIED', 'NOTCARR'):
            return '%s %s' % (c, self.obj(p[0]))
        if c == 'CHANCE':
            return 'CHANCE %d' % p[0]
        if c in CONDS_FLAG and p[0] in FLAGS_PALABRA:
            pred, tipo = FLAGS_PALABRA[p[0]]
            return self._alguna(pred, tipo, self._sel(c, p, self._codigos(tipo)))
        if c in CONDS_FLAG and p[0] == FLAG_LOC:
            return self._en_salas(self._sel(c, p, range(x.nloc)))
        if c in ('ZERO', 'NOTZERO'):
            return '%s %s 0' % (self.flag(p[0]), '=' if c == 'ZERO' else '<>')
        if c in ('EQ', 'NOTEQ', 'GT', 'LT'):
            op = {'EQ': '=', 'NOTEQ': '<>', 'GT': '>', 'LT': '<'}[c]
            return '%s %s %d' % (self.flag(p[0]), op, p[1])
        if c in ('SAME', 'NOTSAME', 'BIGGER', 'SMALLER'):
            op = {'SAME': '=', 'NOTSAME': '<>', 'BIGGER': '>', 'SMALLER': '<'}[c]
            return '%s %s %s' % (self.flag(p[0]), op, self.flag(p[1]))
        if c == 'ISAT':
            return 'ISAT %s %s' % (self.obj(p[0]), self.loc(p[1]))
        if c == 'ISNOTAT':
            return 'NOT ISAT %s %s' % (self.obj(p[0]), self.loc(p[1]))
        if c == 'NOUN2':
            return 'NOUN2 %s' % self.palabra(2, p[0])
        if c == 'QUIT':                 # "¿seguro?": se da por si
            self._cuenta(self.aproximados, c)
            return ''
        return None

    @staticmethod
    def _sel(c, p, todos):
        """Los valores de todos con los que se cumple la condicion c sobre un
        flag (ZERO/NOTZERO/EQ/NOTEQ/GT/LT con los parametros p)."""
        n = p[1] if c in ('EQ', 'NOTEQ', 'GT', 'LT') else 0
        f = {'ZERO': lambda k: k == 0, 'NOTZERO': lambda k: k != 0,
             'EQ': lambda k: k == n, 'NOTEQ': lambda k: k != n,
             'GT': lambda k: k > n, 'LT': lambda k: k < n}[c]
        return [k for k in todos if f(k)]

    def _en_salas(self, sel):
        """El jugador esta en una de las salas sel: AT a OR AT b..., o NOTAT
        de las demas si son menos. Sin parentesis, que el lenguaje no tiene:
        cada condicion de una entrada va en su propio IF. '' = siempre."""
        sel = sorted(set(sel))
        resto = [i for i in range(self.x.nloc) if i not in sel]
        if not sel:
            return FALSO
        if not resto:
            return ''
        if len(resto) < len(sel):
            return ' AND '.join('NOTAT %s' % self.loc(i) for i in resto)
        return ' OR '.join('AT %s' % self.loc(i) for i in sel)

    def _codigos(self, tipo):
        """Los numeros de palabra de un tipo, mas 255 (ninguna). Los de verbo
        llevan los nombres convertibles, que en DAAD tambien hacen de verbo."""
        voc = self.x.vocabulario
        if tipo == 0:
            return {n for _p, n, t in voc
                    if t == 0 or (t == 2 and n <= ULTIMO_CONVERTIBLE)} | {NINGUNA}
        return {n for _p, n, t in voc if t == tipo} | {NINGUNA}

    def _alguna(self, pred, tipo, sel):
        """La palabra del hueco pred (VERB, NOUN1, NOUN2) es una de sel
        (numeros de palabra; 255 = ninguna, que es VERB _)."""
        todas = self._codigos(tipo)
        sel = sorted(set(sel) & todas)
        resto = sorted(todas - set(sel))
        pal = lambda n: '_' if n == NINGUNA else self.palabra(tipo, n)
        if not sel:
            return FALSO
        if not resto:
            return ''
        if len(resto) < len(sel):
            return ' AND '.join('NOT %s %s' % (pred, pal(n)) for n in resto)
        return ' OR '.join('%s %s' % (pred, pal(n)) for n in sel)

    def _movimiento(self):
        """Los numeros de verbo (los valores del flag 33) de movimiento: los de
        las conexiones y los de palabras que son una direccion."""
        x = self.x
        m = {pal for i in range(x.nloc) for pal, _d in x.conexiones[i]}
        for tipo in (0, 2):
            por_num = {}
            for p, n, t in x.vocabulario:
                if t == tipo and (tipo == 0 or n <= ULTIMO_CONVERTIBLE):
                    por_num.setdefault(n, []).append(p)
            m |= {n for n, ps in por_num.items() if _es_direccion(ps)}
        return m

    def _solo_movimiento(self, h, v):
        """La hoja h (con v, el verbo de su cabecera) solo se cumple con una
        palabra de movimiento: detras de MOVE 38, es la respuesta de DAAD para
        cuando no se puede ir por ahi."""
        pos = self._codigos(0)
        if v != NINGUNA:
            pos &= {v}
        for c, ind, p in h:
            if c == '_NOUN':
                continue
            if c == '_VERB':
                pos &= {p[0]}
                continue
            if ind or c not in daad_ddb.CONDICIONES:
                break
            if c in CONDS_FLAG and p[0] == FLAG_VERBO:
                pos &= set(self._sel(c, p, pos))
        return bool(pos) and pos <= self._movimiento()

    @staticmethod
    def _marca(h):
        """Hace falta apuntar en _HECHO que la entrada ha hecho algo? No si no
        tiene acciones, ni si desde la primera ya no hay condiciones y acaba en
        DONE, OK o END (llega seguro al MATCH o al final del juego)."""
        es_cond = lambda c: c in daad_ddb.CONDICIONES or c in ('_VERB', '_NOUN')
        i = next((j for j, (c, _i, _p) in enumerate(h) if not es_cond(c)), None)
        if i is None:
            return False
        return not (h[-1][0] in ('DONE', 'NOTDONE', 'OK', 'END')
                    and not any(es_cond(c) for c, _i, _p in h[i:]))

    # ---- acciones: lista de lineas ----
    def accion(self, c, p, fin):
        L = []
        if c in ESCRIBE_FLAG and p[ESCRIBE_FLAG[c]] in FLAGS_PALABRA:
            return None, None           # cambiar la frase: no hay equivalente
        if c == 'DESC':
            L.append('DESC')
        elif c == 'GOTO':
            L += ['GOTO %s' % self.loc(p[0])]
        elif c in ('MESSAGE', 'MES'):
            L += _prints(self.txt('MSG', p[0]))
        elif c == 'SYSMESS':
            L += _prints(self.txt('SYS', p[0]))
        elif c == 'LISTAT':
            # un objeto por linea (un PRINT acaba siempre en salto) y, si no
            # hay ninguno, el mensaje 53 ("nada")
            dest = {254: 'INVEN', 253: 'PUESTO', 252: 'NADA', 255: 'AQUI'}.get(
                p[0], self.loc(p[0]))
            nada = _prints(self.txt('SYS', 53))
            L += ['REM LISTAT %d' % p[0]]
            if nada:
                self.vars.add('_LISTA')
                L += ['LET _LISTA = 0', 'DOALL %s' % dest, '  PRINT "{#DOALL}"',
                      '  LET _LISTA = 1', 'ENDDOALL', 'IF _LISTA = 0 THEN']
                L += ['  ' + l for l in nada] + ['ENDIF']
            else:
                L += ['DOALL %s' % dest, '  PRINT "{#DOALL}"', 'ENDDOALL']
        elif c in ('GET', 'DROP', 'WEAR', 'REMOVE', 'DESTROY'):
            L.append('%s %s' % (c, self.obj(p[0])))
        elif c == 'CREATE':
            L.append('CREATE %s' % self.obj(p[0]))
        elif c == 'PLACE':
            if p[1] == 255:
                L.append('CREATE %s' % self.obj(p[0]))
            else:
                L.append('PUT %s %s' % (self.obj(p[0]), self.loc(p[1])))
        elif c == 'SWAP':
            self._cuenta(self.aproximados, c)
            L += ['REM SWAP %d %d (aproximado: el segundo sale donde estaba el primero si estaba aqui)' % tuple(p),
                  'IF PRESENT %s THEN' % self.obj(p[0]),
                  '  DESTROY %s' % self.obj(p[0]), '  CREATE %s' % self.obj(p[1]),
                  'ENDIF']
        elif c == 'SET':
            L.append('LET %s = 255' % self.flag(p[0]))
        elif c == 'CLEAR':
            L.append('LET %s = 0' % self.flag(p[0]))
        elif c in ('PLUS', 'MINUS'):
            if p[0] == FLAG_PUNTOS and c == 'PLUS':
                L.append('ADDSCORE %d' % p[1])
            else:
                f = self.flag(p[0])
                L.append('LET %s = %s %s %d' % (f, f, '+' if c == 'PLUS' else '-', p[1]))
        elif c == 'LET':
            if p[0] == FLAG_LOC:
                L.append('GOTO %s' % self.loc(p[1]))
            else:
                L.append('LET %s = %d' % (self.flag(p[0]), p[1]))
        elif c in ('ADD', 'SUB'):
            a, b = self.flag(p[0]), self.flag(p[1])
            L.append('LET %s = %s %s %s' % (b, b, '+' if c == 'ADD' else '-', a))
        elif c in ('PRINT', 'DPRINT'):
            L.append('PRINT "{%s}"' % self.flag(p[0]))
        elif c == 'NEWLINE':
            L.append('NEWLINE')
        elif c == 'SPACE':
            L.append('PRINT " "')
        elif c == 'CLS':
            L.append('CLS')
        elif c == 'ANYKEY':             # "pulsa una tecla" y la espera
            L += _prints(self.txt('SYS', 16)) + ['PAUSE 0']
        elif c == 'PAUSE':
            L.append('REM PAUSE %d' % p[0])
        elif c == 'END':
            L.append('END')
        elif c in ('DONE', 'NOTDONE'):
            L.append(fin)
        elif c == 'OK':
            L += _prints(self.txt('SYS', 15)) + [fin]
        elif c == 'PUTIN':
            L.append('PUTIN %s %s' % (self.obj(p[0]), self.obj(p[1])))
        elif c == 'TAKEOUT':
            L.append('TAKEOUT %s %s' % (self.obj(p[0]), self.obj(p[1])))
        elif c in ('AUTOG', 'AUTOD', 'AUTOW', 'AUTOR'):
            L.append('REM %s: lo hace solo el motor de Scriba' % c)
            if self.respuestas:         # lo que diga el motor ya cuenta
                L.append('LET %s = 0' % HECHO)
            return L, 'auto'
        else:
            return None, None
        return L, None

    # ---- una entrada (lista de condacts) -> lineas, anidando condiciones ----
    def entrada(self, cs, fin, ind, marca=False):
        """marca: apuntar en _HECHO, antes de la primera accion que se
        traduzca, que la entrada ha hecho algo (ver HECHO)."""
        out, abiertos, pad = [], 0, ind
        for c, indir, p in cs:
            if indir:
                self._cuenta(self.sin_equivalente, c + ' @')
                out.append(pad + 'REM %s @%s (indireccion)' % (c, p))
                continue
            if FLAG_LLEVA in [p[i] for i in LEE_FLAG.get(c, ()) if i < len(p)]:
                self.usa_lleva = True
                out.append(pad + 'CALL %s' % SUB_LLEVA)
            if c == '_MUEVE':           # MOVE 38: lo que diga el motor cuenta
                # (p[0]: las condiciones de delante ya son de movimiento)
                t = '' if p[0] else self._alguna('VERB', 0, self._movimiento())
                out += [pad + 'IF %s THEN' % t, pad + '  LET %s = 0' % HECHO,
                        pad + 'ENDIF'] if t else [pad + 'LET %s = 0' % HECHO]
                continue
            if c in ('_VERB', '_NOUN'):
                out.append(pad + 'IF %s %s THEN' % (
                    'VERB' if c == '_VERB' else 'NOUN1',
                    self.palabra(0 if c == '_VERB' else 2, p[0])))
                abiertos += 1
                pad += '  '
                continue
            if c in daad_ddb.CONDICIONES:
                t = self.cond(c, p)
                if t is None:
                    self._cuenta(self.sin_equivalente, c)
                    out.append(pad + 'REM %s %s (sin equivalente; se da por cierta)'
                               % (c, ' '.join(map(str, p))))
                    continue
                self._cuenta(self.ok, c)
                if t:
                    out.append(pad + 'IF %s THEN' % t)
                    abiertos += 1
                    pad += '  '
                continue
            if c == 'PROCESS':
                self._cuenta(self.ok, c)
                if marca:
                    out.append(pad + 'LET %s = 1' % HECHO)
                    marca = False
                out += self.subproceso(p[0], pad)
                continue
            lineas, tipo = self.accion(c, p, fin)
            if lineas is None:
                self._cuenta(self.sin_equivalente, c)
                out.append(pad + 'REM %s %s' % (c, ' '.join(map(str, p))))
                continue
            self._cuenta(self.ok, c)
            if marca and tipo != 'auto' and any(not l.startswith('REM') for l in lineas):
                out.append(pad + 'LET %s = 1' % HECHO)
                marca = False
            out += [pad + l for l in lineas]
        for _ in range(abiertos):
            pad = pad[:-2]
            out.append(pad + 'ENDIF')
        return out

    def cabecera(self, v, n):
        conds = []
        if v != 255:
            conds.append('VERB %s' % self.palabra(0, v))
        if n != 255:
            conds.append('NOUN1 %s' % self.palabra(2, n))
        return ' AND '.join(conds)

    def subproceso(self, n, pad):
        if self.niv >= 4 or n >= len(self.x.procesos):
            self._cuenta(self.sin_equivalente, 'PROCESS (anidado)')
            return [pad + 'REM PROCESS %d (demasiado anidado)' % n]
        self.niv += 1
        h = '_H%d' % self.niv
        self.vars.add(h)
        out = [pad + 'REM -- PROCESS %d --' % n, pad + 'LET %s = 0' % h]
        for v, nn, cs in self.x.procesos[n]:
            out.append(pad + 'IF %s = 0 THEN' % h)
            cab = self.cabecera(v, nn)
            p2 = pad + '  '
            if cab:
                out.append(p2 + 'IF %s THEN' % cab)
                p2 += '  '
            out += self.entrada(cs, 'LET %s = 1' % h, p2)
            if cab:
                out.append(pad + '  ENDIF')
            out.append(pad + 'ENDIF')
        self.niv -= 1
        return out

    def hojas(self, cs, prof=0):
        """Aplana las llamadas de cola: una entrada que es "condiciones +
        PROCESS n [+ DONE]" se convierte en una hoja por cada entrada del
        subproceso, con las condiciones del padre delante. Asi cada hoja es un
        bloque pequeno (el motor nativo limita un IF a 255 bytes) y no se
        copia el subproceso entero en cada sitio que lo llama.
        Devuelve [(condacts)], donde las condiciones de verbo/nombre del
        subproceso van como pseudo-condacts _VERB/_NOUN."""
        k = len(cs)
        cola_done = k >= 2 and cs[-1][0] == 'DONE' and cs[-2][0] == 'PROCESS'
        if cola_done:
            k -= 1
        if (prof < 6 and k >= 1 and cs[k - 1][0] == 'PROCESS' and not cs[k - 1][1]
                and all(c in daad_ddb.CONDICIONES and not i for c, i, _p in cs[:k - 1])
                and cs[k - 1][2][0] < len(self.x.procesos)):
            pre = list(cs[:k - 1])
            n = cs[k - 1][2][0]
            self._cuenta(self.ok, 'PROCESS')
            out = []
            for v, nn, sub in self.x.procesos[n]:
                cab = []
                if v != 255:
                    cab.append(('_VERB', False, [v]))
                if nn != 255:
                    cab.append(('_NOUN', False, [nn]))
                for h in self.hojas(sub, prof + 1):
                    out.append(pre + cab + h)
            if cola_done:                 # nada del subproceso caso: DONE igual
                out.append(pre + [('DONE', False, [])])
            return out
        return [list(cs)]

    def tabla(self, n, como_on):
        """Proceso n: como bloques ON (respuestas) o como IFs (por turno)."""
        out = []
        if n >= len(self.x.procesos):
            return out
        if como_on:
            self.respuestas = True
            tras_move = False
            for v, nn, cs in self.x.procesos[n]:
                for h in self.hojas(cs):
                    cab = 'ON %s %s' % (self.palabra(0, v) if v != 255 else '*',
                                        self.palabra(2, nn) if nn != 255 else '*')
                    k = next((i for i, (c, ind, p) in enumerate(h)
                              if c == 'MOVE' and not ind and p[0] == FLAG_LOC), None)
                    if k is not None:
                        # mover al jugador por las conexiones: lo hace el motor
                        # con las salidas de cada sala, despues de las
                        # respuestas; lo que sigue en la entrada es lo de
                        # despues de moverse, que tambien hace el motor
                        self._cuenta(self.ok, 'MOVE')
                        out += [cab, '  REM MOVE 38: mueve el motor de Scriba, '
                                'con las salidas de cada sala']
                        solo = self._solo_movimiento(h[:k], v)
                        out += self.entrada(h[:k] + [('_MUEVE', False, [solo])], 'MATCH', '  ')
                        out += ['ENDON', '']
                        tras_move = True
                        continue
                    if tras_move and self._solo_movimiento(h, v):
                        self._cuenta(self.aproximados, 'no se puede ir (lo dice el motor)')
                        out += ['REM (entrada de DAAD para cuando no se puede ir por '
                                'ahi: en Scriba lo dice el motor)', '']
                        continue
                    out.append(cab)
                    cuerpo = self.entrada(h, 'MATCH', '  ', self._marca(h))
                    if any('lo hace solo el motor' in l for l in cuerpo):
                        cuerpo = [l for l in cuerpo if l.strip() != 'MATCH']
                    out += cuerpo + ['ENDON', '']
            self.respuestas = False
            return out
        # por turno: las entradas en orden; DONE corta el resto del proceso
        self.vars.add('_H0')
        out.append('LET _H0 = 0')
        for v, nn, cs in self.x.procesos[n]:
            for h in self.hojas(cs):
                cab = []
                if v != 255:
                    cab.append(('_VERB', False, [v]))
                if nn != 255:
                    cab.append(('_NOUN', False, [nn]))
                out.append('IF _H0 = 0 THEN')
                out += self.entrada(cab + h, 'LET _H0 = 1', '  ')
                out.append('ENDIF')
        return out

    # ---- el juego ----
    def juego(self):
        x = self.x
        # vocabulario
        verbos, nombres = {}, {}
        grupos = {}
        for pal, num, tipo in x.vocabulario:
            grupos.setdefault((tipo, num), []).append(pal)
        for (tipo, num), pals in grupos.items():
            clave = self._clave(tipo, num)
            syn = [p.lower() for p in pals]
            if tipo == 0:               # dos con la misma clave: se juntan
                lst = verbos.setdefault(clave, [])
                lst += [s for s in syn if s not in lst]
            elif tipo == 2:
                lst = nombres.setdefault(clave, [])
                lst += [s for s in syn if s not in lst]
                if num <= ULTIMO_CONVERTIBLE:
                    verbos.setdefault(clave, syn)
        # direcciones -> verbos de Scriba
        def dir_de(num):
            for pal in [p.upper() for p, n, t in x.vocabulario if n == num and t in (0, 2)]:
                for d, nombres_d in DIRS.items():
                    if pal in nombres_d:
                        return d
            return None
        locs, extra = {}, []
        for i in range(x.nloc):
            texto = self.txt('LOC', i)
            nombre = texto.strip().split('\n')[0].split('.')[0][:40] if self.textos else '[LOC %d]' % i
            ex = {k: None for k in 'NSEOUD'}
            for pal, dest in x.conexiones[i]:
                d = dir_de(pal)
                if d and ex[d] is None:
                    ex[d] = self.loc(dest)
                else:
                    extra.append((self.palabra(0, pal), i, dest))
            locs[self.loc(i)] = {'name': nombre or 'Localizacion %d' % i,
                                 'description': texto, 'dark': False,
                                 'exits': ex, 'on_enter': []}
        objs = {}
        for i in range(x.nobj):
            noun, _adj = x.obj_pal[i]
            attr = x.obj_attr[i]
            objs[self.obj(i)] = {
                'name': self.txt('OBJ', i), 'noun': self.palabra(2, noun) if noun != 255 else '',
                'description': '', 'location': self.loc(x.ini[i]),
                'weight': attr & 0x3f, 'wearable': bool(attr & 0x40),
                'container': bool(attr & 0x80), 'openable': False,
                'light_source': i == 0, 'lit': i == 0, 'open': False,
                'locked': False, 'key': None, 'attributes': []}
        # logica
        self.vars.add(HECHO)
        resp = ['REM Importado de DAAD: proceso 0 (respuestas)', '',
                'REM %s: alguna entrada ha hecho algo; si es asi, al final no se '
                'dice "No puedes hacerlo" (como en DAAD)' % HECHO,
                'ON * *', '  LET %s = 0' % HECHO, 'ENDON', '']
        for pal, a, b in extra:
            resp += ['ON %s * *' % pal, '  IF AT %s THEN' % self.loc(a),
                     '    GOTO %s' % self.loc(b), '    DESC', '    MATCH',
                     '  ENDIF', 'ENDON', '']
        resp += self.tabla(0, True)
        resp += ['ON * *', '  IF %s <> 0 THEN' % HECHO, '    MATCH', '  ENDIF', 'ENDON']
        antes = ['REM Importado de DAAD: proceso 1'] + self.tabla(1, False)
        despues = ['REM Importado de DAAD: proceso 2'] + self.tabla(2, False)
        variables = {'_PUNTOS': 0, '_TURNOS': 0}
        for f in sorted(v for v in self.vars if isinstance(v, int)):
            variables['_F%d' % f] = 0
        for h in sorted(v for v in self.vars if isinstance(v, str)):
            variables[h] = 0
        mensajes = {}
        if self.textos:
            for k, clave in SISTEMA.items():
                if k < len(x.sistema) and x.sistema[k].strip():
                    mensajes[clave] = x.sistema[k].strip()
        inicio = ['REM importado de DAAD']
        if self.usa_lleva:
            inicio += ['', 'REM DAAD: el flag 1 es cuantos objetos se llevan (los '
                       'puestos no cuentan)', 'SUB %s' % SUB_LLEVA, '  LET _F1 = 0',
                       '  DOALL INVEN', '    LET _F1 = _F1 + 1', '  ENDDOALL', 'ENDSUB']
        meta = {'title': 'Importado de DAAD', 'author': '', 'version': '1.0',
                'language': x.idioma if x.idioma in ('es', 'en') else 'es',
                'start_location': '@l0', 'max_score': 0, 'start_message': ''}
        if mensajes:
            meta['mensajes'] = mensajes
        return {
            'metadata': meta, 'variables': variables,
            'vocabulary': {'verbs': verbos, 'nouns': nombres, 'prepositions': {}},
            'locations': locs, 'objects': objs, 'timers': {},
            'condacts': {'on_start': '\n'.join(inicio),
                         'responses': '\n'.join(resp),
                         'before_turn': '\n'.join(antes),
                         'after_turn': '\n'.join(despues), 'on_end': ''},
            'fx': [],
        }

    def informe(self):
        tot = lambda d: sum(d.values())
        return {
            'traducidos': tot(self.ok), 'aproximados': tot(self.aproximados),
            'sin_equivalente': tot(self.sin_equivalente),
            'detalle_aproximados': dict(sorted(self.aproximados.items(), key=lambda t: -t[1])),
            'detalle_sin_equivalente': dict(sorted(self.sin_equivalente.items(), key=lambda t: -t[1])),
            'variables': len(self.vars),
        }


def importa(ruta, base=None, textos=True):
    x = daad_ddb.lee(ruta, base)
    t = Traductor(x, textos)
    return t.juego(), t.informe(), x


def main():
    a = [s for s in sys.argv[1:] if not s.startswith('--')]
    if len(a) < 2:
        print(__doc__)
        sys.exit(2)
    base = None
    if '--base' in sys.argv:
        base = int(sys.argv[sys.argv.index('--base') + 1], 0)
    juego, inf, _x = importa(a[0], base, '--sin-textos' not in sys.argv)
    with io.open(a[1], 'w', encoding='utf-8') as f:
        yaml.safe_dump(juego, f, allow_unicode=True, sort_keys=False, width=100)
    for k, v in inf.items():
        print('%-24s %s' % (k, v))


if __name__ == '__main__':
    main()
