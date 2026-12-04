.syntax unified
.thumb
.section .rodata.evil,"a"
.global "evil</script><img src=x onerror=alert(1)>&amp;"
.type "evil</script><img src=x onerror=alert(1)>&amp;",%object
"evil</script><img src=x onerror=alert(1)>&amp;": .word 1
.size "evil</script><img src=x onerror=alert(1)>&amp;", 4
