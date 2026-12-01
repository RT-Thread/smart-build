/* Test-only POSIX control/observation channel; UI actions use the UART. */
#define _GNU_SOURCE
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <netinet/in.h>
#include <termios.h>
#include <signal.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>

#define COMMAND_MAX 8192
#define OUTPUT_MAX (4 * 1024 * 1024)
#define IO_CHUNK (64 * 1024)

static int write_all(int fd, const void *data, size_t length)
{
    const char *p;
    ssize_t done;
    p = data;
    while (length > 0)
    {
        done = write(fd, p, length);
        if (done <= 0) return -1;
        p += done;
        length -= done;
    }
    return 0;
}

static int serve(int port)
{
    int server, client, pipes[2], status, one;
    struct sockaddr_in address;
    char command[COMMAND_MAX], header[80];
    unsigned char *output;
    size_t used, length;
    ssize_t amount;
    pid_t child;

    output = malloc(OUTPUT_MAX);
    if (!output) return 1;
    server = socket(AF_INET, SOCK_STREAM, 0);
    if (server < 0) return 2;
    one = 1;
    setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    memset(&address, 0, sizeof(address));
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_ANY);
    address.sin_port = htons(port);
    if (bind(server, (struct sockaddr *)&address, sizeof(address)) < 0 || listen(server, 2) < 0)
        return 3;
    signal(SIGPIPE, SIG_IGN);
    for (;;)
    {
        client = accept(server, NULL, NULL);
        if (client < 0) continue;
        length = 0;
        while (length < sizeof(command) - 1)
        {
            amount = read(client, command + length, 1);
            if (amount <= 0 || command[length] == '\n') break;
            length++;
        }
        command[length] = '\0';
        if (length == sizeof(command) - 1 || pipe(pipes) < 0)
        {
            close(client);
            continue;
        }
        child = fork();
        if (child == 0)
        {
            close(server);
            close(client);
            close(pipes[0]);
            dup2(pipes[1], STDOUT_FILENO);
            dup2(pipes[1], STDERR_FILENO);
            close(pipes[1]);
            execl("/bin/sh", "sh", "-c", command, (char *)NULL);
            _exit(127);
        }
        close(pipes[1]);
        used = 0;
        if (child < 0)
        {
            status = 125 << 8;
        }
        else
        {
            /* Read in bounded chunks: a single multi-megabyte read forces the
             * kernel to allocate a bounce buffer of the same size. */
            while (used < OUTPUT_MAX)
            {
                size_t want = OUTPUT_MAX - used;
                if (want > IO_CHUNK) want = IO_CHUNK;
                amount = read(pipes[0], output + used, want);
                if (amount <= 0) break;
                used += amount;
            }
            if (used == OUTPUT_MAX) kill(child, SIGKILL);
            while (waitpid(child, &status, 0) < 0 && errno == EINTR) { }
        }
        close(pipes[0]);
        one = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
        if (used == OUTPUT_MAX) one = 124;
        snprintf(header, sizeof(header), "%d %lu\n", one, (unsigned long)used);
        if (write_all(client, header, strlen(header)) == 0) write_all(client, output, used);
        close(client);
    }
}

int main(int argc, char **argv)
{
    int fd, rc;
    long remaining;
    unsigned char input[256];
    ssize_t amount;
    struct winsize size;
    struct termios settings, saved;
    volatile unsigned char *fault_address;
    if (argc == 3 && strcmp(argv[1], "serve") == 0) return serve(atoi(argv[2]));
    if (argc == 2 && strcmp(argv[1], "fault") == 0)
    {
        fault_address = (volatile unsigned char *)strtoul(argv[1] + 5, NULL, 10);
        return *fault_address;
    }
    if (argc == 4 && strcmp(argv[1], "input") == 0)
    {
        remaining = strtol(argv[3], NULL, 10);
        if (remaining < 1 || remaining > 65536 || tcgetattr(STDIN_FILENO, &saved) < 0) return 2;
        fd = open(argv[2], O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (fd < 0) return 2;
        settings = saved;
        cfmakeraw(&settings);
        if (tcsetattr(STDIN_FILENO, TCSANOW, &settings) < 0) return 2;
        printf("PROBE_INPUT_READY\n");
        fflush(stdout);
        rc = 0;
        while (remaining > 0)
        {
            amount = read(STDIN_FILENO, input,
                          remaining < (long)sizeof(input) ? (size_t)remaining : sizeof(input));
            if (amount <= 0 || write_all(fd, input, (size_t)amount) < 0)
            {
                rc = 1;
                break;
            }
            remaining -= amount;
        }
        tcsetattr(STDIN_FILENO, TCSANOW, &saved);
        close(fd);
        return rc;
    }
    if (argc < 3) return 2;
    fd = open(argv[2], O_RDWR | O_NOCTTY);
    if (fd < 0) { perror("open tty"); return 1; }
    memset(&size, 0, sizeof(size));
    if (strcmp(argv[1], "size") == 0 && argc == 5)
    {
        /* A terminal controller may update a foreground application's TTY.
         * Do not stop this background observer on the job-control ioctl. */
        signal(SIGTTOU, SIG_IGN);
        size.ws_row = atoi(argv[3]);
        size.ws_col = atoi(argv[4]);
        if (ioctl(fd, TIOCSWINSZ, &size) < 0) { perror("TIOCSWINSZ"); return 1; }
    }
    rc = ioctl(fd, TIOCGWINSZ, &size);
    if (rc < 0) { perror("TIOCGWINSZ"); return 1; }
    printf("rows=%u cols=%u foreground=%ld", size.ws_row, size.ws_col, (long)tcgetpgrp(fd));
    if (tcgetattr(fd, &settings) == 0)
        printf(" iflag=%lx oflag=%lx lflag=%lx", (unsigned long)settings.c_iflag,
               (unsigned long)settings.c_oflag, (unsigned long)settings.c_lflag);
    printf("\n");
    close(fd);
    return 0;
}
