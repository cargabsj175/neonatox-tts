#!/bin/sh
# Compila los binarios de omnivoice.cpp (CPU por defecto, ggml enlazado
# estáticamente) y los copia a las rutas de salida indicadas por Meson.
# Con --vulkan activa GGML_VULKAN y aplica temporalmente el parche de shaders.
set -eu

if [ "$#" -lt 5 ]; then
    echo "Uso: $0 <cmake> <fuente-omnivoice.cpp> <build-cmake> <salida-omnivoice-tts> <salida-omnivoice-codec> [--vulkan]" >&2
    exit 2
fi

cmake_bin="$1"
source_dir="$2"
cmake_build_dir="$3"
out_tts="$4"
out_codec="$5"
shift 5

vulkan=0
for opt in "$@"; do
    case "$opt" in
        --vulkan)
            vulkan=1
            ;;
        *)
            echo "Opción desconocida: $opt" >&2
            exit 2
            ;;
    esac
done

if [ ! -f "$source_dir/CMakeLists.txt" ]; then
    echo "No se encontró omnivoice.cpp en $source_dir (¿faltó inicializar el submódulo?)" >&2
    exit 1
fi

patch_applied=0
patch_file=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)/patches/ggml-vulkan-shaderc-noopt.patch
ggml_dir="$source_dir/ggml"
patch_opts="-p1 -t --no-backup-if-mismatch -F0"

cleanup() {
    if [ "$patch_applied" -eq 1 ]; then
        if ! patch -d "$ggml_dir" $patch_opts -R --silent < "$patch_file"; then
            echo "Aviso: no se pudo revertir el parche de Vulkan en $ggml_dir" >&2
        fi
        patch_applied=0
    fi
}
trap cleanup EXIT

if [ "$vulkan" -eq 1 ]; then
    if [ ! -f "$patch_file" ]; then
        echo "No se encontró el parche de Vulkan: $patch_file" >&2
        exit 1
    fi
    if [ ! -f "$ggml_dir/src/ggml-vulkan/vulkan-shaders/vulkan-shaders-gen.cpp" ]; then
        echo "No se encontró el submódulo ggml en $ggml_dir (¿falta git submodule update --init --recursive?)" >&2
        exit 1
    fi
    if patch -d "$ggml_dir" $patch_opts --dry-run --silent < "$patch_file"; then
        patch -d "$ggml_dir" $patch_opts --silent < "$patch_file"
        patch_applied=1
    elif patch -d "$ggml_dir" $patch_opts -R --dry-run --silent < "$patch_file"; then
        echo "El parche de Vulkan ya estaba aplicado en $ggml_dir"
    else
        echo "No se pudo aplicar el parche de Vulkan ($patch_file); ¿modificaste $ggml_dir?" >&2
        exit 1
    fi
fi

mkdir -p "$cmake_build_dir"

if [ "$vulkan" -eq 1 ]; then
    ggml_vulkan=ON
else
    ggml_vulkan=OFF
fi

"$cmake_bin" -S "$source_dir" -B "$cmake_build_dir" \
    -DCMAKE_BUILD_TYPE=Release \
    -DGGML_BLAS=OFF \
    -DGGML_CCACHE=OFF \
    -DBUILD_SHARED_LIBS=OFF \
    -DGGML_STATIC=ON \
    -DGGML_BACKEND_DL=OFF \
    -DGGML_CPU=ON \
    -DGGML_CUDA=OFF \
    -DGGML_VULKAN="$ggml_vulkan" \
    -DGGML_METAL=OFF \
    -DGGML_SYCL=OFF \
    -DGGML_OPENCL=OFF \
    -DGGML_RPC=OFF

jobs="${NINJA_JOBS:-$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)}"
"$cmake_bin" --build "$cmake_build_dir" \
    --target omnivoice-tts omnivoice-codec \
    --parallel "$jobs"

mkdir -p "$(dirname "$out_tts")" "$(dirname "$out_codec")"
install -m 0755 "$cmake_build_dir/omnivoice-tts" "$out_tts"
install -m 0755 "$cmake_build_dir/omnivoice-codec" "$out_codec"
