# clock_check.py - how fast can THIS ThumbyColor really run?
#
# The game sets 300 MHz (engine.freq in MainGame.py), twice the RP2350's
# rated 150 MHz. Whether a unit takes that depends on its processor and
# its flash chip. This test finds out without the game: at rising clock
# speeds it reads files from flash and fills memory, and compares the
# checksums with those taken at 150 MHz.
#
# RUN (device in the launcher, USB connected):
#     mpremote run tool/clock_check.py
# Takes about a minute. Nothing is written to the device, and the clock
# is back at 150 MHz at the end.
#
# READ THE RESULT
#   "ok" up to 300        the clock is not the problem
#   errors at a speed     flash or memory is wrong at that speed
#   blue screen / hang    the last line printed names the speed

import gc
import os
import sys
import time

import engine_main          # sets the engine up (screen, fault handler)
import engine
import machine

FOLDERS = ('/Games/WingCommander/assets', '/system/assets', '/system')
SPEEDS = (200, 225, 250, 266, 276, 300)     # MHz
SECONDS = 8                                 # per speed
MAX_BYTES = 160 * 1024      # per pass; far more than the 16 KB flash cache

try:
    from binascii import crc32
except ImportError:
    def crc32(data, value=0):
        for b in data:
            value = (value * 31 + b) & 0x3FFFFFFF
        return value

# memory + arithmetic load, as machine code like the game's pixel loops
SRC = '''
@micropython.viper
def mix(buf, n: int, seed: int) -> int:
    p = ptr32(buf)
    x = seed
    i = 0
    while i < n:
        x = (x ^ (x << 13)) & 0x3FFFFFFF
        x = x ^ (x >> 17)
        x = (x ^ (x << 5)) & 0x3FFFFFFF
        p[i] = x
        i += 1
    s = 0
    i = 0
    while i < n:
        s = ((s ^ p[i]) + i) & 0x3FFFFFFF
        i += 1
    return s
'''


def say(*args):
    print(*args)
    time.sleep_ms(60)       # let USB send the line before a crash


def pick_files():
    for folder in FOLDERS:
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        files = []
        total = 0
        for n in names:
            path = folder + '/' + n
            st = os.stat(path)
            if st[0] & 0x4000 or st[6] < 512:       # folder, or tiny
                continue
            files.append(path)
            total += st[6]
            if total >= MAX_BYTES:
                break
        if files:
            return folder, files, total
    return None, [], 0


def checksum(path, buf, view):
    value = 0
    with open(path, 'rb') as f:
        while True:
            n = f.readinto(buf)
            if not n:
                return value
            value = crc32(view[0:n], value)


def registers():
    """(flash clock divider, core voltage) from the chip's registers."""
    timing = machine.mem32[0x400D000C]              # QMI M0_TIMING
    vreg = machine.mem32[0x4010000C]                # POWMAN VREG
    return (timing & 0xFF) or 256, 0.55 + 0.05 * ((vreg >> 4) & 0x1F)


def main():
    say('firmware', engine.firmware_date(), '|', sys.version)
    folder, files, total = pick_files()
    if not files:
        say('no files to read - copy the game to the device first')
        return
    say('reading', len(files), 'files,', total, 'bytes from', folder)

    space = {}
    try:
        exec(SRC, space)
    except Exception as e:
        say('no machine-code test:', type(e).__name__)
    mix = space.get('mix')
    gc.collect()
    buf = bytearray(4096)
    view = memoryview(buf)
    ram = bytearray(32768)

    engine.freq(150 * 1000 * 1000)
    want = [checksum(p, buf, view) for p in files]
    if [checksum(p, buf, view) for p in files] != want:
        say('two passes at 150 MHz differ: the flash itself is bad')
        return
    want_ram = mix(ram, 8192, 12345) if mix else 0
    div, volt = registers()
    say('reference at 150 MHz taken; flash divider %d, core %.2f V'
        % (div, volt))

    good = 150
    clean = True
    for mhz in SPEEDS:
        say('%d MHz ... (flash at %d MHz)' % (mhz, mhz // div))
        engine.freq(mhz * 1000 * 1000)
        bad_flash = bad_ram = passes = 0
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < SECONDS * 1000:
            for i in range(len(files)):
                try:
                    if checksum(files[i], buf, view) != want[i]:
                        bad_flash += 1
                except (OSError, ValueError):
                    bad_flash += 1
                if mix and mix(ram, 8192, 12345) != want_ram:
                    bad_ram += 1
            passes += 1
        now, volt = registers()
        engine.freq(150 * 1000 * 1000)
        if now != div:
            say('  note: the flash divider is now', now)
            div = now
        if bad_flash or bad_ram:
            say('  ERRORS: flash %d, memory %d in %d passes'
                % (bad_flash, bad_ram, passes))
            clean = False
        else:
            say('  ok, %d passes, core %.2f V' % (passes, volt))
            if clean:
                good = mhz
    say('RESULT: clean up to', good, 'MHz')


main()
