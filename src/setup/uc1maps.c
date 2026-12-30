/*
 * uc1_maps.exe: starts the map import (tools/uc1import/uc1setup.py) with the
 * Python that ships in the uc1tool folder beside it, so a player needs none.
 *
 * uc1tool\python310._pth names the only places that Python looks in; nothing
 * of a Python installed on the PC is read or changed.
 */
#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <stdlib.h>

#pragma comment(lib, "shell32.lib")

typedef int(__cdecl *PyMain)(int, wchar_t **);

/* Double-clicked, the window would close before the last line was read. */
static int leave(int code)
{
    DWORD ids[2], mode;
    if (GetConsoleMode(GetStdHandle(STD_INPUT_HANDLE), &mode) && GetConsoleProcessList(ids, 2) == 1) {
        printf("\nPress Enter to close.\n");
        fflush(stdout);
        getchar();
    }
    return code;
}

int main(void)
{
    static wchar_t dir[32768], dll[32768], script[32768];
    wchar_t *slash, **in, **out;
    HMODULE py;
    PyMain run;
    int n = 0, i, code;

    GetModuleFileNameW(NULL, dir, 32000);
    if ((slash = wcsrchr(dir, L'\\')) != NULL)
        *slash = 0;
    swprintf(dll, 32768, L"%s\\uc1tool\\python310.dll", dir);
    swprintf(script, 32768, L"%s\\uc1tool\\uc1import\\uc1setup.py", dir);
    /* (a whole path and this flag: its own DLLs come from its own folder) */
    py = LoadLibraryExW(dll, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    run = py ? (PyMain)(void *)GetProcAddress(py, "Py_Main") : NULL;
    if (!run) {
        printf("The uc1tool folder beside this program is missing or incomplete.\n"
               "Unzip the whole download again.\n");
        return leave(1);
    }
    in = CommandLineToArgvW(GetCommandLineW(), &n);
    if (!in || !(out = calloc((size_t)n + 6, sizeof *out)))
        return leave(1);
    out[0] = in[0];
    out[1] = L"-B";
    out[2] = L"-X";
    out[3] = L"utf8";                   /* (what the game reads from it is UTF-8) */
    out[4] = script;
    for (i = 1; i < n; i++)
        out[i + 4] = in[i];
    SetConsoleTitleW(L"Unreal Championship maps");
    code = run(n + 4, out);
    return leave(code);
}
