#!/usr/bin/env python3
"""
Deploy the ThumbCommander games (and the thumby_engine they depend on)
to a device.

The repo is split into a reusable engine (thumby_engine/) and the games
(games/). Each hardware target only needs the engine modules it actually
imports, so this tool deploys a per-platform subset - nothing the target
never imports is copied or compiled:

  thumby      : grayscale display + 1-bit cutscenes, no audio
  thumbycolor : RGB565 display + IMA-ADPCM audio + TDL8 cutscenes

Multiple games share the same engine package; each game is staged and
deployed to its own device folder:

  :/lib/thumby_engine/          (the engine as a package of .mpy files -
                                 a proper folder, never the device root)
  :/Games/ThumbCommander/
  :/Games/MarioCards/
  :/Games/MarioKarts/
      <entry>                  (entry point on the device - the only .py
                                on the device: the firmware can only
                                start .py files, so this is a small shim
                                that puts the game dir on sys.path and
                                imports MainGame; the engine resolves
                                from /lib, a firmware default path. The
                                Thumby firmware starts <GameName>.py,
                                the ThumbyColor firmware starts main.py)
      MainGame.mpy             (the real entry module)
      ...                      (every other module as its own .mpy)
      manifest.txt, icon.bmp   (game browser metadata - ThumbyColor
                                only, copied as-is like the entry)
      assets/                  (one flat directory; the per-platform
                                subset is selected by extension)

Code deployment:
  * every module is compiled to its own .mpy (mpy-cross has no --pack
    - that flag never existed in any version), and MicroPython imports
    a package folder of .mpy files just as well as a single file; on
    the device all code is bytecode, which is what saves the little
    RAM they have;
  * every module is compiled with -O3 and -s <file name>: -O3 is
    the only optimisation level that does anything (-O1 and -O2
    compile byte-identical to -O0), and what it removes is the
    per-scope bytecode that stores docstrings - measured: some 6 to
    8 percent off every module, with the qstr and object tables
    byte-identical so no name, string or constant object is ever
    dropped; the text of a docstring never enters those tables at
    any level, so this port's documentation costs the device
    nothing either way; -s makes the .mpy name its module by the
    short file name instead of embedding the full staging path as a
    qstr (that path is 110 characters in every module of a build);
  * the only exception is the entry point: the firmware can only
    start .py files, so the shim (main.py in the repo) is copied
    as-is - renamed per platform - and everything else (including
    MainGame.py) is compiled;
  * a compile failure fails the whole deploy - there is no .py
    fallback, because .py source costs too much RAM on the devices;
  * the native/viper emitter requires an explicit target architecture,
    given with the '=' syntax (-march=<arch>): armv6m for the Thumby
    (RP2040, Cortex-M0+) and armv7emsp for the ThumbyColor (RP2350,
    the arch verified on the device). A file's plain parts stay
    bytecode, its @micropython.native/@viper parts become machine
    code; the Thumb ASM engine modules require the default ARM architecture.

Transport:
  * by default everything is staged under build/<platform>/ (the
    device layout: lib/ + Games/<game>/ - inspect it, copy it by
    hand, or point mpremote at it);
  * with --remote [target] the staged files are pushed via mpremote.

The two targets need different mpy-cross builds: Thumby is compiled
with the repo-local tool/mpy-cross (the system binary does not work
for it), ThumbyColor with the system-wide mpy-cross on PATH.
--mpy-cross overrides the choice for whichever platform is built.
This tool prints the mpy-cross version used per platform.

Usage:
    python3 tool/deploy.py                        # stage+compile all platforms
    python3 tool/deploy.py --game mariocards      # the MarioCards game
    python3 tool/deploy.py --game mariokart       # the MarioKarts game
    python3 tool/deploy.py thumbycolor --game wingcommander
    python3 tool/deploy.py thumbycolor            # one platform
    python3 tool/deploy.py thumby --no-compile    # plain .py (debug only)
    python3 tool/deploy.py thumbycolor --remote 192.168.1.42
    python3 tool/deploy.py all --game mariocards --remote
"""

import argparse
import os
import shutil
import struct
import subprocess

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The two targets need different mpy-cross builds. Thumby only works
# with the repo-local build, so it is kept in the repo (tool/);
# ThumbyColor uses the system-wide mpy-cross on PATH.
LOCAL_MPY_CROSS = os.path.join(REPO_ROOT, 'tool', 'mpy-cross')
# The engine lives in a proper library folder on the device, not in the
# device root. The firmware's default sys.path includes /lib, so the
# engine resolves from there without any main.py setup.
DEVICE_ENGINE_DIR = '/lib/thumby_engine'

# The one file the firmware runs directly. It can only be a .py, so each
# game ships a small shim (main.py in the repo: game dir on sys.path +
# import MainGame); it is the single file deployed as source,
# everything else is .mpy. The name on the device is platform-specific:
# the Thumby firmware starts <GameName>.py, the ThumbyColor firmware
# starts main.py.
GAME_ENTRY = 'main.py'

# --- Games -------------------------------------------------------------------
# Every game in the repo: its device folder name, the platform-specific
# entry shim name and its module lists (relative to games/<game>/).
# 'common' modules go to both targets; 'thumby' / 'thumbycolor' add the
# per-target ones. The engine manifest below is shared by all games.

GAMES = {
    'thumbcommander': {
        'device_name': 'ThumbCommander',
        'entry': {'thumby': 'ThumbCommander.py',
                  'thumbycolor': 'main.py'},
        'modules': {
            'common': [GAME_ENTRY, 'MainGame.py', 'constants.py',
                       'campaign_engine.py', 'waypoint_system.py'],
            'thumby': ['intro.py'],
            'thumbycolor': ['color_enhancements.py', 'manifest.txt',
                            'icon.bmp'],
        },
    },
    'mariocards': {
        'device_name': 'MarioCards',
        'entry': {'thumby': 'MarioCards.py',
                  'thumbycolor': 'main.py'},
        'modules': {
            'common': [GAME_ENTRY, 'MainGame.py', 'constants.py'],
            'thumby': ['intro.py'],
            'thumbycolor': ['color_enhancements.py', 'manifest.txt',
                            'icon.bmp'],
        },
    },
    'mariokart': {
        'device_name': 'MarioKarts',
        'entry': {'thumby': 'MarioKarts.py',
                  'thumbycolor': 'main.py'},
        'modules': {
            'common': [GAME_ENTRY, 'MainGame.py', 'constants.py'],
            'thumby': ['intro.py'],
            'thumbycolor': ['color_enhancements.py', 'manifest.txt',
                            'icon.bmp'],
        },
    },
    # Wing Commander: ThumbyColor only (128x128 colour, the RAM of the
    # RP2350). Its assets are not in the repo - tool/wc1_convert.py
    # builds them from the player's own copy of the game.
    'wingcommander': {
        'device_name': 'WingCommander',
        'platforms': ['thumbycolor'],
        'entry': {'thumbycolor': 'main.py'},
        'pack_assets': True,
        'modules': {
            'common': [GAME_ENTRY, 'MainGame.py',
                       'world.py', 'ai.py',
                       'flight.py', 'options.py', 'wckeys.py',
                       'talk.py', 'roomseq.py', 'scene.py', 'campaign.py',
                       'ui.py', 'wcdata.py', 'wcgfx.py', 'wcmath.py',
                       'sky.py', 'scramble.py', 'launchseq.py',
                       'deathseq.py', 'ejectseq.py', 'funeralseq.py',
                       'titleseq.py', 'introfx.py', 'training.py',
                       # sound; wcpc.py is the PC's output only
                       'wcaudio.py', 'wcmusic.py', 'wcsfx.py',
                       'wctune.py',
                       'wcfm.py', 'wcout.py',
                       # pixel loops; if wcasm.py ever fails to compile,
                       # leave it out: wcpix.py does the same, slower
                       'wcasm.py', 'wcpix.py'],
            'thumbycolor': ['manifest.txt', 'icon.bmp'],
        },
    },
}

# --- Per-platform engine manifests --------------------------------------------
# Engine: only the modules a target actually imports (see the import graph
# of thumby_engine/platform/__init__.py). The pc/ subpackage and audio/pc.py
# exist solely for the CPython target and are never deployed.

ENGINE_COMMON = [
    'thumby_engine/platform/__init__.py',
    'thumby_engine/platform/constants.py',
    'thumby_engine/util/fpmath.py',
    'thumby_engine/util/stream_json.py',
]
ENGINE_THUMBY = [
    'thumby_engine/display/grayscale.py',
    'thumby_engine/display/grayscale_asm.py',
    'thumby_engine/cutscene/grayscale.py',
]
ENGINE_THUMBYCOLOR = [
    'thumby_engine/display/color.py',
    'thumby_engine/display/color_asm.py',
    'thumby_engine/audio/hardware.py',
    'thumby_engine/cutscene/color.py',
]

MANIFESTS = {
    'thumby': ENGINE_COMMON + ENGINE_THUMBY,
    'thumbycolor': ENGINE_COMMON + ENGINE_THUMBYCOLOR,
}

# One flat assets/ directory per game; each platform deploys the
# subset it actually loads (fonts and campaign JSONs are shared, sprite
# and audio files are platform-specific by extension). Runtime state
# (keymap.json, settings.json, campaign_saves.json) lives in the game
# dir root and is created on the device at runtime - not deployed.
ASSETS_DIR = 'assets'


def asset_files_for(platform, names):
    """The per-platform subset of the flat assets/ directory."""
    if platform == 'thumby':
        return [f for f in names
                if f.endswith(('.BIT.bin', '.SHD.bin', '_campaign.json'))
                or f.startswith('font')]
    # .wc / .wcs: the converted Wing Commander data (tool/wc1_convert.py)
    return [f for f in names
            if f.endswith(('.COL.bin', '.ima', '_campaign.json', '.wc',
                           '.wcs'))
            or f.startswith('font')]

# mpy-cross -march per target. The native/viper emitter requires an
# explicit arch, and this mpy-cross only accepts the '=' syntax:
# -march=<arch>, not '-march <arch>' (the space form is a usage error).
#   thumby      : RP2040, Cortex-M0+  -> armv6m   (ARMv6-M)
#   thumbycolor : RP2350, Cortex-M33  -> armv7emsp - the arch the device
#                 firmware accepts (verified on the device); the Thumb ASM
#                 engine modules require the default ARM architecture. A single -march
#                 compiles a file's plain parts as bytecode and its
#                 @micropython.native/@viper parts as machine code.
DEFAULT_ARCH = {
    'thumby': 'armv6m',
    'thumbycolor': 'armv7emsp',
}


# --- Helpers ----------------------------------------------------------------

def find_tool(name, override=None):
    """Locate an executable; an explicit path (e.g. --mpy-cross) wins."""
    if override:
        return override if os.path.exists(override) else None
    found = shutil.which(name)
    if found:
        return found
    # Some shells leave a literal '~' in PATH; shutil.which doesn't
    # expand it, so try the expanded entries too.
    for entry in os.environ.get('PATH', '').split(os.pathsep):
        if '~' in entry:
            cand = os.path.join(os.path.expanduser(entry), name)
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return cand
    return None


def run(cmd):
    print('  $ ' + ' '.join(cmd))
    r = subprocess.run(cmd)
    if r.returncode != 0:
        raise SystemExit(f'command failed ({r.returncode}): {" ".join(cmd)}')
    return r


def check_manifest(platform, game_name):
    """Fail early with a clear list of any missing source files."""
    game = GAMES[game_name]
    missing = []
    for f in MANIFESTS[platform]:
        if not os.path.isfile(os.path.join(REPO_ROOT, f)):
            missing.append(f)
    for f in game['modules']['common'] + game['modules'][platform]:
        if not os.path.exists(os.path.join(REPO_ROOT, 'games', game_name, f)):
            missing.append('games/' + game_name + '/' + f)
    if not os.path.isdir(os.path.join(REPO_ROOT, 'games', game_name,
                                      ASSETS_DIR)):
        missing.append('games/' + game_name + '/' + ASSETS_DIR)
    if missing:
        print(f'error: missing files for target {platform} '
              f'({game_name}):')
        for f in missing:
            print(f'  {f}')
        raise SystemExit(1)

# --- Staging ----------------------------------------------------------------

def pack_assets(folder):
    """Replace all files of a folder by one, pack.wc. The game keeps it
    open: on the device, opening a file by name searches the directory,
    which is slow with many files. Read by wcdata.py of wingcommander,
    which describes the format; the name hash must match its _find()."""
    entries = {}
    for name in sorted(os.listdir(folder)):
        h = 0
        for c in name.encode():
            h = ((h << 5) - h + c) & 0xFFFFFF
        if h in entries:
            raise SystemExit(f'error: {name} and {entries[h][0]} have the '
                             f'same hash; rename one')
        with open(os.path.join(folder, name), 'rb') as f:
            entries[h] = (name, f.read())
    pos = 8 + 12 * len(entries)
    head = b'WCPK' + struct.pack('<i', len(entries))
    body = b''
    for h in sorted(entries):
        data = entries[h][1]
        head += struct.pack('<3i', h, pos + len(body), len(data))
        body += data
    for name, _ in entries.values():
        os.remove(os.path.join(folder, name))
    with open(os.path.join(folder, 'pack.wc'), 'wb') as f:
        f.write(head + body)
    print(f'  packed {len(entries)} assets, {pos + len(body)} bytes')


def stage(platform, game_name, stage_base):
    """Copy the manifest into stage_base/<platform>/ using the device
    layout (lib/ + Games/<device name>/). Only this game's folders are
    wiped, so several games can share one staging tree."""
    game = GAMES[game_name]
    stage_dir = os.path.join(stage_base, platform)
    engine_dir = os.path.join(stage_dir, 'lib', 'thumby_engine')
    if os.path.isdir(engine_dir):
        shutil.rmtree(engine_dir)
    game_dir = os.path.join(stage_dir, 'Games', game['device_name'])
    if os.path.isdir(game_dir):
        shutil.rmtree(game_dir)

    # Engine package, staged in the device layout (:/lib/thumby_engine)
    for f in MANIFESTS[platform]:
        rel = f[len('thumby_engine/'):]
        dst = os.path.join(engine_dir, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(REPO_ROOT, f), dst)

    # Game modules (the entry shim included - it stays .py, see
    # compile_dir; on the device it is named per platform)
    repo_game_dir = os.path.join(REPO_ROOT, 'games', game_name)
    os.makedirs(game_dir, exist_ok=True)
    for f in game['modules']['common'] + game['modules'][platform]:
        dst_name = game['entry'][platform] if f == GAME_ENTRY else f
        shutil.copy2(os.path.join(repo_game_dir, f),
                     os.path.join(game_dir, dst_name))

    # Assets: the one flat directory, filtered per platform
    asset_src = os.path.join(repo_game_dir, ASSETS_DIR)
    asset_dst = os.path.join(game_dir, ASSETS_DIR)
    os.makedirs(asset_dst, exist_ok=True)
    for f in asset_files_for(platform, os.listdir(asset_src)):
        shutil.copy2(os.path.join(asset_src, f), os.path.join(asset_dst, f))
    if game.get('pack_assets'):
        pack_assets(asset_dst)

    n_engine = len(MANIFESTS[platform])
    n_game = len(game['modules']['common'] + game['modules'][platform])
    n_assets = len(os.listdir(asset_dst))
    print(f'[{platform}/{game_name}] staged {n_engine} engine + '
          f'{n_game} game modules + {n_assets} assets -> {game_dir}')
    return stage_dir


# --- Compilation -------------------------------------------------------------

def mpy_cross_version(mpy_cross):
    """Return the version line printed by mpy-cross."""
    try:
        out = subprocess.run([mpy_cross, '--version'],
                             capture_output=True, text=True)
        text = (out.stdout or '') + (out.stderr or '')
        return next((l.strip() for l in text.splitlines()
                     if 'MicroPython v' in l or 'emitting mpy' in l),
                    mpy_cross)
    except Exception:
        return mpy_cross


def compile_dir(dirpath, mpy_cross, keep_py, arch, entry=None,
                lines=False):
    """Compile every .py under dirpath in place to .mpy.

    The entry file (main.py) is never compiled: the firmware can only
    start .py files, so it stays source. Any other file that fails to
    compile fails the whole deploy - .py source costs too much RAM on
    the devices to be a fallback.
    """
    # '=' syntax: this mpy-cross rejects the space-separated form.
    cmd_arch = ['-march=' + arch] if arch else []
    for root, dirs, files in os.walk(dirpath):
        dirs[:] = [d for d in dirs if d != '__pycache__']
        for f in files:
            if not f.endswith('.py') or f == entry:
                continue
            src = os.path.join(root, f)
            out = os.path.splitext(src)[0] + '.mpy'
            # -O3: the only level that does anything (-O1/-O2 are
            # byte-identical to -O0): it strips the per-scope
            # bytecode that stores docstrings, some 6-8% off the
            # file, qstr and object tables byte-identical; -s: the
            # .mpy names its module by this short file name, not by
            # the full staging path (a 110-character qstr in every
            # module of a build).
            cmd = ([mpy_cross] + cmd_arch + ['-O3', '-s'])
            if lines:
                # --lines: emit bytecode version 5, not the default
                # 6. v6 tracebacks print "line 1" on the device; v5
                # may print real lines again. Whether the firmware
                # loads a v5 .mpy at all is untested, so this is a
                # debug build only; v5 also costs bytes, and not
                # evenly (measured: titleseq +475, world +3,915,
                # scramble -893). The local v1.19 mpy-cross for
                # thumby has no -b flag: use --lines with the system
                # binary on thumbycolor.
                cmd += ['-b', '5']
            cmd += [f, '-o', out, src]
            print('  $ ' + ' '.join(cmd))
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                if os.path.exists(out):
                    os.remove(out)
                print(f'error: {src} failed to compile:')
                print((r.stderr or r.stdout).strip() or 'unknown error')
                raise SystemExit(1)
            if not keep_py:
                os.remove(src)


# --- Transport ----------------------------------------------------------------

def push_remote(platform, game_name, stage_dir, target):
    """Push the staged files to the device with mpremote."""
    game = GAMES[game_name]
    device_dir = '/Games/' + game['device_name']
    tag = f'[{platform}/{game_name}]'
    tgt = f'--target {target} ' if target else ''
    engine_local = os.path.join(stage_dir, 'lib', 'thumby_engine')
    game_local = os.path.join(stage_dir, 'Games', game['device_name'])
    mpremote = find_tool('mpremote')
    if not mpremote:
        print(f'{tag} mpremote not found - staging only. To push by')
        print(f'{tag} hand:')
        print(f'{tag}   mpremote {tgt}mkdir :/lib')
        print(f'{tag}   mpremote {tgt}cp {engine_local} {DEVICE_ENGINE_DIR}')
        print(f'{tag}   mpremote {tgt}mkdir :/Games')
        print(f'{tag}   mpremote {tgt}cp {game_local} {device_dir}')
        return
    base = [mpremote] + (['--target', target] if target else [])
    run(base + ['mkdir', ':/lib'])
    run(base + ['cp', engine_local, DEVICE_ENGINE_DIR])
    run(base + ['mkdir', ':/Games'])
    run(base + ['mkdir', device_dir])
    run(base + ['cp', game_local, device_dir])
    print(f'{tag} pushed to device'
          f'{f" ({target})" if target else ""}')


# --- Main ---------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(
        description='Stage, compile and deploy a ThumbCommander game per platform.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='examples:\n'
               '  python3 tool/deploy.py\n'
               '  python3 tool/deploy.py --game mariocards\n'
               '  python3 tool/deploy.py --game mariokart\n'
               '  python3 tool/deploy.py thumbycolor --no-compile\n'
               '  python3 tool/deploy.py thumby --remote 192.168.1.42\n'
               '  python3 tool/deploy.py all --game mariocards --remote\n')
    ap.add_argument('platform', nargs='?', default='all',
                    choices=['thumby', 'thumbycolor', 'all'],
                    help='target to deploy (default: all)')
    ap.add_argument('--game', choices=sorted(GAMES.keys()),
                    default='thumbcommander',
                    help='game to deploy (default: thumbcommander)')
    ap.add_argument('--stage', default=os.path.join(REPO_ROOT, 'build'),
                    help='staging base directory (default: <repo>/build)')
    ap.add_argument('--mpy-cross', metavar='PATH',
                    help='path to the mpy-cross binary, overriding the '
                         'per-platform default (tool/mpy-cross for '
                         'thumby, the PATH one for thumbycolor)')
    ap.add_argument('--arch', metavar='ARCH', default=None,
                    help='mpy-cross -march= override (default per target: '
                         'armv6m for thumby, armv7emsp for thumbycolor; '
                         'rv32imc is unsupported by the Thumb ASM modules)')
    ap.add_argument('--no-compile', action='store_true',
                    help='stage plain .py sources instead of .mpy '
                         '(debug only - source costs a lot of RAM on '
                         'the devices)')
    ap.add_argument('--keep-py', action='store_true',
                    help='keep the .py sources next to the compiled .mpy')
    ap.add_argument('--lines', action='store_true',
                    help='compile to bytecode version 5 instead of 6 - '
                         'may restore real line numbers in device '
                         'tracebacks; firmware loadability of v5 is '
                         'untested so this is a debug build only, and '
                         'the files grow (measured: titleseq +475, '
                         'world +20 percent) - never ship it')
    ap.add_argument('--remote', nargs='?', const='default', default=None,
                    metavar='TARGET',
                    help='push to the device via mpremote (optionally with a'
                         ' target such as an IP address)')
    args = ap.parse_args()
    if args.arch and args.arch.lower() == 'rv32imc':
        raise SystemExit(
            'error: --arch rv32imc is unsupported by the Thumb ASM engine '
            'modules; use the default ARM architecture')

    platforms = (['thumby', 'thumbycolor'] if args.platform == 'all'
                 else [args.platform])
    game = GAMES[args.game]

    for platform in platforms:
        if platform not in game.get('platforms', ('thumby', 'thumbycolor')):
            print(f'=== {platform}/{args.game}: not available on this '
                  f'target, skipped ===')
            continue
        print(f'=== {platform}/{args.game} ===')
        check_manifest(platform, args.game)

        # Per-platform mpy-cross: the two targets need different builds
        # (see LOCAL_MPY_CROSS), so resolve inside the loop.
        mpy_cross = None
        if not args.no_compile:
            if args.mpy_cross:
                mpy_cross = find_tool('mpy-cross', args.mpy_cross)
                if not mpy_cross:
                    raise SystemExit(
                        f'error: --mpy-cross path not found: {args.mpy_cross}')
            elif platform == 'thumby':
                if not (os.path.isfile(LOCAL_MPY_CROSS)
                        and os.access(LOCAL_MPY_CROSS, os.X_OK)):
                    raise SystemExit(
                        f'error: repo-local mpy-cross not found at '
                        f'{LOCAL_MPY_CROSS} (Thumby needs the local '
                        f'build, the system one does not work for it)')
                mpy_cross = LOCAL_MPY_CROSS
            else:
                mpy_cross = find_tool('mpy-cross')
                if not mpy_cross:
                    raise SystemExit(
                        'error: system mpy-cross not found on PATH - '
                        'install a recent one (pip install mpy-cross) '
                        'or pass --mpy-cross PATH. '
                        '--no-compile is for quick debugging only: '
                        'plain .py source costs too much RAM on the '
                        'devices.')
            print(mpy_cross_version(mpy_cross))
        arch = args.arch if args.arch is not None else DEFAULT_ARCH[platform]
        stage_dir = stage(platform, args.game, args.stage)
        if mpy_cross:
            compile_dir(os.path.join(stage_dir, 'lib', 'thumby_engine'),
                        mpy_cross, args.keep_py, arch,
                        lines=args.lines)
            compile_dir(os.path.join(stage_dir, 'Games',
                                     game['device_name']),
                        mpy_cross, args.keep_py, arch,
                        entry=game['entry'][platform],
                        lines=args.lines)
        else:
            print(f'[{platform}/{args.game}] not compiled '
                  f'(--no-compile, debug only)')
        if args.remote:
            target = None if args.remote == 'default' else args.remote
            push_remote(platform, args.game, stage_dir, target)
        print()


if __name__ == '__main__':
    main()
