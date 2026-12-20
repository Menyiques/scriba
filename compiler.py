#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import sys, io
# En modo --windowed (PyInstaller) no hay consola: sys.stdout/stderr son None.
if getattr(sys.stdout, 'buffer', None) is not None:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
if getattr(sys.stderr, 'buffer', None) is not None:
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
"""
Scriba - validador de aventuras conversacionales
Valida un juego (YAML o JSON): estructura, referencias entre entidades y
sintaxis de los scripts BASIC (condacts). NO genera ningún binario: el
intérprete de Python y el exportador a ZX Spectrum leen el YAML directamente.

Uso:  python compiler.py juego.yaml          → valida y muestra errores/avisos
      python compiler.py -v juego.yaml       → además resumen del juego
"""

import json
import yaml
import os
import argparse
import paws_lang


def validate_game(game: dict) -> list[str]:
    """Valida la estructura del juego y devuelve lista de errores."""
    errors = []

    # Metadata obligatoria
    meta = game.get("metadata", {})
    for field in ["title", "author", "start_location"]:
        if field not in meta:
            errors.append(f"metadata.{field} es obligatorio")

    # Localización inicial debe existir
    start_loc = meta.get("start_location")
    locations = game.get("locations", {})
    if start_loc and start_loc not in locations:
        errors.append(f"start_location '{start_loc}' no existe en locations")

    # Verificar salidas de localizaciones
    valid_dirs = ('N', 'S', 'E', 'O', 'U', 'D')
    for loc_id, loc in locations.items():
        for direction, dest in loc.get("exits", {}).items():
            if direction not in valid_dirs:
                errors.append(f"locations.{loc_id}.exits: dirección '{direction}' "
                              f"no válida (usa N/S/E/O/U/D)")
            if dest and dest not in locations:
                errors.append(f"locations.{loc_id}.exits.{direction} → '{dest}' no existe")

    # Verificar objetos
    objects = game.get("objects", {})
    for obj_id, obj in objects.items():
        # Location válida
        loc = obj.get("location")
        _esp = ("@INVEN", "@ONME", "@NOWHERE", "INVEN", "PUESTO", "NADA")
        if loc and str(loc).upper() not in _esp \
                and loc not in locations and loc not in objects:
            errors.append(f"objects.{obj_id}.location '{loc}' no existe")

        # Llave del contenedor existe
        key = obj.get("key")
        if key and key not in objects:
            errors.append(f"objects.{obj_id}.key '{key}' no existe en objects")

    # Detectar ciclos de contención (A dentro de B dentro de A): provocarían
    # recursión infinita al calcular pesos
    reported_cycles = set()
    for obj_id in objects:
        seen = {obj_id}
        cur = objects[obj_id].get("location")
        while cur in objects:
            if cur in seen:
                cyc = frozenset(seen)
                if cyc not in reported_cycles:
                    reported_cycles.add(cyc)
                    errors.append(f"objects: ciclo de contención que incluye "
                                  f"'{obj_id}' y '{cur}'")
                break
            seen.add(cur)
            cur = objects[cur].get("location")

    # Verificar timers
    timers = game.get("timers", {})
    for tim_id, tim in timers.items():
        if tim.get("turns", 0) <= 0:
            errors.append(f"timers.{tim_id}.turns debe ser > 0")

    return errors


# ─── VALIDACIÓN DE SCRIPTS BASIC ─────────────────────────────────────────────

_OBJ_CMDS = {'GET', 'DROP', 'LIT', 'UNLIT', 'OPEN', 'CLOSE', 'LOCK', 'UNLOCK',
             'DESTROY', 'WEAR', 'REMOVE'}


def _resolves_to_object(arg: str, objects: dict) -> bool:
    """¿arg es un id de objeto o coincide con el noun (5 letras) de alguno?
    #DOALL es el objeto de la vuelta de un DOALL."""
    if arg in objects or arg.upper() == '#DOALL':
        return True
    a5 = arg[:5].upper()
    return any((o.get("noun") or "")[:5].upper() == a5 for o in objects.values())


def validate_script(name: str, script, game: dict, errors: list, warnings: list):
    """
    Valida un script BASIC: bloques IF/ENDIF y ON/ENDON equilibrados y
    referencias a objetos/localizaciones/timers existentes.
    Los bloques en formato JSON legacy se ignoran.
    """
    if isinstance(script, list):
        if not script or not isinstance(script[0], str):
            return  # formato JSON legacy
        lines = script
    elif isinstance(script, str):
        lines = script.split('\n')
    else:
        return

    objects   = game.get("objects", {})
    locations = game.get("locations", {})
    timers    = game.get("timers", {})
    if_depth = on_depth = 0
    prev_was_on = False
    # Subrutinas: SUB nombre ... ENDSUB solo al nivel de arriba de una seccion
    # de condacts; CALL tiene que nombrar una que exista; RETURN, dentro de una
    subs = paws_lang.subs_del_juego(game) if paws_lang else {}
    en_condacts = name.startswith('condacts.')
    en_sub = None
    doall_depth = 0
    aviso_doall = False

    for raw in lines:
        code = raw.strip()
        if not code:
            continue
        parts = code.split(None, 1)
        if parts[0].isdigit():  # quitar número de línea
            code = parts[1].strip() if len(parts) > 1 else ''
            if not code:
                continue
        tokens = code.split()
        cmd = tokens[0].upper()
        up  = code.upper()

        if paws_lang and paws_lang.es_sub(code):
            nom = paws_lang.es_sub(code)
            if not en_condacts:
                errors.append(f"{name}: SUB {tokens[1]}: las subrutinas se escriben "
                              f"en los condacts (respuestas, before_turn...), no aquí")
            elif en_sub or if_depth or on_depth:
                errors.append(f"{name}: SUB {tokens[1]} dentro de otro bloque: las "
                              f"subrutinas van fuera de los ON, los IF y otras SUB")
            en_sub = nom
            sub_if = if_depth
        elif cmd == 'SUB':
            errors.append(f"{name}: '{code}': SUB lleva un nombre de letras, "
                          f"números y _ (SUB abre_puerta)")
        elif cmd == 'ENDSUB':
            if not en_sub:
                errors.append(f"{name}: ENDSUB sin SUB")
            elif if_depth != sub_if:
                errors.append(f"{name}: SUB {en_sub}: algún IF sin ENDIF")
                if_depth = sub_if
            en_sub = None
        elif cmd == 'CALL':
            if len(tokens) < 2:
                errors.append(f"{name}: CALL sin nombre de subrutina")
            elif tokens[1].upper() not in subs:
                errors.append(f"{name}: CALL {tokens[1]}: no hay ninguna SUB {tokens[1]}")
        elif cmd == 'RETURN':
            if not en_sub:
                errors.append(f"{name}: RETURN fuera de una subrutina (SUB ... ENDSUB)")
        elif cmd == 'DOALL':
            doall_depth += 1
            dest = tokens[1] if len(tokens) > 1 else ''
            if not dest:
                errors.append(f"{name}: DOALL sin destino (DOALL @sala, INVEN, PUESTO, "
                              f"AQUI o #contenedor)")
            elif dest.upper() == '#DOALL':
                errors.append(f"{name}: DOALL #DOALL: el destino no puede ser el objeto de "
                              f"otro DOALL")
            elif dest not in locations and dest not in objects \
                    and dest.upper() not in ("@INVEN", "@ONME", "@NOWHERE", "INVEN",
                                             "PUESTO", "NADA", "AQUI", "@AQUI"):
                errors.append(f"{name}: DOALL {dest}: no es una localización, INVEN, "
                              f"PUESTO, NADA, AQUI ni un objeto")
        elif cmd == 'ENDDOALL':
            doall_depth -= 1
            if doall_depth < 0:
                errors.append(f"{name}: ENDDOALL sin DOALL")
                doall_depth = 0
        elif cmd == 'IF' and ' THEN' in up:
            if_depth += 1
            # Validar la sintaxis de la condición con el parser compartido
            cond = code[2:up.rfind(' THEN')].strip()
            try:
                paws_lang.parse_condition(cond)
            except paws_lang.ParseError as e:
                errors.append(f"{name}: condición inválida '{cond}': {e}")
        elif cmd == 'LET' and '=' in code:
            # Validar la sintaxis de la expresión del LET
            rhs = code.split('=', 1)[1].strip()
            try:
                paws_lang.parse_expr(rhs)
            except paws_lang.ParseError as e:
                errors.append(f"{name}: expresión LET inválida '{rhs}': {e}")
        elif cmd == 'ENDIF':
            if_depth -= 1
            if if_depth < 0:
                errors.append(f"{name}: ENDIF sin IF")
                if_depth = 0
        elif cmd == 'ON':
            # Varias cabeceras ON consecutivas comparten un cuerpo y un solo
            # ENDON: solo abren nivel en la primera del grupo.
            if not prev_was_on:
                on_depth += 1
        elif cmd == 'ENDON':
            on_depth -= 1
            if on_depth < 0:
                errors.append(f"{name}: ENDON sin ON")
                on_depth = 0
        elif cmd in _OBJ_CMDS and len(tokens) > 1:
            if not _resolves_to_object(tokens[1], objects):
                warnings.append(f"{name}: {cmd} '{tokens[1]}' no es un objeto conocido")
        elif cmd == 'GOTO' and len(tokens) > 1:
            if tokens[1] not in locations:
                errors.append(f"{name}: GOTO '{tokens[1]}' no existe en locations")
        elif cmd in ('TIMER_START', 'TIMER_STOP', 'TIMER_RESET') and len(tokens) > 1:
            if tokens[1] not in timers:
                errors.append(f"{name}: {cmd} '{tokens[1]}' no existe en timers")
        elif cmd in ('CREATE', 'PUT') and len(tokens) > 2:
            if not _resolves_to_object(tokens[1], objects):
                warnings.append(f"{name}: {cmd} '{tokens[1]}' no es un objeto conocido")
            dest = tokens[2]
            if dest not in locations \
               and dest.upper() not in ("@INVEN", "@ONME", "@NOWHERE",
                                        "INVEN", "PUESTO", "NADA", "AQUI", "@AQUI") \
               and dest not in objects:
                errors.append(f"{name}: destino '{dest}' de {cmd} no existe")
        elif cmd in ('PUTIN', 'TAKEOUT') and len(tokens) > 2:
            for a in tokens[1:3]:
                if not _resolves_to_object(a, objects):
                    warnings.append(f"{name}: {cmd} '{a}' no es un objeto conocido")

        prev_was_on = (cmd == 'ON')
        if '#DOALL' in up and doall_depth == 0 and not en_sub and cmd != 'DOALL' \
                and not aviso_doall:
            warnings.append(f"{name}: #DOALL fuera de un DOALL: no es ningún objeto")
            aviso_doall = True

    if doall_depth:
        errors.append(f"{name}: {doall_depth} DOALL sin ENDDOALL")
    if en_sub:
        errors.append(f"{name}: SUB {en_sub} sin ENDSUB")
    if if_depth:
        errors.append(f"{name}: {if_depth} IF sin ENDIF")
    if on_depth:
        errors.append(f"{name}: {on_depth} ON sin ENDON")


# ─── Predicados: ninguna condición debe usar uno que el motor no conozca ─────
#
# Un predicado desconocido no es un detalle de estilo: ningún backend puede
# evaluarlo, así que la condición se comporta de forma distinta a la escrita
# (el intérprete la da por falsa y avisa; un export la emite como constante).
# Esta comprobación caza tanto un CARRIED mal tecleado como un predicado que
# un refactor del motor se haya dejado por el camino.

def _script_lines(script):
    if isinstance(script, list):
        return script if (script and isinstance(script[0], str)) else []
    if isinstance(script, str):
        return script.split('\n')
    return []


def _iter_conditions(script):
    """Condición de cada IF del script, ya sin el 'IF' ni el 'THEN'."""
    for raw in _script_lines(script):
        code = raw.strip()
        parts = code.split(None, 1)
        if parts and parts[0].isdigit():
            code = parts[1].strip() if len(parts) > 1 else ''
        if code[:3].upper() not in ('IF ', 'IF'):
            continue
        if code[:2].upper() != 'IF' or (len(code) > 2 and not code[2].isspace()):
            continue
        cond = code[2:].strip()
        up = cond.upper()
        if up.endswith(' THEN'):
            cond = cond[:-5].strip()
        elif up.endswith('THEN') and len(cond) > 4:
            cond = cond[:-4].strip()
        if cond:
            yield cond


def _walk_preds(node):
    if not isinstance(node, tuple):
        return
    if node[0] == 'pred':
        yield node[1]
    elif node[0] in ('or', 'and'):
        for hijo in node[1]:
            yield from _walk_preds(hijo)
    elif node[0] == 'not':
        yield from _walk_preds(node[1])


def _secciones_con_script(game):
    for sec, script in (game.get('condacts') or {}).items():
        yield f'condacts.{sec}', script
    for lid, loc in (game.get('locations') or {}).items():
        for hook in ('on_enter', 'on_look'):
            yield f'locations.{lid}.{hook}', (loc or {}).get(hook)
    for tid, tim in (game.get('timers') or {}).items():
        yield f'timers.{tid}.on_expire', (tim or {}).get('on_expire')


def check_predicates(game: dict, errors: list):
    """Añade a 'errors' cada condición que use un predicado desconocido."""
    if paws_lang is None:
        return
    for name, script in _secciones_con_script(game):
        for cond in _iter_conditions(script):
            try:
                ast = paws_lang.parse_condition(cond)
            except Exception:
                continue          # la sintaxis ya la valida validate_script
            for kw in _walk_preds(ast):
                if kw.upper() not in paws_lang.PREDICATES:
                    errors.append(
                        f"{name}: 'IF {cond}' usa '{kw}', que no es un "
                        f"predicado conocido. Ningún motor sabe evaluarlo: "
                        f"la condición no hará lo que dice.")


def validate_scripts(game: dict) -> tuple:
    """Valida todos los scripts BASIC del juego. Devuelve (errors, warnings)."""
    errors, warnings = [], []

    for sec, script in game.get("condacts", {}).items():
        validate_script(f"condacts.{sec}", script, game, errors, warnings)

    for lid, loc in game.get("locations", {}).items():
        for hook in ("on_enter", "on_look"):
            validate_script(f"locations.{lid}.{hook}", loc.get(hook),
                            game, errors, warnings)

    for tid, tim in game.get("timers", {}).items():
        validate_script(f"timers.{tid}.on_expire", tim.get("on_expire"),
                        game, errors, warnings)

    check_predicates(game, errors)

    # Dos SUB con el mismo nombre: valdría la primera y la otra no se llamaría
    if paws_lang:
        vistos = {}
        for sec, script in (game.get("condacts") or {}).items():
            for ln in paws_lang._codigo_lineas(script):
                nom = paws_lang.es_sub(ln)
                if nom and nom in vistos:
                    errors.append(f"condacts.{sec}: SUB {nom} repetida (ya está en "
                                  f"condacts.{vistos[nom]}); vale la primera")
                elif nom:
                    vistos[nom] = sec
        if len(vistos) > paws_lang.SUB_MAX:
            errors.append(f"condacts: {len(vistos)} subrutinas; las máquinas "
                          f"admiten {paws_lang.SUB_MAX}")

    # Nouns duplicados entre objetos: el parser solo distingue las primeras
    # 5 letras, así que dos objetos con el mismo noun son ambiguos
    seen_nouns = {}
    for oid, obj in game.get("objects", {}).items():
        n5 = (obj.get("noun") or "")[:5].upper()
        if not n5:
            warnings.append(f"objects.{oid}: sin noun — el jugador no podrá "
                            f"referirse a él")
            continue
        if n5 in seen_nouns:
            warnings.append(f"objects: '{seen_nouns[n5]}' y '{oid}' comparten "
                            f"el noun '{n5}' (ambiguo para el parser)")
        else:
            seen_nouns[n5] = oid

    return errors, warnings


def check_vocabulary(game: dict) -> tuple:
    """
    Analiza el vocabulario. Devuelve (truncated, duplicates):
    - truncated: aliases más largos de 5 caracteres (el intérprete los trunca)
    - duplicates: misma palabra (5 letras) asignada a dos entradas distintas —
      solo una "ganará" en el intérprete.
    """
    vocab = game.get("vocabulary", {})
    truncated = []
    duplicates = []
    assigned = {}   # w5 → (section, key)

    section_types = [("verbs", "VERB"), ("nouns", "NOUN"), ("prepositions", "PREP")]
    for section, tipo in section_types:
        for key, aliases in vocab.get(section, {}).items():
            seen = set()
            for alias in (aliases or []):
                if len(alias) > 5:
                    truncated.append(f"'{alias}' → '{alias[:5]}' ({section}/{key})")
                w5 = alias[:5].upper()
                if w5 in seen:
                    continue
                seen.add(w5)
                prev = assigned.get(w5)
                if prev and prev != (section, key):
                    duplicates.append(
                        f"'{w5}' en {prev[0]}/{prev[1]} y {section}/{key} "
                        f"(ganará {section}/{key})")
                assigned[w5] = (section, key)

    return truncated, duplicates


def normalize_vocabulary(game: dict, verbose: bool = False) -> dict:
    """Imprime los avisos de vocabulario (ver check_vocabulary)."""
    truncated, duplicates = check_vocabulary(game)

    if truncated and verbose:
        print(f"  Aliases truncados a 5 chars ({len(truncated)}):")
        for w in truncated[:10]:
            print(f"  {w}")
        if len(truncated) > 10:
            print(f"  ... y {len(truncated)-10} más")

    if duplicates:
        print(f"AVISO: aliases duplicados en el vocabulario ({len(duplicates)}):")
        for w in duplicates:
            print(f"  {w}")

    return game


def validate_file(input_path: str, verbose: bool = False) -> bool:
    """Valida un juego YAML/JSON. Devuelve True si no hay errores."""

    print(f"[Scriba] Leyendo: {input_path}")

    try:
        with open(input_path, 'r', encoding='utf-8') as f:
            if input_path.lower().endswith('.json'):
                game = json.load(f)
            else:
                game = yaml.safe_load(f)
    except (json.JSONDecodeError, yaml.YAMLError) as e:
        print(f"ERROR: Formato inválido: {e}")
        return False
    except FileNotFoundError:
        print(f"ERROR: Archivo no encontrado: {input_path}")
        return False

    # Estructura + scripts BASIC (condacts, on_enter, on_expire...)
    errors = validate_game(game)
    s_errors, s_warnings = validate_scripts(game)
    errors += s_errors

    if s_warnings:
        print(f"AVISOS EN SCRIPTS ({len(s_warnings)}):")
        for w in s_warnings:
            print(f"  ! {w}")

    # Avisos de vocabulario (aliases truncados, duplicados)
    normalize_vocabulary(game, verbose=verbose)

    if errors:
        print(f"ERRORES ({len(errors)}):")
        for err in errors:
            print(f"  ✗ {err}")
        return False

    print("[Scriba] OK  El juego es válido (sin errores)")

    # Compatibilidad por plataforma: lo que el juego usa y un destino no tiene.
    try:
        import capabilities
        for target in ('spectrum', 'next', 'cpc', 'msx2', 'pcw', 'zxv'):
            aviso = capabilities.report(game, target)
            if aviso:
                print(aviso)
    except Exception:
        pass

    if verbose:
        meta = game.get("metadata", {})
        print(f"\n  Título:        {meta.get('title', 'Sin título')}")
        print(f"  Autor:         {meta.get('author', 'Desconocido')}")
        print(f"  Localizaciones:{len(game.get('locations', {}))}")
        print(f"  Objetos:       {len(game.get('objects', {}))}")
        print(f"  Timers:        {len(game.get('timers', {}))}")

    return True


def main():
    parser = argparse.ArgumentParser(
        description='Scriba - Valida aventuras conversacionales (YAML/JSON)',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos:
  python compiler.py juego.yaml       → valida y muestra errores/avisos
  python compiler.py -v juego.yaml    → además un resumen del juego

El intérprete (interpreter.py) y el exportador a ZX (spectrum_export.py)
leen el YAML directamente; ya no se genera ningún binario .pawb.
        """
    )
    parser.add_argument('input', help='Archivo de entrada (.yaml o .json)')
    parser.add_argument('-v', '--verbose', action='store_true', help='Salida detallada')
    args = parser.parse_args()
    sys.exit(0 if validate_file(args.input, verbose=args.verbose) else 1)


if __name__ == '__main__':
    main()
