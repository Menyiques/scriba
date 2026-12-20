# Scriba 3.2 — Novedades desde la 2.3

Scriba 3.2 trae una máquina más, el **ZX-V**, y un lenguaje con más alcance:
subrutinas, órdenes a otros personajes y recorrer objetos. Y, sobre todo, el
mismo juego en todas partes: en las máquinas de 8 bits, los verbos y los
mensajes de serie son ahora los del probador de PC y de Windows, y responden
igual. (La 3.1 no llegó a publicarse; lo suyo va aquí.)

Desde la 3.0, todas las máquinas de 8 bits salen de un mismo motor escrito en
ensamblador Z80, compilado dentro del propio Scriba: no hace falta instalar
nada más, y la misma aventura se exporta a ocho máquinas distintas y a Windows.

El manual (`Scriba manual v3.2.pdf`) lo explica todo con detalle; aquí va el
resumen. Si vienes de la 3.0, lo nuevo está justo debajo.

---

## Lo nuevo en la 3.2

### Máquinas

- **ZX-V** (nuevo): «Exportar ZX-V (.zxv)…» da un programa para el ZX-V de
  Cronomantic, con el mismo juego que las demás máquinas: 42 columnas, 16
  colores, una imagen por sala con su propia paleta, portada que se ve mientras
  carga, y música y efectos por el AY. Las imágenes salen de `img/ZXV` o, si
  no, de `img/Original`. Sin FLASH ni muestras digitalizadas por ahora.
- **Juegos más grandes en las máquinas**: hasta 255 objetos, 256 variables y
  252 salas (antes, 64 objetos y 64 variables, y en la práctica 90 salas). Si
  un juego pasa de 251 verbos o de 253 nombres distintos, la exportación lo
  dice en vez de perderlos sin avisar.
- El motor ha crecido (subrutinas, órdenes, `DOALL`, los verbos de serie) sin
  quitarle sitio al juego: DAS BOOT sigue cabiendo en todas las máquinas en sus
  cinco idiomas.

### Lenguaje

- **Subrutinas**: `SUB nombre` … `ENDSUB` define un bloque y `CALL nombre` lo
  ejecuta desde cualquier sitio (respuestas, `before_turn`, temporizadores,
  `on_enter`, otras subrutinas); `RETURN` sale antes de tiempo. Hasta 8 una
  dentro de otra.
- **Órdenes a otros personajes**: `JUAN, COGE LA LLAVE` (o `DECIR A JUAN "COGE
  LA LLAVE"`) llega como `ON DECIR JUAN`, y dentro, `PARSE` hace que el verbo y
  los nombres del turno sean los de la orden.
- **Recorrer objetos**: `DOALL destino` … `ENDDOALL` repite el bloque con cada
  objeto de una sala, del inventario, de lo que se lleva puesto o de un
  contenedor, que se nombra `#DOALL`.
- `PRINT "{#objeto}"` escribe el nombre de un objeto, y `AQUI` es la sala del
  jugador (`DOALL AQUI`, `PUT #x AQUI`).
- Multiplicar, dividir y `MOD` funcionan también en las máquinas.

### El mismo juego en todas partes

- Las máquinas tienen ya todos los verbos de serie del probador de PC:
  **PONERSE, QUITARSE, ABRIR, CERRAR, METER y SACAR**, y MIRAR, COGER, DEJAR,
  INVENTARIO y EXAMINAR responden como en PC (contenedores, peso, lo que se
  lleva puesto, COGER TODO pasando por las respuestas del juego).
- Los mensajes de serie dicen lo mismo en PC y en las máquinas, y salen en el
  idioma del juego aunque no se hayan traducido. Una sala sin salidas dice
  «No hay salidas visibles.» (un mensaje nuevo, en «Mensajes del sistema…»).
- El turno va en el mismo orden en todas partes (`before_turn`, las
  respuestas, los temporizadores y `after_turn`), y el `on_enter` de una sala
  corre al entrar, también en las máquinas.
- Una palabra que es verbo y nombre a la vez (CERRAR y CERRADURA) se entiende
  igual en todas partes; `ON * …` vale para cualquier verbo, y las respuestas
  ven también las frases sin verbo («LLAVE» sola) y la línea vacía.
- `LLEVAR_MAX` a 0, o sin la variable, es «sin límite de peso».

### Importar juegos de DAAD

- Los juegos importados se pueden jugar: los flags de sistema (los objetos que
  se llevan, el verbo y los nombres de la frase, la sala) pasan a lo que son en
  Scriba, y moverse, coger y dejar los hace el motor, con sus mensajes. Se
  acabaron las condiciones con paréntesis que el lenguaje no entendía, los
  «No puedes hacerlo» de más y los textos de varias líneas partidos.

### Correcciones destacadas

- En las máquinas, `ON COGER LINTERNA`, `IF VERB EXAMINAR` e `IF NOUN1
  LINTERNA` no casaban nunca, y una respuesta vacía hacía RECUPERAR.
- En PC, `PRINT "{_PUNTOS}"` y las demás variables de sistema salían a 0, y
  `#objeto.isat = INVEN` (sin arroba) no se cumplía nunca.
- El peso, en las máquinas, cuenta lo que va dentro de los contenedores, y
  `_PESO_ACT` vale lo que se lleva.

---

## Desde la 3.0: un motor para todas las máquinas

### Máquinas

| Máquina | Fichero | Lo que lleva |
|---|---|---|
| ZX Spectrum 48K | `.tap` | texto y portada |
| ZX Spectrum 128K | `.tap` | imágenes, portada con música, efectos y muestras de sonido |
| ZX Spectrum Next | `.nex` | imágenes a todo color, portada con música, efectos y muestras |
| Amstrad CPC 6128 | `.dsk` | Modo 1 (40 columnas, 4 colores) o Modo 2 (80 columnas); portada con música y efectos |
| MSX2 | `.rom` | cartucho que arranca solo; imágenes en color, portada con música y efectos |
| Amstrad PCW 8256 / 8512 | `.dsk` | disco que arranca solo; 90 columnas e imágenes en blanco y negro |
| ZX-V | `.zxv` | 42 columnas a 16 colores, imágenes con su propia paleta, portada con música y efectos (desde la 3.2) |
| Windows | `.exe` | un único ejecutable con el juego dentro, a todo color |

- **Amstrad PCW** (nuevo): un disco que arranca solo, sin CP/M ni LocoScript.
  Para el 8512, dos discos: el A arranca y el B (720K) lleva el resto.
- **MSX2** (nuevo): un cartucho MegaROM que arranca solo en cualquier MSX2 o en
  un emulador (openMSX, WebMSX, blueMSX).
- **Amstrad CPC**: elige Modo 1 o Modo 2; el texto que no cabe va a la memoria
  extra del 6128; la portada se ve mientras carga el resto, y los discos cargan
  en la mitad de tiempo que antes.
- **ZX Spectrum 48K y 128K, y Next**: con el motor nativo, más rápido y con
  mucho más sitio para el juego.
- **Windows**: «Exportar para Windows» da un solo `.exe` con el juego dentro,
  comprimido y cifrado (quien abra la carpeta no ve el texto ni las soluciones).
  Ya no hace falta `ScribaPlayer.exe`: el reproductor es el propio `Scriba.exe`.
- **Exportar todos los idiomas y máquinas** (menú Archivo): todo de una vez, en
  segundo plano, con un informe final.

### Imágenes, sonido y presentación

- **Una imagen por sala en cada máquina**, sacada de un máster en color
  (`img/Original`) o de arte preparado a mano para cada una (`img/Spectrum`,
  `img/Next`, `img/AmstradCPC`, `img/MSX`, `img/PCW`). En `img/Spectrum` vale
  `.scr`, `.jpg`, `.png` o `.bmp`. El nombre vale con arroba y sin ella.
- **Portada** (`screen.*`) e **imagen de presentación** (`intro.*`), que sale
  con el mensaje inicial.
- **Condact `SCR`**: pinta una pantalla suelta (una tira o la pantalla entera),
  y `SCR @sala nombre` cambia la imagen de una sala (la base intacta y luego en
  llamas).
- **Sonido**: música del título (`.psg` o `.mid`), efectos (`PLAY "nombre"`) y
  muestras digitalizadas (`SAMPLE`, en 128K y Next). Un clic ligero al teclear,
  en todas las máquinas.
- Una sala a oscuras no enseña su imagen hasta que haya luz.

### Para el jugador

- **GRABAR** y **RECUPERAR** la partida (en todas menos en el 48K). Lo grabado
  sobrevive a «jugar otra vez».
- **SALIDAS** dice por dónde se puede ir.
- **ACABAR** abandona la partida (antes era SALIR, que ahora enseña las
  salidas; los juegos antiguos siguen funcionando).
- **EX** abrevia EXAMINAR; **VERSION** dice qué versión del juego es y con qué
  Scriba se compiló.
- EXAMINAR describe los objetos en todas las máquinas, INVENTARIO pone un objeto
  por línea, COGER TODO y DEJAR TODO avisan si no hay nada, y ENTER sin escribir
  nada es un turno con su propio mensaje.
- Al terminar, el juego ofrece otra partida.
- El analizador de las máquinas distingue las 5 primeras letras de cada palabra
  (antes 4): ya no se confunden palabras como PRISONER y PRISE.

### Para el autor

- **Idiomas**: cada juego se escribe en un idioma, y su autor decide a cuántos
  lo traduce (Archivo → «Exportar literales para traducir», que ahora lleva
  también los objetos y los textos de los temporizadores). Scriba trae de serie
  los verbos, las preposiciones y los mensajes del sistema en español, inglés,
  portugués y, como novedad, catalán y francés; para cualquier otro idioma se
  parte del español y se cambian en «Verbos/preposiciones…» y «Mensajes del
  sistema…».
- **Importar juegos de DAAD** (`.ddb`, versiones 1 y 2 de 8 bits): vocabulario,
  salas, objetos, mensajes y lógica.
- **Metadatos**: el nombre de los ficheros exportados (`DAS-BOOT_128kb_es.tap`…)
  y el color del borde, que ahora vale en todas las máquinas.
- **Validar juego** (F7) avisa de los predicados desconocidos y de lo que cada
  máquina no soporta; al exportar, una ventana dice cuánto ocupa cada parte y
  qué no ha cabido.
- **Editor**: la tabla de objetos se ordena por cualquier columna, Ctrl+F busca
  en la pestaña Referencia y el mensaje inicial de cada objeto se edita en su
  ficha.
- **Lenguaje**: `PRINT "Te quedan {_PILAS} turnos"`, `ISAT` con contenedores,
  `CREATE`/`PUT` con destino y la lectura de `#objeto.propiedad` funcionan en
  todas las máquinas (con `LET`, en las máquinas se pueden cambiar `lit`, `open`
  y `locked`).
- Los identificadores llevan prefijo: `@sala`, `#objeto`, `_variable`. La
  pestaña Problemas tiene «Migrar prefijos» para los juegos antiguos.

### Correcciones destacadas

- En las máquinas, los juegos terminan de verdad (END) y ofrecen otra partida.
- Los objetos que empiezan en el inventario o puestos, y las propiedades de
  objeto (`#linterna.lit`, `#caja.open`…), funcionan en todas las máquinas.
- Los juegos traducidos: las salidas, QUIT, las direcciones, TODO y los
  apóstrofos (`l'uniforme`) funcionan en su idioma.
- Se respeta la sala inicial (`start_location`) en todas las máquinas.
- En el CPC ya no se pierden letras al teclear ni se escapa el texto largo por
  arriba sin dar tiempo a leerlo.

<!-- AUTO:INICIO desde="3.2 — 2026-12-20" -->
<!-- AUTO:FIN -->

## Ejemplos incluidos

- **El Faro** (`Games/el_faro`): una aventura breve de tres salas, solo texto,
  para empezar.
- **DAS BOOT — Demo** (`Games/operacion_tifon_negro_demo`): las primeras salas de
  DAS BOOT, con imágenes, portada y música.

Ábrelos con Scriba (Archivo → Abrir), pruébalos con «▶ Probar juego» y
expórtalos a la máquina que quieras.
