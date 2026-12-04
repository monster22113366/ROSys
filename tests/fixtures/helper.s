.syntax unified
.thumb
.section .text.helper_from_archive,"ax",%progbits
.p2align 4
.global helper
.type helper,%function
.thumb_func
helper: bx lr
.size helper, .-helper
