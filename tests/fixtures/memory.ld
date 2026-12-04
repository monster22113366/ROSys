ENTRY(entry)
MEMORY {
 FLASH (rx) : ORIGIN = 0x08000000, LENGTH = 16K
 RAM (rw) : ORIGIN = 0x20000000, LENGTH = 4K
}
SECTIONS {
 .fixture_output_with_long_name : { *(.text*) KEEP(*(.rodata*)) } >FLASH
 .data : { KEEP(*(.data*)) } >RAM AT>FLASH
 .bss (NOLOAD) : { KEEP(*(COMMON)) } >RAM
 ._user_heap_stack (NOLOAD) : { . += 32; } >RAM
 fixture_alias = ADDR(.data);
 fixture_abs = 0x1234;
}
