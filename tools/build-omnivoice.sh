#!/bin/sh
# Compila los binarios de omnivoice.cpp (solo CPU, ggml enlazado estáticamente)
# y los copia a las rutas de salida indicadas por Meson.
set -eu

if [ "$#" -lt 5 ]; then
    echo "Uso: $0 <cmake> <fuente-omnivoice.cpp> <build-cmake> <salida-omnivoice-tts> <salida-omnivoice-codec>" >&2
    exit 2
fi

cmake_bin="$1"
source_dir="$2"
cmake_build_dir="$3"
out_tts="$4"
out_codec="$5"
shift 5

if [ ! -f "$source_dir/CMakeLists.txt" ]; then
    echo "No se encontró omnivoice.cpp en $source_dir (¿faltó inicializar el submódulo?)" >&2
    exit 1
fi

mkdir -p "$cmake_build_dir"

"$cmake_bin" -S "$source_dir" -B "$cmake_build_dir" \
    -DCMAKE_BUILD_TYPE=Release \
    -DGGML_BLAS=OFF \
    -DGGML_CCACHE=OFF \
    -DBUILD_SHARED_LIBS=OFF \
    -DGGML_STATIC=ON \
    -DGGML_BACKEND_DL=OFF \
    -DGGML_CPU=ON \
    -DGGML_CUDA=OFF \
    -DGGML_VULKAN=OFF \
    -DGGML_METAL=OFF \
    -DGGML_SYCL=OFF \
    -DGGML_OPENCL=OFF \
    -DGGML_RPC=OFF \
    "$@"

jobs="${NINJA_JOBS:-$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)}"
"$cmake_bin" --build "$cmake_build_dir" \
    --target omnivoice-tts omnivoice-codec \
    --parallel "$jobs"

mkdir -p "$(dirname "$out_tts")" "$(dirname "$out_codec")"
install -m 0755 "$cmake_build_dir/omnivoice-tts" "$out_tts"
install -m 0755 "$cmake_build_dir/omnivoice-codec" "$out_codec"
