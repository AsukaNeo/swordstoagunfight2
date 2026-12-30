cmake_minimum_required(VERSION 3.20)

# Swords to a Gunfight 2: an original Xbox game,
# statically recompiled with xboxrecomp. The toolkit sits next to this folder
# (../xboxrecomp), and the game's code is lifted into src/recomp/gen/ by
# lift.sh from your own copy. That folder is never committed.

project(swordstoagunfight2 C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
add_compile_definitions(WIN32_LEAN_AND_MEAN NOMINMAX)

set(XBOXRECOMP_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../xboxrecomp" CACHE PATH
    "Path to the xboxrecomp toolkit (v0.16.0 with Aggro Royale's patch applied)")
add_subdirectory(${XBOXRECOMP_DIR} ${CMAKE_BINARY_DIR}/xboxrecomp)

# CONFIGURE_DEPENDS so a re-lift that adds or removes a file is picked up
# without re-running cmake by hand.
# STG_GEN_DIR: the generated C to build (src/recomp/gen; a copy run through
# xboxrecomp/tools/recomp/reg_locals.py, say, to compare).
set(STG_GEN_DIR "src/recomp/gen" CACHE STRING "Directory of the lifted C")
file(GLOB RECOMP_GEN_SOURCES CONFIGURE_DEPENDS "${STG_GEN_DIR}/*.c")

add_executable(${PROJECT_NAME} WIN32
    src/main.c
    src/recomp_manual.c          # hand-written replacements for game functions
    src/game_check.c             # is this the supported default.xbe?
    src/game_import.c            # first-run setup from a disc image or folder
    src/xiso.c                   # Xbox disc image reader
    src/uc1_import.c             # Unreal Championship's maps, from the title card
    src/dsound_guard.c           # DirectSound voice service, its list walk checked
    src/prof_sampler.c           # sampling profiler, off unless RECOMP_PROF=1
    src/script_log.c             # STG_SCRIPT_LOG: UnrealScript calls by name
    ${RECOMP_GEN_SOURCES}
)
target_include_directories(${PROJECT_NAME} PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/src
    ${CMAKE_CURRENT_SOURCE_DIR}/src/recomp
    ${XBOXRECOMP_DIR}/include
    ${XBOXRECOMP_DIR}/src/video  # game_options.h: the Gameplay tab
    # recomp_types.h, which the lifted code includes: a fresh lift
    # writes none, so a build from build.bat takes the toolkit's.
    ${XBOXRECOMP_DIR}/templates/runtime
)
target_link_libraries(${PROJECT_NAME} PRIVATE
    xboxrecomp
    d3d11 dxgi dxguid xinput winmm
    bcrypt                       # SHA-1 for the game check
    dbghelp                      # crash reports name the guest function that faulted
)
if(MSVC)
    # The generated files are huge: /bigobj for their section count.
    target_compile_options(${PROJECT_NAME} PRIVATE /bigobj /MP8)
    target_link_options(${PROJECT_NAME} PRIVATE /LARGEADDRESSAWARE /MAP)
endif()

# Window title prefix and settings file name (swordstoagunfight2.ini).
target_compile_definitions(xbox_video PRIVATE RECOMP_APP_NAME="SwordsToAGunfight2")

option(STG_RELEASE "Build for a downloadable release" OFF)
if(STG_RELEASE)
    target_compile_definitions(${PROJECT_NAME} PRIVATE STG_RELEASE=1)
else()
    file(TO_NATIVE_PATH "${XBOXRECOMP_DIR}/game_files" STG_FALLBACK_GAME_DIR_NATIVE)
    string(REPLACE "\\" "\\\\" STG_FALLBACK_GAME_DIR_C "${STG_FALLBACK_GAME_DIR_NATIVE}")
    target_compile_definitions(${PROJECT_NAME} PRIVATE
        STG_FALLBACK_GAME_DIR="${STG_FALLBACK_GAME_DIR_C}")
endif()

set(STG_VERSION "dev" CACHE STRING "Version shown on the launcher")
target_compile_definitions(${PROJECT_NAME} PRIVATE STG_VERSION="${STG_VERSION}")

# The exe's icon, the settings sidebar's logo, the title screen's wordmark and
# the menu theme, from assets/ (src/stg.rc.in). Absolute paths, so rc.exe
# finds them from any folder. The version in the four numbers a VERSIONINFO
# takes: "dev" is 0,0,0,0.
set(STG_ICON "${CMAKE_CURRENT_SOURCE_DIR}/assets/stg.ico")
set(STG_LOGO "${CMAKE_CURRENT_SOURCE_DIR}/assets/stg-logo-byline.png")
set(STG_TITLE "${CMAKE_CURRENT_SOURCE_DIR}/assets/stg-logo.png")
set(STG_TITLE_MARK "${CMAKE_CURRENT_SOURCE_DIR}/assets/asukaneo-mark.png")
set(STG_THEME "${CMAKE_CURRENT_SOURCE_DIR}/assets/stg-theme.txt")
set(STG_VERSION_RC "0,0,0,0")
if(STG_VERSION MATCHES "([0-9]+)\\.([0-9]+)\\.([0-9]+)")
    set(STG_VERSION_RC "${CMAKE_MATCH_1},${CMAKE_MATCH_2},${CMAKE_MATCH_3},0")
endif()
configure_file(src/stg.rc.in ${CMAKE_CURRENT_BINARY_DIR}/stg.rc @ONLY)
target_sources(${PROJECT_NAME} PRIVATE ${CMAKE_CURRENT_BINARY_DIR}/stg.rc)

# uc1_maps.exe: the Unreal Championship map import for players, run by the
# Python that tools/make_uc1tool.py puts beside it.
configure_file(src/setup/uc1maps.rc.in ${CMAKE_CURRENT_BINARY_DIR}/uc1maps.rc @ONLY)
add_executable(uc1_maps src/setup/uc1maps.c ${CMAKE_CURRENT_BINARY_DIR}/uc1maps.rc)
set_target_properties(uc1_maps PROPERTIES MSVC_RUNTIME_LIBRARY "MultiThreaded")
