// ARM EABI. No CRT or libc. Only the kernel boundary and stack setup.
.syntax unified
.arm
.section .text._start,"ax"
.global _start
_start:
    bl ENTRY
    mov r7, #1
    svc #0
    udf #0

.macro call name, nr
    .section .text.\name,"ax"
    .global \name
\name:
    push {r4, r7}
    mov r7, #\nr
.endm
.macro done
    svc #0
    pop {r4, r7}
    bx lr
.endm
call sys_pid, 20
    done
call sys_write, 4
    done
call sys_fork, 2
    done
call sys_access, 33
    done
call sys_mkdir, 39
    done
call sys_mount, 21
    mov r4, #0
    done
call sys_wait, 114
    mov r2, #0
    mov r3, #0
    done
call sys_exec, 11
    mov r2, #0
    push {r0, r2}
    mov r1, sp
    svc #0
    add sp, #8
    pop {r4, r7}
    bx lr
// Only the device entry receives this fixed argument vector and environment.
call sys_check, 11
    mov r3, #0
    push {r0, r1, r3, r4}
    mov r1, sp
    ldr r2, =env
    svc #0
    add sp, #16
    pop {r4, r7}
    bx lr
    .ltorg
    .section .rodata.check,"a"
    .align 2
env:
    .word library, xdg, wayland, 0
library: .asciz "LD_LIBRARY_PATH=."
xdg: .asciz "XDG_RUNTIME_DIR=/run/wayland"
wayland: .asciz "WAYLAND_DISPLAY=wayland-0"

call sys_poweroff, 88
    ldr r0, =0xfee1dead
    ldr r1, =0x28121969
    ldr r2, =0x4321fedc
    mov r3, #0
    done

// Keep Blood's bounds and overflow checks as hard failures in the probe.
.section .text.trap,"ax"
.global __blood_trap_bounds_check_id
.global __blood_trap_integer_overflow_id
__blood_trap_bounds_check_id:
__blood_trap_integer_overflow_id:
    udf #0
