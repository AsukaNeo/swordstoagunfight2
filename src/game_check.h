/*
 * The game check: the program runs only on the player's own copy of the
 * supported game release (USA/Europe, version 1).
 * The recompiled code is tied to that exact program, and the download holds
 * no game files, so a release build checks default.xbe before it starts.
 */
#ifndef STG_GAME_CHECK_H
#define STG_GAME_CHECK_H

#include <stddef.h>

/* The project's name: windows, messages, the saves folder. The ini and the
 * window title come from RECOMP_APP_NAME in CMakeLists.txt. */
#define STG_APP "Swords to a Gunfight 2"

/* SHA-1 of the supported default.xbe. build.bat checks the same value. */
#define STG_XBE_SHA1 "1f6e3417b6a912b5d3503593fd54d9b7a92c4bd0"

/* 1 if `xbe` (the whole default.xbe, `size` bytes) is the supported release.
 * `found` receives its SHA-1 as 40 lower-case hex digits (empty if it could
 * not be computed); it must hold 41 characters. */
int stg_game_check(const void *xbe, size_t size, char found[41]);

#endif /* STG_GAME_CHECK_H */
