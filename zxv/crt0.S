/*
 * crt0.S - Entrada del anfitrion de Scriba en el ZX-V.
 *
 * La ROM ya ha cargado la imagen, borrado el BSS y dado la pila (la suya: la
 * cabecera lleva tope 0). Lo de la VRAM oculta no se borra aqui: lo escribe
 * carga() entero, con el enlace libre.
 */
    .section .text.start, "ax"
    .globl _start
_start:
    tail main
