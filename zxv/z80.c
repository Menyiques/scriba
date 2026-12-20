/*
 * z80.c - El Z80 del anfitrion del ZX-V (ver z80.h).
 *
 * Decodificacion por campos x/y/z/p/q (la de "Decoding Z80 opcodes"): asi los
 * prefijos DD y FD salen solos, cambiando HL por IX/IY, H/L por IXH/IXL e
 * (HL) por (IX+d), en lugar de llevar dos tablas mas.
 */
#include "z80.h"

uint8_t *z80_slot[4];
volatile int z80_stop;

#define FC  0x01
#define FN  0x02
#define FPV 0x04
#define F3  0x08
#define FH  0x10
#define F5  0x20
#define FZ  0x40
#define FS  0x80

static uint8_t sz53[256];      /* S, Z, 5 y 3 */
static uint8_t sz53p[256];     /* lo mismo y la paridad en PV */

void z80_init(void)
{
    for (int i = 0; i < 256; i++) {
        uint8_t f = (uint8_t)(i & (FS | F5 | F3));
        if (i == 0)
            f |= FZ;
        sz53[i] = f;
        int p = 0;
        for (int b = 0; b < 8; b++)
            p ^= (i >> b) & 1;
        sz53p[i] = (uint8_t)(f | (p ? 0 : FPV));
    }
}

/* ------------------------------------------------------------------ memoria */
static inline uint8_t rd(uint16_t a) { return z80_slot[a >> 14][a & 0x3FFF]; }
static inline void wr(uint16_t a, uint8_t v) { z80_slot[a >> 14][a & 0x3FFF] = v; }
static inline uint16_t rd16(uint16_t a) { return (uint16_t)(rd(a) | (rd((uint16_t)(a + 1)) << 8)); }
static inline void wr16(uint16_t a, uint16_t v) { wr(a, (uint8_t)v); wr((uint16_t)(a + 1), (uint8_t)(v >> 8)); }

static inline uint8_t fetch(Z80 *z) { return rd(z->pc++); }
static inline uint16_t fetch16(Z80 *z) { uint16_t v = rd16(z->pc); z->pc += 2; return v; }
static inline void incr(Z80 *z) { z->r = (uint8_t)((z->r & 0x80) | ((z->r + 1) & 0x7F)); }

static inline void push(Z80 *z, uint16_t v) { z->sp -= 2; wr16(z->sp, v); }
static inline uint16_t pop(Z80 *z) { uint16_t v = rd16(z->sp); z->sp += 2; return v; }

/* --------------------------------------------------------------------- ALU */
static inline void add8(Z80 *z, uint8_t v, int cy)
{
    unsigned a = z->a, r = a + v + (unsigned)cy;
    z->f = (uint8_t)(sz53[r & 0xFF] | ((r >> 8) & FC) | ((a ^ v ^ r) & FH) |
                     ((((a ^ ~(unsigned)v) & (a ^ r)) & 0x80) >> 5));
    z->a = (uint8_t)r;
}

static inline uint8_t sub8(Z80 *z, uint8_t v, int cy)
{
    unsigned a = z->a, r = a - v - (unsigned)cy;
    z->f = (uint8_t)(sz53[r & 0xFF] | ((r >> 8) & FC) | FN | ((a ^ v ^ r) & FH) |
                     ((((a ^ v) & (a ^ r)) & 0x80) >> 5));
    return (uint8_t)r;
}

static inline void alu(Z80 *z, int op, uint8_t v)
{
    switch (op) {
    case 0: add8(z, v, 0); break;
    case 1: add8(z, v, z->f & FC); break;
    case 2: z->a = sub8(z, v, 0); break;
    case 3: z->a = sub8(z, v, z->f & FC); break;
    case 4: z->a &= v; z->f = (uint8_t)(sz53p[z->a] | FH); break;
    case 5: z->a ^= v; z->f = sz53p[z->a]; break;
    case 6: z->a |= v; z->f = sz53p[z->a]; break;
    default: sub8(z, v, 0); z->f = (uint8_t)((z->f & ~(F3 | F5)) | (v & (F3 | F5))); break;
    }
}

static inline uint8_t inc8(Z80 *z, uint8_t v)
{
    uint8_t r = (uint8_t)(v + 1);
    z->f = (uint8_t)((z->f & FC) | sz53[r] | ((v & 0x0F) == 0x0F ? FH : 0) | (v == 0x7F ? FPV : 0));
    return r;
}

static inline uint8_t dec8(Z80 *z, uint8_t v)
{
    uint8_t r = (uint8_t)(v - 1);
    z->f = (uint8_t)((z->f & FC) | FN | sz53[r] | ((v & 0x0F) == 0 ? FH : 0) | (v == 0x80 ? FPV : 0));
    return r;
}

static inline uint16_t add16(Z80 *z, uint16_t a, uint16_t b)
{
    uint32_t r = (uint32_t)a + b;
    z->f = (uint8_t)((z->f & (FS | FZ | FPV)) | ((r >> 16) & FC) |
                     (((a ^ b ^ r) >> 8) & FH) | ((r >> 8) & (F3 | F5)));
    return (uint16_t)r;
}

static inline uint16_t adc16(Z80 *z, uint16_t a, uint16_t b)
{
    uint32_t r = (uint32_t)a + b + (z->f & FC);
    z->f = (uint8_t)(((r >> 16) & FC) | (((a ^ b ^ r) >> 8) & FH) |
                     (((~(uint32_t)(a ^ b) & (a ^ r)) >> 13) & FPV) |
                     ((r & 0xFFFF) ? 0 : FZ) | ((r >> 8) & (FS | F3 | F5)));
    return (uint16_t)r;
}

static inline uint16_t sbc16(Z80 *z, uint16_t a, uint16_t b)
{
    uint32_t r = (uint32_t)a - b - (z->f & FC);
    z->f = (uint8_t)(FN | ((r >> 16) & FC) | (((a ^ b ^ r) >> 8) & FH) |
                     ((((uint32_t)(a ^ b) & (a ^ r)) >> 13) & FPV) |
                     ((r & 0xFFFF) ? 0 : FZ) | ((r >> 8) & (FS | F3 | F5)));
    return (uint16_t)r;
}

/* rot: RLC RRC RL RR SLA SRA SLL SRL */
static inline uint8_t rot(Z80 *z, int op, uint8_t v)
{
    uint8_t c, r;
    switch (op) {
    case 0: c = v >> 7; r = (uint8_t)((v << 1) | c); break;
    case 1: c = v & 1; r = (uint8_t)((v >> 1) | (c << 7)); break;
    case 2: c = v >> 7; r = (uint8_t)((v << 1) | (z->f & FC)); break;
    case 3: c = v & 1; r = (uint8_t)((v >> 1) | ((z->f & FC) << 7)); break;
    case 4: c = v >> 7; r = (uint8_t)(v << 1); break;
    case 5: c = v & 1; r = (uint8_t)((v >> 1) | (v & 0x80)); break;
    case 6: c = v >> 7; r = (uint8_t)((v << 1) | 1); break;
    default: c = v & 1; r = (uint8_t)(v >> 1); break;
    }
    z->f = (uint8_t)(sz53p[r] | c);
    return r;
}

static inline void bit(Z80 *z, int n, uint8_t v)
{
    uint8_t m = (uint8_t)(v & (1u << n));
    z->f = (uint8_t)((z->f & FC) | FH | (m ? (m & FS) : (FZ | FPV)) | (v & (F3 | F5)));
}

static inline int cond(Z80 *z, int cc)
{
    switch (cc) {
    case 0: return !(z->f & FZ);
    case 1: return z->f & FZ;
    case 2: return !(z->f & FC);
    case 3: return z->f & FC;
    case 4: return !(z->f & FPV);
    case 5: return z->f & FPV;
    case 6: return !(z->f & FS);
    default: return z->f & FS;
    }
}

static void daa(Z80 *z)
{
    uint8_t a = z->a, corr = 0;
    int c = z->f & FC, h;
    if ((z->f & FH) || (a & 0x0F) > 9)
        corr = 6;
    if (c || a > 0x99) {
        corr |= 0x60;
        c = 1;
    }
    if (z->f & FN) {
        h = (z->f & FH) && (a & 0x0F) < 6;
        a = (uint8_t)(a - corr);
    } else {
        h = (a & 0x0F) > 9;
        a = (uint8_t)(a + corr);
    }
    z->a = a;
    z->f = (uint8_t)(sz53p[a] | (z->f & FN) | (c ? FC : 0) | (h ? FH : 0));
}

/* ------------------------------------------------- registros por su numero */
/* idx: 0 = HL, 1 = IX, 2 = IY. Los r = 6 ((HL)) no pasan por aqui. */
static inline uint8_t getr(Z80 *z, int r, int idx)
{
    switch (r) {
    case 0: return z->b;
    case 1: return z->c;
    case 2: return z->d;
    case 3: return z->e;
    case 4: return idx == 0 ? z->h : idx == 1 ? z->ixh : z->iyh;
    case 5: return idx == 0 ? z->l : idx == 1 ? z->ixl : z->iyl;
    default: return z->a;
    }
}

static inline void setr(Z80 *z, int r, int idx, uint8_t v)
{
    switch (r) {
    case 0: z->b = v; break;
    case 1: z->c = v; break;
    case 2: z->d = v; break;
    case 3: z->e = v; break;
    case 4: if (idx == 0) z->h = v; else if (idx == 1) z->ixh = v; else z->iyh = v; break;
    case 5: if (idx == 0) z->l = v; else if (idx == 1) z->ixl = v; else z->iyl = v; break;
    default: z->a = v; break;
    }
}

static inline uint16_t *hlp(Z80 *z, int idx)
{
    return idx == 0 ? &z->hl : idx == 1 ? &z->ix : &z->iy;
}

/* rp[p]: BC DE HL SP; rp2[p]: BC DE HL AF */
static inline uint16_t getrp(Z80 *z, int p, int idx)
{
    switch (p) {
    case 0: return z->bc;
    case 1: return z->de;
    case 2: return *hlp(z, idx);
    default: return z->sp;
    }
}

static inline void setrp(Z80 *z, int p, int idx, uint16_t v)
{
    switch (p) {
    case 0: z->bc = v; break;
    case 1: z->de = v; break;
    case 2: *hlp(z, idx) = v; break;
    default: z->sp = v; break;
    }
}

/* la direccion de (HL) o de (IX+d): con indice, lee el desplazamiento */
static inline uint16_t memaddr(Z80 *z, int idx)
{
    if (idx == 0)
        return z->hl;
    int8_t d = (int8_t)fetch(z);
    return (uint16_t)(*hlp(z, idx) + d);
}

/* ---------------------------------------------------------------------- CB */
static void op_cb(Z80 *z, int idx)
{
    uint16_t addr = 0;
    if (idx) {
        addr = memaddr(z, idx);     /* DD CB d op: el desplazamiento va antes */
    }
    uint8_t op = fetch(z);
    if (!idx)
        incr(z);
    int x = op >> 6, y = (op >> 3) & 7, r = op & 7;
    uint8_t v;
    if (idx)
        v = rd(addr);
    else if (r == 6) {
        addr = z->hl;
        v = rd(addr);
    } else
        v = getr(z, r, 0);
    switch (x) {
    case 0: v = rot(z, y, v); break;
    case 1:
        bit(z, y, v);
        return;
    case 2: v = (uint8_t)(v & ~(1u << y)); break;
    default: v = (uint8_t)(v | (1u << y)); break;
    }
    if (idx) {
        wr(addr, v);
        if (r != 6)
            setr(z, r, 0, v);        /* lo no documentado: tambien al registro */
    } else if (r == 6)
        wr(addr, v);
    else
        setr(z, r, 0, v);
}

/* ---------------------------------------------------------------------- ED */
static void op_ed(Z80 *z)
{
    uint8_t op = fetch(z);
    incr(z);
    int x = op >> 6, y = (op >> 3) & 7, r = op & 7, p = y >> 1, q = y & 1;
    if (op == 0xFE) {                 /* llamada al anfitrion */
        int n = fetch(z);
        z80_host(z, n);
        return;
    }
    if (x == 1) {
        switch (r) {
        case 0: {
            uint8_t v = z80_in(z, z->bc);
            if (y != 6)
                setr(z, y, 0, v);
            z->f = (uint8_t)((z->f & FC) | sz53p[v]);
            break;
        }
        case 1:
            z80_out(z, z->bc, y == 6 ? 0 : getr(z, y, 0));
            break;
        case 2:
            if (q == 0)
                z->hl = sbc16(z, z->hl, getrp(z, p, 0));
            else
                z->hl = adc16(z, z->hl, getrp(z, p, 0));
            break;
        case 3: {
            uint16_t nn = fetch16(z);
            if (q == 0)
                wr16(nn, getrp(z, p, 0));
            else
                setrp(z, p, 0, rd16(nn));
            break;
        }
        case 4: {
            uint8_t v = z->a;
            z->a = 0;
            z->a = sub8(z, v, 0);
            break;
        }
        case 5:
            z->pc = pop(z);
            z->iff1 = z->iff2;
            break;
        case 6:
            z->im = (uint8_t)((y & 3) == 0 ? 0 : (y & 3) == 2 ? 1 : (y & 3) == 3 ? 2 : 0);
            break;
        default:
            switch (y) {
            case 0: z->i = z->a; break;
            case 1: z->r = z->a; break;
            case 2:
                z->a = z->i;
                z->f = (uint8_t)((z->f & FC) | sz53[z->a] | (z->iff2 ? FPV : 0));
                break;
            case 3:
                z->a = z->r;
                z->f = (uint8_t)((z->f & FC) | sz53[z->a] | (z->iff2 ? FPV : 0));
                break;
            case 4: {           /* RRD */
                uint8_t v = rd(z->hl);
                wr(z->hl, (uint8_t)((v >> 4) | (z->a << 4)));
                z->a = (uint8_t)((z->a & 0xF0) | (v & 0x0F));
                z->f = (uint8_t)((z->f & FC) | sz53p[z->a]);
                break;
            }
            case 5: {           /* RLD */
                uint8_t v = rd(z->hl);
                wr(z->hl, (uint8_t)((v << 4) | (z->a & 0x0F)));
                z->a = (uint8_t)((z->a & 0xF0) | (v >> 4));
                z->f = (uint8_t)((z->f & FC) | sz53p[z->a]);
                break;
            }
            default: break;
            }
        }
        return;
    }
    if (x == 2 && r <= 3 && y >= 4) {
        int dir = (y & 1) ? -1 : 1;    /* y = 5, 7: hacia abajo */
        int rep = y >= 6;
        switch (r) {
        case 0:                      /* LDI LDD LDIR LDDR */
            do {
                wr(z->de, rd(z->hl));
                z->hl = (uint16_t)(z->hl + dir);
                z->de = (uint16_t)(z->de + dir);
                z->bc--;
            } while (rep && z->bc);
            z->f = (uint8_t)((z->f & (FS | FZ | FC)) | (z->bc ? FPV : 0));
            break;
        case 1: {                    /* CPI CPD CPIR CPDR */
            uint8_t v, res;
            do {
                v = rd(z->hl);
                res = (uint8_t)(z->a - v);
                z->hl = (uint16_t)(z->hl + dir);
                z->bc--;
            } while (rep && z->bc && res);
            z->f = (uint8_t)((z->f & FC) | FN | (sz53[res] & (FS | FZ)) |
                             ((z->a ^ v ^ res) & FH) | (z->bc ? FPV : 0));
            break;
        }
        case 2:                      /* INI IND INIR INDR */
            do {
                wr(z->hl, z80_in(z, z->bc));
                z->hl = (uint16_t)(z->hl + dir);
                z->b--;
            } while (rep && z->b);
            z->f = (uint8_t)((z->f & FC) | FN | (z->b ? 0 : FZ));
            break;
        default:                     /* OUTI OUTD OTIR OTDR */
            do {
                z->b--;
                z80_out(z, z->bc, rd(z->hl));
                z->hl = (uint16_t)(z->hl + dir);
            } while (rep && z->b);
            z->f = (uint8_t)((z->f & FC) | FN | (z->b ? 0 : FZ));
            break;
        }
    }
    /* lo demas: NOP de dos bytes */
}

/* -------------------------------------------------------------- una orden */
static void step(Z80 *z)
{
    uint8_t op = fetch(z);
    incr(z);
    int idx = 0;
    while (op == 0xDD || op == 0xFD) {
        idx = op == 0xDD ? 1 : 2;
        op = fetch(z);
        incr(z);
    }
    if (op == 0xCB) {
        op_cb(z, idx);
        return;
    }
    if (op == 0xED) {
        op_ed(z);
        return;
    }
    int x = op >> 6, y = (op >> 3) & 7, r = op & 7, p = y >> 1, q = y & 1;
    switch (x) {
    case 0:
        switch (r) {
        case 0:
            switch (y) {
            case 0: break;
            case 1: { uint16_t t = z->af; z->af = z->af_; z->af_ = t; break; }
            case 2: {
                int8_t d = (int8_t)fetch(z);
                if (--z->b)
                    z->pc = (uint16_t)(z->pc + d);
                break;
            }
            case 3: { int8_t d = (int8_t)fetch(z); z->pc = (uint16_t)(z->pc + d); break; }
            default: {
                int8_t d = (int8_t)fetch(z);
                if (cond(z, y - 4))
                    z->pc = (uint16_t)(z->pc + d);
                break;
            }
            }
            break;
        case 1:
            if (q == 0)
                setrp(z, p, idx, fetch16(z));
            else
                *hlp(z, idx) = add16(z, *hlp(z, idx), getrp(z, p, idx));
            break;
        case 2:
            switch (y) {
            case 0: wr(z->bc, z->a); break;
            case 1: z->a = rd(z->bc); break;
            case 2: wr(z->de, z->a); break;
            case 3: z->a = rd(z->de); break;
            case 4: wr16(fetch16(z), *hlp(z, idx)); break;
            case 5: *hlp(z, idx) = rd16(fetch16(z)); break;
            case 6: wr(fetch16(z), z->a); break;
            case 7: z->a = rd(fetch16(z)); break;
            default: break;
            }
            break;
        case 3:
            if (q == 0)
                setrp(z, p, idx, (uint16_t)(getrp(z, p, idx) + 1));
            else
                setrp(z, p, idx, (uint16_t)(getrp(z, p, idx) - 1));
            break;
        case 4:
            if (y == 6) {
                uint16_t a = memaddr(z, idx);
                wr(a, inc8(z, rd(a)));
            } else
                setr(z, y, idx, inc8(z, getr(z, y, idx)));
            break;
        case 5:
            if (y == 6) {
                uint16_t a = memaddr(z, idx);
                wr(a, dec8(z, rd(a)));
            } else
                setr(z, y, idx, dec8(z, getr(z, y, idx)));
            break;
        case 6:
            if (y == 6) {
                uint16_t a = memaddr(z, idx);
                wr(a, fetch(z));
            } else
                setr(z, y, idx, fetch(z));
            break;
        default:
            switch (y) {
            case 0: {
                uint8_t c = z->a >> 7;
                z->a = (uint8_t)((z->a << 1) | c);
                z->f = (uint8_t)((z->f & (FS | FZ | FPV)) | c | (z->a & (F3 | F5)));
                break;
            }
            case 1: {
                uint8_t c = z->a & 1;
                z->a = (uint8_t)((z->a >> 1) | (c << 7));
                z->f = (uint8_t)((z->f & (FS | FZ | FPV)) | c | (z->a & (F3 | F5)));
                break;
            }
            case 2: {
                uint8_t c = z->a >> 7;
                z->a = (uint8_t)((z->a << 1) | (z->f & FC));
                z->f = (uint8_t)((z->f & (FS | FZ | FPV)) | c | (z->a & (F3 | F5)));
                break;
            }
            case 3: {
                uint8_t c = z->a & 1;
                z->a = (uint8_t)((z->a >> 1) | ((z->f & FC) << 7));
                z->f = (uint8_t)((z->f & (FS | FZ | FPV)) | c | (z->a & (F3 | F5)));
                break;
            }
            case 4: daa(z); break;
            case 5:
                z->a = (uint8_t)~z->a;
                z->f = (uint8_t)((z->f & (FS | FZ | FPV | FC)) | FH | FN | (z->a & (F3 | F5)));
                break;
            case 6:
                z->f = (uint8_t)((z->f & (FS | FZ | FPV)) | FC | (z->a & (F3 | F5)));
                break;
            default:
                z->f = (uint8_t)((z->f & (FS | FZ | FPV)) | ((z->f & FC) ? FH : FC) |
                                 (z->a & (F3 | F5)));
                break;
            }
            break;
        }
        break;
    case 1:
        if (y == 6 && r == 6) {
            z80_halt(z);
        } else if (r == 6) {
            uint16_t a = memaddr(z, idx);
            setr(z, y, 0, rd(a));       /* LD H,(IX+d) es la H de verdad */
        } else if (y == 6) {
            uint16_t a = memaddr(z, idx);
            wr(a, getr(z, r, 0));
        } else
            setr(z, y, idx, getr(z, r, idx));
        break;
    case 2:
        if (r == 6)
            alu(z, y, rd(memaddr(z, idx)));
        else
            alu(z, y, getr(z, r, idx));
        break;
    default:
        switch (r) {
        case 0:
            if (cond(z, y))
                z->pc = pop(z);
            break;
        case 1:
            if (q == 0) {
                uint16_t v = pop(z);
                if (p == 3)
                    z->af = v;
                else
                    setrp(z, p, idx, v);
            } else {
                switch (p) {
                case 0: z->pc = pop(z); break;
                case 1: {
                    uint16_t t;
                    t = z->bc; z->bc = z->bc_; z->bc_ = t;
                    t = z->de; z->de = z->de_; z->de_ = t;
                    t = z->hl; z->hl = z->hl_; z->hl_ = t;
                    break;
                }
                case 2: z->pc = *hlp(z, idx); break;
                default: z->sp = *hlp(z, idx); break;
                }
            }
            break;
        case 2: {
            uint16_t nn = fetch16(z);
            if (cond(z, y))
                z->pc = nn;
            break;
        }
        case 3:
            switch (y) {
            case 0: z->pc = fetch16(z); break;
            case 2: { uint8_t n = fetch(z); z80_out(z, (uint16_t)((z->a << 8) | n), z->a); break; }
            case 3: { uint8_t n = fetch(z); z->a = z80_in(z, (uint16_t)((z->a << 8) | n)); break; }
            case 4: {
                uint16_t t = rd16(z->sp);
                wr16(z->sp, *hlp(z, idx));
                *hlp(z, idx) = t;
                break;
            }
            case 5: { uint16_t t = z->de; z->de = z->hl; z->hl = t; break; }
            case 6: z->iff1 = z->iff2 = 0; break;
            case 7: z->iff1 = z->iff2 = 1; break;
            default: break;   /* CB: no llega aqui */
            }
            break;
        case 4: {
            uint16_t nn = fetch16(z);
            if (cond(z, y)) {
                push(z, z->pc);
                z->pc = nn;
            }
            break;
        }
        case 5:
            if (q == 0) {
                push(z, p == 3 ? z->af : getrp(z, p, idx));
            } else if (p == 0) {
                uint16_t nn = fetch16(z);
                push(z, z->pc);
                z->pc = nn;
            }
            break;
        case 6:
            alu(z, y, fetch(z));
            break;
        default:
            push(z, z->pc);
            z->pc = (uint16_t)(y * 8);
            break;
        }
        break;
    }
}

void z80_run(Z80 *z)
{
    while (!z80_stop)
        step(z);
}

/* una sola orden (para el arnes de pruebas de PC) */
void z80_step_uno(Z80 *z)
{
    step(z);
}
