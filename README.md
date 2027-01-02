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
- Solo para el backend Vulkan opcional (`-Dvulkan=true`): `vulkan-headers`,
  `vulkan-loader`, `glslc` y `spirv-headers` (véase
  [Backend Vulkan](#backend-vulkan-opcional)).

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

### Backend Vulkan (opcional)

La opción de Meson `vulkan` (desactivada por defecto) compila `omnivoice.cpp`
con el backend Vulkan:

```sh
meson setup build --prefix=/usr -Dvulkan=true
meson compile -C build
```

Para activarla en un directorio ya configurado:

```sh
meson setup --reconfigure build -Dvulkan=true
```

Si Meson responde «Unknown option: "vulkan"» (pasa en directorios de
compilación creados antes de existir `meson_options.txt`), ejecuta primero un
reconfigure sin opciones y después el de arriba, o borra `build/` y vuelve a
hacer `meson setup`.

Requisitos adicionales en el sistema: cabeceras y cargador de Vulkan
(`vulkan-headers` y `vulkan-loader`, que aportan `vulkan.h` y `libvulkan.so`),
`glslc` (paquete `glslc` o `shaderc`) y `SPIRV-Headers` (`spirv-headers`);
CMake los busca con `find_package(Vulkan COMPONENTS glslc)` y
`find_package(SPIRV-Headers CONFIG REQUIRED)`.

#### Parche para `glslc` 2026.3

Con `glslc` 2026.3 la optimización SPIR-V (`-O`) falla en los shaders nuevos del
backend Vulkan con errores como:

```text
shaderc: internal error: compilation succeeded but failed to optimize:
Invalid capability operand: 5447   # CooperativeMatrixDecodeVectorNV (shaders _cm2)
Invalid capability operand: 4229   # Float4EXT (mxfp4/nvfp4, shaders *_ocp)
```

El frontend de `glslc` sí acepta esas extensiones; solo su optimizador interno
no reconoce las capacidades. Por eso `patches/ggml-vulkan-shaderc-noopt.patch`
amplía la lista de shaders que se compilan sin `-O` (los sufijos `_cm2` y
`_ocp`, igual que ya hacían `coopmat`, `bf16`, `rope` y `_dot2`) en
`ggml/src/ggml-vulkan/vulkan-shaders/vulkan-shaders-gen.cpp`.

`tools/build-omnivoice.sh` aplica el parche de forma temporal cuando compila
con `--vulkan` (es decir, con `-Dvulkan=true` en Meson) y lo revierte al
terminar, para no dejar cambios en el submódulo. Si el parche no puede
aplicarse (por ejemplo, porque ya lo modificaste), el script avisa y falla;
para dejarlo aplicado de forma permanente aplícalo a mano:

```sh
patch -d omnivoice.cpp/ggml -p1 < patches/ggml-vulkan-shaderc-noopt.patch
```

### Parche de hilos de CPU (`--threads`)

`omnivoice.cpp` no permite elegir por sí solo el número de hilos de CPU:
usa una heurística automática (un hilo por núcleo físico). El parche
`patches/omnivoice-cpu-threads.patch` añade la opción `--threads <n>` a
`omnivoice-tts`, `omnivoice-codec` y `tts-server` (`0` = automático), más
el campo `n_threads` en la ABI pública (`ov_init_params`, ABI 5). Es el
que usa la fila **«Hilos de CPU»** de *Salida y cómputo* en la interfaz.

`tools/build-omnivoice.sh` aplica el parche de forma temporal en **toda**
compilación, con o sin Vulkan, y lo revierte al terminar, para no dejar
cambios en el submódulo (igual que el parche de shaders de Vulkan). Si no
puede aplicarse (por ejemplo, porque actualizaste el submódulo y cambió el
contexto), el script avisa y falla; para dejarlo aplicado de forma
permanente:

```sh
patch -d omnivoice.cpp -p1 < patches/omnivoice-cpu-threads.patch
```

#### ¿Cuántos hilos conviene usar?

Con `0` (automático) se usa un hilo por núcleo físico (hilos lógicos / 2).
Subir de ahí suele aportar poco: los hiperhilos **comparten** las unidades
SIMD del mismo núcleo y la carga pesada (los GEMM de MaskGIT) está
limitada por cómputo, no por espera de memoria, así que dos hilos por
núcleo no duplican el rendimiento.

Medición de referencia en una Intel Xeon E5-2670 (8 núcleos / 16 hilos,
sin AVX2) con `omnivoice-base-Q8_0`, fase `Generate` de MaskGIT y la
misma semilla:

| `--threads` | Tiempo de generación |
| --- | --- |
| 4 | ~34.9 s |
| 8 (automático) | ~18.0 s |
| 12 | ~17.3 s |
| 16 | ~16.9–18.4 s |

8 y 16 hilos quedan dentro del ruido (±3 %) entre pasadas; 4 es
claramente peor (~2× más lento). Recomendación: dejar `0` (automático),
que rinde igual que 16 con la mitad de hilos compitiendo. Con el backend
Vulkan la elección apenas importa, porque los hilos solo afectan al
respaldo de CPU para las ops que la GPU no delega.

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
