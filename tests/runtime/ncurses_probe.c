/* Test-only input decoding probe; does not replace application assertions. */
#define _GNU_SOURCE
#include <ncurses/curses.h>
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    FILE *output;
    int key, row;
    if (argc != 3) return 2;
    output = fopen(argv[1], "w");
    if (!output) return 2;
    if (!initscr()) return 2;
    raw();
    noecho();
    keypad(stdscr, atoi(argv[2]) != 0);
    mvaddstr(0, 0, "CURSES_INPUT_READY");
    refresh();
    row = 1;
    while ((key = getch()) != 4)
    {
        fprintf(output, "%d:%s\n", key, keyname(key));
        fflush(output);
        mvprintw(row, 0, "%d:%s", key, keyname(key));
        row = row == LINES - 1 ? 1 : row + 1;
        refresh();
    }
    endwin();
    fclose(output);
    return 0;
}
