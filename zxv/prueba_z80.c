/*
 * prueba_z80.c - Arnes de PC para comparar zxv/z80.c con z80.py (lo usa
 * zxv/prueba_z80.py). Lee de la entrada: 65536 bytes de memoria, y despues
 * pc, sp, af, bc, de, hl, ix, iy (u16 cada uno) y el numero de pasos (u32).
 * Escribe una linea por paso: los registros y una suma de la memoria.
 */
#include <stdio.h>
#include <string.h>
#ifdef _WIN32
#include <io.h>
#include <fcntl.h>
#endif
#include "z80.h"

static uint8_t mem[65536];

void z80_host(Z80 *z, int n) { (void)z; (void)n; }
void z80_halt(Z80 *z) { (void)z; }
uint8_t z80_in(Z80 *z, uint16_t port) { (void)z; (void)port; return 0xFF; }
void z80_out(Z80 *z, uint16_t port, uint8_t v) { (void)z; (void)port; (void)v; }

static uint16_t lee16(FILE *f) { int lo = fgetc(f), hi = fgetc(f); return (uint16_t)(lo | (hi << 8)); }

int main(void)
{
#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
#endif
    if (fread(mem, 1, 65536, stdin) != 65536)
        return 1;
    Z80 z;
    memset(&z, 0, sizeof z);
    z.pc = lee16(stdin); z.sp = lee16(stdin); z.af = lee16(stdin); z.bc = lee16(stdin);
    z.de = lee16(stdin); z.hl = lee16(stdin); z.ix = lee16(stdin); z.iy = lee16(stdin);
    unsigned pasos = lee16(stdin);
    pasos |= (unsigned)lee16(stdin) << 16;
    for (int i = 0; i < 4; i++)
        z80_slot[i] = mem + 16384 * i;
    z80_init();
    /* un paso cada vez: z80_run con z80_stop puesto ejecuta cero, asi que
     * se usa el truco de parar tras cada orden desde fuera */
    extern void z80_step_uno(Z80 *z);
    for (unsigned k = 0; k < pasos; k++) {
        z80_step_uno(&z);
        uint32_t s = 0;
        for (int i = 0; i < 65536; i++)
            s = s * 31 + mem[i];
        printf("%04X %04X %04X %04X %04X %04X %04X %04X %08X\n", z.pc, z.sp,
               z.af & 0xFFD7, z.bc, z.de, z.hl, z.ix, z.iy, s);
    }
    return 0;
}
