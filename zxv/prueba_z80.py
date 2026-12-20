# -*- coding: utf-8 -*-
"""
prueba_z80.py - Compara el Z80 en C del anfitrion del ZX-V (zxv/z80.c) con
z80.py, el simulador con el que se verifica el motor en las demas maquinas.

Genera programas al azar con las instrucciones que usa el motor (todas las
de ALU, rotaciones, BIT/SET/RES, bloques, IX/IY...), los ejecuta en los dos
y compara registros, flags (sin los bits 3 y 5) y memoria tras CADA orden.

    python zxv/prueba_z80.py [programas] [semilla]

Necesita el gcc de msys2 (C:/msys64/mingw64/bin) para el arnes de PC.
"""
import os
import random
import struct
import subprocess
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
import z80 as pz          # noqa: E402
import z80asm             # noqa: E402

GCC = r'C:\msys64\mingw64\bin\gcc.exe'
EXE = os.path.join(os.environ.get('TEMP', AQUI), 'scriba_prueba_z80.exe')

R8 = ['a', 'b', 'c', 'd', 'e', 'h', 'l']
ALU = ['add a,', 'adc a,', 'sub ', 'sbc a,', 'and ', 'xor ', 'or ', 'cp ']
ROT = ['rlc', 'rrc', 'rl', 'rr', 'sla', 'sra', 'srl']
DATOS = 0x8000


def compila():
    fuentes = [os.path.join(AQUI, 'z80.c'), os.path.join(AQUI, 'prueba_z80.c')]
    if os.path.isfile(EXE) and all(os.path.getmtime(EXE) > os.path.getmtime(f) for f in fuentes):
        return
    env = dict(os.environ)
    env['PATH'] = os.path.dirname(GCC) + os.pathsep + env.get('PATH', '')
    subprocess.check_call([GCC, '-O2', '-Wall', '-o', EXE] + fuentes, env=env)


def puntero(rnd, reg):
    return '        ld    %s,&%04X' % (reg, DATOS + rnd.randrange(0, 200))


def instruccion(rnd, n):
    """Una o varias lineas de ensamblador; las de memoria cargan antes su
    puntero para no escribir encima del programa."""
    t = rnd.randrange(30)
    d = rnd.randrange(-20, 20)
    ix = rnd.choice(['ix', 'iy'])
    dd = '(%s%+d)' % (ix, d)
    if t == 0:
        return ['        %s%s' % (rnd.choice(ALU), rnd.choice(R8))]
    if t == 1:
        return ['        %s%d' % (rnd.choice(ALU), rnd.randrange(256))]
    if t == 2:
        return [puntero(rnd, 'hl'), '        %s(hl)' % rnd.choice(ALU)]
    if t == 3:
        return [puntero(rnd, ix), '        %s%s' % (rnd.choice(ALU), dd)]
    if t == 4:
        return ['        %s %s' % (rnd.choice(['inc', 'dec']), rnd.choice(R8))]
    if t == 5:
        return [puntero(rnd, 'hl'), '        %s (hl)' % rnd.choice(['inc', 'dec'])]
    if t == 6:
        return [puntero(rnd, ix), '        %s %s' % (rnd.choice(['inc', 'dec']), dd)]
    if t == 7:
        return ['        add   hl,%s' % rnd.choice(['bc', 'de', 'hl', 'sp'])]
    if t == 8:
        return ['        %s hl,%s' % (rnd.choice(['adc', 'sbc']), rnd.choice(['bc', 'de', 'hl', 'sp']))]
    if t == 9:
        return ['        add   hl,%s' % rnd.choice(['bc', 'de'])]
    if t == 10:
        return ['        %s %s' % (rnd.choice(['inc', 'dec']), rnd.choice(['bc', 'de', 'hl', 'ix', 'iy']))]
    if t == 11:
        return ['        ' + rnd.choice(['rlca', 'rrca', 'rla', 'rra', 'daa', 'cpl', 'neg', 'scf', 'ccf'])]
    if t == 12:
        return ['        %s %s' % (rnd.choice(ROT), rnd.choice(R8))]
    if t == 13:
        return [puntero(rnd, 'hl'), '        %s (hl)' % rnd.choice(ROT)]
    if t == 14:
        return [puntero(rnd, 'hl'), '        %s (hl)' % rnd.choice(ROT)]
    if t == 15:
        op = rnd.choice(['bit', 'set', 'res'])
        return ['        %s %d,%s' % (op, rnd.randrange(8), rnd.choice(R8))]
    if t == 16:
        op = rnd.choice(['bit', 'set', 'res'])
        return [puntero(rnd, 'hl'), '        %s %d,(hl)' % (op, rnd.randrange(8))]
    if t == 17:
        op = rnd.choice(['bit', 'set', 'res'])
        return [puntero(rnd, 'hl'), '        %s %d,(hl)' % (op, rnd.randrange(8))]
    if t == 18:
        a, b = rnd.choice(R8), rnd.choice(R8)
        return ['        ld    %s,%s' % (a, b)]
    if t == 19:
        return [puntero(rnd, 'hl'), '        ld    %s,(hl)' % rnd.choice(R8)]
    if t == 20:
        return [puntero(rnd, ix), '        ld    %s,%s' % (rnd.choice(R8), dd)]
    if t == 21:
        return [puntero(rnd, ix), '        ld    %s,%s' % (dd, rnd.choice(R8 + ['%d' % rnd.randrange(256)]))]
    if t == 22:
        return ['        ' + rnd.choice(['ex    de,hl', "ex    af,af'", 'exx'])]
    if t == 23:
        # sin AF: llevaria a la memoria los bits 3 y 5 de F, que el motor
        # no mira y los dos simuladores no calculan igual
        r = rnd.choice(['bc', 'de', 'hl', 'ix', 'iy'])
        s = rnd.choice(['bc', 'de', 'hl', 'ix', 'iy'])
        return ['        push  %s' % r, '        pop   %s' % s]
    if t == 24:
        op = rnd.choice(['ldi', 'ldd', 'ldir', 'lddr'])
        return [puntero(rnd, 'hl'), puntero(rnd, 'de'),
                '        ld    bc,%d' % rnd.randrange(0, 12), '        ' + op]
    if t == 25:
        return ['        ex    (sp),hl']
    if t == 26:
        cc = rnd.choice(['nz', 'z', 'nc', 'c'])
        return ['        jr    %s,s%d' % (cc, n), '        inc   b', 's%d:' % n]
    if t == 27:
        cc = rnd.choice(['nz', 'z', 'nc', 'c', 'po', 'pe', 'p', 'm'])
        return ['        jp    %s,s%d' % (cc, n), '        inc   c', 's%d:' % n]
    if t == 28:
        r = rnd.choice(['bc', 'de', 'hl'])
        return ['        ld    (&%04X),%s' % (DATOS + 210 + rnd.randrange(20), r),
                '        ld    %s,(&%04X)' % (rnd.choice(['bc', 'de', 'hl']),
                                              DATOS + 200 + rnd.randrange(30))]
    return ['        ld    b,%d' % rnd.randrange(1, 4), 'd%d:    inc   e' % n,
            '        djnz  d%d' % n]


def programa(rnd, largo=60):
    L = []
    for n in range(largo):
        L += instruccion(rnd, n)
    L.append('fin:    nop')
    return '\n'.join(L) + '\n'


def una(rnd):
    org = 0x4000
    src = programa(rnd)
    code, sym = z80asm.assemble(src, org=org)
    mem = bytearray(rnd.randrange(256) for _ in range(65536))
    mem[org:org + len(code)] = code
    regs = [org, 0x9000] + [rnd.randrange(65536) for _ in range(6)]
    # z80.py
    cpu = pz.Z80(bytearray(mem))
    cpu.pc, cpu.sp, cpu.af, cpu.bc, cpu.de, cpu.hl, cpu.ix, cpu.iy = regs
    traza = []
    fin = sym['fin']
    pasos = 0
    while cpu.pc != fin and pasos < 5000:
        try:
            cpu.step()
        except RuntimeError as e:      # z80.py no la tiene: el motor tampoco
            return 'SALTA ' + str(e)
        pasos += 1
        s = 0
        for b in cpu.mem:
            s = (s * 31 + b) & 0xFFFFFFFF
        traza.append('%04X %04X %04X %04X %04X %04X %04X %04X %08X' % (
            cpu.pc, cpu.sp, cpu.af & 0xFFD7, cpu.bc, cpu.de, cpu.hl, cpu.ix, cpu.iy, s))
    entrada = bytes(mem) + struct.pack('<8HI', *regs, pasos)
    salida = subprocess.run([EXE], input=entrada, stdout=subprocess.PIPE, check=True).stdout
    c = salida.decode('ascii').split()
    c = [' '.join(c[i:i + 9]) for i in range(0, len(c), 9)]
    for k, (a, b) in enumerate(zip(traza, c)):
        if a != b:
            lineas = [l for l in src.split('\n') if l.strip()]
            pc0 = int(traza[k - 1].split()[0], 16) if k else org
            return 'paso %d distinto (orden en &%04X: %s)\n  antes : %s\n  z80.py: %s\n  z80.c : %s' % (
                k, pc0, mem[pc0:pc0 + 4].hex(), traza[k - 1] if k else '-', a, b)
    if len(c) != len(traza):
        return 'distinto numero de pasos: %d / %d' % (len(traza), len(c))
    return None


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    semilla = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    compila()
    rnd = random.Random(semilla)
    saltados = {}
    for i in range(n):
        mal = una(rnd)
        if mal and mal.startswith('SALTA '):
            k = mal.split(' en ')[0][6:]
            saltados[k] = saltados.get(k, 0) + 1
            continue
        if mal:
            print('programa %d: %s' % (i, mal))
            sys.exit(1)
    print('%d programas, todo igual' % (n - sum(saltados.values())))
    for k, v in sorted(saltados.items()):
        print('  saltados %d (z80.py no tiene %s)' % (v, k))


if __name__ == '__main__':
    main()
