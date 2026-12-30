# Avisos de terceros y licencias

**Neonatox TTS (antes OmniVoice TTS) — interfaz gráfica GTK4/libadwaita para omnivoice.cpp**  
Copyright (C) 2026 Carlos Sánchez  
Licencia: GNU General Public License, versión 3 o posterior (`GPL-3.0-or-later`).  
El texto completo de la licencia está en [`LICENSE`](LICENSE).

Esta interfaz utiliza, invoca o acompaña a los componentes y modelos que se
indican a continuación. Cada proyecto conserva sus propios avisos de autoría y
licencia originales; la GPLv3 de esta interfaz no sustituye ni modifica las
licencias de terceros.

## Software

### omnivoice.cpp

- Proyecto: <https://github.com/ServeurpersoCom/omnivoice.cpp>
- Uso: motor local de texto a voz y codificador de referencias (`omnivoice-tts`,
  `omnivoice-codec`).
- Licencia: MIT (`MIT`).
- Copyright: Copyright (c) 2023-2026 The omnivoice.cpp authors.
- Texto completo: [`omnivoice.cpp/LICENSE`](omnivoice.cpp/LICENSE).

### ggml

- Proyecto: <https://github.com/ggerganov/ggml> (incluido en el árbol de
  `omnivoice.cpp`).
- Uso: backend de inferencia GGML.
- Licencia: MIT (`MIT`).
- Copyright: Copyright (c) 2023-2026 The ggml authors.
- Texto completo: [`omnivoice.cpp/ggml/LICENSE`](omnivoice.cpp/ggml/LICENSE).

### cpp-httplib

- Proyecto: <https://github.com/yhirose/cpp-httplib> (incluido en
  `omnivoice.cpp/vendor`).
- Uso: servidor HTTP opcional de `omnivoice.cpp`.
- Licencia: MIT (`MIT`).
- Copyright: Copyright (c) 2017 yhirose.
- Texto completo: [`omnivoice.cpp/vendor/cpp-httplib/LICENSE`](omnivoice.cpp/vendor/cpp-httplib/LICENSE).

### yyjson

- Proyecto: <https://github.com/ibireme/yyjson> (incluido en
  `omnivoice.cpp/vendor`).
- Uso: lectura y escritura JSON en `omnivoice.cpp`.
- Licencia: MIT (`MIT`).
- Copyright: Copyright (c) 2020 YaoYuan <ibireme@gmail.com>.
- Texto completo: en la cabecera de
  [`omnivoice.cpp/vendor/yyjson/yyjson.h`](omnivoice.cpp/vendor/yyjson/yyjson.h).

### Texto de la licencia MIT aplicable a los componentes anteriores

```text
MIT License

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### Dependencias del sistema

La interfaz se ejecuta sobre bibliotecas y programas del sistema que no se
incluyen en este repositorio y que conservan sus propias licencias:

- **GTK 4** — LGPL-2.1-or-later: <https://www.gtk.org/>
- **libadwaita** — LGPL-2.1-or-later: <https://gnome.pages.gitlab.gnome.org/libadwaita/>
- **PyGObject** — LGPL-2.1-or-later: <https://pygobject.gnome.org/>
- **GStreamer** (reproducción mediante `Gtk.MediaFile`) — LGPL-2.1-or-later;
  los complementos instalados pueden tener sus propias licencias:
  <https://gstreamer.freedesktop.org/>
- **Python** — PSF-2.0: <https://www.python.org/>
- **FFmpeg y ffprobe** — LGPL-2.1-or-later o GPL-2.0-or-later según cómo se
  haya compilado FFmpeg; la interfaz los invoca como programas externos
  opcionales para convertir referencias de audio y obtener su duración:
  <https://ffmpeg.org/legal.html>

## Modelos

Los archivos de modelos no forman parte de esta interfaz y no se redistribuyen
con ella; se descargan o convierten por separado y están sujetos a las
licencias y condiciones de sus proyectos de origen.

### Modelo OmniVoice

- Proyecto: **OmniVoice**, Xiaomi / k2-fsa
- Referencia: <https://github.com/k2-fsa/OmniVoice>
- Modelo original: <https://huggingface.co/k2-fsa/OmniVoice>
- Licencia: Apache License 2.0 (`Apache-2.0`), según la documentación de
  `omnivoice.cpp`.
- Versiones GGUF preconvertidas/cuantizadas:
  <https://huggingface.co/Serveurperso/OmniVoice-GGUF>

### Tokenizador / códec de audio Higgs Audio v2

- Proyecto: **Higgs Audio v2 Tokenizer**, Boson AI
  (`bosonai/higgs-audio-v2-tokenizer`)
- Referencia: <https://huggingface.co/bosonai/higgs-audio-v2-tokenizer>
- Licencia: Apache License 2.0 (`Apache-2.0`), según la documentación de
  `omnivoice.cpp`.
- Uso: codificación y decodificación de audio (archivos `.rvq` y referencias de
  voz clonada).

El texto de la licencia Apache 2.0 se incluye en
[`LICENSES/Apache-2.0.txt`](LICENSES/Apache-2.0.txt). Las conversiones a GGUF o
cuantizaciones realizadas por herramientas de terceros no alteran la licencia
de los modelos originales.
