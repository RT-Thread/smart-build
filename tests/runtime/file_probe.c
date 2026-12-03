/* Minimal file(1) probe used only by the QEMU TUI test image. */

#define _POSIX_C_SOURCE 200809L

#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static const char *type_for(const char *path)
{
    unsigned char buffer[512];
    int descriptor;
    int count;
    int index;
    int binary = 0;

    descriptor = open(path, O_RDONLY);
    if (descriptor < 0)
        return "cannot open";

    count = (int) read(descriptor, buffer, sizeof(buffer));
    close(descriptor);
    if (count < 0)
        return "cannot read";
    if (count >= 4 && buffer[0] == 0x7f && buffer[1] == 'E' &&
        buffer[2] == 'L' && buffer[3] == 'F')
        return "ELF executable";

    for (index = 0; index < count; index++)
    {
        if (buffer[index] == 0 || (buffer[index] < 0x09 && buffer[index] != '\n'))
        {
            binary = 1;
            break;
        }
    }
    return binary ? "data" : "ASCII text";
}

int main(int argc, char **argv)
{
    const char *path;
    FILE *stream;
    char line[256];

    if (argc < 2)
        return 1;
    if (strcmp(argv[1], "--popen") == 0)
    {
        stream = popen("/usr/bin/file -z -b -S -L /tmp/sbuild-tui/left/alpha.txt 2>/dev/null", "r");
        if (stream == NULL)
        {
            puts("popen=NULL");
            return 0;
        }
        if (fgets(line, sizeof(line), stream) == NULL)
            puts("popen=EMPTY");
        else
            printf("popen=%s", line);
        pclose(stream);
        return 0;
    }
    path = argv[argc - 1];
    printf("%s\n", type_for(path));
    return 0;
}
