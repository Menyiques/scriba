/*
 * scriba_zxv.c - El anfitrion del ZX-V: ejecuta el motor Z80 de Scriba.
 *
 * El ZX-V es un RISC-V. En lugar de portar el motor (y mantener dos), este
 * programa lleva un Z80 (z80.c) y le da la maquina que espera la capa de
 * plataforma de zxv_nativo.py: las rutinas de pantalla, teclado, sonido y
 * bancos de PLAT_ASM son ahi llamadas al anfitrion (ED FE n), que se
 * atienden aqui.
 *
 * EL FICHERO .ZXV
 *   cabecera + pantalla de carga (la portada, si la hay) + este programa, y
 *   detras los bancos del formato (ZXVBANK1), que la ROM deja abiertos en
 *   PROG_FILE:
 *     "cfg"  la configuracion (abajo) y las tablas de imagenes
 *     "ram"  la imagen de la RAM del Z80 (motor + base de datos), en `org`
 *     "txt"  los bancos de 16K de la ventana &C000 (texto, FX, musica y, en
 *            el modo prueba, el guion): ids 1, 2, 3...
 *     "img"  las imagenes: [paleta 32 bytes RGB565][filas x 1024 bytes]. Se
 *            leen del fichero al ir a usarlas, no se cargan.
 *
 * LA MEMORIA
 *   0x2000A000  48K   la RAM del Z80 (&0000-&BFFF, ranuras 0-2)
 *   0x20016000  24K   la pantalla en sombra (se dibuja aqui y se copia a la
 *                     pagina 0 en el VBLANK: nunca a mitad de transferencia)
 *   0x2001C000  96K   bancos 1-6 (la pagina 1, que nunca se ensena)
 *   tras el BSS       bancos 7..., hasta 16K por debajo de la pila
 *
 * LA PANTALLA (modo 0): 42 x 24 con la fuente de 6 pixeles del motor, que
 * vive en la RAM del Z80 (PLOT recibe la direccion del glifo). Los indices
 * de color son los del Spectrum, con BRIGHT en el bit 3 (los de la paleta
 * de siempre). Las imagenes llevan su paleta en otra tabla (la 1 las de
 * sala y las tiras, la 2 las pantallas enteras del SCR, la 3 la portada) y
 * la tabla por linea la elige en sus lineas.
 */
#include <stdint.h>
#include "zxv.h"
#include "zxv_api.h"
#include "z80.h"

/* ------------------------------------------------------------ servicios */
enum {
    H_PLOT = 1, H_CLS, H_SCROLL, H_BORDER, H_SNDREG, H_KMREAD, H_KSCAN,
    H_KCLICK, H_KFLUSH, H_TXTPAGE, H_INIT, H_PIC, H_NOPIC, H_SCR, H_TITLE,
};

#define F_PRUEBA 0x0001

#define RAMZ80   ((uint8_t *)0x2000A000u)
#define SOMBRA   ((uint8_t *)0x20016000u)
#define BANCOS1  ((uint8_t *)0x2001C000u)
#define NBANCOS1 6
#define BANCO    16384u
#define XOFF     2              /* 42 x 6 = 252 pixeles: 2 de margen */
#define LINEA0   24             /* primera linea del area activa en la tabla */
#define NINGUNA  0xFFFFFFFFu

#define REG8(a)  (*(volatile uint8_t *)(uintptr_t)(a))
#define REG32(a) (*(volatile uint32_t *)(uintptr_t)(a))

extern uint8_t __bss_end[];

/* ------------------------------------------- lo que hace falta de libc */
void *memcpy(void *d, const void *s, unsigned n)
{
    uint8_t *a = d;
    const uint8_t *b = s;
    if ((((uintptr_t)a | (uintptr_t)b | n) & 3) == 0) {
        uint32_t *x = d;
        const uint32_t *y = s;
        for (n >>= 2; n; n--)
            *x++ = *y++;
        return d;
    }
    while (n--)
        *a++ = *b++;
    return d;
}

void *memmove(void *d, const void *s, unsigned n)
{
    uint8_t *a = d;
    const uint8_t *b = s;
    if (a <= b || a >= b + n)
        return memcpy(d, s, n);
    while (n--)
        a[n] = b[n];
    return d;
}

void *memset(void *d, int c, unsigned n)
{
    uint8_t *a = d;
    while (n--)
        *a++ = (uint8_t)c;
    return d;
}

/* ------------------------------------------------------ el modo prueba */
/* En el emulador con --test, ECALL 64 es write() y 93 es exit(): la traza de
 * la bateria sale por la salida estandar. En una maquina de verdad un ECALL
 * es una excepcion, asi que solo se usa con la marca del modo prueba, que
 * solo lleva el .zxv de la bateria. */
static long sc(long n, long a, long b, long c)
{
    register long a7 __asm__("a7") = n;
    register long a0 __asm__("a0") = a;
    register long a1 __asm__("a1") = b;
    register long a2 __asm__("a2") = c;
    __asm__ volatile("ecall" : "+r"(a0) : "r"(a7), "r"(a1), "r"(a2) : "memory");
    return a0;
}

static char traza[256];
static unsigned ntraza;

static void traza_vacia(void)
{
    if (ntraza)
        sc(64, 1, (long)traza, (long)ntraza);
    ntraza = 0;
}

static void traza_pon(uint8_t c)
{
    traza[ntraza++] = (char)c;
    if (c == 10 || ntraza == sizeof traza)
        traza_vacia();
}

/* --------------------------------------------------------- el fichero */
static int fd;
static uint32_t img_off;        /* donde empieza "img" en el fichero */

static uint16_t cfg_flags, cfg_org, cfg_start, cfg_sp, cfg_nbancos, cfg_nloc, cfg_nscr;
static uint32_t cfg_titulo;
static uint32_t pics[256];
static uint32_t scr_off[256];
static uint8_t scr_filas[256];

static uint32_t u32le(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
static uint16_t u16le(const uint8_t *p) { return (uint16_t)(p[0] | p[1] << 8); }

static void falla(const char *msg)
{
    zxv_report_error(1, msg);
    for (;;)
        ;
}

static void lee(uint32_t off, void *dst, uint32_t n)
{
    uint8_t *p = dst;
    if (zxv_file_seek(fd, (int32_t)off, 0) < 0)
        falla("Scriba: no puedo leer el juego");
    while (n) {
        uint32_t k = n > 4096 ? 4096 : n;
        int r = zxv_file_read(fd, p, k);
        if (r <= 0)
            falla("Scriba: el juego esta cortado");
        p += r;
        n -= (uint32_t)r;
    }
}

static uint8_t *banco_hi;       /* bancos 7... en la RAM de usuario */

static uint8_t *banco(unsigned id)
{
    if (id < 1 || id > cfg_nbancos)
        id = 1;
    if (id <= NBANCOS1)
        return BANCOS1 + (id - 1) * BANCO;
    return banco_hi + (id - 1 - NBANCOS1) * BANCO;
}

static uint8_t indice[16 + 48 * 16];

static const uint8_t *entrada(const char *nombre, unsigned n)
{
    for (unsigned i = 0; i < n; i++) {
        const uint8_t *e = indice + 16 + 48 * i;
        unsigned k = 0;
        while (nombre[k] && e[k] == (uint8_t)nombre[k])
            k++;
        if (!nombre[k] && !e[k])
            return e;
    }
    return 0;
}

static void carga(void)
{
    uint32_t pf = REG32(ZXV_SYSVARS + 0x2C);       /* PROG_FILE: fd + 1 */
    if (!pf)
        falla("Scriba: faltan los datos del juego");
    fd = (int)pf - 1;
    uint8_t cierre[16];
    int fin = zxv_file_seek(fd, -16, 2);
    if (fin < 0)
        falla("Scriba: no puedo leer el juego");
    lee((uint32_t)fin, cierre, 16);
    uint32_t ioff = u32le(cierre + 8), ilen = u32le(cierre + 12);
    if (ilen < 16 || ilen > sizeof indice)
        falla("Scriba: el indice del juego no vale");
    lee(ioff, indice, ilen);
    unsigned n = u32le(indice);
    if (16 + 48 * n > ilen)
        falla("Scriba: el indice del juego no vale");
    const uint8_t *ecfg = entrada("cfg", n), *eram = entrada("ram", n);
    const uint8_t *etxt = entrada("txt", n), *eimg = entrada("img", n);
    if (!ecfg || !eram)
        falla("Scriba: faltan los datos del juego");

    static uint8_t cfg[2048 + 32];
    uint32_t tcfg = u32le(ecfg + 28);
    if (tcfg > sizeof cfg || tcfg < 32)
        falla("Scriba: la configuracion no vale");
    lee(u32le(ecfg + 20), cfg, tcfg);
    if (cfg[0] != 'S' || cfg[1] != 'C' || cfg[2] != 'R' || cfg[3] != 'B')
        falla("Scriba: la configuracion no vale");
    cfg_flags = u16le(cfg + 6);
    cfg_org = u16le(cfg + 8);
    cfg_start = u16le(cfg + 10);
    cfg_sp = u16le(cfg + 12);
    cfg_nbancos = u16le(cfg + 14);
    cfg_nloc = u16le(cfg + 16);
    cfg_nscr = u16le(cfg + 18);
    cfg_titulo = u32le(cfg + 20);
    if (cfg_nloc > 256 || cfg_nscr > 256 || 32u + 4u * cfg_nloc + 8u * cfg_nscr > tcfg)
        falla("Scriba: la configuracion no vale");
    for (unsigned i = 0; i < cfg_nloc; i++)
        pics[i] = u32le(cfg + 32 + 4 * i);
    for (unsigned i = 0; i < cfg_nscr; i++) {
        const uint8_t *s = cfg + 32 + 4 * cfg_nloc + 8 * i;
        scr_off[i] = u32le(s);
        scr_filas[i] = s[4];
    }
    img_off = eimg ? u32le(eimg + 20) : 0;

    /* Los bancos que no caben en la pagina 1, detras del programa y con 16K
     * de pila por debajo de la de ahora */
    banco_hi = (uint8_t *)(((uintptr_t)__bss_end + 15) & ~(uintptr_t)15);
    volatile uint32_t aqui = 0;
    uintptr_t tope = ((uintptr_t)&aqui - 16384) & ~(uintptr_t)15;
    if (cfg_nbancos > NBANCOS1 &&
        (uintptr_t)banco_hi + (cfg_nbancos - NBANCOS1) * BANCO > tope)
        falla("Scriba: el juego no cabe en la memoria");

    /* La VRAM oculta y la pagina 1 se escriben con el enlace libre */
    REG8(ZXV_V_PAGE) = 0;
    zxv_wait_vblank();
    while (REG32(ZXV_SYSVARS + 0x1C) & 1)
        ;
    memset(RAMZ80, 0, 3 * BANCO);
    uint32_t tram = u32le(eram + 28);
    if ((uint32_t)cfg_org + tram > 3 * BANCO)
        falla("Scriba: el motor no cabe");
    lee(u32le(eram + 20), RAMZ80 + cfg_org, tram);
    if (cfg_nbancos) {
        if (!etxt || u32le(etxt + 28) != cfg_nbancos * BANCO)
            falla("Scriba: faltan los bancos de texto");
        uint32_t o = u32le(etxt + 20);
        for (unsigned i = 1; i <= cfg_nbancos; i++, o += BANCO)
            lee(o, banco(i), BANCO);
    }
}

/* ------------------------------------------------------------ pantalla */
static uint16_t pal[4][16];
static uint8_t remap[240];      /* la tabla de cada linea del cuadro */
static uint8_t borde;
static int sucia, pal_sucia, lt_sucia;
static int sala_puesta = -1;    /* la imagen de sala que hay en la franja */

static void presenta(void)
{
    zxv_wait_vblank();
    while (REG32(ZXV_SYSVARS + 0x1C) & 1)        /* LINK_BUSY */
        ;
    memcpy((void *)ZXV_VRAM0_BASE, SOMBRA, 24576);
    if (pal_sucia)
        for (int t = 0; t < 4; t++)
            for (int i = 0; i < 16; i++)
                *(volatile uint16_t *)(uintptr_t)(ZXV_PALETTE(t) + 2u * i) = pal[t][i];
    if (lt_sucia) {
        volatile uint32_t *lt = (volatile uint32_t *)(uintptr_t)ZXV_LINE_TABLE;
        for (int l = 0; l < 240; l++) {
            lt[2 * l] = 0xFFFF00FFu | (uint32_t)remap[l] << 8;
            lt[2 * l + 1] = 0x0000FFFFu;
        }
    }
    REG8(ZXV_V_BORDER) = borde;
    REG8(ZXV_V_REMAP) = 0;
    REG8(ZXV_V_PAGE) = 0;
    REG8(ZXV_V_FLAGS) = (uint8_t)((REG8(ZXV_V_FLAGS) | ZXV_VFLAG_LINETAB) & ~ZXV_VFLAG_BLANK);
    sucia = pal_sucia = lt_sucia = 0;
}

static inline int tinta(int attr) { return (attr & 7) | ((attr >> 3) & 8); }
static inline int papel(int attr) { return ((attr >> 3) & 7) | ((attr >> 3) & 8); }

static void lineas(int desde, int n, uint8_t t)
{
    for (int l = LINEA0 + desde; l < LINEA0 + desde + n && l < 240; l++)
        remap[l] = t;
    lt_sucia = 1;
}

static void plot(uint16_t glifo, int fila, int col, int attr, int inv)
{
    if (fila > 23 || col > 41)
        return;
    int t = tinta(attr), p = papel(attr);
    if (inv) {
        int x = t;
        t = p;
        p = x;
    }
    int x0 = XOFF + col * 6;
    uint8_t *lin = SOMBRA + fila * 1024;
    for (int y = 0; y < 8; y++, lin += 128) {
        uint8_t g = z80_rd((uint16_t)(glifo + y));
        for (int i = 0; i < 6; i++) {
            int x = x0 + i;
            int c = (g & (0x80 >> i)) ? t : p;
            uint8_t *b = lin + (x >> 1);
            if (x & 1)
                *b = (uint8_t)((*b & 0x0F) | c << 4);
            else
                *b = (uint8_t)((*b & 0xF0) | c);
        }
    }
    sucia = 1;
}

static void rellena(int fila, int nfilas, int attr)
{
    uint32_t w = (uint32_t)papel(attr) * 0x11111111u;
    uint32_t *p = (uint32_t *)(SOMBRA + fila * 1024);
    for (int n = nfilas * 256; n; n--)
        *p++ = w;
    lineas(fila * 8, nfilas * 8, 0xFF);
    sucia = 1;
}

static void cls(int arriba, int attr)
{
    if (arriba > 23)
        arriba = 23;
    rellena(arriba, 24 - arriba, attr);
    if (arriba < 8)
        sala_puesta = -1;       /* la imagen de la sala se ha ido */
}

static void scroll(int arriba, int abajo, int attr)
{
    if (abajo > 23)
        abajo = 23;
    if (arriba > abajo)
        return;
    if (abajo > arriba) {
        memmove(SOMBRA + arriba * 1024, SOMBRA + (arriba + 1) * 1024, (unsigned)(abajo - arriba) * 1024);
        memmove(remap + LINEA0 + arriba * 8, remap + LINEA0 + (arriba + 1) * 8, (unsigned)(abajo - arriba) * 8);
    }
    rellena(abajo, 1, attr);
}

/* Una imagen del fichero (paleta y filas x 8 lineas) a la franja de arriba */
static void imagen(uint32_t off, int filas, int tabla)
{
    lee(img_off + off, pal[tabla], 32);
    lee(img_off + off + 32, SOMBRA, (uint32_t)filas * 1024);
    lineas(0, filas * 8, (uint8_t)tabla);
    pal_sucia = sucia = 1;
}

/* ------------------------------------------------------------- teclado */
/* Unicode -> lo que espera el motor: ASCII; las letras con tilde, la Ñ y la
 * Ç sin nada (como esta el vocabulario); Retroceso, 127; Enter, 13. */
static int mapea(int k)
{
    static const char latin[65] =
        "AAAAAAACEEEEIIIIDNOOOOOxOUUUUYTs"
        "aaaaaaaceeeeiiiidnooooo/ouuuuyty";
    if (k == 0x0D)
        return 13;
    if (k == 0x08 || k == 0x7F)
        return 127;
    if (k >= 32 && k < 127)
        return k;
    if (k == 0xBF)
        return '?';
    if (k == 0xA1)
        return '!';
    if (k >= 0xC0 && k <= 0xFF) {
        char c = latin[k - 0xC0];
        return (c == 'x' || c == '/' || c == 'T' || c == 't' || c == 's') ? 0 : c;
    }
    return 0;
}

static int tecla(void)
{
    for (;;) {
        int k = zxv_key_get();
        if (k < 0)
            return 0;
        k = mapea(k);
        if (k)
            return k;
    }
}

static int alguna(void)
{
    uint8_t o = 0;
    for (int i = 0; i < 32; i++)
        o |= REG8(ZXV_I_KEYMAP + i);
    return o;
}

/* -------------------------------------------------------------- tiempo */
static uint32_t tic;

static void espera_tic(void)
{
    uint32_t ahora = zxv_time_us();
    tic += 20000;               /* 50 Hz, como el Spectrum: la musica y PAUSE */
    if ((int32_t)(ahora - tic) > 60000 || (int32_t)(tic - ahora) > 20000)
        tic = ahora;            /* muy atrasados (una carga): no correr luego */
    while ((int32_t)(zxv_time_us() - tic) < 0)
        ;
}

/* ------------------------------------------------- lo que pide el Z80 */
static inline void cf(Z80 *z, int v)
{
    z->f = (uint8_t)(v ? (z->f | Z80_FC) : (z->f & ~Z80_FC));
}

void z80_host(Z80 *z, int n)
{
    switch (n) {
    case H_PLOT:
        plot(z->hl, z->b, z->c, z->d, z->e);
        break;
    case H_CLS:
        cls(z->a, z->d);
        break;
    case H_SCROLL:
        scroll(z->b, z->c, z->d);
        break;
    case H_BORDER:
        borde = z->a & 15;
        break;
    case H_SNDREG:
        zxv_ay_write(z->a & 15, z->c);
        break;
    case H_KMREAD: {
        if (sucia)
            presenta();
        int k = tecla();
        if (k)
            z->a = (uint8_t)k;
        cf(z, k != 0);
        break;
    }
    case H_KSCAN:
        z->a = (uint8_t)alguna();
        break;
    case H_KCLICK:
        if (!(cfg_flags & F_PRUEBA)) {
            uint32_t t = zxv_time_us();
            for (int i = 0; i < 4; i++)
                zxv_beeper_event_at(t + 250u * (uint32_t)i, !(i & 1));
        }
        break;
    case H_KFLUSH:
        while (zxv_key_get() >= 0)
            ;
        break;
    case H_TXTPAGE:
        z80_slot[3] = banco(z->a);
        break;
    case H_INIT:
        borde = z->a & 15;
        for (int i = 0; i < 16; i++)
            pal[0][i] = (uint16_t)ZXV_STD_RGB565(i);
        pal_sucia = 1;
        cls(0, 56);
        break;
    case H_PIC: {
        unsigned loc = z->a;
        int hay = loc < cfg_nloc && pics[loc] != NINGUNA;
        if (hay && (int)loc != sala_puesta) {
            imagen(pics[loc], 8, 1);
            sala_puesta = (int)loc;
        }
        cf(z, hay);
        break;
    }
    case H_NOPIC:
        sala_puesta = -1;
        break;
    case H_SCR: {
        unsigned i = z->a;
        z->a = 0;
        if (i < cfg_nscr && scr_filas[i] && scr_off[i] != NINGUNA) {
            int filas = scr_filas[i];
            imagen(scr_off[i], filas, filas == 8 ? 1 : 2);
            sala_puesta = -1;
            z->a = (uint8_t)filas;
        }
        break;
    }
    case H_TITLE:
        if (cfg_titulo != NINGUNA) {
            imagen(cfg_titulo, 24, 3);
            borde = 0;
            sala_puesta = -1;
        }
        cf(z, cfg_titulo != NINGUNA);
        break;
    default:
        break;
    }
}

void z80_halt(Z80 *z)
{
    (void)z;
    if (cfg_flags & F_PRUEBA)
        return;                 /* la bateria no espera a nada */
    if (sucia)
        presenta();
    espera_tic();
}

uint8_t z80_in(Z80 *z, uint16_t port)
{
    (void)z;
    (void)port;
    return 0xFF;
}

void z80_out(Z80 *z, uint16_t port, uint8_t v)
{
    (void)z;
    if (!(cfg_flags & F_PRUEBA))
        return;
    if ((port & 0xFF) == 0x2F)
        traza_pon(v);
    else if ((port & 0xFF) == 0x2D) {
        traza_vacia();
        presenta();             /* para la captura de pantalla */
        sc(93, 0, 0, 0);
        for (;;)
            ;
    }
}

int main(void)
{
    carga();
    z80_init();
    static Z80 z;
    for (int i = 0; i < 3; i++)
        z80_slot[i] = RAMZ80 + i * BANCO;
    z80_slot[3] = banco(1);
    z.pc = cfg_start;
    z.sp = cfg_sp;
    tic = zxv_time_us();
    z80_run(&z);
    return 0;
}
