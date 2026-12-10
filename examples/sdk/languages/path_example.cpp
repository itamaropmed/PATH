// PATH C++ integration: one independently validated Python model, no shell.
// This is a process adapter; it does not claim a native C++ modeling API.
#include <cerrno>
#include <cstring>
#include <iostream>
#ifdef _WIN32
#include <process.h>
#else
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>
extern char **environ;
#endif
int main(int argc, char** argv) {
    if (argc < 3) {
        std::cerr << "Usage: " << argv[0] << " PYTHON MODEL.py [model options]\n";
        return 64;
    }
#ifdef _WIN32
    auto code = _spawnvp(_P_WAIT, argv[1], argv + 1);
    if (code == -1) { std::cerr << "Python launch failed\n"; return 70; }
    return static_cast<int>(code);
#else
    pid_t pid;
    int error = posix_spawnp(&pid, argv[1], nullptr, nullptr, argv + 1, environ);
    if (error) { std::cerr << std::strerror(error) << '\n'; return 70; }
    int status;
    while (waitpid(pid, &status, 0) == -1) {
        if (errno != EINTR) { std::cerr << "waitpid failed\n"; return 70; }
    }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
#endif
}
