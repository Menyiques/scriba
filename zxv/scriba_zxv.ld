/* scriba_zxv.ld - El anfitrion de Scriba: todo seguido en la RAM de usuario.
 * La RAM del Z80, la pantalla en sombra y los primeros bancos van en la VRAM
 * que no se ensena, por direccion (ver scriba_zxv.c), no por el enlazador. */
OUTPUT_ARCH("riscv")
ENTRY(_start)

MEMORY
{
    URAM (rwx) : ORIGIN = 0x20034000, LENGTH = 0x3C000
}

SECTIONS
{
    .text : {
        KEEP(*(.text.start))
        *(.text*)
    } > URAM
    .rodata : { *(.rodata*) *(.srodata*) } > URAM
    .data : { *(.data*) *(.sdata*) . = ALIGN(4); } > URAM
    __image_end = .;
    .bss (NOLOAD) : {
        __bss_start = .;
        *(.bss*) *(.sbss*)
        *(COMMON)
        . = ALIGN(16);
        __bss_end = .;
    } > URAM
    /DISCARD/ : { *(.comment) *(.riscv.attributes) *(.note*) *(.eh_frame*) }
}
