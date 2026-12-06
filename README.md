# KuaEnigma2

Visor web local para los canales de un deco **Enigma2** (Vu+, Zgemma, Dreambox, Gigablue…). Lee los bouquets
del webif del deco (OpenWebif), reproduce sus canales en el navegador y les pone la **guía de Movistar+ de 7
días publicada por Koala**. También lista y reproduce las grabaciones del disco del deco.

Es un fork de [TDT local](https://github.com/LaQuay/TDTChannels): de allí vienen el reproductor, el mosaico,
la guía, el sonido y el aspecto. Aquí se le quitó la TDT, la radio y U7D, y se le puso el deco en su lugar.

## Qué hace

- **Canales del deco**: lee `/web/getallservices`, elige el bouquet configurado y respeta sus secciones
  (`----CINE----`, `----DEPORTES----`…) como categorías. Los separadores no se listan como canales.
- **Reproducción**: MPEG-TS del deco. Si el canal ya es H.264/AAC se reenvía tal cual; si va en MPEG-2 (la
  mayoría de los SD de Movistar+) se transcodifica con ffmpeg manteniendo su resolución nativa (1080p sigue en
  1080p, el SD no se reescala) a H.264/AAC. Los canales cifrados salen
  descifrados por el propio deco (OSCam); si un puerto los entrega cifrados se prueba el otro (8001/8002).
- **Guía Koala 7 días**: XMLTV de `jungle-team` + su mapa *service reference → canal*. Se empareja por
  referencia y, para los pocos que no tienen, por nombre normalizado. Se refresca sola.
- **Picons** del deco, cacheados en disco.
- **Grabaciones**: navega las carpetas de `/media/hdd/movie` y las reproduce (transcodificadas; sin saltar
  hacia atrás, porque el flujo se convierte al vuelo).
- **Programar grabaciones desde la guía**: cada programa lleva un icono de rec; al pulsarlo se crea el
  temporizador en el deco y queda encendido en rojo; si se vuelve a pulsar, se desprograma.
- **Multivisión** de 4 canales con audio rotativo.
- **Favoritos, búsqueda, secciones, guía por canal, sonido** (igualador de volumen y ecualizador).
- **Asistente de IA** opcional (apagado por defecto), contra cualquier servidor compatible con OpenAI.
- **Ajustes** desde la propia web: dirección y puerto del webif, usuario y clave, bouquet, guía y asistente.
- **Estudio de aspecto**: atmósferas, tipografía, efectos de luz y **transparencia de la interfaz** (25–100 %) que deja ver el halo de ambiente en panel, mandos, diálogos y menú; la pantalla del stream nunca se hace transparente.

## Requisitos

- Un deco Enigma2 con **OpenWebif** accesible en la LAN y su servidor de streaming (puerto 8001; si tu imagen
  usa *transtreamproxy* de OSCam, también el 8002).
- El servidor (contenedor o Python) necesita **ffmpeg** en el PATH para los canales SD y las grabaciones.
- Python 3.9 o superior, sin dependencias de pip: solo biblioteca estándar.

## Arranque con Docker

```yaml
services:
  kuaenigma2:
    image: ghcr.io/kuattillo/kuaenigma2:latest
    container_name: kuaenigma2
    pull_policy: always
    restart: always
    network_mode: host
    user: "1000:1000"
    environment:
      - TZ=Europe/Madrid
      - E2_HOST=192.168.1.50
      - E2_PORT=888
      - E2_USER=
      - E2_PASSWORD=
      - E2_BOUQUET=Movistar+ IPLUSHD
    volumes:
      - /srv/docker/kuaenigma2:/data
    command: ["python", "-m", "kuaenigma2", "--lan", "--port", "8789"]
```

```bash
docker pull ghcr.io/kuattillo/kuaenigma2:latest
docker run --rm --network host -v "$PWD/data:/data" -e E2_HOST=192.168.1.50 ghcr.io/kuattillo/kuaenigma2:latest
```

La imagen se publica en `ghcr.io/kuattillo/kuaenigma2` con `latest` y el número de versión en cada push a
`main` o tag `v*`. Para construirla en local: `docker build -t kuaenigma2 .`.

Abre `http://IP:8789/`. Si no hay deco configurado, la propia página pide la dirección en **Ajustes**.

## Arranque desde el código

```bash
python3 -m kuaenigma2 --lan --port 8789 --deco 192.168.1.50 --bouquet "Movistar+ IPLUSHD"
```

Opciones útiles: `--webif-port`, `--stream-port`, `--user`, `--password`, `--data-dir`, `--no-epg`,
`--no-browser`, `--verbose`. Todo lo del deco se puede fijar también con variables de entorno (`E2_HOST`,
`E2_PORT`, `E2_USER`, `E2_PASSWORD`, `E2_BOUQUET`).

## Ajustes

Se guardan en `data/settings.json` (permisos 600, porque pueden llevar la clave del webif). La contraseña
nunca se devuelve a la página. En **Ajustes ▸ Deco** hay un botón para probar la conexión y listar bouquets.

## Cómo se resuelve el vídeo

| Fuente | Qué se hace |
|---|---|
| Canal H.264 + audio AAC/MP3 por 8001 | se reenvía tal cual (arranque ~3 s) |
| Canal MPEG-2 (SD) | ffmpeg lee el flujo por tubería y saca H.264/AAC a resolución nativa (SD corregido de aspecto) |
| Canal H.264 con SPS+PPS+IDR | se copia el vídeo sin recomprimir y solo se convierte el audio a AAC |
| 8001 cifrado o sin PMT | tras dos reintentos por 8001 se prueba 8002 (transtreamproxy) |
| Grabaciones | ffmpeg lee la referencia `1:0:0:0:0:0:0:0:0:0:<ruta>` y transcodifica |

El navegador reproduce MPEG-TS con [mpegts.js](https://github.com/xqq/mpegts.js), incluido en `static/vendor`.

## Límites conocidos (v1.0)

- **El multivisión y los canales SD gastan CPU**: cada casilla del mosaico es una transcodificación a 480p; en
  vista simple el 1080p se reescala a 1080p con CRF 20 y `preset medium` (unos 3× tiempo real en un i7-13620H).
- **Las grabaciones no permiten saltar** en el tiempo: se transcodifican al vuelo y el flujo no tiene
  duración conocida. Se pueden ver enteras.
- Un canal que el deco no entrega en claro por ninguno de los dos puertos muestra un aviso; no hay forma de
  descifrarlo desde fuera del deco.
- La guía depende de Koala: los canales que no publica (Baloncesto, CNBC, CGTN…) se quedan sin programación.

## Pruebas

```bash
python3 -m pytest -q
```

Cubren el analizador de transporte (PAT/PMT, filtro por programa), el mapeo de la guía y el lector del
webif con XML de ejemplo.

## Versiones

La **1.0.0** es la primera versión publicada y el punto de partida del conteo: `1.0.x` para correcciones,
`1.1.0` para funciones nuevas. El detalle de cada versión está en [CHANGELOG.md](CHANGELOG.md).

## Contacto

¿Dudas, fallos o sugerencias? Escríbeme por cualquiera de estas vías:

[![Telegram](https://img.shields.io/badge/Telegram-%40Kuatto-26A5E4?logo=telegram&logoColor=white)](https://t.me/Kuatto)
[![Email](https://img.shields.io/badge/Email-kuatto%40gmail.com-EA4335?logo=gmail&logoColor=white)](mailto:kuatto@gmail.com)

## Créditos y licencia

Apache 2.0. Fork de TDT local (LaQuay), con mpegts.js (Apache 2.0) y la guía de jungle-team (Koala EPG).
La tematización (atmósferas, tipografías y efectos del «Estudio de aspecto») está inspirada en el proyecto
**PulseCore**, el sistema de atmósferas de MediaScraper. Sin garantías: es un cacharro casero.
