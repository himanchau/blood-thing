#ifndef DASH_KMS_H
#define DASH_KMS_H
#include <stdint.h>
#define DASH_XRGB8888 0x34325258u
void *kms_open(void *mali, int test);
void *kms_window(void);
int kms_wait(void);
int kms_present(void);
void kms_close(void);
#endif
