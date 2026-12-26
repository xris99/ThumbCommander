# sound_check.py - is it the speaker, the files or the player?
#
# Run it on the ThumbyColor, with the game already copied to it:
#
#   mpremote run tool/sound_check.py
#
# 1. a beep, straight to the speaker, without any code of the game;
# 2. the intro's music for 15 seconds, through the game's own player;
# 3. four sound effects of the flight.
# It prints what it finds. After each player a line like
#   WC audio: 15 s, late 0 ms, core 1 late 15
# "late" is time the driver on core 0 did not keep up with (0 is right),
# "core 1 late" counts samples; some twenty at the start are normal.

import gc
import os
import sys
import time

import engine_main          # sets the engine up: display, amplifier
import engine
from machine import PWM, Pin

DIR = '/Games/WingCommander'

engine.freq(250_000_000)

print('1. beep: you should hear two seconds of a clear tone')
print('   amplifier pin 20 is', Pin(20).value(), '(1 = on)')
pwm = PWM(Pin(23), freq=120000)
end = time.ticks_add(time.ticks_ms(), 2000)
due = time.ticks_us()
level = 0
while time.ticks_diff(end, time.ticks_ms()) > 0:
    level = 24000 - level
    pwm.duty_u16(level)
    due = time.ticks_add(due, 500)              # 1 kHz
    while time.ticks_diff(due, time.ticks_us()) > 0:
        pass
pwm.duty_u16(0)

os.chdir(DIR)
sys.path.insert(0, '.')
have = os.listdir()
missing = [n for n in ('wcaudio', 'wcmusic', 'wcsfx', 'wcfm', 'wcout')
           if n + '.mpy' not in have and n + '.py' not in have]
if not missing:
    import wcdata as D
    missing = [n for n in ('tim.wc', 'mus.wc', 'sfx.wc') if not D.exists(n)]
print('2. music: missing files:', missing or 'none')
if not missing:
    import wcmusic
    gc.collect()
    print('   free memory', gc.mem_free())
    player = wcmusic.MusicPlayer(start_output=False)
    player.set_volume(100)
    print('   song found:', player.play_music(19, loop=False))
    print('   output started:', player._start_output())
    gc.collect()
    print('   free memory', gc.mem_free())
    for i in range(15):
        time.sleep(1)
        print('   %2d s, position %d, error %r' % (
            i + 1, player.sequence_position(), player._output_error))
    player.close()

    print('3. effects: laser, missile, explosion, fly-by')
    import wcsfx
    player = wcsfx.EffectPlayer()
    player.set_volume(100)
    for number in (8, 1, 4, 2):
        print('   effect', number, player.play_effect(number))
        time.sleep(1.5)
    player.close()
print('done')
