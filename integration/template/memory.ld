ENTRY(Reset_Handler)
MEMORY {
  FLASH (rx) : ORIGIN = 0x08000000, LENGTH = 1024K
  DTCMRAM (xrw) : ORIGIN = 0x20000000, LENGTH = 128K
  RAM_D1 (xrw) : ORIGIN = 0x24000000, LENGTH = 320K
  RAM_D2 (xrw) : ORIGIN = 0x30000000, LENGTH = 16K
  RAM_D3 (xrw) : ORIGIN = 0x38000000, LENGTH = 16K
  ITCMRAM (xrw) : ORIGIN = 0x00000000, LENGTH = 64K
}
SECTIONS {
  .text : { *(.text*) *(.rodata*) } > FLASH
  .data : { *(.data*) } > DTCMRAM AT> FLASH
  .bss (NOLOAD) : { *(.bss*) *(COMMON) } > DTCMRAM
  .workspace (NOLOAD) : { *(.workspace) } > RAM_D1
  .dma (NOLOAD) : { *(.dma) } > RAM_D2
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) }
}
