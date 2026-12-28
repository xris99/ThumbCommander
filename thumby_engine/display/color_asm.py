# color_asm.py - the pixel loops of color.py in assembler. Only for the
# ThumbyColor; on the PC pc/color_pix.py takes this module's place.
#
# All functions take four arguments. A buffer arrives as its address, and
# r4 to r7 are saved by the compiler. A pixel is 16 bits (RGB565). Nothing
# is checked here: what is outside the screen or the sprite, the caller
# leaves out. tool/engine_asm_check.py runs these functions on the PC.

# fill(buffer, colour, words, 0)
@micropython.asm_thumb
def fill(r0, r1, r2, r3):
    lsl(r3, r1, 16)
    lsr(r3, r3, 16)
    lsl(r1, r1, 16)
    orr(r1, r3)
    label(LOOP)
    str(r1, [r0, 0])
    add(r0, 4)
    sub(r2, 1)
    bne(LOOP)


# blit_rgb_row(buffer, sprite, sprite, par): one row of pixels.
# par: 0 first byte in the buffer, 1 first byte in the sprite, 2 pixels,
#      3 colour that is left out, 65536 = none
@micropython.asm_thumb
def blit_rgb_row(r0, r1, r2, r3):
    ldr(r4, [r3, 0])
    add(r0, r0, r4)
    ldr(r4, [r3, 4])
    add(r1, r1, r4)
    ldr(r4, [r3, 8])
    ldr(r5, [r3, 12])
    label(PIXEL)
    ldrh(r6, [r1, 0])
    cmp(r5, r6)
    beq(SKIP)
    strh(r6, [r0, 0])
    label(SKIP)
    add(r0, 2)
    add(r1, 2)
    sub(r4, 1)
    bne(PIXEL)


# scaled_row(buffer, sprite, sprite, par): one row of a scaled sprite.
# par: 0 to 3 as above, 4 is 1 if there is a colour to leave out,
#      5... step in the sprite after each pixel, in bytes
@micropython.asm_thumb
def scaled_row(r0, r1, r2, r3):
    ldr(r4, [r3, 0])
    add(r0, r0, r4)
    ldr(r4, [r3, 4])
    add(r1, r1, r4)
    ldr(r4, [r3, 8])
    mov(r2, 20)
    add(r2, r3, r2)
    label(PIXEL)
    ldrh(r6, [r1, 0])
    ldr(r7, [r3, 16])
    lsl(r7, r7, 31)
    bpl(NO_KEY)
    ldr(r7, [r3, 12])
    cmp(r7, r6)
    beq(SKIP)
    label(NO_KEY)
    strh(r6, [r0, 0])
    label(SKIP)
    ldr(r5, [r2, 0])
    add(r1, r1, r5)
    add(r0, 2)
    add(r2, 4)
    sub(r4, 1)
    bne(PIXEL)


# copy32(to, from, words, 0)
@micropython.asm_thumb
def copy32(r0, r1, r2, r3):
    label(LOOP)
    ldr(r3, [r1, 0])
    str(r3, [r0, 0])
    add(r0, 4)
    add(r1, 4)
    sub(r2, 1)
    bne(LOOP)
