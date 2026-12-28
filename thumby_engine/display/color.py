# Color (RGB565) display driver for ThumbyColor and the PC emulation.
import sys
from array import array
from gc import collect , mem_free
from struct import unpack
from ..platform.constants import get_constants
from engine_draw import back_fb
from  engine import time_to_next_tick, tick, fps_limit
from utime import ticks_ms, ticks_diff, ticks_add, sleep_ms
import framebuf
from machine import Timer, Pin
from ..util.fpmath import fpmul, fpdiv
from . import color_asm as _asm     # on the PC this is pc/color_pix.py

timer = Timer()

# The device's engine sends its buffer with every tick that is due and then
# clears it to black. The PC emulation keeps the picture.
TICK_CLEARS = sys.implementation.name != 'cpython'
if TICK_CLEARS:
    from engine_draw import back_fb_data

PC = get_constants(True)  # Force ThumbyColor constants
_COPY_WORDS = PC.WIDTH * PC.HEIGHT * 2 // 4

# what the rows of color_asm.py read: 5 values and a step for each of up
# to 128 pixels
_row_par = array('i', [0] * 133)

buzzer = Pin(5, Pin.OUT)
def _rumble(duration:int):
    global timer
    buzzer.value(1)
    timer.init(mode=Timer.ONE_SHOT, period=duration, callback=_norumble)

def _norumble(thisTimer):
  buzzer.value(0)
  thisTimer.deinit()

class ColorDisplay:
    """Native resolution ThumbyColor display using internal buffer"""

    def __init__(self, font=None, fps=0):
        # Get the engine's framebuffer
        self.engine_fb = back_fb()

        # Create our own internal buffer for viper operations
        self.buffer = bytearray(PC.WIDTH * PC.HEIGHT * 2)  #2 bytes per pixel for RGB565

        # Create a framebuffer object from our buffer for blitting
        self.internal_fb = framebuf.FrameBuffer(self.buffer, PC.WIDTH, PC.HEIGHT, framebuf.RGB565)
        self._bind()

        # Reusable row scratch for _stream_sprite_to_fb (allocated on first use)
        self._row_w = 0
        self._row_buffer = None

        # The engine is game-agnostic: font and target FPS are supplied by
        # the game (e.g. display.setFont(PC.FONT_FILE, ...) / setFPS(PC.FPS)).
        self.font_bmap = None
        # DIBslamReal()'s game-wide deadline. The display outlives scene
        # modules, so all cinematics inherit the same pacing clock.
        self._frame_deadline = 0
        # whether the engine's buffer holds a picture not yet sent
        self._ready = False
        self._front = None          # see use_engine_buffer()
        self._begun = 0             # when fill() cleared for a new picture
        if font is not None:
            self.setFont(*font)
        if fps:
            fps_limit(fps)

    def use_engine_buffer(self):
        """Draw straight into the engine's buffer from now on (device only).

        It frees this display's own 32 KB and saves copying every picture.
        The engine has two buffers: a tick sends the one that was drawn
        into, swaps them and clears the new one. poll() then copies the
        picture just sent back into it, so a game still finds the screen
        as it left it. `buffer` is the engine's own object, which follows
        the swap: keep the object, never a memoryview of it."""
        if not TICK_CLEARS or self._front is not None:
            return
        from engine_draw import front_fb_data
        data = back_fb_data()
        _asm.copy32(data, self.buffer, _COPY_WORDS, 0)
        self.buffer = data
        self.internal_fb = self.engine_fb
        self._bind()
        self._front = front_fb_data()

    def fill(self, color):
        """Fill screen with color"""
        _asm.fill(self.buffer, color, _COPY_WORDS, 0)
        # a new picture begins: poll() keeps the old one on the screen
        # until update() says that this one is done
        self._begun = ticks_ms() | 1
    
    def _bind(self):
        """The framebuffer's own functions under this display's names. A
        game calls them a hundred times a picture, and a Python method in
        between costs as much as the drawing itself:
            setPixel(x, y, color)
            drawFilledRectangle(x, y, width, height, color)
            drawRectangle(x, y, width, height, color)      the outline
            drawLine(x0, y0, x1, y1, color)
            drawText(text, x, y, color)
        """
        fb = self.internal_fb
        self.setPixel = fb.pixel
        self.drawFilledRectangle = fb.fill_rect
        self.drawRectangle = fb.rect
        self.drawLine = fb.line
        self.drawText = fb.text

    @micropython.native
    def drawSprite(self, sprite):
        self._blit_rows(sprite.frame_data, sprite.x, sprite.y, sprite.width,
                        sprite.height, sprite.key)

    @micropython.native
    def drawSpriteWithScale(self, sprite):
        self._blit_scaled(sprite.frame_view, sprite.x, sprite.y,
                          sprite.scaledWidth, sprite.scaledHeight, sprite.key,
                          sprite.width, fpdiv(256<<16, sprite.scale)>>16,
                          1 if sprite.mirrorX else 0,
                          1 if sprite.mirrorY else 0)

    # These two work out in viper what is visible, and leave the pixels of
    # each row to the assembler. They must stay viper: as plain Python this
    # part takes longer than the assembler saves.

    @micropython.viper
    def _blit_rows(self, src, x:int, y:int, width:int, height:int, key:int):
        """A picture of `width` x `height` RGB565 pixels at (x, y)."""
        count = width
        first = 0
        if x < 0:
            first = 0 - x
            count += x
            x = 0
        if x + count > 128:
            count = 128 - x
        if y < 0:
            first += (0 - y) * width
            height += y
            y = 0
        if y + height > 128:
            height = 128 - y
        if count <= 0 or height <= 0:
            return
        if key < 0 or key > 65535:
            key = 65536                 # no pixel has this colour

        row = _asm.blit_rgb_row
        buf = self.buffer
        par = _row_par
        p = ptr32(par)
        p[0] = (y * 128 + x) * 2
        p[1] = first * 2
        p[2] = count
        p[3] = key
        while height > 0:
            row(buf, src, src, par)
            p[0] = p[0] + 256
            p[1] = p[1] + width * 2
            height -= 1

    @micropython.viper
    def _blit_scaled(self, src, x:int, y:int, width:int, height:int, key:int,
                     realWidth:int, scale:int, mirrorX:int, mirrorY:int):
        """A sprite of `realWidth` pixels a row, drawn `width` x `height`;
        `scale` is the step in the sprite for a pixel, times 256."""
        # the visible columns and rows
        xFirst = 0
        if x < 0:
            xFirst = 0 - x
        count = width
        if x + count > 128:
            count = 128 - x
        count -= xFirst
        yFirst = 0
        if y < 0:
            yFirst = 0 - y
        yEnd = height
        if y + yEnd > 128:
            yEnd = 128 - y
        if count <= 0 or yFirst >= yEnd:
            return

        row = _asm.scaled_row
        buf = self.buffer
        par = _row_par
        p = ptr32(par)
        p[0] = ((y + yFirst) * 128 + x + xFirst) * 2
        p[2] = count
        p[3] = key
        p[4] = 1
        if key < 0 or key > 65535:
            p[4] = 0

        # the steps from one source column to the next
        sx = xFirst
        dx = 1
        if mirrorX:
            sx = width - 1 - xFirst
            dx = -1
        first = (sx * scale) >> 8
        before = first
        i = 1
        while i < count:
            sx += dx
            now = (sx * scale) >> 8
            p[4 + i] = (now - before) * 2
            before = now
            i += 1
        p[4 + count] = 0

        while yFirst < yEnd:
            sy = yFirst
            if mirrorY:
                sy = height - 1 - yFirst
            sy = (sy * scale) >> 8
            p[1] = (sy * realWidth + first) * 2
            row(buf, src, src, par)
            p[0] = p[0] + 256
            yFirst += 1

    def _copy_to_engine(self):
        if TICK_CLEARS:
            _asm.copy32(back_fb_data(), self.buffer, _COPY_WORDS, 0)
        else:
            # the PC draws its window with this
            self.engine_fb.blit(self.internal_fb, 0, 0)

    @micropython.native  
    def draw_sprite_from_file(self, filename, x=0, y=0, key=-1):
        try:
            with open(filename, 'rb') as f:
                # Read header (4 bytes: width + height as uint16)
                header = f.read(4)
                width, height = unpack('<HH', header)
                f.read(4)  # Skip frame count and flags
                self._stream_sprite_to_fb(f, x, y, width, height, key)
                return True
        except Exception as e:
            print(f"Error drawing sprite from file {filename}: {e}")
            return False

    @micropython.native
    def _stream_sprite_to_fb(self, file_handle, x, y, width, height, key):
        if self._row_w != width:
            self._row_w = width
            self._row_buffer = bytearray(width * 2)
        row_buffer = self._row_buffer
        row = 0
        while row < height:
            file_handle.readinto(row_buffer)
            self._blit_rows(row_buffer, x, y + row, width, 1, key)
            row += 1

    def draw_open_sprite(self, file_handle, x, y, width, height, key):
        """Draw a single-frame .COL sprite from an already-open handle
        (pixel data at offset 8) via the normal key-based row stream."""
        file_handle.seek(8)
        self._stream_sprite_to_fb(file_handle, x, y, width, height, key)

    @micropython.native
    def update(self, cinematic=False):
        """Present the internal buffer to the engine framebuffer.

        Cinematic frames bypass the engine FPS limiter; their scene owns
        the deadline and calls cinematic_wait() after this one blit.
        """
        self._begun = 0
        if self._front is not None:
            # the picture is in the engine's buffer already: send it
            if not cinematic:
                while (time_to_next_tick() > 0):
                    pass
                self.poll()
            return
        if not cinematic:
            while (time_to_next_tick() > 0):
                pass
            if TICK_CLEARS and not self._ready:
                self._copy_to_engine()
            tick()
        # Blit our internal buffer to the engine's framebuffer
        self._copy_to_engine()
        self._ready = True

    def poll(self):
        """Sample the buttons with an engine tick. A tick that is due also
        sends the engine's buffer: when no new picture is waiting there,
        give it the last one again, or the screen would go black."""
        if self._front is not None:
            # just cleared for the next scene: not black in between
            # (but never more than a moment, the buttons need the tick)
            if self._begun and ticks_diff(ticks_ms(), self._begun) < 400:
                return False
            ticked = tick()
            if ticked:
                _asm.copy32(self.buffer, self._front, _COPY_WORDS, 0)
            return ticked
        if TICK_CLEARS and not self._ready and time_to_next_tick() <= 0:
            self._copy_to_engine()
        ticked = tick()
        if ticked:
            self._ready = False
        return ticked
    
    def wait_until(self, deadline):
        """Wait without presenting or sampling input."""
        while True:
            remaining = ticks_diff(deadline, ticks_ms())
            if remaining <= 0:
                break
            if remaining > 1:
                sleep_ms(remaining - 1)

    def cinematic_wait(self, deadline):
        """Wait for an absolute ticks_ms() deadline without another blit."""
        self.wait_until(deadline)
        self.poll()

    def cinematic_frame(self, deadline):
        """Present once, then wait until deadline and sample input once."""
        self.update(True)
        self.cinematic_wait(deadline)

    @micropython.native
    def cinematic_slam(self):
        """DIBslam()/DIBslamReal(): present, wait, then re-arm the clock."""
        self.update(True)
        self.wait_until(self._frame_deadline)
        now = ticks_ms()
        if self._front is not None:
            # send it now, not with the next poll()
            while (time_to_next_tick() > 0):
                pass
            self.poll()
            # One slow picture must not delay all that follow: keep the
            # clock, unless a pause lies behind.
            if 0 <= ticks_diff(now, self._frame_deadline) < 250:
                now = self._frame_deadline
        self._frame_deadline = ticks_add(now, 62)

    def blit_framebuffer(self, fb, x, y, key=-1, palette=None):
        """Public blit of an arbitrary framebuffer (used by the cutscene
        player). palette: optional 256-color RGB565 palette to map an
        8-bit indexed source through."""
        if palette is not None:
            self.internal_fb.blit(fb, x, y, key, palette)
        else:
            self.internal_fb.blit(fb, x, y, key)

    def show(self):
        """Alias for update()"""
        self.update()

    def enableGrayscale(self):
        """Compatibility method"""
        pass
    
    def setFPS(self, fps):
        """Set frame rate"""
        fps_limit(fps)
    
    def setFont(self, fontFile, width, height, space):
        """Text is rendered using the fb text() method. This is just for Thumby compatibility; the font is not used for rendering in ThumbyColor."""
        self.font_bmap = None
            
class ColorSprite:
    """Native resolution sprite for ThumbyColor with efficient scaling"""
    
    def __init__(self, width, height, bitmapData, x=0, y=0, key=-1, mirrorX=False, mirrorY=False):
        self.x = x
        self.y = y
        self.key = key
        self.mirrorX = mirrorX
        self.mirrorY = mirrorY
        
        # Scaling properties
        self.scale = 1<<16
        self.scaledWidth = width
        self.scaledHeight = height
        
        # File handle for efficient frame switching
        self.file_handle = None
        self.frame_data = None
        
        # Detect if this is a color sprite
        if isinstance(bitmapData, str) and bitmapData.endswith('.COL.bin'):
            self._load_color_sprite(bitmapData)
        elif isinstance(bitmapData, bytearray):
            self.width = width
            self.height = height
            self.pixels_per_frame = self.width * self.height
            self.bytes_per_frame = self.pixels_per_frame * 2  # 2 bytes per RGB565 pixel
            self.frame_data = memoryview(bitmapData)[0:self.bytes_per_frame]
            self.frameCount = len(bitmapData) // self.bytes_per_frame
            self.frame_view = memoryview(self.frame_data)
        else:
            print(f"Could not load color sprite; not a color file {bitmapData}")
    
    def _load_color_sprite(self, filename):
        """Load native color sprite and keep file open"""
        self.file_handle = open(filename, 'rb')
        
        # Read header
        header = self.file_handle.read(8)
        self.width, self.height, self.frameCount, flags = unpack('<HHHH', header)
        
        # Setup dimensions
        self.scaledWidth = fpmul(self.width<<16, self.scale)>>16
        self.scaledHeight = fpmul(self.height<<16, self.scale)>>16
        
        # Calculate frame properties
        self.pixels_per_frame = self.width * self.height
        self.bytes_per_frame = self.pixels_per_frame * 2  # 2 bytes per RGB565 pixel
        self.currentFrame = 0
        
        # Pre-allocate frame buffer
        self.frame_data = bytearray(self.bytes_per_frame)
        
        # Load first frame
        self.file_handle.readinto(self.frame_data)
        
        # Create memoryview for efficient access
        self.frame_view = memoryview(self.frame_data)
    
    @micropython.native  
    def setFrame(self, frame):
        """Set animation frame efficiently using seek"""
        if frame == self.currentFrame:
            return
            
        self.currentFrame = frame % self.frameCount
        
        if self.file_handle:
            # Seek to frame position
            frame_offset = 8 + self.currentFrame * self.bytes_per_frame
            self.file_handle.seek(frame_offset)
            
            # Read frame data directly into buffer
            self.file_handle.readinto(self.frame_data)
    
    @micropython.native  
    def setScale(self, scale):
        """Set sprite scale in fixed point"""
        self.scale = scale
        self.scaledWidth = fpmul(self.width<<16, self.scale)>>16
        self.scaledHeight = fpmul(self.height<<16, self.scale)>>16
    
    def __del__(self):
        """Clean up file handle when sprite is destroyed"""
        if self.file_handle:
            self.file_handle.close()
    
    def setLifes(self, lifes):
        """Store life count for HUD display"""
        self.lifes = lifes
    
    def getLifes(self):
        """Get life count"""
        return getattr(self, 'lifes', 0)

# Set global Sprite class
Sprite = ColorSprite

def create_sprite(width, height, bitmap_data, x=0, y=0, key=-1, mirrorX=False, mirrorY=False, cWidth=0, cHeight=0):
    """ThumbyColor version that prioritizes color sprites with memory management.

    `bitmap_data` is either the path of a .COL.bin file, or a (BIT, SHD)
    tuple of the 1-bit source sprite. In the tuple case the matching color
    sprite is derived: <prefix>_<cWidth>_<cHeight>.COL.bin, looked up in the
    same directory as the 1-bit sources. This lets a game call
    create_sprite() identically on both platforms.
    """
    # Force GC before creating new sprites
    collect()
    color_file = ""
    if isinstance(bitmap_data, tuple) and isinstance(bitmap_data[0], str):
        base_file = bitmap_data[0]
        # Calculate output dimensions
        output_width = width if cWidth == 0 else cWidth
        output_height = height if cHeight == 0 else cHeight
        # Sprite names are '<prefix>_<w>_<h>.<ext>'; derive from the
        # basename so underscores in parent directories can't break
        # the lookup.
        name = base_file.rsplit('/', 1)[-1]
        prefix = name.split("_")[0]
        directory = base_file[:len(base_file) - len(name)]
        color_file = directory + prefix + f'_{output_width}_{output_height}.COL.bin'
    elif isinstance(bitmap_data, str):
        # Try color version first
        color_file = bitmap_data
    else:
        # Fall back to standard sprite
        return Sprite(width, height, bitmap_data, x, y, key, mirrorX, mirrorY)
        
    print(f"Loading sprite: {color_file}")
    sprite = Sprite(0, 0, color_file, x, y, key, mirrorX, mirrorY)
    print(f"Free memory after loading Sprite: {mem_free()}")
    return sprite