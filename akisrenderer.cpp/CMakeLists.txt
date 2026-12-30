# AKIŞ çekirdeği — CC0 1.0
cmake_minimum_required(VERSION 3.16)
project(akis CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
add_compile_options(-Wall -Wextra -Wno-unused-parameter -O2)

set(AKIS_SRC src/compress.cpp src/store.cpp src/math.cpp src/image.cpp src/exr.cpp src/jpeg.cpp src/gl.cpp src/scene.cpp
             src/usda.cpp src/usdc.cpp src/usd_zip.cpp src/usd_scene.cpp src/renderer.cpp src/capi.cpp)
add_library(akis_core STATIC ${AKIS_SRC})
target_include_directories(akis_core PUBLIC include)
find_package(Threads REQUIRED)
target_link_libraries(akis_core PUBLIC ${CMAKE_DL_LIBS} Threads::Threads)

# Blender köprüsü ve diğer diller için paylaşımlı kitaplık (C API)
add_library(akis SHARED ${AKIS_SRC})
target_include_directories(akis PUBLIC include)
target_link_libraries(akis PRIVATE ${CMAKE_DL_LIBS} Threads::Threads)
target_link_options(akis PRIVATE -static-libstdc++ -static-libgcc)

add_executable(akis-render cli/main.cpp)
target_link_libraries(akis-render PRIVATE akis_core)
target_link_options(akis-render PRIVATE -static-libstdc++ -static-libgcc)

add_executable(test_image tests/test_image.cpp)
target_link_libraries(test_image PRIVATE akis_core)

add_executable(test_akz tests/test_akz.cpp src/compress.cpp)
target_include_directories(test_akz PRIVATE include)
