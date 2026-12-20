/*
 * z80.h - Un Z80 en C para el anfitrion del ZX-V.
 *
 * El ZX-V lleva un RISC-V, no un Z80, y Scriba tiene un solo motor para todas
 * sus maquinas: el de game_engine.ENGINE_ASM, en Z80. Este nucleo lo ejecuta
 * tal cual; lo que en las otras maquinas es hardware (pantalla, teclado, AY,
 * bancos) aqui son "llamadas al anfitrion": la instruccion ED FE nn, que en un
 * Z80 de verdad es un NOP de dos bytes y aqui llama a z80_host(nn).
 *
 * No cuenta ciclos: el motor se sincroniza con HALT (50 Hz), y HALT llama a
 * z80_halt(). Las interrupciones no se vectorizan nunca (no hay gestor que
 * haga nada util). Los bits 3 y 5 de F no se imitan: el motor no los mira.
 */
#ifndef SCRIBA_Z80_H
#define SCRIBA_Z80_H

#include <stdint.h>

typedef struct Z80 {
    union { struct { uint8_t f, a; }; uint16_t af; };
    union { struct { uint8_t c, b; }; uint16_t bc; };
    union { struct { uint8_t e, d; }; uint16_t de; };
    union { struct { uint8_t l, h; }; uint16_t hl; };
    union { struct { uint8_t ixl, ixh; }; uint16_t ix; };
    union { struct { uint8_t iyl, iyh; }; uint16_t iy; };
    uint16_t af_, bc_, de_, hl_;
    uint16_t sp, pc;
    uint8_t i, r, iff1, iff2, im;
} Z80;

/* La memoria: cuatro ranuras de 16K. La 3 (&C000-&FFFF) es la ventana de
 * paginacion: el anfitrion la apunta al banco que pida TXTPAGE. */
extern uint8_t *z80_slot[4];

static inline uint8_t z80_rd(uint16_t a) { return z80_slot[a >> 14][a & 0x3FFF]; }
static inline void z80_wr(uint16_t a, uint8_t v) { z80_slot[a >> 14][a & 0x3FFF] = v; }

#define Z80_FC 0x01

/* Lo que pone el anfitrion */
void z80_host(Z80 *z, int n);                     /* ED FE n */
void z80_halt(Z80 *z);                            /* HALT */
uint8_t z80_in(Z80 *z, uint16_t port);
void z80_out(Z80 *z, uint16_t port, uint8_t v);

void z80_init(void);                              /* tablas de flags */
void z80_run(Z80 *z);                             /* hasta que z80_stop != 0 */
extern volatile int z80_stop;

#endif
