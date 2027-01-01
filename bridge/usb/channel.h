#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    void *context;
    bool (*read)(void *, void *, uint32_t);
    bool (*write)(void *, const void *, uint32_t);
    void (*cancel)(void *);
} Bulk;

typedef enum { DENY, VERIFY, ATTACH, FORCE_USB, VIEW } Operation;
Operation operation(const char *command);
bool valid_serial(const char *serial);
int tunnel(Bulk bulk, Operation mode, int input, int output);
