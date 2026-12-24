#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "s0_fuzz.h"

typedef void (*Target)(const uint8_t *, size_t);
#define T(name) {#name, s0_fuzz_##name}
static const struct { const char *name; Target run; } targets[] = {
#include "targets.h"
};
static Target run;

int LLVMFuzzerInitialize(int *argc, char ***argv) {
    (void)argc; (void)argv;
    const char *want = getenv("S0_FUZZ");
    for (size_t i = 0; i < sizeof targets / sizeof *targets; i++)
        if (want && !strcmp(want, targets[i].name)) run = targets[i].run;
    if (!run) { fprintf(stderr, "S0_FUZZ must name a target\n"); exit(2); }
    return 0;
}

int LLVMFuzzerTestOneInput(const uint8_t *d, size_t n) {
    run(d, n);
    if (blood_last_trap_code()) { fprintf(stderr, "trap: %s\n", blood_last_trap_msg()); __builtin_trap(); }
    return 0;
}
