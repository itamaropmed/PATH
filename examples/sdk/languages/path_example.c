/* PATH C integration: execute the Python model with separate argv entries.
   This is a process adapter, not a native C solver API. POSIX + Windows. */
#include <stdio.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
#ifdef _WIN32
#include <process.h>
#else
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>
extern char **environ;
#endif
int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "Usage: %s PYTHON MODEL.py [model options]\n", argv[0]);
        return 64;
    }
#ifdef _WIN32
    intptr_t result = _spawnvp(_P_WAIT, argv[1], (const char * const *)(argv + 1));
    if (result == -1) { perror("Python launch"); return 70; }
    return (int)result;
#else
    pid_t pid;
    int error = posix_spawnp(&pid, argv[1], NULL, NULL, argv + 1, environ);
    if (error) { fprintf(stderr, "Python launch: %s\n", strerror(error)); return 70; }
    int status;
    while (waitpid(pid, &status, 0) == -1) {
        if (errno != EINTR) { perror("waitpid"); return 70; }
    }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
#endif
}
