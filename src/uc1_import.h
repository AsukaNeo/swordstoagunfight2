/* The Unreal Championship (2002) map import on the title card: uc1_import.c. */
#ifndef STG_UC1_IMPORT_H
#define STG_UC1_IMPORT_H

/* Before the title card: its row, if uc1_maps.exe came with this build.
 * mods is the folder the game reads mods from. */
void stg_uc1_card(const char *exe_dir, const char *game_dir, const char *mods);
/* Whether it came with this build. */
int stg_uc1_available(const char *exe_dir);
/* The Gameplay tab's row for the same: does it, and returns the status line. */
const char *stg_uc1_option(void);
/* Play was chosen: a build under way stops (it goes on another time). */
void stg_uc1_play(void);

#endif
