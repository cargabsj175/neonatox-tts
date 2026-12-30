# Neonatox TTS

Interfaz gráfica GTK4 + libadwaita para [omnivoice.cpp](https://github.com/ServeurpersoCom/omnivoice.cpp),
un motor local de texto a voz (TTS) con voz automática, diseño de voz y
clonación de voz mediante GGML.

- Interfaz: GNU GPL v3 o posterior, © 2026 Carlos Sánchez.
- `omnivoice.cpp` se incluye como submódulo Git (MIT) con su propio submódulo
  `ggml`; los modelos y componentes de terceros conservan sus licencias
  originales (véase [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).

## Requisitos

- Python 3.10 o posterior con PyGObject, GTK >= 4.10 y libadwaita >= 1.4.
- `meson` >= 1.0, `ninja`, `cmake` y un compilador de C/C++ con OpenMP.
- `ffmpeg` (opcional, para transcodificar audios de referencia).
- `xdg-open` para abrir carpetas desde la interfaz.

Ejemplos de instalación de dependencias:

```sh
# Debian / Ubuntu
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 meson ninja-build cmake ffmpeg

# Fedora
sudo dnf install python3-gobject gtk4 libadwaita meson ninja-build cmake ffmpeg

# Arch
sudo pacman -S python-gobject gtk4 libadwaita meson ninja cmake ffmpeg
```

## Clonar con submódulos

```sh
git clone --recurse-submodules <url-del-repositorio> NeonatoxTTS
cd NeonatoxTTS
```

Si ya clonaste el repositorio sin submódulos:

```sh
git submodule update --init --recursive
```

Esto descarga `omnivoice.cpp` y, dentro de él, `ggml`.

## Compilar e instalar con Meson

La compilación se hace **solo para CPU** y enlaza `ggml` de forma estática, de
modo que los ejecutables instalados no dependen de bibliotecas del árbol de
fuentes. Meson invoca CMake con las opciones acordadas:

```sh
meson setup build --prefix=/usr
meson compile -C build
sudo meson install -C build
```

Para probar en un prefijo local sin tocar el sistema:

```sh
meson setup build --prefix="$HOME/.local"
meson compile -C build
meson install -C build
```

Opciones de CMake usadas por `tools/build-omnivoice.sh`:

```sh
cmake -S omnivoice.cpp -B build/omnivoice.cpp-build \
  -DCMAKE_BUILD_TYPE=Release \
  -DGGML_BLAS=OFF \
  -DGGML_CCACHE=OFF \
  -DBUILD_SHARED_LIBS=OFF \
  -DGGML_STATIC=ON \
  -DGGML_BACKEND_DL=OFF \
  -DGGML_CPU=ON \
  -DGGML_CUDA=OFF -DGGML_VULKAN=OFF -DGGML_METAL=OFF \
  -DGGML_SYCL=OFF -DGGML_OPENCL=OFF -DGGML_RPC=OFF
```

`meson install` instala únicamente los binarios y recursos, no el código
fuente:

| Archivo instalado | Destino |
| --- | --- |
| `neonatox-tts` | `bindir` (`/usr/bin` o prefijo elegido) |
| `omnivoice-tts`, `omnivoice-codec` | `bindir` |
| `io.github.cargabsj175.NeonatoxTts.desktop` | `datadir/applications` |
| `io.github.cargabsj175.NeonatoxTts.svg` | `datadir/icons/hicolor/scalable/apps` |
| `io.github.cargabsj175.NeonatoxTts.metainfo.xml` | `datadir/metainfo` |
| Licencias y avisos | `datadir/doc/neonatox-tts` |

La interfaz localiza `omnivoice-tts` y `omnivoice-codec` junto a su propio
ejecutable instalado, en `PATH` o en el árbol de compilación local. Se pueden
forzar rutas concretas con las variables de entorno `NEONATOX_TTS_BIN` y
`NEONATOX_CODEC_BIN` (o los nombres antiguos `OMNIVOICE_TTS_BIN` y
`OMNIVOICE_CODEC_BIN`).

## Uso

```sh
neonatox-tts
```

También se puede ejecutar directamente desde el repositorio:

```sh
./neonatox-tts.py
```

### Nombres de archivo de audio

Por defecto está activa la opción **Nombres automáticos** en *Salida y cómputo*.
El campo de salida se interpreta como carpeta o como nombre base (por ejemplo,
`~/Música/neonatox-tts.wav`) y cada generación crea un archivo nuevo con el
patrón:

```
<prefijo>_<modo>_<AAAA-MM-DD>_<HH-MM-SS>.wav
```

Los modos son `voz-automatica`, `diseno-voz` y `clonacion-voz`. Si el nombre
resultante ya existe (por ejemplo, dos generaciones en el mismo segundo), se
añade `_2`, `_3`, etc. Si se indica una carpeta existente como salida, el
prefijo es `neonatox-tts`.

Al desactivar **Nombres automáticos**, se usa la ruta exacta del campo de
salida, pero tampoco se sobrescribe: si el archivo ya existe se añade un sufijo
numérico antes de la extensión. La configuración guarda esta preferencia en la
clave `auto_output`.

### Modelos

Los modelos GGUF **no** se incluyen en el repositorio ni se instalan en el
prefijo. Se guardan en la carpeta de datos del usuario:

```
${XDG_DATA_HOME:-~/.local/share}/neonatox-tts/models/
```

Desde la interfaz, en **Avanzado > Modelos**, pulsa **Descargar…** para bajar
los modelos recomendados desde Hugging Face:

- `omnivoice-base-Q8_0.gguf` — modelo LLM (~626 MB)
- `omnivoice-tokenizer-Q8_0.gguf` — códec/tokenizer (~276 MB)

La descarga muestra el progreso en el mismo popup que la generación y se puede
cancelar. Los archivos se escriben primero con extensión `.part`, se valida su
tamaño y solo entonces se renombran. También puedes copiar modelos GGUF
manualmente a esa carpeta o elegir otro archivo desde la interfaz.

### Configuración y voces

La configuración y la biblioteca «Mis voces» viven en:

```
${XDG_CONFIG_HOME:-~/.config}/neonatox-tts/
```

Al arrancar por primera vez se migra automáticamente la configuración y las
voces de la etapa anterior (`omnivoice-gui`) si existen.

## Icono

El icono incluido está en `data/io.github.cargabsj175.NeonatoxTts.svg`. En
[docs/icon-prompt.md](docs/icon-prompt.md) hay un prompt detallado en inglés y
español para generar variantes con IA, además de consejos de exportación.

## Licencia

La interfaz Neonatox TTS se distribuye bajo GNU GPL v3 o posterior; consulta
[LICENSE](LICENSE). Las licencias y atribuciones de `omnivoice.cpp`, `ggml`,
`OmniVoice`, `Higgs Audio v2 Tokenizer` y demás componentes de terceros se
conservan en [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) y
`LICENSES/Apache-2.0.txt`.
