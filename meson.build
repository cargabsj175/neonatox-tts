project(
  'neonatox-tts',
  'c',
  version: '1.0.0',
  license: 'GPL-3.0-or-later',
  meson_version: '>=1.0.0',
  default_options: [
    'buildtype=release',
  ],
)

cmake = find_program('cmake', required: true)

app_id = 'io.github.cargabsj175.NeonatoxTts'
datadir = get_option('datadir')
bindir = get_option('bindir')

# Compila omnivoice.cpp (ggml estático) con las opciones de CMake acordadas y
# deja los dos ejecutables que usa la interfaz en el bindir. Con -Dvulkan=true
# se activa GGML_VULKAN y tools/build-omnivoice.sh aplica el parche de shaders.
omnivoice_command = [
  find_program('tools/build-omnivoice.sh'),
  cmake,
  meson.project_source_root() / 'omnivoice.cpp',
  meson.current_build_dir() / 'omnivoice.cpp-build',
  '@OUTPUT0@',
  '@OUTPUT1@',
]
if get_option('vulkan')
  omnivoice_command += ['--vulkan']
endif

omnivoice_build = custom_target(
  'omnivoice-binaries',
  output: ['omnivoice-tts', 'omnivoice-codec'],
  command: omnivoice_command,
  build_by_default: true,
  build_always_stale: true,
  install: true,
  install_dir: bindir,
)

# Interfaz gráfica instalada como `neonatox-tts`.
configure_file(
  input: 'neonatox-tts.py',
  output: 'neonatox-tts',
  copy: true,
  install: true,
  install_dir: bindir,
  install_mode: 'rwxr-xr-x',
)

install_data(
  'data/@0@.desktop'.format(app_id),
  install_dir: datadir / 'applications',
)

install_data(
  'data/@0@.svg'.format(app_id),
  install_dir: datadir / 'icons' / 'hicolor' / 'scalable' / 'apps',
)

install_data(
  'data/@0@.metainfo.xml'.format(app_id),
  install_dir: datadir / 'metainfo',
)

docdir = datadir / 'doc' / meson.project_name()
install_data(
  'LICENSE',
  'THIRD_PARTY_NOTICES.md',
  install_dir: docdir,
)
install_data(
  'LICENSES/Apache-2.0.txt',
  install_dir: docdir / 'LICENSES',
)
