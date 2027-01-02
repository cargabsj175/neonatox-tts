#!/bin/sh
# Compila los binarios de omnivoice.cpp (CPU por defecto, ggml enlazado
# estáticamente) y los copia a las rutas de salida indicadas por Meson.
# Aplica temporalmente parches al submódulo y los revierte al terminar:
#   - omnivoice-cpu-threads.patch: siempre (añade --threads a las tools).
#   - ggml-vulkan-shaderc-noopt.patch: solo con --vulkan (shaders de ggml).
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

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ggml_dir="$source_dir/ggml"
patch_opts="-p1 -t --no-backup-if-mismatch -F0"

# Lista (una por línea, "fichero:destino") de parches aplicados en esta
# ejecución; cleanup() los revierte al salir.
applied_patches=""

cleanup() {
    [ -n "$applied_patches" ] || return 0
    printf '%s\n' "$applied_patches" | while IFS= read -r entry; do
        [ -n "$entry" ] || continue
        patch_file=${entry%:*}
        target_dir=${entry#*:}
        if ! patch -d "$target_dir" $patch_opts -R --silent < "$patch_file"; then
            echo "Aviso: no se pudo revertir el parche $patch_file en $target_dir" >&2
        fi
    done
}
trap cleanup EXIT

# apply_submodule_patch <fichero-parche> <directorio-destino> <nombre>
# Aplica el parche con -p1 en el directorio destino. Si ya estaba aplicado
# no se registra (cleanup no revierte cambios ajenos a esta ejecución).
apply_submodule_patch() {
    pf="$1"
    td="$2"
    name="$3"
    if [ ! -f "$pf" ]; then
        echo "No se encontró el parche $name: $pf" >&2
        exit 1
    fi
    if patch -d "$td" $patch_opts --dry-run --silent < "$pf"; then
        patch -d "$td" $patch_opts --silent < "$pf"
        applied_patches="$applied_patches$pf:$td
"
    elif patch -d "$td" $patch_opts -R --dry-run --silent < "$pf"; then
        echo "El parche $name ya estaba aplicado en $td"
    else
        echo "No se pudo aplicar el parche $name ($pf); ¿modificaste $td?" >&2
        exit 1
    fi
}

# Parche de hilos de CPU (--threads): lo usa la fila «Hilos de CPU» de la
# GUI, así que se aplica en toda compilación, con o sin Vulkan.
apply_submodule_patch "$repo_root/patches/omnivoice-cpu-threads.patch" "$source_dir" "de hilos de CPU"

if [ "$vulkan" -eq 1 ]; then
    if [ ! -f "$ggml_dir/src/ggml-vulkan/vulkan-shaders/vulkan-shaders-gen.cpp" ]; then
        echo "No se encontró el submódulo ggml en $ggml_dir (¿falta git submodule update --init --recursive?)" >&2
        exit 1
    fi
    apply_submodule_patch "$repo_root/patches/ggml-vulkan-shaderc-noopt.patch" "$ggml_dir" "de Vulkan"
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
