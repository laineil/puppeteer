/* Starts the Python inside Puppeteer.app in this very process, so that macOS sees one program called
   Puppeteer: that is the name in the Dock and in System Settings, Privacy & Security. */
#include <dlfcn.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <mach-o/dyld.h>

static void up(char *path) {
    char *cut = strrchr(path, '/');
    if (cut) *cut = 0;
}

int main(int argc, char **argv) {
    char raw[PATH_MAX], exe[PATH_MAX], base[PATH_MAX], text[3 * PATH_MAX];
    uint32_t size = sizeof raw;
    if (_NSGetExecutablePath(raw, &size) || !realpath(raw, exe)) return 70;
    strcpy(base, exe);
    up(base); up(base);                                 /* Puppeteer.app/Contents */

    snprintf(text, sizeof text, "%s/Resources/python", base);
    setenv("PYTHONHOME", text, 1);
    snprintf(text, sizeof text, "%s/Resources/app:%s/Resources/packages", base, base);
    setenv("PYTHONPATH", text, 1);
    setenv("PYTHONNOUSERSITE", "1", 1);
    setenv("PYTHONDONTWRITEBYTECODE", "1", 1);          /* writing inside the app would break its signature */
    setenv("PYTHONUTF8", "1", 1);
    snprintf(text, sizeof text, "%s/Resources/python/lib/libpython" PYTHON ".dylib", base);
    up(base);
    setenv("PUPPETEER_APP", base, 1);
    chdir("/");

    const char *home = getenv("HOME");
    if (home && !isatty(2)) {                           /* opened from Finder: keep early errors in the log file */
        char log[PATH_MAX];
        snprintf(log, sizeof log, "%s/Library/Logs/Puppeteer.log", home);
        freopen(log, "a", stdout);
        freopen(log, "a", stderr);
    }

    void *lib = dlopen(text, RTLD_NOW | RTLD_GLOBAL);
    int (*run)(int, char **) = lib ? (int (*)(int, char **))dlsym(lib, "Py_BytesMain") : NULL;
    if (!run) {
        const char *why = dlerror();
        fprintf(stderr, "Puppeteer could not start: %s\n", why ? why : "unknown reason");
        execl("/usr/bin/osascript", "osascript", "-e", "on run a", "-e", "display alert \"Puppeteer could not start\" message (item 1 of a)",
              "-e", "end run", why ? why : "unknown reason", (char *)NULL);
        return 71;
    }
    char **args = calloc(argc + 3, sizeof *args);
    int n = 0;
    args[n++] = exe;
    args[n++] = "-m";
    args[n++] = "puppeteer";
    for (int i = 1; i < argc; i++)
        if (strncmp(argv[i], "-psn_", 5)) args[n++] = argv[i];
    return run(n, args);
}
