#!/usr/bin/env python3
"""
Scriba - interprete de aventuras conversacionales
Intérprete CLI para aventuras conversacionales en formato YAML (o JSON)

Uso:
  python interpreter.py ejemplo.yaml
  python interpreter.py ejemplo.json
"""

import copy
import json
import sys
import os
import argparse
import random
import re
import yaml
import textwrap
import paws_lang
import scriba_info

# Direcciones válidas y sus opuestos
DIRECTIONS = {
    'N': 'N', 'NORTE': 'N', 'NORTH': 'N',
    'S': 'S', 'SUR': 'S', 'SOUTH': 'S',
    'E': 'E', 'ESTE': 'E', 'EAST': 'E',
    'O': 'O', 'OESTE': 'O', 'WEST': 'O', 'W': 'O',
    'U': 'U', 'ARRIBA': 'U', 'UP': 'U', 'SUBIR': 'U',
    'D': 'D', 'ABAJO': 'D', 'DOWN': 'D', 'BAJAR': 'D'
}

DIR_NAMES = {
    'N': 'Norte', 'S': 'Sur', 'E': 'Este',
    'O': 'Oeste', 'U': 'Arriba', 'D': 'Abajo'
}

# Nombres de dirección por idioma (para la lista "Salidas:").
DIR_NAMES_L = {
    'es': {'N': 'Norte', 'S': 'Sur', 'E': 'Este', 'O': 'Oeste', 'U': 'Arriba', 'D': 'Abajo'},
    'en': {'N': 'North', 'S': 'South', 'E': 'East', 'O': 'West', 'U': 'Up', 'D': 'Down'},
    'pt': {'N': 'Norte', 'S': 'Sul', 'E': 'Este', 'O': 'Oeste', 'U': 'Acima', 'D': 'Abaixo'},
    'ca': {'N': 'Nord', 'S': 'Sud', 'E': 'Est', 'O': 'Oest', 'U': 'Amunt', 'D': 'Avall'},
    'fr': {'N': 'Nord', 'S': 'Sud', 'E': 'Est', 'O': 'Ouest', 'U': 'Haut', 'D': 'Bas'},
}

# Los nombres de las salidas salen del catalogo compartido de mensajes
# (dir_n..dir_d), que es de donde los saca tambien el motor nativo de Z80. Si no
# lo estuvieran, una traduccion hecha en el editor cambiaria el Spectrum y no el
# PC, que es como estaba hasta v2.53. La tabla de arriba se queda de ultimo
# recurso, por si se usa el interprete sin el catalogo al lado.
DIR_MID = {'N': 'dir_n', 'S': 'dir_s', 'E': 'dir_e',
           'O': 'dir_o', 'U': 'dir_u', 'D': 'dir_d'}
try:
    import mensajes as _mensajes
    _MSG_DEF = _mensajes.defaults()
except Exception:
    _MSG_DEF = {}

# Mensajes del sistema del INTÉRPRETE de PC por idioma (es/en/pt). El idioma sale
# de metadata['language']; metadata['mensajes'][id] (catálogo compartido) tiene
# prioridad si existe, así una traducción personalizada del editor vale también en
# PC. Placeholders: {o} objeto, {p} puntos, {max} máximo, {c} contenido, {k} llave,
# {dirs} salidas.
MSGS = {
    'no_entiendo_ayuda': ("No entiendo eso. Escribe AYUDA para ver los comandos.",
                          "I don't understand that. Type HELP for the commands.",
                          "Não percebo isso. Escreve AJUDA para ver os comandos."),
    # el de las ordenes que no se entienden: el del catalogo (no_entiendo), que
    # el autor cambia en el editor; no_entiendo_ayuda solo si el autor lo
    # escribe (Scriba no trae un verbo AYUDA de serie)
    'no_entiendo':    ("No entiendo eso.", "I don't understand that.", "Não percebo isso."),
    'no_hacer':       ("No puedes hacer eso.", "You can't do that.", "Não podes fazer isso."),
    'no_direccion':   ("No puedes ir en esa dirección.", "You can't go that way.", "Não podes ir nessa direção."),
    'pasa_tiempo':    ("Pasa el tiempo...", "Time passes...", "O tempo passa..."),
    'oscuro_total':   ("Está completamente oscuro. No puedes ver nada.",
                       "It's completely dark. You can't see anything.",
                       "Está completamente escuro. Não consegues ver nada."),
    'oscuro_ver':     ("Está demasiado oscuro para ver nada.", "It's too dark to see anything.", "Está escuro demais para ver."),
    'oscuro_hay':     ("Está demasiado oscuro para ver qué hay.", "It's too dark to see what's here.", "Está escuro demais para ver o que há."),
    'no_especial':    ("No ves nada especial.", "You see nothing special.", "Não vês nada de especial."),
    'no_ves_eso':     ("No ves eso aquí.", "You don't see that here.", "Não vês isso aqui."),
    'aqui_hay':       ("Aquí hay {o}.", "There is {o} here.", "Aqui está {o}."),
    'salidas':        ("Salidas: {dirs}", "Exits: {dirs}", "Saídas: {dirs}"),
    'sin_salidas':    ("No hay salidas visibles.", "There are no visible exits.", "Não há saídas visíveis."),
    'no_llevas_nada': ("No llevas nada.", "You aren't carrying anything.", "Não levas nada."),
    'llevas_cab':     ("Llevas:", "You are carrying:", "Levas:"),
    'contiene_inline':("(contiene: {c})", "(contains: {c})", "(contém: {c})"),
    'puesto_cab':     ("Llevas puesto:", "You are wearing:", "Vestes:"),
    'peso_inv':       ("Peso: {p}/{m}", "Weight: {p}/{m}", "Peso: {p}/{m}"),
    'ya_llevas':      ("Ya llevas {o}.", "You already have {o}.", "Já levas {o}."),
    'no_coger':       ("No puedes coger eso.", "You can't take that.", "Não podes apanhar isso."),
    'no_cabe_peso':   ("No puedes cargar tanto peso.", "You can't carry that much.", "Não podes carregar tanto peso."),
    'peso_max':       ("Llevas demasiado peso.", "You're carrying too much weight.", "Levas peso demais."),
    'coges':          ("Coges {o}.", "You take {o}.", "Apanhas {o}."),
    'nada_coger':     ("No ves nada que puedas coger aquí.", "You see nothing you can take here.", "Não vês nada que possas apanhar aqui."),
    'que_coger':      ("¿Qué quieres coger?", "What do you want to take?", "O que queres apanhar?"),
    'dejas':          ("Dejas {o}.", "You drop {o}.", "Largas {o}."),
    'nada_dejar':     ("No llevas nada que dejar.", "You have nothing to drop.", "Não levas nada para largar."),
    'que_dejar':      ("¿Qué quieres dejar?", "What do you want to drop?", "O que queres largar?"),
    'no_llevas_eso':  ("No llevas eso.", "You aren't carrying that.", "Não levas isso."),
    'contiene':       ("Contiene: {c}", "Contains: {c}", "Contém: {c}"),
    'vacio':          ("Está vacío.", "It's empty.", "Está vazio."),
    'que_poner':      ("¿Qué quieres ponerte?", "What do you want to wear?", "O que queres vestir?"),
    'no_inventario':  ("No llevas eso o no está en tu inventario.", "You don't have that in your inventory.", "Não tens isso no teu inventário."),
    'no_ponerte':     ("No puedes ponerte {o}.", "You can't wear {o}.", "Não podes vestir {o}."),
    'te_pones':       ("Te pones {o}.", "You put on {o}.", "Vestes {o}."),
    'que_quitar':     ("¿Qué quieres quitarte?", "What do you want to take off?", "O que queres tirar?"),
    'no_puesto':      ("No llevas puesto eso.", "You aren't wearing that.", "Não tens isso vestido."),
    'te_quitas':      ("Te quitas {o}.", "You take off {o}.", "Tiras {o}."),
    'que_abrir':      ("¿Qué quieres abrir?", "What do you want to open?", "O que queres abrir?"),
    'no_abrir':       ("No puedes abrir {o}.", "You can't open {o}.", "Não podes abrir {o}."),
    'ya_abierto':     ("Ya está abierto.", "It's already open.", "Já está aberto."),
    'abres_con':      ("Abres {o} con {k}.", "You open {o} with {k}.", "Abres {o} com {k}."),
    'cerrado_llave':  ("Está cerrado con llave.", "It's locked.", "Está trancado."),
    'abres':          ("Abres {o}.", "You open {o}.", "Abres {o}."),
    'dentro_hay':     ("Dentro hay: {c}.", "Inside there is: {c}.", "Lá dentro há: {c}."),
    'que_cerrar':     ("¿Qué quieres cerrar?", "What do you want to close?", "O que queres fechar?"),
    'no_cerrar':      ("No puedes cerrar {o}.", "You can't close {o}.", "Não podes fechar {o}."),
    'ya_cerrado':     ("Ya está cerrado.", "It's already closed.", "Já está fechado."),
    'cierras':        ("Cierras {o}.", "You close {o}.", "Fechas {o}."),
    'que_meter':      ("¿Qué quieres meter?", "What do you want to put?", "O que queres pôr?"),
    'donde_meter':    ("¿Dónde quieres meterlo?", "Where do you want to put it?", "Onde queres pô-lo?"),
    'primero_coger':  ("Primero tienes que coger {o}.", "You need to take {o} first.", "Primeiro tens de apanhar {o}."),
    'no_meter_si':    ("No puedes meter algo dentro de sí mismo.", "You can't put something inside itself.", "Não podes pôr algo dentro de si mesmo."),
    'no_contenedor_p':("No puedes meter nada en {o}.", "You can't put anything in {o}.", "Não podes pôr nada em {o}."),
    'cont_cerrado':   ("{o} está cerrado.", "{o} is closed.", "{o} está fechado."),
    'no_cabe':        ("No cabe en {o}.", "It doesn't fit in {o}.", "Não cabe em {o}."),
    'metes':          ("Metes {o} en {c}.", "You put {o} in {c}.", "Pões {o} em {c}."),
    'que_sacar':      ("¿Qué quieres sacar?", "What do you want to take out?", "O que queres tirar?"),
    'no_dentro':      ("No está en ningún contenedor.", "It's not in any container.", "Não está em nenhum recipiente."),
    'peso_sacar':     ("Llevarías demasiado peso.", "You'd be carrying too much.", "Ficarias com peso demais."),
    'sacas':          ("Sacas {o} de {c}.", "You take {o} out of {c}.", "Tiras {o} de {c}."),
    'puntos_mas':     ("[+{n} puntos]", "[+{n} points]", "[+{n} pontos]"),
    'puntuacion':     ("Puntuación: {p}/{max}", "Score: {p}/{max}", "Pontuação: {p}/{max}"),
    'fin_juego':      ("FIN DEL JUEGO - Puntuación: {p}/{max}", "GAME OVER - Score: {p}/{max}", "FIM DO JOGO - Pontuação: {p}/{max}"),
    'abandonar':      ("¿Seguro que quieres abandonar la aventura? (s/n)", "Are you sure you want to quit the adventure? (y/n)", "Tens a certeza que queres abandonar a aventura? (s/n)"),
    'hasta_luego':    ("¡Hasta luego!", "See you later!", "Até logo!"),
    'pulsa_enter':    ("[Pulsa ENTER]", "[Press ENTER]", "[Prima ENTER]"),
    'grabada':        ("Partida grabada.", "Game saved.", "Jogo gravado."),
    'recuperada':     ("Partida recuperada.", "Game restored.", "Jogo recuperado."),
    'sin_grabar':     ("No hay ninguna partida grabada.", "There is no saved game.",
                       "Não há nenhum jogo gravado."),
    'otra_partida':   ("Pulsa ENTER para jugar otra vez.", "Press ENTER to play again.",
                       "Prima ENTER para jogar outra vez."),
    'fin_aventura':   ("¡Hasta la próxima aventura!", "Until the next adventure!", "Até à próxima aventura!"),
}

# Catalan y frances (columnas 4 y 5) de los mensajes que solo usa el
# interprete de PC. Los del catalogo comun (mensajes.py) los trae la
# traduccion del juego en metadata['mensajes'], y los que falten aqui salen en
# espanol. En frances, de usted (vous), como es costumbre en sus aventuras.
MSGS_CA_FR = {
    'no_entiendo_ayuda': ("No ho entenc. Escriu AJUDA per veure les ordres.",
                          "Je ne comprends pas. Tapez AIDE pour voir les commandes."),
    'no_entiendo':     ("No ho entenc.", "Je ne comprends pas."),
    'pasa_tiempo':     ("Passa el temps...", "Le temps passe..."),
    'sin_salidas':     ("No hi ha sortides visibles.", "Aucune sortie visible."),
    'contiene_inline': ("(conté: {c})", "(contient : {c})"),
    'puesto_cab':      ("Portes posat:", "Vous portez :"),
    'peso_inv':        ("Pes: {p}/{m}", "Poids : {p}/{m}"),
    'no_cabe_peso':    ("No pots carregar tant de pes.", "Vous ne pouvez pas porter autant de poids."),
    'contiene':        ("Conté: {c}", "Contient : {c}"),
    'vacio':           ("És buit.", "C'est vide."),
    'que_poner':       ("Què et vols posar?", "Que voulez-vous mettre ?"),
    'no_inventario':   ("No portes això o no és a l'inventari.",
                        "Vous n'avez pas cela ou ce n'est pas dans votre inventaire."),
    'que_quitar':      ("Què et vols treure?", "Que voulez-vous enlever ?"),
    'que_abrir':       ("Què vols obrir?", "Que voulez-vous ouvrir ?"),
    'abres':           ("Obres {o}.", "Vous ouvrez {o}."),
    'dentro_hay':      ("A dins hi ha: {c}.", "À l'intérieur, il y a : {c}."),
    'que_cerrar':      ("Què vols tancar?", "Que voulez-vous fermer ?"),
    'no_cerrar':       ("No pots tancar {o}.", "Vous ne pouvez pas fermer {o}."),
    'cierras':         ("Tanques {o}.", "Vous fermez {o}."),
    'que_meter':       ("Què vols ficar?", "Que voulez-vous mettre ?"),
    'donde_meter':     ("On ho vols ficar?", "Où voulez-vous le mettre ?"),
    'primero_coger':   ("Primer has d'agafar {o}.", "Vous devez d'abord prendre {o}."),
    'no_meter_si':     ("No pots ficar una cosa dins de si mateixa.",
                        "Vous ne pouvez pas mettre une chose dans elle-même."),
    'no_contenedor_p': ("No pots ficar res a {o}.", "Vous ne pouvez rien mettre dans {o}."),
    'cont_cerrado':    ("{o} està tancat.", "{o} est fermé."),
    'no_cabe':         ("No hi cap a {o}.", "Cela ne rentre pas dans {o}."),
    'que_sacar':       ("Què vols treure?", "Que voulez-vous sortir ?"),
    'no_dentro':       ("No és dins de cap contenidor.", "Ce n'est dans aucun contenant."),
    'peso_sacar':      ("Portaries massa pes.", "Vous porteriez trop de poids."),
    'abandonar':       ("Segur que vols abandonar l'aventura? (s/n)",
                        "Voulez-vous vraiment abandonner l'aventure ? (o/n)"),
    'hasta_luego':     ("Fins aviat!", "À bientôt !"),
    'pulsa_enter':     ("[Prem ENTER]", "[Appuyez sur ENTRÉE]"),
    'otra_partida':    ("Prem ENTER per tornar a jugar.", "Appuyez sur ENTRÉE pour rejouer."),
    'fin_aventura':    ("Fins a la propera aventura!", "À la prochaine aventure !"),
}
for _k, (_ca, _fr) in MSGS_CA_FR.items():
    MSGS[_k] = tuple(MSGS[_k][:3]) + (_ca, _fr)

# Verbos de dirección (completos y truncados a 5) → forma canónica corta.
# Se usa tanto al construir el vocabulario como al casar responses legacy.
DIR_VERB_CANON = {
    'NORTE': 'N', 'NORTH': 'N',
    'SUR': 'S', 'SOUTH': 'S',
    'ESTE': 'E', 'EAST': 'E',
    'OESTE': 'O', 'WEST': 'O',
    'ARRIBA': 'U', 'ARRIB': 'U', 'UP': 'U', 'SUBIR': 'U',
    'ABAJO': 'D', 'DOWN': 'D', 'BAJAR': 'D',
}



# ─── VOCABULARIO PREDEFINIDO (constantes de handle_builtin) ─────────────────
# Las claves se truncan a 5 letras para obtener el canonical que usa handle_builtin.
# Estos verbos se inyectan automáticamente en todos los juegos.

BUILTIN_VERBS = {
    'examinar':   ['examinar', 'mirar', 'ver', 'observar', 'ex'],
    'coger':      ['coger', 'tomar', 'agarrar', 'recoger'],
    'dejar':      ['dejar', 'soltar', 'depositar'],
    'poner':      ['ponerse', 'vestir', 'equipar'],       # canonical: PONER
    'quita':      ['quitarse', 'desvestir', 'quitar'],    # canonical: QUITA
    'meter':      ['meter', 'introducir', 'insertar'],
    'sacar':      ['sacar', 'extraer'],
    'inventario': ['inventario', 'inv', 'i'],             # canonical: INVEN
    'punt':       ['puntos', 'puntuacion', 'score'],      # canonical: PUNT
    'salidas':    ['salidas', 'salida', 'salir', 'exits', 'exit'],   # canonical: SALID
    'acabar':     ['acabar', 'abandonar', 'fin', 'quit'],     # canonical: ACABA
    'abrir':      ['abrir', 'abre'],
    'cerrar':     ['cerrar', 'cierra'],                   # canonical: CERRA
}

BUILTIN_PREPS = {
    'en':     ['en', 'dentro', 'interior'],
    'con':    ['con'],
    'a':      ['a', 'al', 'hacia'],
    'de':     ['de', 'del', 'desde'],
    'sobre':  ['sobre', 'encima'],
    'bajo':   ['bajo', 'debajo'],
    'para':   ['para'],
    'entre':  ['entre'],
    'sin':    ['sin'],
}


def _corta5(lst):
    """Recorta cada palabra a 5 letras y quita duplicados (como vocab_base/motor)."""
    out, vistos = [], set()
    for w in lst:
        w5 = str(w)[:5]
        k = w5.lower()
        if k in vistos:
            continue
        vistos.add(k)
        out.append(w5)
    return out


# Claves Y sinónimos de serie recortados a 5 letras (inventario->inven,
# agarrar->agarr, observar->obser...), igual que hace el motor al compilar; asi
# lo que ve el editor coincide. Si dos claves colisionan al recortar, se fusionan
# sus sinónimos.
def _corta5_dict(d):
    out = {}
    for k, v in d.items():
        k5 = str(k)[:5]
        out[k5] = _corta5(out.get(k5, []) + list(v))
    return out

BUILTIN_VERBS = _corta5_dict(BUILTIN_VERBS)
BUILTIN_PREPS = _corta5_dict(BUILTIN_PREPS)

# Variables de sistema. En el YAML/editor van con prefijo '_' (como el resto),
# pero el motor interno las usa por su nombre fijo sin prefijo. norm_var() le
# quita el '_' inicial SOLO a estas cuatro (el export ZX ya hace lo mismo al
# eliminar los no-alfanuméricos en _vname).
_SYS_VARS = ('PUNTOS', 'TURNOS', 'LLEVAR_MAX', 'PESO_ACT')

def norm_var(name):
    n = str(name)
    if n[:1] == '_' and n[1:].upper() in _SYS_VARS:
        return n[1:].upper()
    return n

# Ubicaciones especiales (forma que escribe el autor) -> forma interna del motor.
# Únicas válidas: @INVEN, @ONME, @NOWHERE.
_SPECIAL_LOC = {'@INVEN': 'INVEN', '@ONME': 'PUESTO', '@NOWHERE': 'NADA'}

def norm_loc(loc):
    """Ubicación especial escrita con @ (@INVEN/@ONME/@NOWHERE) -> forma interna.
    Insensible a mayúsculas. Localizaciones reales (@loc) y contenedores (#obj) se
    dejan intactos (con su caja original)."""
    return _SPECIAL_LOC.get(str(loc).upper(), loc)

# ─── LENGUAJE BASIC PARA CONDACTS ────────────────────────────────────────────

class PAWSBasic:
    """
    Intérprete del mini-lenguaje BASIC para condacts PAWS.

    Sintaxis:
        [num] REM comentario
        [num] IF condicion THEN
        [num]   comandos...
        [num] ELSE
        [num]   comandos...
        [num] ENDIF

    Condiciones: AT loc, NOTAT loc, CARRIED obj, NOTCARR obj, PRESENT obj,
                 ABSENT obj, WORN obj, ISAT obj loc, DARK, CHANCE pct,
                 TIMER id val, NOT <cond>
                 Expresiones: VAR=0, VAR>5, VAR!=0, VAR>=10, NOT(VAR=0)

    Comandos: PRINT "texto", LET var = expr, ADDSCORE n, GOTO loc,
              GET obj, DROP obj, CREATE obj loc, DESTROY obj,
              PUTIN obj contenedor, LIT obj, UNLIT obj,
              TIMER_START id, TIMER_STOP id, TIMER_RESET id,
              DESC, SCORE, END, QUIT
    """

    def __init__(self, interp):
        self.interp = interp
        self.lines = []
        self.pos = 0
        self._stop = False
        # Las palabras del turno (las que ha dejado _partida tras analizar la
        # orden): before_turn, los temporizadores y after_turn tambien las ven,
        # como en las maquinas. Las respuestas las ponen ellas mismas.
        (self._current_verb, self._current_noun1,
         self._current_noun2) = getattr(interp, '_palabras', None) or (None, None, None)
        # Hook de debug: callable(line_text, condition_result=None) o None
        self.pre_exec_hook = None
        # Subrutinas: RETURN acaba este script (el de la SUB) y _depth cuenta
        # las llamadas CALL que hay por encima
        self._ret = False
        self._depth = 0
        # DOALL: el objeto de la vuelta en curso (#DOALL) y cuantos hay en
        # marcha, uno dentro de otro
        self._doall = None
        self._doall_depth = 0

    def run(self, script):
        """Ejecuta un script BASIC (string o lista de strings)."""
        if isinstance(script, list):
            raw = script
        else:
            raw = script.split('\n')

        self.lines = []
        for line in raw:
            line = line.strip()
            if not line:
                continue
            # Quitar número de línea opcional
            parts = line.split(None, 1)
            if parts[0].isdigit():
                code = parts[1].strip() if len(parts) > 1 else ''
            else:
                code = line
            if code:
                self.lines.append(code)

        self.pos = 0
        try:
            self._run_block()
        except Exception as e:
            # Un script malformado no debe tumbar la partida
            print(f"[Error en script BASIC: {e}]")

    # ── Ejecución de bloques ─────────────────────────────────────────────────

    def _run_block(self):
        """Ejecuta líneas hasta ELSE, ENDIF, ENDON o fin de script."""
        while self.pos < len(self.lines) and self.interp.running and not self._stop \
                and not self._ret:
            line = self.lines[self.pos]
            if self._doall:                # #DOALL es el objeto de esta vuelta
                line = _RE_DOALL.sub(lambda m: self._doall, line)
            upper = line.upper().strip()

            if upper in ('ENDIF', 'ELSE', 'ENDON'):
                return  # el padre leerá este token

            self.pos += 1

            # DOALL destino ... ENDDOALL: el cuerpo, una vez por objeto
            primera = upper.split()[0] if upper.split() else ''
            if primera == 'DOALL':
                if self.pre_exec_hook:
                    self.pre_exec_hook(line, None)
                cuerpo, fin = self._gather_doall()
                partes = line.split()
                self._doall_run(partes[1] if len(partes) > 1 else '', cuerpo)
                self.pos = fin
                continue
            if primera == 'ENDDOALL':
                continue

            # SUB nombre ... ENDSUB: se define, no se ejecuta (CALL la llama)
            if paws_lang.es_sub(line):
                while self.pos < len(self.lines) and not paws_lang.es_endsub(self.lines[self.pos]):
                    self.pos += 1
                self.pos += 1
                continue

            if upper == 'REM' or upper.startswith('REM '):
                if self.pre_exec_hook:
                    self.pre_exec_hook(line, None)
                continue
            elif upper.startswith('IF ') and ' THEN' in upper:
                then_idx = upper.rfind(' THEN')
                cond_str = line[3:then_idx].strip()
                cond_result = self._eval_condition(cond_str)
                if self.pre_exec_hook:
                    self.pre_exec_hook(line, cond_result)
                # ejecutar el bloque IF directamente ya evaluado
                if cond_result:
                    self._run_block()
                    if self.pos < len(self.lines):
                        upper2 = self.lines[self.pos].upper().strip()
                        self.pos += 1
                        if upper2 == 'ELSE':
                            self._skip_to_endif()
                else:
                    self._skip_to_else_or_endif()
                    if self.pos < len(self.lines):
                        upper2 = self.lines[self.pos].upper().strip()
                        self.pos += 1
                        if upper2 == 'ELSE':
                            self._run_block()
                            if self.pos < len(self.lines) and \
                               self.lines[self.pos].upper().strip() == 'ENDIF':
                                self.pos += 1
            elif upper.startswith('ON '):
                on_match = self._eval_on_match(line)
                if self.pre_exec_hook:
                    self.pre_exec_hook(line, on_match)
                self._execute_on(line)
            else:
                if self.pre_exec_hook:
                    self.pre_exec_hook(line, None)
                self._execute_statement(line)

    def _gather_doall(self):
        """Las lineas del cuerpo del DOALL que empieza en self.pos (con los
        DOALL de dentro) y el indice detras de su ENDDOALL."""
        depth, i, cuerpo = 0, self.pos, []
        while i < len(self.lines):
            w = (self.lines[i].strip().split() or [''])[0].upper()
            if w == 'DOALL':
                depth += 1
            elif w == 'ENDDOALL':
                if depth == 0:
                    return cuerpo, i + 1
                depth -= 1
            cuerpo.append(self.lines[i])
            i += 1
        return cuerpo, i

    def _doall_run(self, dest, cuerpo):
        """Ejecuta el cuerpo una vez por cada objeto que este en el destino
        (@sala, INVEN, PUESTO, NADA, AQUI o #contenedor), en el orden del juego.
        Se mira al llegar a cada objeto: lo que el cuerpo mueva cuenta ya, como
        en las maquinas (c_doall)."""
        interp = self.interp
        if self._doall_depth >= paws_lang.DOALL_MAX:
            print(f"[BASIC: DOALL {dest}: más de {paws_lang.DOALL_MAX} uno dentro "
                  f"de otro; no se hace]")
            return
        guarda = (self.lines, self.pos, self._doall)
        self._doall_depth += 1
        try:
            for oid in list(interp.objects):
                if self._stop or self._ret or not interp.running:
                    break
                if not interp.obj_isat(oid, dest):
                    continue
                self.lines, self.pos, self._doall = cuerpo, 0, oid
                self._run_block()
        finally:
            self.lines, self.pos, self._doall = guarda
            self._doall_depth -= 1

    def _skip_to_else_or_endif(self):
        """Salta hasta ELSE o ENDIF al nivel actual (IFs anidados aumentan nivel)."""
        depth = 0
        while self.pos < len(self.lines):
            upper = self.lines[self.pos].upper().strip()
            if upper.startswith('IF ') and ' THEN' in upper:
                depth += 1
            elif upper == 'ENDIF':
                if depth == 0:
                    return
                depth -= 1
            elif upper == 'ELSE' and depth == 0:
                return
            self.pos += 1

    def _skip_to_endif(self):
        """Salta hasta el ENDIF de cierre (manejando IFs anidados)."""
        depth = 0
        while self.pos < len(self.lines):
            upper = self.lines[self.pos].upper().strip()
            if upper.startswith('IF ') and ' THEN' in upper:
                depth += 1
            elif upper == 'ENDIF':
                if depth == 0:
                    self.pos += 1
                    return
                depth -= 1
            self.pos += 1
    # ── ON / ENDON / MATCH ──────────────────────────────────────────────────

    def _canon_slot(self, slot, verbo=False):
        """Normaliza los tokens de un hueco ON a la forma canónica de 5 letras
        que produce el parser (p.ej. 'puerta'->'PUERT', 'norte'->'N'), igual que
        el motor compilado. '*' y '_' se dejan intactos. Sin esto, un token de
        más de 5 letras (como 'puerta') nunca casaría con el canónico 'PUERT'.
        verbo=True es el hueco del verbo: una palabra que es verbo y nombre a
        la vez vale ahí por el verbo, como en nativecc.vocab_id."""
        if slot in ('*', '_'):
            return slot
        vl = getattr(self.interp, 'vocab_lookup', {}) or {}
        amb = getattr(self.interp, '_ambos', {}) if verbo else {}
        objs = getattr(self.interp, 'objects', {}) or {}
        id_ci = {oid.upper(): oid for oid in objs}
        out = []
        for tok in slot:
            # ID de objeto (empieza por '#'): se resuelve a su Noun canónico,
            # de modo que 'ON cavar #arena' equivale a 'ON cavar arena'.
            if tok.startswith('#') and tok in id_ci:
                out.append((objs[id_ci[tok]].get('noun') or '')[:5].upper())
                continue
            c5 = tok[:5].upper()
            if c5 == 'SALIR' and getattr(self.interp, 'legado_salir', False):
                out.append('ACABA')
                continue
            if c5 in amb:
                out.append(amb[c5][0])
                continue
            entry = vl.get(c5)
            out.append(entry[1] if entry else c5)
        return out

    def _eval_on_match(self, line):
        """¿El bloque ON casa con el verbo/nombres del turno? Cada hueco admite
        palabra, * (cualquiera), _ (ninguno) o alternativas (A OR B)."""
        rest = line.split(None, 1)
        rest = rest[1] if len(rest) > 1 else ''
        s = [self._canon_slot(x, i == 0)
             for i, x in enumerate(paws_lang.parse_on(rest))]
        return (paws_lang.on_slot_matches(s[0], self._current_verb) and
                paws_lang.on_slot_matches(s[1], self._current_noun1) and
                paws_lang.on_slot_matches(s[2], self._current_noun2))

    def _execute_on(self, line):
        """
        Ejecuta un bloque ON verbo [nombre1 [nombre2]] ... ENDON.
        Cada hueco: palabra, * (cualquiera), _ (ninguno) o (A OR B) alternativas.
        MATCH dentro del bloque detiene el script (handled).

        Se admiten VARIAS cabeceras ON consecutivas compartiendo un mismo cuerpo:
            ON abrir _puerta _llave
            ON usar _llave _puerta
              ... cuerpo ...
            ENDON
        El cuerpo se ejecuta si casa CUALQUIERA de las cabeceras (OR).
        """
        matched = self._eval_on_match(line)
        # Consumir cabeceras ON consecutivas adicionales (comparten cuerpo).
        while self.pos < len(self.lines) and \
                self.lines[self.pos].upper().strip().startswith('ON '):
            hdr = self.lines[self.pos]
            self.pos += 1
            m = self._eval_on_match(hdr)
            if self.pre_exec_hook:
                self.pre_exec_hook(hdr, m)
            matched = matched or m
        if matched:
            self._run_block()                    # ejecuta cuerpo hasta ENDON
            if self.pos < len(self.lines) and self.lines[self.pos].upper().strip() == 'ENDON':
                self.pos += 1                    # consume ENDON
        else:
            self._skip_to_endon()                # salta bloque

    def _skip_to_endon(self):
        """Salta hasta ENDON al nivel actual."""
        depth = 0
        while self.pos < len(self.lines):
            upper = self.lines[self.pos].upper().strip()
            if upper.startswith('ON '):
                depth += 1
            elif upper == 'ENDON':
                if depth == 0:
                    self.pos += 1
                    return
                depth -= 1
            self.pos += 1

    # ── Evaluación de condiciones ────────────────────────────────────────────

    # La gramática de condiciones y expresiones vive ahora en paws_lang
    # (parser único compartido con el compilador y el export al Spectrum).

    def _predicate(self, name, args):
        """Resuelve una condición-palabra-clave. VERB/NOUN1/NOUN2 acceden al
        estado del parser (verbo/nombres del turno); el resto se delega a
        interp.check_condition (AT, CARRIED, ISAT, DARK, CHANCE, TIMER...)."""
        # La palabra del autor se compara en su forma canónica, como en los
        # ON: VERB EXAMINAR = VERB EXAMI, NOUN1 #arena = el nombre de la arena.
        # '_' es "ninguna" (VERB _: PARSE de una orden sin verbo).
        if name in ('VERB', 'NOUN1', 'NOUN2'):
            pattern = args[0].upper() if args else '*'
            actual = {'VERB': self._current_verb, 'NOUN1': self._current_noun1,
                      'NOUN2': self._current_noun2}[name]
            if pattern == '*':
                return True
            if pattern == '_':
                return actual is None
            return actual is not None and actual == self._canon_slot(
                [pattern], name == 'VERB')[0]
        return self.interp.check_condition({"condition": name, "args": args})

    def _getvar(self, n):
        """Resuelve un identificador en una expresión: '#objeto.propiedad' lee la
        propiedad; '#objeto' suelto, '@loc' e INVEN/PUESTO/NADA se devuelven como
        su id (para comparar con #obj.isat); el resto es una variable."""
        if not n:
            return 0
        if n[0] == '#':
            return self.interp.obj_prop(n) if '.' in n else n
        if n[0] == '@' and n.upper() != '@AQUI':
            return norm_loc(n)   # @INVEN/@ONME/@NOWHERE -> forma interna; @loc intacto
        # los destinos sin arroba, como en las maquinas (#obj.isat = INVEN), y
        # AQUI, la sala del jugador
        u = n.upper()
        if u in ('INVEN', 'PUESTO', 'NADA'):
            return u
        if u in ('AQUI', '@AQUI'):
            return self.interp.player_location
        return self.interp.variables.get(norm_var(n), 0)

    def _eval_condition(self, cond_str):
        """Evalúa una condición con el parser compartido (paws_lang):
        AND/OR/NOT, paréntesis, comparaciones con expresiones aritméticas
        completas y las condiciones-palabra-clave PAWS. Un error de sintaxis
        no tumba la partida (avisa y devuelve False)."""
        try:
            return paws_lang.eval_condition(
                paws_lang.parse_condition(cond_str),
                self._getvar,
                self._predicate)
        except paws_lang.ParseError as e:
            print(f"[Error de sintaxis en condición '{cond_str}': {e}]")
            return False

    # ── Evaluación de expresiones ────────────────────────────────────────────

    def _eval_expr(self, expr):
        """Evalúa una expresión aritmética con el parser compartido
        (paws_lang): números, variables, + - * / MOD, paréntesis y menos
        unario con precedencia correcta."""
        try:
            return paws_lang.eval_expr(
                paws_lang.parse_expr(expr),
                self._getvar)
        except paws_lang.ParseError as e:
            print(f"[Error de sintaxis en expresión '{expr}': {e}]")
            return 0

    def _extract_str(self, s):
        """Quita comillas de un string si las tiene."""
        s = s.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
            return s[1:-1]
        return s

    def _format_str(self, s):
        """
        Extrae el string y sustituye {VARIABLE} por su valor.
        Ejemplo: PRINT "Llevas {TURNOS} turnos y {PUNTOS} puntos"
        """
        text = self._extract_str(s)
        def replace(m):
            # las del sistema (_PUNTOS, _LLEVAR_MAX...) se guardan sin el
            # guion bajo: sin norm_var salian siempre a 0
            name = m.group(1)
            return str(self.interp.variables.get(norm_var(name), 0))
        # {#objeto}: su nombre (con DOALL, PRINT "Llevas {#DOALL}.")
        def nombre(m):
            oid = self.interp.resolve_obj(m.group(1))
            obj = self.interp.objects.get(oid)
            return str(obj.get('name') or '') if obj else m.group(0)
        if self._doall:
            text = _RE_DOALL.sub(lambda m: self._doall, text)
        text = re.sub(r'\{(#[A-Za-z0-9_]+)\}', nombre, text)
        return re.sub(r'\{([A-Z_][A-Z0-9_]*)\}', replace, text)

    # ── Ejecución de comandos ────────────────────────────────────────────────

    def _execute_statement(self, line):
        """Ejecuta un comando BASIC."""
        interp = self.interp
        parts = line.strip().split(None, 1)
        if not parts:
            return
        cmd = parts[0].upper()
        rest = parts[1].strip() if len(parts) > 1 else ''

        if cmd in ('PRINT', 'PRINTLN'):
            msg = self._format_str(rest)
            if '\n' in msg:
                print(msg)
            else:
                print(textwrap.fill(msg, width=76))

        elif cmd == 'LET':
            if '=' in rest:
                lhs, rhs = rest.split('=', 1)
                lhs = lhs.strip()
                val = self._eval_expr(rhs)
                if lhs.startswith('#'):        # LET #objeto.propiedad = valor
                    interp.set_obj_prop(lhs, val)
                else:
                    interp.variables[norm_var(lhs)] = val

        elif cmd == 'ADDSCORE':
            try:
                n = int(rest.strip())
                interp.variables['PUNTOS'] = interp.variables.get('PUNTOS', 0) + n
                print(self.interp._t('puntos_mas', n=n))
            except ValueError:
                pass

        elif cmd == 'GOTO':
            # Por diseño NO describe la localización (los juegos existentes
            # hacen GOTO + DESC explícito). Usa DESC para mostrarla.
            loc_id = rest.strip()
            if loc_id in interp.locations:
                interp.player_location = loc_id
                interp.execute_condact_blocks(
                    interp.locations[loc_id].get('on_enter', []))

        elif cmd == 'DESC':
            interp.describe_location()

        elif cmd == 'SCORE':
            interp.execute_action({"action": "SCORE", "args": []})

        elif cmd == 'END':
            interp.execute_action({"action": "END", "args": []})

        elif cmd == 'MATCH':
            self._stop = True          # respuesta manejada, no seguir ON blocks

        elif cmd == 'CALL':
            self._call(rest.split()[0] if rest.split() else '')

        elif cmd == 'RETURN':
            self._ret = True           # sale de la subrutina (ver _call)

        elif cmd == 'PARSE':
            # la orden del jugador pasa a ser la frase: VERB, NOUN1 y NOUN2
            # son los suyos durante el resto de este script
            o = getattr(interp, 'orden', None)
            if o is None:
                v = n1 = n2 = None
            else:
                v, n1, n2 = interp.parse(o, orden=False)
            self._current_verb, self._current_noun1, self._current_noun2 = v, n1, n2

        elif cmd == 'QUIT':
            interp.running = False

        elif cmd == 'NEWLINE':
            print()

        elif cmd == 'CLS':
            interp.pantalla = None         # el CLS se lleva la pantalla suelta

        elif cmd in ('BEEP', 'BORDER', 'PAUSE', 'INK', 'PAPER', 'BRIGHT',
                     'FLASH', 'INVERSE'):
            pass   # comandos ZX BASIC literales: solo en la exportacion a Spectrum

        elif cmd == 'PLAY':
            interp.play_fx(rest.strip())   # efecto de sonido (FX)

        elif cmd == 'SAMPLE':
            interp.play_sample(rest.strip())   # muestra digitalizada

        elif cmd == 'SCR':
            # pantalla suelta (SCR nombre) o reasignada a una sala (SCR @sala
            # nombre): en el PC se ensena en el panel de imagen, con el fichero
            # de img/Original que tenga ese nombre
            import capabilities
            args = rest.split()
            sala, nombre = capabilities.partes_scr(
                args[0] if args else '', ' '.join(args[1:]) if len(args) > 1 else '')
            if sala is None:
                interp.pantalla = nombre or None
            elif nombre:
                interp.loc_pantalla[sala] = nombre

        elif cmd in ('GET', 'DROP', 'LIT', 'UNLIT', 'OPEN', 'CLOSE',
                     'LOCK', 'UNLOCK', 'DESTROY', 'WEAR', 'REMOVE'):
            interp.execute_action({"action": cmd, "args": [rest.strip()]})

        elif cmd in ('TIMER_START', 'TIMER_STOP', 'TIMER_RESET'):
            interp.execute_action({"action": cmd, "args": [rest.strip()]})

        elif cmd in ('CREATE', 'PUTIN', 'TAKEOUT', 'PUT'):
            args = rest.split()
            # AQUI: la sala del jugador
            if cmd in ('CREATE', 'PUT') and len(args) > 1 and args[1].upper() in ('AQUI', '@AQUI'):
                args[1] = interp.player_location
            interp.execute_action({"action": cmd, "args": args[:2]})

        else:
            # Antes se ignoraba en silencio; avisar ayuda a depurar el juego
            print(f"[BASIC: comando desconocido '{cmd}']")

    def _call(self, nombre):
        """CALL nombre: ejecuta el cuerpo de SUB nombre ... ENDSUB con el mismo
        verbo y nombres del turno. MATCH dentro de la subrutina corta también a
        quien la llamó (como en las máquinas); RETURN solo a ella."""
        cuerpo = self.interp.subrutinas().get(nombre.upper())
        if cuerpo is None:
            print(f"[BASIC: no hay ninguna SUB '{nombre}']")
            return
        if self._depth >= paws_lang.CALL_MAX:
            # las máquinas tampoco la hacen: su pila de llamadas no da más
            print(f"[BASIC: CALL {nombre}: más de {paws_lang.CALL_MAX} "
                  f"llamadas una dentro de otra; no se hace]")
            return
        sub = PAWSBasic(self.interp)
        sub._current_verb = self._current_verb
        sub._current_noun1 = self._current_noun1
        sub._current_noun2 = self._current_noun2
        sub.pre_exec_hook = self.pre_exec_hook
        sub._depth = self._depth + 1
        sub._doall = self._doall
        sub._doall_depth = self._doall_depth
        # el depurador del editor sabe en que pestana esta por su _cur_section:
        # mientras corre la subrutina, la suya
        dep = getattr(self.pre_exec_hook, '__self__', None)
        antes = getattr(dep, '_cur_section', None)
        if antes is not None:
            dep._cur_section = self.interp._subs_sec.get(nombre.upper(), antes)
        try:
            sub.run(cuerpo)
        finally:
            if antes is not None:
                dep._cur_section = antes
        if sub._stop:
            self._stop = True
        # un PARSE dentro de la subrutina vale tambien para quien la llamo
        self._current_verb = sub._current_verb
        self._current_noun1 = sub._current_noun1
        self._current_noun2 = sub._current_noun2


_RE_DOALL = re.compile(r'(?i)#DOALL\b')


class PAWSInterpreter:
    def play_sample(self, n):
        """Reproduce una muestra digitalizada (SAMPLE "nombre") como vista previa:
        el WAV que reconstruye wav2ay con los 16 niveles del AY, que es lo que
        de verdad se oye en 128K y Next. Solo en Windows; si no, en silencio."""
        smp = self.game.get('samples') or []
        try:
            import fx_engine
            idx = fx_engine.fx_index(smp, n) - 1
        except Exception:
            return
        if not (0 <= idx < len(smp)):
            return
        try:
            import winsound
            import wav2ay
            m = smp[idx]
            wav = wav2ay.wav_de_datos(bytes.fromhex(m.get('data', '')),
                                      int(m.get('hz', 11025)))
            winsound.PlaySound(wav, winsound.SND_MEMORY | winsound.SND_ASYNC)
        except Exception:
            pass

    def play_fx(self, n):
        """Reproduce el efecto de sonido referenciado por PLAY (nombre entre
        comillas o número, 1-based) como vista previa (WAV). En Windows suena; en
        otros sistemas o sin audio, se ignora en silencio."""
        fx = self.game.get('fx') or []
        try:
            import fx_engine
            idx = fx_engine.fx_index(fx, n) - 1
        except Exception:
            try:
                idx = int(n) - 1
            except (TypeError, ValueError):
                return
        if not (0 <= idx < len(fx)):
            return
        try:
            import winsound
            e = fx[idx]
            if e.get('afx'):
                import afx as _afx
                data = _afx.render_wav(_afx.parse_afx(bytes.fromhex(e['afx'])))
            else:
                import fx_engine
                data = fx_engine.wav_bytes(e)
            winsound.PlaySound(data, winsound.SND_MEMORY | winsound.SND_ASYNC)
        except Exception:
            pass

    def _t(self, mid, **subs):
        """Mensaje de sistema localizado. Prioridad: override del autor
        (metadata['mensajes'][mid], catálogo compartido) > tabla del idioma del
        juego (MSGS) > español. Sustituye los placeholders {x} por subs."""
        ov = (self.meta.get('mensajes') or {})
        txt = ov.get(mid)
        if not txt:
            row = MSGS.get(mid)
            if row:
                idx = {'en': 1, 'pt': 2, 'ca': 3, 'fr': 4}.get(self._lang, 0)
                txt = row[idx] if idx < len(row) else row[0]
            else:
                txt = ''
        txt = str(txt)
        if '{max}' in txt:
            txt = txt.replace('{max}', str(self.meta.get('max_score', 0) or 0))
        for k, v in subs.items():
            txt = txt.replace('{' + k + '}', str(v))
        return txt

    def _dir_name(self, d):
        """Nombre de la dirección 'd' (N/S/E/O/U/D). Prioridad: lo que el autor
        haya puesto en el catálogo (metadata['mensajes'][dir_x]) > el valor por
        defecto del catálogo compartido > la tabla por idioma. Es el mismo orden
        que sigue el motor nativo (cpc_nativo._sys_msgs_y_salidas), así que las
        salidas se escriben igual en PC que en Spectrum, CPC y Next."""
        mid = DIR_MID.get(d)
        if mid:
            txt = (self.meta.get('mensajes') or {}).get(mid) or _MSG_DEF.get(mid)
            if txt and str(txt).strip():
                return str(txt).strip()
        return DIR_NAMES_L.get(self._lang, DIR_NAMES_L['es']).get(d, d)

    def __init__(self, game: dict):
        self.game = game
        self.meta = game.get("metadata", {})
        _lng = str(self.meta.get('language') or 'es').strip().lower()
        self._lang = ('pt' if _lng.startswith(('pt', 'por'))
                      else 'en' if _lng.startswith('en')
                      else 'ca' if _lng.startswith('ca')
                      else 'fr' if _lng.startswith('fr') else 'es')
        self.variables = {norm_var(k): v
                          for k, v in (game.get("variables", {}) or {}).items()}
        self.locations = game.get("locations", {})
        self.objects = {}
        self.timers = {}
        # pantalla suelta puesta por SCR (nombre base del fichero), o None.
        # Dura hasta el siguiente CLS o hasta que se describe una sala, igual
        # que en las maquinas de 8 bits. El reproductor de ventana la ensena.
        self.pantalla = None
        # SCR @sala pantalla: pantalla que sustituye a la imagen de una sala
        self.loc_pantalla = {}
        # Imagen de la presentacion ('intro'), o None. La pone el reproductor
        # de ventana si el juego trae intro.* en tira: entonces sale con el
        # mensaje inicial y la partida espera ENTER antes de describir la
        # primera sala, como el PAUSE 0 de las maquinas nativas. Sin ella, la
        # presentacion no se para (el probador y las baterias no la ponen).
        # Lo que pone el reproductor y la partida grabada sobreviven a 'jugar
        # otra vez', que vuelve a llamar a __init__ (ver run).
        self.imagen_intro = getattr(self, 'imagen_intro', None)
        # Con otra_partida (tambien del reproductor), al acabar se ofrece jugar
        # otra vez, como en las maquinas nativas. Sin ella, se acaba y ya.
        self.otra_partida = getattr(self, 'otra_partida', False)
        # GRABAR / RECUPERAR: una sola partida grabada, en memoria
        self._grabada = getattr(self, '_grabada', None)
        self._sin_turno = False      # la orden de este turno no lo gasta
        self._acabada = False        # termino con END o ACABAR (no al cerrar)
        self.vocab_lookup = {}  # siempre se reconstruye desde el juego
        self._ambos = {}        # palabra -> (verbo, convertible): ver _build_vocab_lookup
        self.responses = game.get("responses", {}).get("entries", [])
        self.condacts = game.get("condacts", {})

        # Estado del juego
        self.player_location = self.meta.get("start_location", "")
        self.running = True
        self.turns = 0
        self.last_command = ""

        # Copiar objetos con estado mutable
        for obj_id, obj_data in game.get("objects", {}).items():
            self.objects[obj_id] = dict(obj_data)
            # normaliza ubicaciones especiales @INVEN/@ONME/@NOWHERE -> interno
            self.objects[obj_id]["location"] = norm_loc(self.objects[obj_id].get("location"))

        # Copiar timers con estado mutable
        for tim_id, tim_data in game.get("timers", {}).items():
            self.timers[tim_id] = dict(tim_data)

        # Localización original de cada objeto: initial_message solo se
        # muestra mientras el objeto siga donde lo dejó el autor.
        self._initial_locs = {oid: o.get("location")
                              for oid, o in self.objects.items()}

        # Reconstruir vocab_lookup si no viene compilado
        if not self.vocab_lookup:
            self._build_vocab_lookup()

        # Sincronizar PESO_ACT con el inventario inicial real
        self.recalc_weight()

    def _build_vocab_lookup(self):
        """Construye tabla de vocabulario desde la definición del juego."""
        vocab = self.game.get("vocabulary", {})
        self.vocab_lookup = {}

        # Vocabulario de SERIE desde vocab_base (idioma del juego + overrides del
        # autor en metadata['vocab_base']). Fuente única compartida con el motor
        # retro. El vocabulario del juego se carga DESPUÉS y puede sobreescribirlo.
        import vocab_base
        meta = self.game.get('metadata') or {}
        _lang = meta.get('language')
        _ov = meta.get('vocab_base') or {}
        vb_verbs = vocab_base.verbs(_lang, _ov)
        vb_dirs = vocab_base.dirs(_lang, _ov)
        vb_preps = vocab_base.preps(_lang, _ov)

        for canonical, syns in vb_verbs.items():
            for alias in syns:
                self.vocab_lookup[alias[:5].upper()] = ("VERB", canonical)
            self.vocab_lookup[canonical] = ("VERB", canonical)
        for canonical, syns in vb_preps.items():
            for alias in syns:
                self.vocab_lookup[alias[:5].upper()] = ("PREP", canonical)
            self.vocab_lookup[canonical] = ("PREP", canonical)
        # Direcciones de serie como verbos (N/S/E/O/U/D) + mapa palabra->canónico.
        dir_verb_map = {}
        for canonical, syns in vb_dirs.items():
            self.vocab_lookup[canonical] = ("VERB", canonical)
            for alias in syns:
                w5 = alias[:5].upper()
                self.vocab_lookup[w5] = ("VERB", canonical)
                dir_verb_map[w5] = canonical
        self._dir_words = dict(dir_verb_map)

        # Palabra especial TODO ("COGER TODO") — integrada en el intérprete, en
        # el idioma del juego (tout, tot, tudo...) y siempre TODO y ALL. El
        # vocabulario del juego se carga después y puede redefinirla.
        nombres = {}        # palabra -> nombre, sin contar los verbos
        for alias in vocab_base.todo(_lang):
            self.vocab_lookup[alias[:5].upper()] = ("NOUN", "TODO")
            nombres[alias[:5].upper()] = "TODO"

        # Las palabras de SALIDAS de serie: un verbo SALIR de los de antes (el de
        # abandonar) no se las lleva, que era justo el problema.
        salidas = {w for w, t in self.vocab_lookup.items() if t == ("VERB", "SALID")}
        # Un juego de los de antes declara el verbo SALIR (el de abandonar). Sus
        # cabeceras «ON SALIR» siguen siendo las de abandonar (ACABAR): SALIR ya
        # es una palabra de SALIDAS de serie, y sin esto ese bloque se quedaria
        # con la orden SALIDAS.
        self.legado_salir = any(str(k)[:5].upper() == 'SALIR'
                                for k in vocab.get("verbs", {}))
        for verb_key, aliases in vocab.get("verbs", {}).items():
            raw_canonical = verb_key[:5].upper()
            legado = vocab_base.RENOMBRADOS.get(raw_canonical)
            # Si es un verbo de dirección, normalizar a forma corta. La clave
            # (NORTE, ARRIB...) es direccion en cualquier idioma: si no, en un
            # juego traducido "ON ARRIB" no casaria con la direccion de subir.
            canonical = (legado or dir_verb_map.get(verb_key.upper())
                         or dir_verb_map.get(raw_canonical)
                         or vocab_base.CLAVES_DIRECCION.get(verb_key.upper())
                         or vocab_base.CLAVES_DIRECCION.get(raw_canonical)
                         or raw_canonical)
            for alias in aliases:
                w5 = alias[:5].upper()
                if legado and w5 in salidas:
                    continue
                # También normalizar alias de dirección
                mapped = dir_verb_map.get(w5)
                self.vocab_lookup[w5] = ("VERB", mapped if mapped else canonical)
            # El propio key
            if not legado:
                self.vocab_lookup[raw_canonical] = ("VERB", canonical)

        # Lo que es verbo antes de cargar los nombres: una palabra que acaba
        # siendo las dos cosas guarda aqui su verbo (ver el final).
        verbos = {w: c for w, (t, c) in self.vocab_lookup.items() if t == "VERB"}

        # Nombre de cada OBJETO autorregistrado (como hace el motor): así el
        # jugador puede referirse al objeto por su noun aunque NO exista una
        # entrada en vocabulary.nouns. Esa entrada queda solo para sinónimos.
        for _oid, _obj in self.objects.items():
            n5 = (_obj.get("noun") or "")[:5].upper()
            if n5:
                self.vocab_lookup.setdefault(n5, ("NOUN", n5))
                nombres.setdefault(n5, n5)

        for noun_key, aliases in vocab.get("nouns", {}).items():
            canonical = noun_key[:5].upper()
            for alias in aliases:
                self.vocab_lookup[alias[:5].upper()] = ("NOUN", canonical)
                nombres[alias[:5].upper()] = canonical
            self.vocab_lookup[canonical] = ("NOUN", canonical)
            nombres[canonical] = canonical

        for prep_key, aliases in vocab.get("prepositions", {}).items():
            canonical = prep_key[:5].upper()
            for alias in aliases:
                self.vocab_lookup[alias[:5].upper()] = ("PREP", canonical)
            self.vocab_lookup[canonical] = ("PREP", canonical)

        # Una palabra que es verbo y nombre a la vez (CERRAR y CERRADURA en 5
        # letras; I y NORTE en un juego importado de DAAD, donde son nombres
        # convertibles) queda de nombre en vocab_lookup y con su verbo en
        # _ambos, y parse() decide por la posicion: es el verbo si la frase aun
        # no lo tiene y el nombre si ya lo tiene. Si verbo y nombre tienen la
        # misma clave (convertible), al hacer de verbo cuenta tambien como
        # nombre, como en DAAD. Lo mismo que el motor de las maquinas
        # (nativecc: la entrada del verbo marcada y la del nombre detras).
        # Excepcion, tambien como en las maquinas (recolecta): un sinonimo de
        # un verbo de serie que el juego usa de nombre es solo nombre (GUARDAR
        # de GRABAR y GUARD, el guardia, en DAS BOOT); la clave del verbo de
        # serie y las direcciones no.
        del_juego = set()
        for verb_key, aliases in vocab.get("verbs", {}).items():
            del_juego.add(verb_key[:5].upper())
            del_juego.update(a[:5].upper() for a in (aliases or []))
        sinonimos_serie = {a[:5].upper() for syns in vb_verbs.values() for a in syns}
        sinonimos_serie -= set(vb_verbs) | set(vb_dirs) | set(dir_verb_map) | del_juego
        conv = vocab_base.convertibles(self.game, lambda w: str(w)[:5].upper())
        self._ambos = {}
        for w, ncan in nombres.items():
            vcan = verbos.get(w)
            e = self.vocab_lookup.get(w)
            if vcan is None or not e or e[0] == "PREP":
                continue
            self.vocab_lookup[w] = ("NOUN", ncan)
            if w not in sinonimos_serie:
                self._ambos[w] = (vcan, w in conv)

    # ─── PARSER ──────────────────────────────────────────────────────────────

    def parse(self, text: str, orden: bool = True) -> tuple:
        """
        Parsea la entrada del jugador.
        Devuelve (verb, noun1, noun2) en forma canónica de 5 letras,
        o None si no se reconoce.

        Una orden a un personaje (JUAN, COGE LA LLAVE o DECIR A JUAN "COGE LA
        LLAVE") se queda aparte en self.orden para PARSE, y lo que se devuelve
        es la frase de delante (paws_lang.separa_orden). orden=False analiza
        el texto tal cual: es lo que hace PARSE con la orden.
        """
        if orden:
            self.orden = None
            delante, ordn, coma = paws_lang.separa_orden(text)
            if ordn is not None:
                v, n1, n2 = self.parse(delante, orden=False)
                if not coma:
                    self.orden = ordn
                    return v, n1, n2
                if v is None and n1 is not None:
                    self.orden = ordn
                    return 'DECIR', n1, n2
                text = delante + ' ' + ordn        # la coma era una coma
        # Sin tildes (el vocabulario va sin ellas: "pêcheur", "três") y con el
        # apostrofo y el guion como separadores ("l'uniforme", "esconde-te"),
        # como hace el motor nativo.
        import unicodedata
        text = ''.join(c for c in unicodedata.normalize('NFD', text)
                       if unicodedata.category(c) != 'Mn')
        for sep in ("'", '’', '-'):
            text = text.replace(sep, ' ')
        words = text.strip().upper().split()
        if not words:
            return None, None, None

        verb = None
        noun1 = None
        noun2 = None
        nouns_before = []   # sustantivos antes de la primera preposición
        nouns_after = []    # sustantivos después de la primera preposición
        prep_seen = False

        for word in words:
            w5 = word[:5]
            clave = w5
            entry = self.vocab_lookup.get(w5)
            if not entry and len(w5) >= 3:
                # Coincidencia parcial solo por prefijo y con un mínimo de
                # 3 letras (evita falsos positivos con palabras muy cortas).
                # Determinista: se prefiere la clave más corta y, a igualdad,
                # la primera por orden alfabético (no el orden del dict).
                candidates = [(key, val) for key, val in self.vocab_lookup.items()
                              if key.startswith(w5)]
                if candidates:
                    candidates.sort(key=lambda kv: (len(kv[0]), kv[0]))
                    clave, entry = candidates[0]

            if entry:
                # Verbo y nombre a la vez: verbo si aun no hay, y si no, nombre;
                # el convertible hace las dos cosas (ver _build_vocab_lookup).
                amb = self._ambos.get(clave)
                if amb is not None and verb is None:
                    verb = amb[0]
                    if not amb[1]:
                        continue
                tipo, canonical = entry
                if tipo == "VERB" and verb is None:
                    verb = canonical
                elif tipo == "NOUN":
                    (nouns_after if prep_seen else nouns_before).append(canonical)
                elif tipo == "PREP":
                    # Las preposiciones separan noun1 de noun2
                    prep_seen = True

        # Dirección como verbo (primer término): según el vocabulario del idioma.
        dir_key = words[0][:5]
        if dir_key in getattr(self, '_dir_words', {}):
            verb = self._dir_words[dir_key]

        # El mismo nombre dos veces seguidas no son dos nombres ("caja fuerte",
        # con caja y fuerte sinonimos de la caja): si no, el segundo hueco se
        # llena y una respuesta "ON ABRIR CAJAF _" deja de casar.
        def _sin_repes(lst):
            return [n for i, n in enumerate(lst) if i == 0 or lst[i - 1] != n]
        nouns_before, nouns_after = _sin_repes(nouns_before), _sin_repes(nouns_after)
        nouns_found = nouns_before + nouns_after
        if nouns_found:
            noun1 = nouns_found[0]
        if nouns_before and nouns_after:
            noun2 = nouns_after[0]
        elif len(nouns_found) > 1:
            noun2 = nouns_found[1]

        return verb, noun1, noun2

    # ─── OBJETOS ─────────────────────────────────────────────────────────────

    def get_objects_at(self, location: str) -> list:
        """Objetos en una localización."""
        return [oid for oid, obj in self.objects.items()
                if obj.get("location") == location]

    def get_inventory(self) -> list:
        """Objetos en el inventario del jugador."""
        return [oid for oid, obj in self.objects.items()
                if obj.get("location") == "INVEN"]

    def get_worn_objects(self) -> list:
        """Objetos puestos."""
        return [oid for oid, obj in self.objects.items()
                if obj.get("location") == "PUESTO" or obj.get("worn", False)]

    def resolve_obj(self, arg: str) -> str:
        """Resuelve un argumento de condact a un ID de objeto.
        Intenta primero como ID directo; si no existe, busca por noun (primeras 5 letras)."""
        if arg in self.objects:
            return arg
        return self.find_object_by_noun(arg, accessible_only=False) or arg

    def obj_reachable(self, obj: dict) -> bool:
        """Un objeto esta al alcance si lo llevas, lo tienes puesto, esta en la
        sala, o esta dentro de un contenedor abierto que a su vez esta al
        alcance. Misma regla que presente() en ZX BASIC y FNpr en CPC."""
        loc = obj.get('location', 'NADA')
        if loc in ('INVEN', 'PUESTO') or loc == self.player_location:
            return True
        cont = self.objects.get(loc)
        if cont and cont.get('container') and cont.get('open'):
            cloc = cont.get('location', 'NADA')
            return cloc in ('INVEN', 'PUESTO') or cloc == self.player_location
        return False

    def obj_isat(self, obj_arg: str, dest_arg: str) -> bool:
        """ISAT obj destino. El destino puede ser @loc, @INVEN / @ONME /
        @NOWHERE (o sus formas internas INVEN / PUESTO / NADA) o #contenedor."""
        obj = self.objects.get(self.resolve_obj(obj_arg))
        if obj is None:
            return False
        if str(dest_arg).upper() in ('AQUI', '@AQUI'):     # la sala del jugador
            return obj.get('location') == self.player_location
        dest = norm_loc(dest_arg)
        # Prioridad: localizacion > centinela > contenedor (por id o nombre),
        # igual que antes de v2.43, pero admitiendo tambien @INVEN/@ONME/@NOWHERE.
        if dest not in self.locations and dest not in ('INVEN', 'PUESTO', 'NADA'):
            dest = self.resolve_obj(dest)
        return obj.get('location', 'NADA') == dest

    def obj_prop(self, ref: str) -> int:
        """Lee '#objeto.propiedad' como entero (0/1 para banderas). Propiedades:
        open, locked, lit, openable, wearable, light_source (o light), fixed,
        weight, carried. Devuelve 0 si el objeto o la propiedad no existen."""
        base, _sep, prop = str(ref).partition('.')
        prop = prop.lower()
        obj = self.objects.get(self.resolve_obj(base), {})
        if not obj:
            return 0
        if prop in ('open', 'locked', 'lit', 'openable', 'wearable', 'container'):
            return 1 if obj.get(prop) else 0
        if prop in ('light', 'light_source'):
            return 1 if obj.get('light_source') else 0
        if prop == 'fixed':
            return 1 if 'fixed' in (obj.get('attributes') or []) else 0
        if prop == 'carried':
            return 1 if obj.get('location') in ('INVEN', 'PUESTO') else 0
        if prop == 'worn':
            return 1 if obj.get('location') == 'PUESTO' or obj.get('worn') else 0
        if prop == 'present':
            return 1 if self.obj_reachable(obj) else 0
        if prop == 'weight':
            return int(obj.get('weight') or 0)
        if prop in ('isat', 'loc', 'location'):
            # ubicación actual del objeto (para comparar: #obj.isat = @loc / INVEN / #cont)
            return obj.get('location')
        return 0

    def set_obj_prop(self, ref, value):
        """Asigna '#objeto.propiedad = valor'. Solo las propiedades con estado
        propio: open, locked, lit, openable, wearable, light_source, fixed, weight.
        carried/worn/present dependen de la ubicación (usa GET/DROP/WEAR...)."""
        base, _sep, prop = str(ref).partition('.')
        prop = prop.lower()
        obj = self.objects.get(self.resolve_obj(base))
        if obj is None:
            return
        v = int(value)
        if prop in ('open', 'locked', 'lit', 'openable', 'wearable'):
            obj[prop] = bool(v)
        elif prop in ('light', 'light_source'):
            obj['light_source'] = bool(v)
        elif prop == 'weight':
            obj['weight'] = v
        elif prop == 'fixed':
            attrs = [a for a in (obj.get('attributes') or []) if a != 'fixed']
            if v:
                attrs.append('fixed')
            obj['attributes'] = attrs

    def find_object_by_noun(self, noun5: str, accessible_only: bool = True) -> str:
        """Busca el ID de objeto por su noun canónico. Prioriza inventario/sala."""
        candidates = []
        for oid, obj in self.objects.items():
            if obj.get("noun", "")[:5].upper() == noun5[:5].upper():
                loc = obj.get("location", "NADA")
                if not accessible_only:
                    candidates.append((oid, loc))
                elif loc in ("INVEN", "PUESTO") or loc == self.player_location:
                    candidates.append((oid, loc))
                else:
                    # Buscar en contenedores accesibles
                    for container_id in self.get_inventory() + self.get_objects_at(self.player_location):
                        cont_obj = self.objects.get(container_id, {})
                        if cont_obj.get("container") and cont_obj.get("open") and loc == container_id:
                            candidates.append((oid, loc))
                            break

        if not candidates:
            return None
        # Priorizar inventario
        for oid, loc in candidates:
            if loc in ("INVEN", "PUESTO"):
                return oid
        return candidates[0][0]

    def get_object_weight(self, obj_id: str, _visited=None) -> int:
        """Peso de un objeto, sumando los objetos contenidos.
        Protegido contra ciclos de contención (A dentro de B dentro de A)."""
        if _visited is None:
            _visited = set()
        if obj_id in _visited:
            return 0
        _visited.add(obj_id)
        obj = self.objects.get(obj_id, {})
        weight = obj.get("weight", 0)
        if obj.get("container"):
            for oid, o in self.objects.items():
                if o.get("location") == obj_id:
                    weight += self.get_object_weight(oid, _visited)
        return weight

    def _peso_max(self):
        """LLEVAR_MAX, o None si no hay limite de peso: el juego no la declara
        o vale 0. Igual en las maquinas (wlimite). Hasta la 3.0 el PC ponia 50
        sin variable y con 0 no dejaba coger nada que pesara."""
        try:
            m = int(self.variables.get('LLEVAR_MAX'))
        except (TypeError, ValueError):
            return None
        return m if m > 0 else None

    def _no_entiendo(self):
        """Una orden que no se entiende: no_entiendo_ayuda si el autor la ha
        escrito (era el de siempre del PC, que mandaba a un AYUDA que no hay de
        serie) y si no, no_entiendo, el mismo que las maquinas."""
        ov = (self.meta.get('mensajes') or {}).get('no_entiendo_ayuda')
        return str(ov) if ov else self._t('no_entiendo')

    def recalc_weight(self) -> int:
        """
        Recalcula PESO_ACT a partir del estado real del inventario y de los
        objetos puestos (incluyendo el contenido de contenedores). Sustituye
        a la contabilidad incremental, que se descuadraba con CREATE/DESTROY/
        PUT de objetos llevados.
        """
        carried = set(self.get_inventory()) | set(self.get_worn_objects())
        total = sum(self.get_object_weight(oid) for oid in carried)
        self.variables["PESO_ACT"] = total
        return total

    def has_light(self) -> bool:
        """¿Hay fuente de luz activa accesible? Cuentan las que lleva el
        jugador y también las encendidas presentes en la sala."""
        accessible = (self.get_inventory() + self.get_worn_objects()
                      + self.get_objects_at(self.player_location))
        for oid in accessible:
            obj = self.objects.get(oid, {})
            if obj.get("light_source") and obj.get("lit"):
                return True
        return False

    def location_is_dark(self) -> bool:
        """¿La localización actual está oscura?"""
        loc = self.locations.get(self.player_location, {})
        return loc.get("dark", False) and not self.has_light()

    # ─── CONDICIONES ─────────────────────────────────────────────────────────

    def check_condition(self, cond: dict) -> bool:
        """Evalúa una condición. Nunca propaga excepciones: un script con
        datos malos (args que faltan, no numéricos...) avisa y devuelve False
        en lugar de tumbar la partida."""
        try:
            return self._check_condition(cond)
        except Exception as e:
            print(f"[Error en condición {cond.get('condition', '?')} "
                  f"{cond.get('args', [])}: {e}]")
            return False

    def _check_condition(self, cond: dict) -> bool:
        condition = cond.get("condition", "")
        args = cond.get("args", [])

        if condition == "AT":
            return self.player_location == args[0]
        elif condition == "NOTAT":
            return self.player_location != args[0]
        elif condition == "CHANCE":
            return random.randint(1, 100) <= int(args[0])
        elif condition == "DARK":
            return self.location_is_dark()
        elif condition == "TIMER":
            tim_id, val = args[0], int(args[1])
            timer = self.timers.get(tim_id, {})
            return timer.get("current", 0) == val

        # ── estado de objeto ────────────────────────────────────────────
        elif condition == "CARRIED":
            return self.obj_prop(args[0] + '.carried') == 1
        elif condition == "NOTCARR":
            return self.obj_prop(args[0] + '.carried') == 0
        elif condition == "PRESENT":
            return self.obj_prop(args[0] + '.present') == 1
        elif condition == "ABSENT":
            return self.obj_prop(args[0] + '.present') == 0
        elif condition == "WORN":
            return self.obj_prop(args[0] + '.worn') == 1
        elif condition == "NOTWORN":
            return self.obj_prop(args[0] + '.worn') == 0
        elif condition == "ISAT":
            return self.obj_isat(args[0], args[1])
        elif condition == "HASOBJOPEN":
            return self.obj_prop(args[0] + '.open') == 1

        # ── estado de variable ──────────────────────────────────────────
        elif condition == "ZERO":
            return self.variables.get(norm_var(args[0]), 0) == 0
        elif condition == "NOTZERO":
            return self.variables.get(norm_var(args[0]), 0) != 0
        elif condition == "EQ":
            return self.variables.get(norm_var(args[0]), 0) == int(args[1])
        elif condition == "GT":
            return self.variables.get(norm_var(args[0]), 0) > int(args[1])
        elif condition == "LT":
            return self.variables.get(norm_var(args[0]), 0) < int(args[1])

        # Predicado desconocido: NO se da por cierto (eso enmascaraba errores
        # de guion durante toda la partida). Se avisa una vez y vale falso.
        avisados = getattr(self, '_pred_avisados', None)
        if avisados is None:
            avisados = self._pred_avisados = set()
        if condition not in avisados:
            avisados.add(condition)
            print(f"[Scriba] condicion desconocida '{condition}': "
                  f"se evalua como FALSA. Revisa el guion.")
        return False

    # Estas se usan desde PAWSBasic._eval_condition via check_condition
    # (VERB/NOUN1/NOUN2 se delegan aquí para acceder al estado del intérprete)

    def check_conditions(self, conditions: list) -> bool:
        return all(self.check_condition(c) for c in conditions)

    # ─── ACCIONES ────────────────────────────────────────────────────────────

    def execute_action(self, action_def: dict):
        """Ejecuta una acción. Las excepciones de scripts defectuosos se
        notifican sin interrumpir la partida."""
        try:
            self._execute_action(action_def)
        except Exception as e:
            print(f"[Error en acción {action_def.get('action', '?')} "
                  f"{action_def.get('args', [])}: {e}]")

    def _execute_action(self, action_def: dict):
        action = action_def.get("action", "")
        args = action_def.get("args", [])

        if action == "PRINTLN":
            msg = args[0] if args else ""
            msg = self.format_message(msg)
            print(textwrap.fill(msg, width=76) if '\n' not in msg else msg)

        elif action == "PRINT":
            msg = args[0] if args else ""
            print(self.format_message(msg), end="")

        elif action == "NEWLINE":
            print()

        elif action == "GOTO":
            loc_id = args[0]
            if loc_id in self.locations:
                self.player_location = loc_id
                dest_loc = self.locations.get(loc_id, {})
                self.execute_condact_blocks(dest_loc.get("on_enter", []))
            else:
                print(f"[Error GOTO: loc '{loc_id}' no existe]")

        elif action == "GET":
            obj_id = self.resolve_obj(args[0])
            obj = self.objects.get(obj_id, {})
            if obj and obj.get("location") not in ("INVEN", "PUESTO"):
                if "fixed" in obj.get("attributes", []):
                    print(self._t('no_coger'))
                else:
                    new_weight = self.recalc_weight() + self.get_object_weight(obj_id)
                    max_w = self._peso_max()
                    if max_w is not None and new_weight > max_w:
                        print(self._t('peso_max'))
                    else:
                        obj["location"] = "INVEN"
                        self.recalc_weight()

        elif action == "DROP":
            obj_id = self.resolve_obj(args[0])
            obj = self.objects.get(obj_id, {})
            if obj:
                obj["location"] = self.player_location
                obj["worn"] = False
                self.recalc_weight()

        elif action == "WEAR":
            obj_id = self.resolve_obj(args[0])
            obj = self.objects.get(obj_id, {})
            if obj and obj.get("wearable"):
                obj["location"] = "PUESTO"
                obj["worn"] = True

        elif action == "REMOVE":
            obj_id = self.resolve_obj(args[0])
            obj = self.objects.get(obj_id, {})
            if obj:
                obj["location"] = "INVEN"
                obj["worn"] = False

        elif action == "PUT":
            obj_id = self.resolve_obj(args[0])
            loc_id = norm_loc(args[1])
            obj = self.objects.get(obj_id, {})
            if obj:
                obj["location"] = loc_id
                obj["worn"] = False
                self.recalc_weight()

        elif action == "PUTIN":
            obj_id       = self.resolve_obj(args[0])
            container_id = self.resolve_obj(args[1])
            obj = self.objects.get(obj_id, {})
            container = self.objects.get(container_id, {})
            if obj and container:
                obj["location"] = container_id
                obj["worn"] = False
                self.recalc_weight()

        elif action == "TAKEOUT":
            obj_id       = self.resolve_obj(args[0])
            container_id = self.resolve_obj(args[1]) if len(args) > 1 else None
            obj = self.objects.get(obj_id, {})
            # Si se indica contenedor, el objeto debe estar realmente dentro
            if obj and (container_id is None or obj.get("location") == container_id):
                obj["location"] = "INVEN"
                self.recalc_weight()

        elif action == "DESTROY":
            obj_id = self.resolve_obj(args[0])
            obj = self.objects.get(obj_id, {})
            if obj:
                obj["location"] = "NADA"
                obj["worn"] = False
                self.recalc_weight()

        elif action == "CREATE":
            obj_id, loc_id = args[0], norm_loc(args[1])
            obj = self.objects.get(obj_id, {})
            if obj:
                obj["location"] = loc_id
                self.recalc_weight()

        elif action == "SET":
            self.variables[norm_var(args[0])] = int(args[1])

        elif action == "ADD":
            k = norm_var(args[0])
            self.variables[k] = self.variables.get(k, 0) + int(args[1])

        elif action == "SUB":
            k = norm_var(args[0])
            self.variables[k] = self.variables.get(k, 0) - int(args[1])

        elif action == "ADDSCORE":
            self.variables["PUNTOS"] = self.variables.get("PUNTOS", 0) + int(args[0])
            print(self._t('puntos_mas', n=args[0]))

        elif action == "SCORE":
            pts = self.variables.get("PUNTOS", 0)
            max_pts = self.meta.get("max_score", 0)
            print(self._t('puntuacion', p=pts))

        elif action == "DESC":
            self.describe_location()

        elif action == "LOOK":
            self.describe_location()

        elif action == "INVEN":
            self.show_inventory()

        elif action == "OPEN":
            obj_id = self.resolve_obj(args[0])
            obj = self.objects.get(obj_id, {})
            if obj:
                obj["open"] = True
                obj["locked"] = False

        elif action == "CLOSE":
            obj_id = self.resolve_obj(args[0])
            obj = self.objects.get(obj_id, {})
            if obj:
                obj["open"] = False

        elif action == "LOCK":
            obj_id = self.resolve_obj(args[0])
            obj = self.objects.get(obj_id, {})
            if obj:
                obj["locked"] = True

        elif action == "UNLOCK":
            obj_id = self.resolve_obj(args[0])
            obj = self.objects.get(obj_id, {})
            if obj:
                obj["locked"] = False

        elif action == "LIT":
            obj_id = self.resolve_obj(args[0])
            obj = self.objects.get(obj_id, {})
            if obj:
                obj["lit"] = True
                obj["light_source"] = True

        elif action == "UNLIT":
            obj_id = self.resolve_obj(args[0])
            obj = self.objects.get(obj_id, {})
            if obj:
                obj["lit"] = False

        elif action == "TIMER_START":
            tim_id = args[0]
            timer = self.timers.get(tim_id, {})
            if timer:
                timer["active"] = True
                timer["current"] = timer.get("turns", 10)

        elif action == "TIMER_STOP":
            tim_id = args[0]
            timer = self.timers.get(tim_id, {})
            if timer:
                timer["active"] = False

        elif action == "TIMER_RESET":
            tim_id = args[0]
            timer = self.timers.get(tim_id, {})
            if timer:
                timer["current"] = timer.get("turns", 10)

        elif action == "END":
            pts = self.variables.get("PUNTOS", 0)
            max_pts = self.meta.get("max_score", 0)
            print(f"\n{'='*50}")
            print(self._t('fin_juego', p=pts))
            print(f"{'='*50}")
            self.running = False

        elif action == "QUIT":
            self.running = False

        elif action == "WAIT":
            print(self._t('pasa_tiempo'))

        elif action == "IF_NOT":
            cond = action_def.get("condition", {})
            if not self.check_condition(cond):
                for a in action_def.get("then", []):
                    self.execute_action(a)
            else:
                for a in action_def.get("else", []):
                    self.execute_action(a)

        elif action == "IF":
            cond = action_def.get("condition", {})
            if self.check_condition(cond):
                for a in action_def.get("then", []):
                    self.execute_action(a)
            else:
                for a in action_def.get("else", []):
                    self.execute_action(a)

    def execute_actions(self, actions: list):
        for action_def in actions:
            if not self.running:
                break
            self.execute_action(action_def)


    def subrutinas(self):
        """{NOMBRE: [líneas]} de los bloques SUB de los condacts. Se vuelve a
        sacar si el autor cambia el código mientras prueba."""
        clave = tuple((k, v if isinstance(v, str) else repr(v))
                      for k, v in (self.condacts or {}).items())
        if clave != getattr(self, '_subs_clave', None):
            self._subs_clave = clave
            self._subs = paws_lang.subs_del_juego({'condacts': self.condacts})
            # la seccion de cada una, para que el depurador del editor marque
            # la linea en su pestana
            self._subs_sec = {}
            for sec, script in (self.condacts or {}).items():
                if isinstance(script, (str, list)):
                    for nom in paws_lang.separa_subs(script)[1]:
                        self._subs_sec.setdefault(nom, sec)
        return self._subs

    def execute_condact_blocks(self, script):
        """
        Ejecuta condacts en formato BASIC (str o lista de str)
        o en formato JSON legacy (lista de bloques {conditions, actions}).
        """
        if not script:
            return
        if isinstance(script, str):
            PAWSBasic(self).run(script)
        elif isinstance(script, list):
            if script and isinstance(script[0], str):
                PAWSBasic(self).run('\n'.join(script))
            else:
                # Formato JSON legacy: lista de bloques {conditions, actions}
                # o lista de acciones directas {action, args}
                for block in script:
                    if not self.running:
                        break
                    if "action" in block:
                        self.execute_action(block)
                    elif self.check_conditions(block.get("conditions", [])):
                        self.execute_actions(block.get("actions", []))
    def format_message(self, msg: str) -> str:
        """Sustituye placeholders en mensajes."""
        # {obj_description:obj_id}
        import re
        def replace_obj_desc(m):
            obj_id = m.group(1)
            obj = self.objects.get(obj_id, {})
            return obj.get("description", f"[{obj_id}]")

        msg = re.sub(r'\{obj_description:(\w+)\}', replace_obj_desc, msg)
        msg = re.sub(r'\{var:(\w+)\}', lambda m: str(self.variables.get(m.group(1), 0)), msg)
        return msg

    # ─── MOVIMIENTO ──────────────────────────────────────────────────────────

    def move_player(self, direction: str):
        """Mueve al jugador en la dirección indicada."""
        loc = self.locations.get(self.player_location, {})
        exits = loc.get("exits", {})

        # Normalizar dirección
        dir_canon = DIRECTIONS.get(direction.upper(), direction.upper())

        dest = exits.get(dir_canon)
        if not dest:
            print(self._t('no_direccion'))
            return

        self.player_location = dest
        self.describe_location()

        # Ejecutar on_enter
        dest_loc = self.locations.get(dest, {})
        on_enter = dest_loc.get("on_enter", [])
        self.execute_condact_blocks(on_enter)

    # ─── DESCRIBIR ───────────────────────────────────────────────────────────

    def describe_location(self):
        self.pantalla = None            # una sala descrita quita la SCR
        loc = self.locations.get(self.player_location, {})
        if not loc:
            print("[Error: localización no encontrada]")
            return

        print(f"\n{loc.get('name', 'Lugar desconocido')}")

        if self.location_is_dark():
            print(self._t('oscuro_total'))
            return

        desc = loc.get("description", "")
        print(textwrap.fill(desc, width=70))

        # Objetos en la sala
        room_objects = self.get_objects_at(self.player_location)
        visible_obj_msgs = []
        for oid in room_objects:
            obj = self.objects.get(oid, {})
            if "fixed" in obj.get("attributes", []):
                # Objetos fijos (escenario, PNJ): se listan solo si el autor
                # definió initial_message. Sin él se asume que la descripción
                # de la sala ya los menciona. Antes se ocultaban SIEMPRE, y
                # PNJ como el pescador o el troll eran invisibles al mirar.
                if obj.get("initial_message"):
                    visible_obj_msgs.append(obj["initial_message"])
            else:
                # initial_message solo mientras el objeto esté donde lo puso
                # el autor; si ya se movió, mensaje genérico (estilo PAW)
                if obj.get("initial_message") and \
                   obj.get("location") == self._initial_locs.get(oid):
                    msg = obj["initial_message"]
                else:
                    msg = self._t('aqui_hay', o=obj.get('name', oid))
                visible_obj_msgs.append(msg)
        if visible_obj_msgs:
            print()
            for msg in visible_obj_msgs:
                print(textwrap.fill(msg, width=70))

        # Salidas
        print("\n" + self._linea_salidas(loc))

    def _linea_salidas(self, loc):
        """La linea "Salidas: N E" de una sala (la de describir y la de SALIDAS)."""
        exits = loc.get("exits", {})
        available = [self._dir_name(d) for d, dest in exits.items() if dest]
        if available:
            # Separadas por un espacio, no por coma: es como las escribe el
            # motor nativo, y con los nombres saliendo ya del mismo catalogo la
            # linea de salidas queda identica en PC y en las maquinas.
            dirs = ' '.join(available)
            txt = self._t('salidas', dirs=dirs)
            # Una traduccion de 'salidas' es solo la etiqueta ("Exits:"), como
            # en el motor nativo, que pone las direcciones detras: sin esto se
            # perdian.
            if dirs not in txt:
                txt = txt.rstrip() + ' ' + dirs
            return txt
        return self._t('sin_salidas')

    def show_inventory(self):
        inventory = self.get_inventory()
        worn = self.get_worn_objects()

        if not inventory and not worn:
            print(self._t('no_llevas_nada'))
            return

        print(self._t('llevas_cab'))
        for oid in inventory:
            obj = self.objects.get(oid, {})
            line = f"  - {obj.get('name', oid)}"
            # Ver si el objeto contiene algo
            contents = [self.objects[cid].get("name", cid)
                       for cid, co in self.objects.items()
                       if co.get("location") == oid]
            if contents:
                line += " " + self._t('contiene_inline', c=', '.join(contents))
            print(line)

        if worn:
            print(self._t('puesto_cab'))
            for oid in worn:
                obj = self.objects.get(oid, {})
                print(f"  - {obj.get('name', oid)}")

        # el peso, solo si hay limite (como en las maquinas)
        max_peso = self._peso_max()
        if max_peso is not None:
            print(self._t('peso_inv', p=self.variables.get("PESO_ACT", 0), m=max_peso))

    # ─── TIMERS ──────────────────────────────────────────────────────────────

    def tick_timers(self):
        for tim_id, timer in self.timers.items():
            if not timer.get("active"):
                continue
            timer["current"] = timer.get("current", 0) - 1
            if timer["current"] <= 0:
                # Timer expirado
                self.execute_condact_blocks(timer.get("on_expire", []))
                if timer.get("loop"):
                    timer["current"] = timer.get("turns", 10)
                else:
                    timer["active"] = False

    # ─── RESPUESTAS ──────────────────────────────────────────────────────────

    def find_response(self, verb: str, noun1: str, noun2: str) -> bool:
        """Busca y ejecuta la primera respuesta que coincida. Devuelve True si encontró."""
        matched = False
        for entry in self.responses:
            ev = entry.get("verb", "_")[:5].upper() if entry.get("verb","_") not in ("*","_") else entry.get("verb","_")
            # Normalizar verbos de dirección (el parser canoniza NORTE → N)
            ev = DIR_VERB_CANON.get(ev, ev)
            en1 = entry.get("noun1", "*")[:5].upper() if entry.get("noun1","*") not in ("*","_") else entry.get("noun1","*")
            en2 = entry.get("noun2", "*")[:5].upper() if entry.get("noun2","*") not in ("*","_") else entry.get("noun2","*")

            # Comparar verbo
            if ev != "*" and ev != verb:
                continue

            # Comparar noun1
            if en1 != "*":
                if en1 == "_" and noun1 is not None:
                    continue
                if en1 != "_" and en1 != noun1:
                    continue

            # Comparar noun2
            if en2 != "*":
                if en2 == "_" and noun2 is not None:
                    continue
                if en2 != "_" and en2 != noun2:
                    continue

            # Verificar condiciones
            if not self.check_conditions(entry.get("conditions", [])):
                continue

            # Ejecutar acciones
            self.execute_actions(entry.get("actions", []))
            if entry.get("message"):
                print(self.format_message(entry["message"]))
            matched = True
            break  # Primera coincidencia

        return matched

    # ─── COMANDOS BUILT-IN ───────────────────────────────────────────────────

    def _builtin_take(self, obj_id: str):
        """Lógica COGER del intérprete para un objeto ya resuelto."""
        obj = self.objects.get(obj_id, {})
        if obj.get("location") in ("INVEN", "PUESTO"):
            print(self._t('ya_llevas', o=obj.get('name', obj_id)))
            return
        if "fixed" in obj.get("attributes", []):
            print(self._t('no_coger'))
            return
        new_w = self.recalc_weight() + self.get_object_weight(obj_id)
        max_w = self._peso_max()
        if max_w is not None and new_w > max_w:
            print(self._t('no_cabe_peso'))
            return
        obj["location"] = "INVEN"
        self.recalc_weight()
        print(self._t('coges', o=obj.get('name', obj_id)))

    def take_all(self):
        """
        COGER TODO: intenta coger cada objeto no fijo de la sala. Cada
        objeto pasa por el pipeline normal (responses BASIC → legacy →
        builtin) para respetar los puntos, flags y bloqueos del juego
        (p. ej. un GET con ADDSCORE en un bloque ON COGER).
        """
        if self.location_is_dark():
            print(self._t('oscuro_hay'))
            return
        # Candidatos: objetos sueltos en la sala + contenido de los
        # contenedores ABIERTOS presentes en la sala
        holders = {self.player_location}
        for cid, c in self.objects.items():
            if (c.get("location") == self.player_location
                    and c.get("container") and c.get("open")):
                holders.add(cid)
        oids = [oid for oid, o in self.objects.items()
                if o.get("location") in holders
                and "fixed" not in o.get("attributes", [])]
        if not oids:
            print(self._t('nada_coger'))
            return
        for oid in oids:
            if not self.running:
                return
            obj = self.objects.get(oid, {})
            noun5 = (obj.get("noun") or "")[:5].upper()
            handled = False
            if noun5:
                resp_script = self.condacts.get("responses", "")
                if resp_script:
                    basic = PAWSBasic(self)
                    basic._current_verb  = "COGER"
                    basic._current_noun1 = noun5
                    basic._current_noun2 = None
                    basic.run(resp_script)
                    handled = basic._stop or not self.running
                if not handled:
                    handled = self.find_response("COGER", noun5, None)
            # Si ninguna response lo manejó y sigue accesible, GET normal
            if not handled and obj.get("location") in holders:
                self._builtin_take(oid)

    def _builtin_drop(self, obj_id: str):
        """Lógica DEJAR del intérprete para un objeto ya resuelto."""
        obj = self.objects.get(obj_id, {})
        obj["location"] = self.player_location
        obj["worn"] = False
        self.recalc_weight()
        print(self._t('dejas', o=obj.get('name', obj_id)))

    def drop_all(self):
        """
        DEJAR TODO: deja cada objeto del inventario, pasando cada uno por
        el pipeline normal (responses → builtin). No toca lo que llevas
        puesto (PUESTO): para eso está QUITARSE.
        """
        oids = self.get_inventory()
        if not oids:
            print(self._t('nada_dejar'))
            return
        for oid in oids:
            if not self.running:
                return
            obj = self.objects.get(oid, {})
            noun5 = (obj.get("noun") or "")[:5].upper()
            handled = False
            if noun5:
                resp_script = self.condacts.get("responses", "")
                if resp_script:
                    basic = PAWSBasic(self)
                    basic._current_verb  = "DEJAR"
                    basic._current_noun1 = noun5
                    basic._current_noun2 = None
                    basic.run(resp_script)
                    handled = basic._stop or not self.running
                if not handled:
                    handled = self.find_response("DEJAR", noun5, None)
            if not handled and obj.get("location") == "INVEN":
                self._builtin_drop(oid)

    def handle_builtin(self, verb: str, noun1: str, noun2: str) -> bool:
        """Maneja comandos built-in del intérprete. Devuelve True si se manejó."""

        # Movimiento
        if verb in ('N', 'S', 'E', 'O', 'U', 'D'):
            # Primero buscar en responses (puede haber condiciones especiales)
            if not self.find_response(verb, noun1, noun2):
                self.move_player(verb)
            return True

        if verb == "INVEN":
            self.show_inventory()
            return True

        if verb == "VERSI":
            for linea in scriba_info.ficha(self.game, 'pc'):
                print(linea)
            return True

        if verb == "EXAMI":
            if self.location_is_dark():
                print(self._t('oscuro_ver'))
                return True
            if noun1:
                obj_id = self.find_object_by_noun(noun1)
                if obj_id:
                    obj = self.objects.get(obj_id, {})
                    print(obj.get("description") or self._t('no_especial'))
                    # Si es contenedor abierto, mostrar contenido
                    if obj.get("container") and obj.get("open"):
                        contents = [self.objects[cid].get("name", cid)
                                   for cid, co in self.objects.items()
                                   if co.get("location") == obj_id]
                        if contents:
                            print(self._t('contiene', c=', '.join(contents)))
                        else:
                            print(self._t('vacio'))
                else:
                    print(self._t('no_ves_eso'))
            else:
                self.describe_location()
            return True

        if verb == "COGER":
            if not noun1:
                print(self._t('que_coger'))
                return True
            if noun1 == "TODO":
                self.take_all()
                return True
            obj_id = self.find_object_by_noun(noun1)
            if not obj_id:
                print(self._t('no_ves_eso'))
                return True
            self._builtin_take(obj_id)
            return True

        if verb == "DEJAR":
            if not noun1:
                print(self._t('que_dejar'))
                return True
            if noun1 == "TODO":
                self.drop_all()
                return True
            obj_id = self.find_object_by_noun(noun1, accessible_only=False)
            if not obj_id or self.objects.get(obj_id, {}).get("location") not in ("INVEN", "PUESTO"):
                print(self._t('no_llevas_eso'))
                return True
            self._builtin_drop(obj_id)
            return True

        if verb == "PONER":
            # "poner X en Y" ("mettre X dans Y") es meter, no ponerse
            if noun2:
                return self.handle_builtin("METER", noun1, noun2)
            if not noun1:
                print(self._t('que_poner'))
                return True
            obj_id = self.find_object_by_noun(noun1, accessible_only=False)
            if not obj_id or self.objects.get(obj_id, {}).get("location") != "INVEN":
                print(self._t('no_inventario'))
                return True
            obj = self.objects.get(obj_id, {})
            if not obj.get("wearable"):
                print(self._t('no_ponerte', o=obj.get('name', obj_id)))
                return True
            obj["location"] = "PUESTO"
            obj["worn"] = True
            print(self._t('te_pones', o=obj.get('name', obj_id)))
            return True

        if verb == "QUITA":
            if not noun1:
                print(self._t('que_quitar'))
                return True
            obj_id = self.find_object_by_noun(noun1, accessible_only=False)
            obj = self.objects.get(obj_id, {}) if obj_id else {}
            if not obj_id or obj.get("location") != "PUESTO":
                print(self._t('no_puesto'))
                return True
            obj["location"] = "INVEN"
            obj["worn"] = False
            print(self._t('te_quitas', o=obj.get('name', obj_id)))
            return True

        if verb == "ABRIR":
            if not noun1:
                print(self._t('que_abrir'))
                return True
            obj_id = self.find_object_by_noun(noun1)
            if not obj_id:
                print(self._t('no_ves_eso'))
                return True
            obj = self.objects.get(obj_id, {})
            if not obj.get("openable"):
                print(self._t('no_abrir', o=obj.get('name', obj_id)))
                return True
            if obj.get("open"):
                print(self._t('ya_abierto'))
                return True
            if obj.get("locked"):
                key_id = obj.get("key")
                key = self.objects.get(key_id, {}) if key_id else {}
                if key_id and key.get("location") in ("INVEN", "PUESTO"):
                    obj["locked"] = False
                    obj["open"] = True
                    print(self._t('abres_con', o=obj.get('name', obj_id),
                                  k=key.get('name', key_id)))
                else:
                    print(self._t('cerrado_llave'))
                return True
            obj["open"] = True
            print(self._t('abres', o=obj.get('name', obj_id)))
            if obj.get("container"):
                contents = [self.objects[cid].get("name", cid)
                            for cid, co in self.objects.items()
                            if co.get("location") == obj_id]
                if contents:
                    print(self._t('dentro_hay', c=', '.join(contents)))
            return True

        if verb == "CERRA":
            if not noun1:
                print(self._t('que_cerrar'))
                return True
            obj_id = self.find_object_by_noun(noun1)
            if not obj_id:
                print(self._t('no_ves_eso'))
                return True
            obj = self.objects.get(obj_id, {})
            if not obj.get("openable"):
                print(self._t('no_cerrar', o=obj.get('name', obj_id)))
                return True
            if not obj.get("open"):
                print(self._t('ya_cerrado'))
                return True
            obj["open"] = False
            print(self._t('cierras', o=obj.get('name', obj_id)))
            return True

        if verb == "METER":
            # METER obj1 EN obj2 (genérico; las responses tienen prioridad)
            if not noun1:
                print(self._t('que_meter'))
                return True
            if not noun2:
                print(self._t('donde_meter'))
                return True
            obj_id = self.find_object_by_noun(noun1, accessible_only=True)
            if not obj_id:
                print(self._t('no_ves_eso'))
                return True
            obj = self.objects.get(obj_id, {})
            if obj.get("location") not in ("INVEN", "PUESTO"):
                print(self._t('primero_coger', o=obj.get('name', obj_id)))
                return True
            container_id = self.find_object_by_noun(noun2, accessible_only=True)
            if not container_id:
                print(self._t('no_ves_eso'))
                return True
            if container_id == obj_id:
                print(self._t('no_meter_si'))
                return True
            container = self.objects.get(container_id, {})
            if not container.get("container"):
                print(self._t('no_contenedor_p',
                              o=container.get('name', container_id)))
                return True
            if container.get("openable") and not container.get("open"):
                print(self._t('cont_cerrado',
                              o=container.get('name', container_id).capitalize()))
                return True
            cap = container.get("capacity", 0)
            if cap > 0:
                contents_w = sum(self.get_object_weight(cid)
                                 for cid, co in self.objects.items()
                                 if co.get("location") == container_id)
                if contents_w + self.get_object_weight(obj_id) > cap:
                    print(self._t('no_cabe', o=container.get('name', container_id)))
                    return True
            obj["location"] = container_id
            obj["worn"] = False
            self.recalc_weight()
            print(self._t('metes', o=obj.get('name', obj_id),
                          c=container.get('name', container_id)))
            return True

        if verb == "SACAR":
            if not noun1:
                print(self._t('que_sacar'))
                return True
            # Buscar el objeto dentro de algún contenedor
            obj_id = self.find_object_by_noun(noun1, accessible_only=True)
            if not obj_id:
                print(self._t('no_ves_eso'))
                return True
            obj = self.objects.get(obj_id, {})
            container_id = obj.get("location")
            container = self.objects.get(container_id, {}) if container_id else {}
            if not container.get("container"):
                print(self._t('no_dentro'))
                return True
            # Mover provisionalmente y validar contra el peso real: si el
            # contenedor ya lo llevaba el jugador, el peso total no cambia.
            prev_loc = obj.get("location")
            obj["location"] = "INVEN"
            max_w = self._peso_max()
            if max_w is not None and self.recalc_weight() > max_w:
                obj["location"] = prev_loc
                self.recalc_weight()
                print(self._t('peso_sacar'))
                return True
            print(self._t('sacas', o=obj.get('name', obj_id),
                          c=container.get('name', container_id)))
            return True

        if verb == "PUNT":
            pts = self.variables.get("PUNTOS", 0)
            max_pts = self.meta.get("max_score", 0)
            print(self._t('puntuacion', p=pts))
            return True

        if verb == "GRABA":
            # GRABAR: una sola partida grabada, en memoria (como el RAMSAVE de
            # las maquinas nativas). No gasta turno y sobrevive a 'jugar otra
            # vez' (run() no la toca al reiniciar).
            self._grabada = self._estado()
            self._sin_turno = True
            print(self._t('grabada'))
            return True

        if verb == "RECUP":
            self._sin_turno = True
            if self._grabada is None:
                print(self._t('sin_grabar'))
                return True
            self._pon_estado(self._grabada)
            # como en las nativas, donde describir borra el texto de antes
            self.describe_location()
            print(self._t('recuperada'))
            return True

        if verb == "SALID":
            # SALIDAS: por donde se puede ir, sin describir otra vez la sala. A
            # oscuras no se ven, como no se ve la sala.
            if self.location_is_dark():
                print(self._t('oscuro_total'))
            else:
                print(self._linea_salidas(
                    self.locations.get(self.player_location, {})))
            return True

        if verb in ("ACABA", "SALIR"):
            # Confirmación delegada (p. ej. intérprete embebido en el editor)
            confirm = getattr(self, "confirm_quit", None)
            if callable(confirm):
                if confirm():
                    self.running = False
                return True
            # Sin consola interactiva (GUI, entrada redirigida): salir directo
            try:
                interactive = sys.stdin is not None and sys.stdin.isatty()
            except Exception:
                interactive = False
            if not interactive:
                self.running = False
                return True
            print(self._t('abandonar'))
            try:
                resp = input("> ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                resp = "s"
            if resp in ("s", "si", "sí", "yes", "y", "sim", "o", "oui"):
                self.running = False
            return True

        return False

    # ─── GRABAR / RECUPERAR ──────────────────────────────────────────────────

    def _estado(self):
        """Lo que guarda GRABAR: lo mismo que el RAMSAVE de las maquinas
        nativas (variables, objetos, temporizadores, sala y pantallas por sala)
        mas la cuenta de turnos."""
        return copy.deepcopy({
            'variables': self.variables, 'objects': self.objects,
            'timers': self.timers, 'player_location': self.player_location,
            'loc_pantalla': self.loc_pantalla, 'turns': self.turns})

    def _pon_estado(self, est):
        """RECUPERAR: deja la partida como estaba al GRABAR."""
        est = copy.deepcopy(est)
        for k, v in est.items():
            setattr(self, k, v)
        self.pantalla = None
        self.recalc_weight()

    # ─── BUCLE PRINCIPAL ─────────────────────────────────────────────────────

    def run(self):
        """Bucle principal. Con otra_partida (lo pone el reproductor de
        ventana), al acabar ofrece jugar otra vez, como las maquinas nativas:
        la partida vuelve a empezar de cero, pero la grabada se conserva."""
        while True:
            self._partida()
            if not (self.otra_partida and self._acabada):
                break
            try:
                input(self._t('otra_partida'))
            except (EOFError, KeyboardInterrupt):
                break
            self.__init__(self.game)

    def _partida(self):
        """Una partida, de la presentacion al final."""
        title = self.meta.get("title", "Aventura sin título")
        print(f"\n{title}")
        self._palabras = (None, None, None)   # on_start: aun no hay orden

        start_msg = self.meta.get("start_message", "")

        # CONDACTS on_start: tras la presentacion, ANTES del mensaje inicial
        self.execute_condact_blocks(self.condacts.get("on_start", []))

        if start_msg:
            if self.imagen_intro:
                self.pantalla = self.imagen_intro
            print(f"\n{start_msg}\n")
            if self.imagen_intro:
                # para que se vea la imagen de la presentacion (describir la
                # sala la quita); en el reproductor, input es su caja de texto
                input(self._t('pulsa_enter'))

        # Describir localización inicial
        self.describe_location()

        # on_enter de la localización inicial (antes nunca se ejecutaba;
        # solo se lanzaba al entrar andando)
        self.execute_condact_blocks(
            self.locations.get(self.player_location, {}).get("on_enter", []))

        while self.running:
            # Prompt
            try:
                print()
                raw = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n" + self._t('hasta_luego'))
                break

            # ENTER sin nada: un turno como otro cualquiera (el reloj corre,
            # como en las maquinas nativas) con su propio mensaje, que cada
            # juego redacta en metadata['mensajes']['linea_vacia']; sin el, el
            # de "No entiendo".
            vacia = not raw
            if not vacia:
                self.last_command = raw
            self.turns += 1
            self._sin_turno = False

            # Parsear, y luego before_turn: como en las maquinas (y en PAWS),
            # before_turn ya ve VERB, NOUN1 y NOUN2 de la orden, y los ven
            # tambien los temporizadores y after_turn. Hasta la 3.0 el PC
            # corria before_turn antes de analizar y ninguno de los tres veia
            # las palabras.
            verb, noun1, noun2 = self.parse(raw)
            self._palabras = (verb, noun1, noun2)

            # CONDACTS before_turn
            self.execute_condact_blocks(self.condacts.get("before_turn", []))
            if not self.running:
                break

            # 1. Responses en BASIC (condacts.responses con ON/ENDON/MATCH).
            # Corren tambien sin verbo y con la linea vacia, como en las
            # maquinas (dispatch: run_response antes de d_vacio): ON * LLAVE
            # con VERB _ contesta a un nombre suelto, que es como los juegos
            # de DAAD preguntan algo. Hasta la 3.2 el PC decia "No entiendo"
            # sin mirarlas.
            handled = False
            resp_script = self.condacts.get("responses", "")
            if resp_script:
                basic = PAWSBasic(self)
                basic._current_verb  = verb
                basic._current_noun1 = noun1
                basic._current_noun2 = noun2
                basic.run(resp_script)
                # MATCH fue llamado, o el script terminó la partida (END):
                # en ambos casos no hay que caer a los built-ins (END
                # detiene el script antes de su MATCH y sin esto se
                # imprimía "No puedes hacer eso." tras el final).
                handled = basic._stop or not self.running

            if handled:
                pass
            elif vacia:
                print(self._t('linea_vacia') or self._no_entiendo())
            elif not verb:
                print(self._no_entiendo())
                # El turno cuenta igualmente: before_turn ya corrió, así que
                # timers y after_turn también deben correr (antes se saltaban
                # y el reloj de misión se congelaba con entradas no válidas).
            else:
                # 2. Responses en formato JSON legacy (compatibilidad)
                if not handled:
                    handled = self.find_response(verb, noun1, noun2)

                # 3. Comandos built-in del intérprete
                if not handled:
                    handled = self.handle_builtin(verb, noun1, noun2)

                if not handled:
                    print(self._t('no_hacer'))

            if not self.running:
                break
            # GRABAR / RECUPERAR no gastan turno: ni temporizadores ni
            # after_turn, como en las maquinas nativas (noturn)
            if self._sin_turno:
                continue

            # Tick timers
            self.tick_timers()

            # CONDACTS after_turn
            self.execute_condact_blocks(self.condacts.get("after_turn", []))

        # acabada de verdad (END o ACABAR), no porque se cerro la ventana
        self._acabada = not self.running
        print("\n" + self._t('fin_aventura'))


# ─── CARGA DE ARCHIVO ────────────────────────────────────────────────────────

def load_game(path: str) -> dict:
    """Carga un juego desde YAML (o JSON)."""
    if not os.path.exists(path):
        print(f"ERROR: Archivo no encontrado: {path}")
        sys.exit(1)
    with open(path, 'r', encoding='utf-8') as f:
        if path.lower().endswith('.json'):
            return json.load(f)
        return yaml.safe_load(f)


def main():
    parser = argparse.ArgumentParser(description='Scriba')
    parser.add_argument('game', help='Archivo de juego (.yaml o .json)')
    args = parser.parse_args()
    game = load_game(args.game)
    interp = PAWSInterpreter(game)
    interp.run()


if __name__ == '__main__':
    main()
