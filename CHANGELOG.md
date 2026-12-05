# Historial de versiones

El conteo de versiones empieza en la **1.0.0** (5 de diciembre de 2026). A partir de aquí:
`1.0.x` para correcciones, `1.1.0` para funciones nuevas y `2.0.0` si cambia algo incompatible.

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
