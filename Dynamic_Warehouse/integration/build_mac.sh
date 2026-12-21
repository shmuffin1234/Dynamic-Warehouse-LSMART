#!/bin/bash
# Optional native build for a Mac with the Xcode Command Line Tools and Python 3.10+.
# Everything, including the dependencies, stays under the ignored runtime folder.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$here/../../.runtime/dynamic"
cd "$here/../../.runtime/dynamic"
runtime=$PWD
prefix="$runtime/deps"
export PATH="$runtime/cmake-local/cmake/data/bin:$PATH"

fetch_source() {
    local dest=$1 url=$2 digest=$3
    if [[ ! -f "$dest" ]]; then
        curl --fail --location --retry 2 "$url" --output "$dest.part"
        echo "$digest  $dest.part" | shasum -a 256 -c -
        mv "$dest.part" "$dest"
    fi
    echo "$digest  $dest" | shasum -a 256 -c -
}

build_library() {
    local src=$1 dest=$2
    shift 2
    cmake -S "$src" -B "$dest" -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_BUILD_TYPE=Release "$@"
    cmake --build "$dest" --parallel 4
    cmake --install "$dest"
}

if [[ ! -x cmake-local/cmake/data/bin/cmake ]]; then
    python3 -m pip install --target cmake-local cmake==3.31.6
fi
if [[ ! -d python/numpy || ! -d python/fire ]]; then
    python3 -m pip install --target python numpy==2.2.6 fire==0.7.0
fi
rev=affaa43db4faf2595e2126fe26234ce475eee596
fetch_source lsmart.tar.gz "https://codeload.github.com/smart-mapf/lifelong-smart/tar.gz/$rev" 5178b44ac6674b3f65e9f564af9186a0c0fabb1890e0ce38320b55682cb0792e
mkdir -p engine
tar xzf lsmart.tar.gz -C engine --strip-components=1
python3 -B "$here/patch.py" engine
if [[ ! -f boost_1_84_0/stage/lib/libboost_program_options.a ]]; then
    fetch_source boost.tar.bz2 https://archives.boost.io/release/1.84.0/source/boost_1_84_0.tar.bz2 cc4b893acf645c9d4b698e9a0f08ca8846aa5d6c68275c14c3e7949c24109454
    tar xjf boost.tar.bz2
    (cd boost_1_84_0 && ./bootstrap.sh --with-libraries=program_options,system,filesystem --prefix=../deps && ./b2 -j4 link=static cxxstd=17 stage)
fi
if [[ ! -f deps/lib/librpc.a ]]; then
    build_library engine/client/externalDependencies/rpclib build-rpc
fi
if [[ ! -f deps/lib/libspdlog.a ]]; then
    fetch_source spdlog.tar.gz https://codeload.github.com/gabime/spdlog/tar.gz/refs/tags/v1.12.0 4dccf2d10f410c1e2feaff89966bfc49a1abb29ef6f08246335b110e001e09a9
    tar xzf spdlog.tar.gz
    build_library spdlog-1.12.0 build-log -DSPDLOG_BUILD_EXAMPLE=OFF
fi
if [[ ! -x deps/libexec/argos3 ]]; then
    fetch_source argos.tar.gz https://codeload.github.com/ilpincy/argos3/tar.gz/refs/tags/3.0.0-beta59 99007ef5eb10bbe4b8f88dcf0600c62c4cc0a5844e85ec0a3c3499b4637ee8b5
    tar xzf argos.tar.gz
    build_library argos3-3.0.0-beta59/src build-argos -DARGOS_FORCE_NO_QTOPENGL=ON -DARGOS_DOCUMENTATION=OFF -DARGOS_INSTALL_LDSOCONF=OFF
fi

# libc++ compatibility and include paths for the non-system dependency prefix.
for component in server planner/RHCR; do
    cmake -S "engine/$component" -B "engine/$component/build" -DBoost_NO_BOOST_CMAKE=ON \
        -DBOOST_ROOT="$runtime/boost_1_84_0" -DCMAKE_PREFIX_PATH="$prefix" \
        -DCMAKE_CXX_FLAGS="-I\"$prefix/include\" -I\"$runtime/boost_1_84_0\" -D_LIBCPP_ENABLE_CXX17_REMOVED_UNARY_BINARY_FUNCTION -D_LIBCPP_ENABLE_CXX17_REMOVED_RANDOM_SHUFFLE -Wno-deprecated-declarations -include cstdint -include numeric -include set" \
        -DCMAKE_EXE_LINKER_FLAGS="-L\"$prefix/lib\"" -DCMAKE_BUILD_TYPE=Release
    cmake --build "engine/$component/build" --parallel 4
done
# The controller, headless loop and visualizer do not use Qt widgets.
cd engine
loop=client/loop_functions/trajectory_loop_functions
viz=plugins/visualizers/external_visualizer
mkdir -p client/build/controllers/footbot_diffusion client/build/loop_functions/trajectory_loop_functions "$viz/build"
sed -i '' '/qt-opengl\/qtopengl_render.h/d' "$loop/trajectory_loop_functions.h"
sed -i '' 's|<fmt/core.h>|<spdlog/fmt/bundled/format.h>|' "$viz/ExternalVisualizer.cpp"
compile_plugin() {
    clang++ -std=c++20 -O2 -dynamiclib -DSPDLOG_COMPILED_LIB -D_LIBCPP_ENABLE_CXX17_REMOVED_UNARY_BINARY_FUNCTION \
        -Iclient -I"$prefix/include" -I"$runtime/boost_1_84_0" -L"$prefix/lib" -L"$prefix/lib/argos3" \
        "$@" -lrpc -lspdlog -largos3core_simulator -largos3plugin_simulator_entities \
        -largos3plugin_simulator_footbot -largos3plugin_simulator_genericrobot
}
controller="$PWD/client/build/controllers/footbot_diffusion/libfootbot_diffusion.dylib"
compile_plugin client/controllers/footbot_diffusion/footbot_diffusion.cpp client/utils/common.cpp -o "$controller"
compile_plugin "$loop/trajectory_loop_functions.cpp" "$controller" -o client/build/loop_functions/trajectory_loop_functions/libtrajectory_loop_functions.dylib
compile_plugin "$viz/ExternalVisualizer.cpp" -o "$viz/build/libexternal_visualizer.dylib"
echo 'Native LSMART build complete.'
