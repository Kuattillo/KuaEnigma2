# Historial de versiones

## 1.3.1 — 2026-12-06

- **Uso desde el móvil**: en vertical el vídeo queda en 16:9 arriba, los mandos pasan a una franja deslizable
  y la lista de canales ocupa el resto con scroll (antes se quedaba sin altura). En horizontal se reparte a
  dos columnas, vídeo a la izquierda y lista a la derecha.
- Cabecera del panel compacta en móvil (marca, pestañas, búsqueda y sección a ancho completo) y marca legible
  en temas claros.
- **EPG Múltiple a pantalla completa** en móvil, con regla horaria cada hora para que no se solapen las horas.

## 1.3.0 — 2026-12-06

- **EPG Múltiple**: botón en el faldón que abre una rejilla con todos los canales de la guía descargada, regla
  de 4 horas, línea de «ahora», filtros (todos/favoritos/deportes/cine) y búsqueda por canal o programa.
- Cada programa futuro lleva un **icono de grabación**: se programa o se quita en el deco en el mismo sitio,
  reutilizando `/api/timers` y `/api/timers/delete` (misma validación y tolerancia de 90 s que la guía).
- Ficha flotante con título, canal, horario, descripción y botón de grabar; los programas ya empezados no se
  pueden programar (igual que en la guía).
- Endpoint `/api/epg/multi?h=4` que sirve la ventana de programación de todos los canales de una vez.

## 1.2.2 — 2026-12-06

- **Captura del fotograma**: botón «Captura» en el faldón que guarda en PNG la imagen actual de la casilla
  activa, a su resolución nativa (1920×1080 en las pruebas), con el nombre del canal y la fecha. No toca el
  stream: dibuja el `<video>` en un canvas del mismo origen.

## 1.2.1 — 2026-12-06

- **Abrir la página desde un enlace de otro sitio** (el acceso directo del homepage, un marcador compartido,
  un chat): el guardián de origen rechazaba la navegación con `petición de otro origen` y solo se entraba
  pegando la URL en una pestaña nueva. Ahora una navegación de primer nivel a una página se permite; la API,
  el proxy, el vídeo y los `POST` siguen exigiendo el mismo origen.
- **`Origin` con HTTPS detrás del proxy**: se comparaba contra `http://<Host>`, así que con NPM en https
  cualquier petición con `Origin` (los `POST` de guardar ajustes, favoritos o programar) caía en
  `origen no permitido`. Ahora se compara solo el nombre del host.

## 1.2.0 — 2026-12-05

- **Interfaz redimensionable**: asa vertical entre el vídeo y la lista (ancho de la lista) y asa horizontal
  bajo la pantalla que cambia el alto del vídeo dejando el faldón de información completo (ya no se encoge
  nunca), con doble clic para restaurar y tamaño recordado. Solo cambia el layout: el stream no se reconecta,
  mantiene su relación de aspecto y sigue reproduciéndose. Verificado a 2560×1440 (4K al 150 %),
  1707×960 y 1366×768 sin desbordamiento.

El conteo de versiones empieza en la **1.0.0** (5 de diciembre de 2026). A partir de aquí:
`1.0.x` para correcciones, `1.1.0` para funciones nuevas y `2.0.0` si cambia algo incompatible.

## 1.1.0 — 2026-12-05

- **Desentrelazado como el de VLC**: los canales emiten en 1080i/576i y el navegador mostraba las líneas del
  movimiento. Se añade `yadif` automático (solo frames marcados entrelazados, igual que el modo automático de
  VLC), forzado Yadif, Bwdif (más calidad) o desactivado.
- **Remuestreo configurable**: Lanczos (nítido, por defecto), Bicúbica o Bilineal al escalar la imagen.
- Nueva pestaña **Imagen** en Ajustes y las mismas opciones en el **menú contextual** del canal: al elegirlas
  se guardan y el canal se recarga al vuelo con el filtro aplicado.
- Verificado con `idet`: sin filtro el 100 % de los frames son TFF (peinado); en automático, 100 % progresivos.

## 1.0.1 — 2026-12-05

- **Más calidad y arranque más rápido**: el 1080p se mantiene en 1080p (antes bajaba a 720p), el SD conserva
  su resolución corrigiendo el aspecto anamórfico, `preset medium` con CRF 20 y hasta 12 Mbps. Medido: LA 1 HD
  pasa de 4,2 a 3,2 s hasta la primera imagen y CUATRO de 6,5 a 2,9 s.
- El vídeo se **copia sin recomprimir** cuando el flujo trae SPS+PPS+IDR (solo se convierte el audio a AAC); si
  el canal empieza a mitad de GOP, como los de Movistar, se transcodifica a resolución nativa.
- ffmpeg se alimenta por tubería de la conexión ya abierta al deco: sin segunda conexión ni espera extra.
- **Reintentos**: cuatro intentos con espera creciente antes de dar error (y tres en el navegador); los dos
  primeros solo por el puerto principal para no caer antes de tiempo en la transcodificación del deco (8002).
- Corregido el mapeo de programas de ffmpeg (`0:v:0`/`0:a:N`), que fallaba con ffmpeg 7.

## 1.0.0 — 2026-12-05

Primera versión publicada de KuaEnigma2, el fork de TDT local para ver en el navegador los canales de un
deco Enigma2 (Vu+ Uno4K probado) con la guía de Movistar+ de Koala.

- Lista de canales del bouquet del deco, con sus secciones (`----CINE----`, `----DEPORTES----`…) como categorías.
- Reproducción MPEG-TS: relay directo si el canal es H.264/AAC y transcodificación con ffmpeg (720p, o 854×480
  en mosaico) cuando va en MPEG-2 o con audio AC-3/MP3. Sonda del PMT para elegir el programa correcto del
  múltiplex y detección de canales cifrados, con 8002 (transtreamproxy) como plan B.
- Pistas de audio: detección de idiomas (incluidos AC-3 con descriptor ISO-639), español por defecto y menú
  contextual para cambiar de pista, recordando la elección por canal.
- Guía Koala de 7 días (XMLTV + mapa de service references) con «ahora y después», ficha por programa y
  **programación de grabaciones en el deco** desde un icono que se enciende en rojo; al volver a pulsarlo se
  desprograma.
- Grabaciones del disco del deco: navegación por carpetas y reproducción.
- Multivisión de cuatro canales con audio rotativo y foco.
- Favoritos, búsqueda, filtros por sección, ventana flotante y pantalla completa.
- Botón **Parar deco** que cierra las conexiones del canal para que el deco deje de emitir.
- Sonido: igualador de volumen y ecualizador.
- Asistente de IA opcional (servidores compatibles con OpenAI), apagado por defecto.
- Ajustes desde la web: deco (dirección, puerto, usuario y clave), bouquet, guía y asistente.
- **Estudio de aspecto** inspirado en PulseCore: 11 atmósferas, tipografías, efectos de luz y transparencia
  de interfaz (25–100 %), con la pantalla del stream siempre opaca.
- Lista de canales movible de lado con un icono al pie.
- Despliegue en Docker (imagen con ffmpeg) y stack nativo para Dockhand.
