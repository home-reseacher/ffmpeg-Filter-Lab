/* Запускающий файл ffmpeg-filter-lab.exe: без консольного окна запускает python\pythonw.exe app\ffmpeg_filter_lab_qt.py.
   Перед запуском: папка ffmpeg\ добавляется в PATH, данные пользователя уходят в %APPDATA%\ffmpeg-filter-lab
   (если FFMPEG_LAB_HOME не задана), лишние PYTHONHOME/PYTHONPATH сбрасываются. Сборка: gcc -O2 -municode -mwindows. */
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR args, int show)
{
    (void)inst; (void)prev; (void)show;
    wchar_t *dir = calloc(32768, sizeof(wchar_t));
    wchar_t *buf = calloc(32768, sizeof(wchar_t));
    wchar_t *line = calloc(65536, sizeof(wchar_t));
    if (!dir || !buf || !line) return 1;

    GetModuleFileNameW(NULL, dir, 32767);
    wchar_t *sl = wcsrchr(dir, L'\\');
    if (sl) *sl = 0;

    DWORD n = GetEnvironmentVariableW(L"PATH", buf, 32767);
    wchar_t *np = calloc(65536, sizeof(wchar_t));
    if (!np) return 1;
    swprintf(np, 65535, L"%ls\\ffmpeg;%ls", dir, n ? buf : L"");
    SetEnvironmentVariableW(L"PATH", np);
    SetEnvironmentVariableW(L"PYTHONHOME", NULL);
    SetEnvironmentVariableW(L"PYTHONPATH", NULL);

    if (!GetEnvironmentVariableW(L"FFMPEG_LAB_HOME", buf, 32767)) {
        DWORD a = GetEnvironmentVariableW(L"APPDATA", buf, 32767);
        if (a) {
            swprintf(np, 65535, L"%ls\\ffmpeg-filter-lab", buf);
            SetEnvironmentVariableW(L"FFMPEG_LAB_HOME", np);
        }
    }

    swprintf(line, 65535, L"\"%ls\\python\\pythonw.exe\" \"%ls\\app\\ffmpeg_filter_lab_qt.py\" %ls", dir, dir, args ? args : L"");
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof si);
    si.cb = sizeof si;
    ZeroMemory(&pi, sizeof pi);
    if (!CreateProcessW(NULL, line, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        swprintf(buf, 32767, L"Не удалось запустить программу.\nПапка: %ls\nУбедитесь, что архив распакован целиком "
                             L"(нужны папки python, app и ffmpeg).", dir);
        MessageBoxW(NULL, buf, L"ffmpeg Filter Lab", MB_ICONERROR | MB_OK);
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
