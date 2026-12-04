.syntax unified
.thumb
.section .text.entry_really_long_name,"ax",%progbits
.global entry
.type entry,%function
.thumb_func
entry:
 bl helper
 bx lr
.size entry, .-entry
.global entry_alias
.thumb_set entry_alias,entry
.global marker
marker:
.section .data.counter,"aw"
.global counter
.type counter,%object
counter: .word 17
.size counter, .-counter
.comm common_buffer,8,4
.section .text.not_linked,"ax"
.word 0x1234
