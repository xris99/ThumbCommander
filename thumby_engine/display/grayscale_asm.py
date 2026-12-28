# grayscale_asm.py - the pixel loops of grayscale.py in assembler. Only for
# the Thumby (RP2040, ARMv6-M); the PC has its own driver.
#
# All functions take four arguments. A buffer arrives as its address, and
# r4 to r7 are saved by the compiler. The screen buffer holds two planes of
# 360 bytes, a byte is eight pixels one below the other. Nothing is checked
# here: what is outside the screen or the sprite, the caller leaves out.
# tool/engine_asm_check.py runs these functions on the PC.

# fill(buffer, colour, words of one plane, bytes from plane to plane)
@micropython.asm_thumb
def fill(r0, r1, r2, r3):
    mov(r4, r1)
    lsl(r1, r1, 31)
    asr(r1, r1, 31)
    lsl(r4, r4, 30)
    asr(r4, r4, 31)
    add(r3, r0, r3)
    label(LOOP)
    str(r1, [r0, 0])
    str(r4, [r3, 0])
    add(r0, 4)
    add(r3, 4)
    sub(r2, 1)
    bne(LOOP)


# blit_row(buffer, plane 1 of the sprite, plane 2, par): one row of pixels.
# par, 32 bits each:
#   0 first byte in the buffer      1 first byte in the sprite
#   2 pixels                        3 bit in the buffer's bytes
#   4 the other bits (255 - bit)    5 bit in the sprite's bytes
#   6 colour that is left out, 4 = none
#   7 flags: 1 there is a plane 2, 2 write the second plane of the buffer
#   8 where in par the steps begin, in bytes; ends behind the last one
#   9 bytes from plane to plane
#   10... step in the sprite after each pixel
@micropython.asm_thumb
def blit_row(r0, r1, r2, r3):
    ldr(r4, [r3, 0])
    add(r0, r0, r4)
    ldr(r4, [r3, 4])
    add(r1, r1, r4)
    add(r2, r2, r4)
    ldr(r4, [r3, 8])
    label(PIXEL)
    ldrb(r5, [r1, 0])
    ldr(r6, [r3, 20])
    and_(r5, r6)
    cmp(r5, 0)
    beq(NO_SRC1)
    mov(r5, 1)
    b(HAVE_SRC1)
    label(NO_SRC1)
    mov(r5, 0)
    label(HAVE_SRC1)
    ldr(r6, [r3, 28])
    lsl(r6, r6, 31)
    bpl(NO_SRC2)
    ldrb(r6, [r2, 0])
    ldr(r7, [r3, 20])
    and_(r6, r7)
    cmp(r6, 0)
    beq(NO_SRC2)
    add(r5, r5, 2)
    label(NO_SRC2)
    ldr(r6, [r3, 24])
    cmp(r6, r5)
    beq(SKIP)
    lsl(r6, r5, 31)
    bpl(NO_DST1)
    ldrb(r6, [r0, 0])
    ldr(r7, [r3, 12])
    orr(r6, r7)
    strb(r6, [r0, 0])
    b(DST1_DONE)
    label(NO_DST1)
    ldrb(r6, [r0, 0])
    ldr(r7, [r3, 16])
    and_(r6, r7)
    strb(r6, [r0, 0])
    label(DST1_DONE)
    ldr(r6, [r3, 28])
    lsl(r6, r6, 30)
    bpl(SKIP)
    lsl(r6, r5, 30)
    bpl(SHD_CLEAR)
    ldr(r6, [r3, 36])
    add(r6, r0, r6)
    ldrb(r7, [r6, 0])
    ldr(r5, [r3, 12])
    orr(r7, r5)
    strb(r7, [r6, 0])
    b(SKIP)
    label(SHD_CLEAR)
    ldr(r6, [r3, 36])
    add(r6, r0, r6)
    ldrb(r7, [r6, 0])
    ldr(r5, [r3, 16])
    and_(r7, r5)
    strb(r7, [r6, 0])
    label(SKIP)
    add(r0, 1)
    ldr(r5, [r3, 32])
    add(r5, r3, r5)
    ldr(r5, [r5, 0])
    add(r1, r1, r5)
    add(r2, r2, r5)
    ldr(r5, [r3, 32])
    add(r5, 4)
    str(r5, [r3, 32])
    sub(r4, 1)
    bne(PIXEL)
