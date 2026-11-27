#!/usr/bin/python3
"""Christmas Tree V4.1 — consolidated, commented edition.

Original Pi Hut 3D tree: 24 red LEDs and one white star. Inspired by Dave
Steele's pihut-xmas-asyncio (https://github.com/davesteele/pihut-xmas-asyncio).

Think of this program as a tiny film director: it chooses the next effect,
calculates a brightness for every LED, then asks pigpiod to display the frame.
The daemon handles the fast electrical pulses independently of Python.

Run normally for automatic mode, --help for individual effects, --test for
software checks without GPIO, or --calibrate to change the saved positions.
Requires a local pigpiod daemon and the Python pigpio library for real LEDs.
"""
import argparse
import json
import math
import random
import signal
import time
from pathlib import Path

# ============================================================================
# 1. SETTINGS — change these to make the tree look the way you want.
# ============================================================================
# A brightness of 0 is off, 1 is full on, and 0.5 is half PWM duty.
# Seconds below are real seconds: there is no global 2x speed multiplier.

# Hardware: the numbers printed on the PCB are LED 1 through LED 24.
# This tuple translates those numbers into the Pi's BCM GPIO pin numbers.
# All 24 assignments were checked individually on the physical tree.
STAR_PIN = 2
LED_ORDER = (
    4, 15, 13, 21, 25, 8,
    5, 10, 16, 17, 27, 26,
    24, 9, 12, 6, 20, 19,
    14, 18, 11, 7, 23, 22,
)
PINS = (STAR_PIN,) + LED_ORDER
LAYOUT_FILE = Path(__file__).resolve().with_name('xmas-layout.json')

# PWM makes a light look dimmer by switching it on for only part of each pulse.
# pigpiod handles those fast pulses; Python only decides how bright to go.
PWM_HZ = 800
FPS = 30                 # How often Python redraws the pattern each second.
MASTER_BRIGHTNESS = 0.75 # Overall brightness cap (average duty, not peak current).

# Ordinary red twinkles: small, independent changes in brightness.
MIN_BRIGHTNESS = 0.35
MAX_BRIGHTNESS = 0.80
ON_TIME = 6.0
OFF_TIME = 0.3
TWINKLE_INTERVAL = (0.12, 0.40)  # Time to glide to a new random brightness.
AMBIENT_DEPTH = 0.04             # Gentle whole-tree breathing; 0 disables it.
AMBIENT_PERIOD = 20.0

# White LED: deliberately much dimmer than the red LEDs.
STAR_MIN = 0.03
STAR_MAX = 0.20
STAR_PERIOD = 10.0        # Seconds for one complete breathing cycle.

# Automatic-mode fades: how gently a routine appears and disappears.
AUTO_FADE_IN = 1.20
AUTO_FADE_OUT = 1.40
METEOR_FADE_IN = 0.35
METEOR_FADE_OUT = 0.65
AUTO_FIRST_GAP = (3, 6)
AUTO_EFFECT_GAP = (4, 8)

# Shooting star: bright head, soft tail, occasional fading embers.
METEOR_GAP = (12, 25)
METEOR_DURATION = 1.4
METEOR_REPEAT = (0.8, 2.0)
METEOR_BACKGROUND = 0.22
METEOR_TAIL = 0.23
METEOR_HEAD = 0.075
METEOR_EMBERS = 0.28

# Original independent snowflakes (only in dedicated flakes mode).
SNOW_GAP = (25, 45)
SNOW_DURATION = 12.0
SNOW_RATE = 2.2

# Waterfall: a band of light travels from top to bottom.
CASCADE_DURATION = 2.4
CASCADE_INTERVAL = 3.5
CASCADE_HEAD = 0.10
CASCADE_TAIL = 0.26
CASCADE_BACKGROUND = 0.04
CASCADE_WAVES = 4

# Double cascade: two bands travel down, one behind the other.
DOUBLE_DELAY = 0.96
DOUBLE_INTERVAL = 4.8
DOUBLE_TAIL = 0.18
DOUBLE_HEAD = 0.09

# Twirl: all the LEDs on an arm glow together; neighbouring arms overlap.
TWIRL_PERIOD = 0.80
TWIRL_WIDTH = 0.65
TWIRL_BACKGROUND = 0.025
TWIRL_DIRECTION = 1      # 1 clockwise; -1 anticlockwise (if arms numbered clockwise).
TWIRL_REVOLUTIONS = 12

# More spatial patterns. The periods specify how long one cycle lasts.
ORBIT_PERIOD = 3.2
ORBIT_TURNS = 1.25
COLLISION_PERIOD = 3.6
BLOOM_PERIOD = 4.0
IGNITION_PERIOD = 4.0
WINDUP_PERIOD = 9.0

# The automatic playlist; meteors are scheduled separately between effects.
NOVEL_MODES = ('orbit', 'collision', 'bloom', 'ignition', 'windup')
AUTO_SEQUENCE = ('waterfall', 'double', 'twirl') + NOVEL_MODES
SPATIAL_MODES = ('cascade', 'snow', 'waterfall', 'double', 'twirl') + NOVEL_MODES
MODES = ('auto', 'twinkle', 'meteor', 'snow', 'cascade', 'flakes',
         'waterfall', 'double', 'twirl') + NOVEL_MODES

# The tree's original manual calibration, as supplied in our conversation.
# Each pair is (arm number, height from the top), keyed by BCM GPIO.
# An existing xmas-layout.json takes precedence. No need to recalibrate.
BUILTIN_LAYOUT = {
    4: (1, .47), 15: (1, .62), 13: (3, .54), 21: (3, .75),
    25: (0, .35), 8: (2, .47), 5: (2, .45), 10: (0, .72),
    16: (3, .30), 17: (1, .40), 27: (1, .35), 26: (3, .46),
    24: (0, .60), 9: (0, .50), 12: (2, .62), 6: (2, .62),
    20: (3, .63), 19: (3, .23), 14: (1, .75), 18: (1, .55),
    11: (2, .35), 7: (2, .70), 23: (0, .70), 22: (0, .60),
}

# Distance from the trunk, one value for each printed LED number 1–24.
# These are photographic estimates, not measurements from a PCB CAD file.
# Only branch bloom uses these values; the other effects use arm and height.
PHOTO_RADIUS = (0.52, 0.63, 0.22, 0.94, 0.23, 0.49,
                0.20, 0.61, 0.31, 0.21, 0.34, 0.41,
                0.44, 0.43, 0.47, 0.27, 0.56, 0.16,
                0.97, 0.28, 0.31, 0.60, 0.05, 0.27)


# ============================================================================
# 2. LITTLE MATH HELPERS — make fades smooth instead of abrupt.
# ============================================================================

def clamp(x):
    """Keep brightness between off (0) and full on (1)."""
    return max(0.0, min(1.0, x))


def smooth(x):
    """Ease in and out, like gently pressing and releasing an accelerator."""
    x = clamp(x)
    return x*x*(3-2*x)


def mix(a, b, x):
    """Blend two brightnesses: 0 selects a, 1 selects b, .5 is halfway."""
    return a+(b-a)*x


def auto_transition_envelope(age, duration, fade_in, fade_out):
    """Smooth fade to/from the live twinkle background; zero at both ends."""
    # Keep some full-strength animation even for unusually short events.
    ramp_in = max(0.001, min(fade_in, duration * 0.45))
    ramp_out = max(0.001, min(fade_out, duration * 0.45))
    return min(smooth(age / ramp_in), smooth((duration-age) / ramp_out))


# ============================================================================
# 3. LED POSITIONS — a little map of where each light lives.
# ============================================================================

def provisional_layout():
    # Illustrative only: four arms, six lights each, top to bottom.
    return {p: (arm, level/5) for arm in range(4)
            for level, p in enumerate(LED_ORDER[arm*6:arm*6+6])}


def load_layout():
    """Prefer the saved map, otherwise use the previously supplied calibration."""
    if not LAYOUT_FILE.exists():
        print('Using built-in calibration; no layout JSON found.', flush=True)
        return BUILTIN_LAYOUT.copy()
    raw = json.loads(LAYOUT_FILE.read_text())
    layout = {int(p): tuple(v) for p, v in raw.items()}
    if set(layout) != set(LED_ORDER) or any(
            len(v) != 2 or v[0] not in range(4) or not 0 <= v[1] <= 1
            for v in layout.values()):
        raise ValueError('Invalid layout: run --calibrate again.')
    return layout


# ============================================================================
# 4. LED DRIVER — send brightness values to pigpiod.
# ============================================================================

class Tree:
    """The bridge between our picture of the tree and the real hardware.

    A frame is a dictionary of GPIO pins and brightnesses. pigpiod turns
    those numbers into fast, accurately timed pulses, so Python does not
    have to switch the LEDs on and off hundreds of times per second.
    """
    def __init__(self):
        self.pi = None
        self.configured = []
        self.ranges = {}
        self.last = {}

    def __enter__(self):
        """Connect to the local daemon and set every LED up, initially dark."""
        import pigpio
        self.pi = pigpio.pi("127.0.0.1", 8888)
        if not self.pi.connected:
            self.pi.stop()
            self.pi = None
            raise RuntimeError("Cannot connect to local pigpiod on port 8888")
        try:
            frequencies = set()
            for p in PINS:
                self.configured.append(p)
                self.pi.write(p, 0)
                self.pi.set_mode(p, pigpio.OUTPUT)
                frequencies.add(self.pi.set_PWM_frequency(p, PWM_HZ))
                steps = self.pi.get_PWM_real_range(p)
                self.pi.set_PWM_range(p, steps)
                self.ranges[p] = steps
                self.pi.set_PWM_dutycycle(p, 0)
                self.last[p] = 0
            print(f"pigpio PWM: {sorted(frequencies)} Hz; "
                  f"duty steps: {sorted(set(self.ranges.values()))}", flush=True)
        except BaseException:
            self.close()
            raise
        return self

    def show(self, frame):
        """Display one picture; send only values that actually changed."""
        for p in PINS:
            duty = round(self.ranges[p] * clamp(MASTER_BRIGHTNESS * frame.get(p, 0)))
            if duty != self.last.get(p):
                self.pi.set_PWM_dutycycle(p, duty)
                self.last[p] = duty

    def close(self):
        """Turn the LEDs off and disconnect, even after an error or Ctrl+C."""
        if self.pi is not None:
            try:
                for p in self.configured:
                    try:
                        self.pi.set_PWM_dutycycle(p, 0)
                        self.pi.write(p, 0)
                    except Exception as exc:
                        print(f"GPIO {p} cleanup failed: {exc}", flush=True)
            finally:
                self.pi.stop()
                self.pi = None
        self.configured.clear()

    def __exit__(self, *args):
        self.close()


# ============================================================================
# 5. CALIBRATION — light one LED at a time and record its position.
# ============================================================================

def calibrate(tree):
    """Ask where each light is, and save the new map only when finished."""
    print('Choose four arms of the tree, numbered 0-3 clockwise viewed from above.')
    print('For each lit LED enter arm and height from 0 (top) to 100 (bottom).')
    print('Example: 2 65. Use Ctrl+C to cancel without saving.')
    layout = {}
    for p in LED_ORDER:
        tree.show({p: 1})
        while True:
            try:
                a, y = map(int, input(f'GPIO {p}: arm height > ').split())
                if a in range(4) and 0 <= y <= 100:
                    layout[p] = (a, y/100)
                    break
            except ValueError:
                pass
            print('Enter an arm 0-3 and a height 0-100.')
    tree.show({})
    temp = LAYOUT_FILE.with_suffix('.tmp')
    temp.write_text(json.dumps(layout, indent=2))
    temp.replace(LAYOUT_FILE)
    print(f'Saved {LAYOUT_FILE}')


# ============================================================================
# 6. TWINKLE — each LED has its own gentle rhythm.
# ============================================================================

class Twinkle:
    """A tiny independent animator for one LED, like a flickering candle."""
    def __init__(self, t):
        self.start = t
        self.end = t + random.uniform(.1, .5)
        self.a = self.b = self.target()
        self.dark_at = t + random.uniform(1, ON_TIME*1.5)

    @staticmethod
    def target():
        """Choose a random brightness, biased toward softer light."""
        return mix(MIN_BRIGHTNESS, MAX_BRIGHTNESS,
                   (10**random.random()-1)/9)

    def value(self, t):
        """Glide toward the next brightness and occasionally fade to dark."""
        if t >= self.end:
            self.a = self.b
            self.b = 1.0 if random.random() < .015 else self.target()
            self.start = t
            self.end = t + random.uniform(*TWINKLE_INTERVAL)
        b = mix(self.a, self.b, smooth((t-self.start)/(self.end-self.start)))
        age = t-self.dark_at
        if age >= OFF_TIME+.24:
            self.dark_at = t+random.uniform(.5*ON_TIME,1.5*ON_TIME)
        elif age >= 0:
            b *= 1-smooth(age/.12) if age < .12 else smooth((age-.12-OFF_TIME)/.12)
        return b


# ============================================================================
# 7. LIGHTING PATTERNS — calculate shapes of light, not electrical pulses.
# ============================================================================

def wave_glow(age, height, tail=CASCADE_TAIL, head_width=CASCADE_HEAD):
    """One downward wave, with a soft leading edge and fading tail."""
    if age < 0:
        return 0.0
    distance = age/CASCADE_DURATION - 0.30 - height
    width = tail if distance >= 0 else head_width
    return math.exp(-(distance/width)**2)


def novel_period(mode):
    """Look up how long a cycle of a newer effect should take."""
    return {'orbit': ORBIT_PERIOD, 'collision': COLLISION_PERIOD,
            'bloom': BLOOM_PERIOD, 'ignition': IGNITION_PERIOD,
            'windup': WINDUP_PERIOD}[mode]


def novel_frame(layout, mode, age):
    """Draw one picture of the five newer patterns using the LED map."""
    # Normalise to the occupied height range, not the full PCB height.
    low = min(y for _, y in layout.values())
    high = max(y for _, y in layout.values())
    phase = (age % novel_period(mode)) / novel_period(mode)
    frame = {}
    for n, p in enumerate(LED_ORDER):
        arm, height = layout[p]
        y = (height-low) / max(high-low, .001)
        if mode == 'orbit':
            # Wide rotating ribbon, rather than a single moving LED.
            glow = 0.0
            for u in (phase, phase+1):
                head = 1.75*u-.30
                angle = TWIRL_DIRECTION*4*ORBIT_TURNS*head
                d = head-y
                vertical = math.exp(-(d/(.31 if d >= 0 else .19))**2)
                angular = math.exp(-(((angle-arm+2)%4-2)/.90)**2)
                glow = max(glow, vertical*(.12+.88*angular))
            b = .025+.975*glow
        elif mode == 'collision':
            # Two waves approach the centre, brighten on contact, then fade.
            u = min(1, phase/.76)
            head = -.18+.68*u
            a = math.exp(-((y-head)/.17)**2)
            c = math.exp(-((y-(1-head))/.17)**2)
            envelope = smooth(phase/.08)*smooth((1-phase)/.24)
            b = .035+.965*envelope*clamp(.74*(a+c)+.28*a*c)
        elif mode == 'bloom':
            # A travelling radial wave from the trunk out to the tips and back.
            radius = PHOTO_RADIUS[n]
            head = -.18+1.36*(1-math.cos(2*math.pi*phase))/2
            d = radius-head
            glow = math.exp(-(d/.23)**2)
            b = .035+.965*glow
        elif mode == 'ignition':
            # White star charges first; red wave follows with a soft tail.
            head = (phase-.28)*2.6-.16
            d = head-y
            glow = math.exp(-(d/(.27 if d >= 0 else .14))**2)
            b = .02+.98*glow*smooth((phase-.23)/.07)*smooth((1-phase)/.08)
        else:  # windup
            # Integrate a sinusoidal speed envelope: slow-fast-slow.
            # Four complete turns per event, smooth at the loop boundary.
            angle = TWIRL_DIRECTION*16*(phase-math.sin(2*math.pi*phase)/(2*math.pi))
            glow = math.exp(-(((angle-arm+2)%4-2)/.65)**2)
            b = .025+.975*glow
        frame[p] = clamp(b)
    return frame


def ignition_star(age):
    """Brighten the white star before the red wave leaves it."""
    phase = (age % IGNITION_PERIOD)/IGNITION_PERIOD
    # Preserve the local maximum/minimum settings; do not flash full white.
    high = clamp(STAR_MAX)
    low = min(high, clamp(STAR_MIN))
    charge = smooth(phase/.24)*smooth((.40-phase)/.12)
    return mix(low, high, charge)


def spatial_frame(layout, mode, age):
    """Calculate coherent effects from the calibrated arm and height."""
    if mode in NOVEL_MODES:
        return novel_frame(layout, mode, age)
    frame = {}
    if mode == 'twirl':
        # Four arms arranged around a circle. Interpolate brightness across
        # adjacent arms; modular distance keeps the 3 -> 0 transition smooth.
        angle = TWIRL_DIRECTION * 4 * age/TWIRL_PERIOD
        for p, (arm, height) in layout.items():
            distance = (angle-arm+2) % 4 - 2
            glow = math.exp(-(distance/TWIRL_WIDTH)**2)
            frame[p] = mix(TWIRL_BACKGROUND, 1.0, glow)
        return frame

    double = mode == 'double'
    # Carry the preceding wave tail across the cycle boundary.
    interval = DOUBLE_INTERVAL if double else CASCADE_INTERVAL
    phase = age % interval
    for p, (_, height) in layout.items():
        if double:
            glow = max(wave_glow(phase + cycle*interval - delay, height, DOUBLE_TAIL, DOUBLE_HEAD)
                       for cycle in (0, 1) for delay in (0, DOUBLE_DELAY))
        else:
            glow = max(wave_glow(phase, height), wave_glow(phase+interval, height))
        frame[p] = mix(CASCADE_BACKGROUND, 1.0, glow)
    return frame


def spatial_duration(mode):
    """Decide how long an effect gets to run in the automatic playlist."""
    if mode in NOVEL_MODES:
        return novel_period(mode) * (1 if mode == "windup" else 3)
    if mode == 'twirl':
        return TWIRL_PERIOD * TWIRL_REVOLUTIONS
    interval = DOUBLE_INTERVAL if mode == 'double' else CASCADE_INTERVAL
    return interval * CASCADE_WAVES


# ============================================================================
# 8. THE DIRECTOR — choose effects and blend them together.
# ============================================================================

class Animation:
    """Remember what is happening now, and what should happen next."""
    def __init__(self, layout, mode):
        self.layout = layout
        self.mode = mode
        self.lights = {p: Twinkle(0) for p in LED_ORDER}
        self.meteor = None
        self.next_meteor = 1 if mode == 'meteor' else random.uniform(*METEOR_GAP)
        self.snow_start = None
        self.next_snow = 1 if mode == 'flakes' else random.uniform(*SNOW_GAP)
        self.next_flake = 0
        self.flakes = []
        self.cascade_start = None
        self.next_cascade = random.uniform(*AUTO_FIRST_GAP)
        self.spatial_index = 0
        self.spatial_mode = "waterfall"

    def frame(self, t):
        """Make one picture of the tree at time t, with no GPIO operations."""
        # Keep the background alive even when another pattern covers it.
        ambient = (1 - AMBIENT_DEPTH) + AMBIENT_DEPTH * math.cos(2 * math.pi * t / AMBIENT_PERIOD)
        base = {p: self.lights[p].value(t)*ambient for p in LED_ORDER}
        overlay = {p: 0.0 for p in LED_ORDER}
        contrast = 0.0
        contrast = self._snowflakes(t, overlay, contrast)
        contrast = self._meteor(t, overlay, contrast)

        # Combine the dimmed background with the bright sparks and tails.
        frame = {p: mix(base[p] * (1 - contrast), 1.0, overlay[p])
                 for p in LED_ORDER}
        frame = self._spatial_effect(t, base, frame)
        return self._white_star(t, frame)

    def _snowflakes(self, t, overlay, contrast):
        """Give each virtual snowflake its own arm, speed and falling glow."""
        # Snow events have priority over starting new meteors.
        if self.mode == 'flakes' and self.snow_start is None and self.meteor is None and t >= self.next_snow:
            self.snow_start = t
            self.next_flake = t
        if self.snow_start is not None:
            age = t-self.snow_start
            contrast = .65*min(smooth(age/1.5), smooth((SNOW_DURATION+4-age)/2))
            if age < SNOW_DURATION and t >= self.next_flake:
                self.flakes.append((t, random.randrange(4), random.uniform(.35,.65)))
                self.next_flake = t+random.expovariate(SNOW_RATE)
            self.flakes = [f for f in self.flakes if (t-f[0])*f[2] < 1.25]
            for born, arm, speed in self.flakes:
                head = (t-born)*speed-.12
                for p,(a,y) in self.layout.items():
                    if a == arm:
                        glow = math.exp(-((y-head)/.115)**2)
                        overlay[p] = max(overlay[p], glow)
            if age >= SNOW_DURATION+4:
                self.snow_start = None
                self.flakes.clear()
                self.next_snow = t+(2 if self.mode == 'flakes' else random.uniform(*SNOW_GAP))
        return contrast

    def _meteor(self, t, overlay, contrast):
        """Launch a comet and leave dim sparks behind its moving head."""
        if self.mode in ('auto','meteor') and self.meteor is None and self.snow_start is None and self.cascade_start is None and t >= self.next_meteor:
            arm = random.randrange(4)
            direction = random.choice((-1,1))
            duration = METEOR_DURATION * random.uniform(.8, 1.2)
            embers = {p: random.uniform(.45, 1.0) if random.random() < .45 else 0.0
                      for p in LED_ORDER}
            self.meteor = (t, arm, direction, duration, embers)
        if self.meteor is not None:
            born, arm, direction, duration, embers = self.meteor
            age = t-born
            # Move diagonally down two adjacent arms, never upwards.
            head = age/duration*1.35-.15
            end = duration+1.0
            if self.mode == 'auto':
                meteor_blend = auto_transition_envelope(age, end, METEOR_FADE_IN, METEOR_FADE_OUT)
                contrast = (1-METEOR_BACKGROUND)*meteor_blend
            else:
                meteor_blend = 1.0
                contrast = (1-METEOR_BACKGROUND)*min(smooth(age/.2), smooth((end-age)/.55))
            for p,(a,y) in self.layout.items():
                if a not in (arm, (arm+direction)%4):
                    continue
                pos = .7*y + (.3 if a != arm else 0)
                d = head-pos
                width = METEOR_TAIL if d >= 0 else METEOR_HEAD
                glow = math.exp(-(d/width)**2)
                # Each ember is born just behind the passing head.
                since = age - (pos+.15)/1.35*duration
                if since > 0:
                    ember = METEOR_EMBERS*embers[p]*smooth(since/.12)*math.exp(-since/.32)
                    glow = max(glow, ember)
                overlay[p] = max(overlay[p], glow*meteor_blend)
            if age >= end:
                self.meteor = None
                self.next_meteor = t+random.uniform(*(METEOR_REPEAT if self.mode == 'meteor' else METEOR_GAP))
        return contrast

    def _spatial_effect(self, t, base, frame):
        """Choose the next routine and gently dissolve into and out of it."""
        # Auto mode rotates through the playlist, with twinkles and occasional
        # meteors in between. Only one main effect runs at a time.
        if self.mode == 'auto' and self.cascade_start is None and self.meteor is None and self.snow_start is None and t >= self.next_cascade:
            self.cascade_start = t
            self.spatial_mode = AUTO_SEQUENCE[self.spatial_index % len(AUTO_SEQUENCE)]
            self.spatial_index += 1
        if self.mode in SPATIAL_MODES:
            frame = spatial_frame(self.layout, self.mode, t)
        elif self.cascade_start is not None:
            age = t-self.cascade_start
            duration = spatial_duration(self.spatial_mode)
            effect = spatial_frame(self.layout, self.spatial_mode, age)
            blend = auto_transition_envelope(age, duration, AUTO_FADE_IN, AUTO_FADE_OUT)
            frame = {p: mix(base[p], effect[p], blend) for p in LED_ORDER}
            if age >= duration:
                self.cascade_start = None
                self.next_cascade = t+random.uniform(*AUTO_EFFECT_GAP)
        return frame

    def _white_star(self, t, frame):
        """Breathe softly, except when ignition makes the star lead the wave."""
        frame[STAR_PIN] = STAR_MIN + (STAR_MAX - STAR_MIN) * (1 - math.cos(2 * math.pi * t / STAR_PERIOD)) / 2
        if self.mode == 'ignition':
            frame[STAR_PIN] = ignition_star(t)
        elif self.cascade_start is not None and self.spatial_mode == 'ignition':
            age = t-self.cascade_start
            envelope = auto_transition_envelope(age, spatial_duration('ignition'),
                                                AUTO_FADE_IN, AUTO_FADE_OUT)
            frame[STAR_PIN] = mix(frame[STAR_PIN], ignition_star(age), envelope)
        return frame


# ============================================================================
# 9. SELF-TEST — practise making pictures without connecting to the tree.
# ============================================================================

def run_tests():
    """Exercise every mode using both an ideal layout and the real calibration."""
    for mode in MODES:
        animation = Animation(provisional_layout(), mode)
        for n in range(120*FPS):
            frame = animation.frame(n/FPS)
            assert set(frame)==set(PINS)
            assert all(0 <= v <= 1 for v in frame.values())
        print(mode, 'OK')
    layout = provisional_layout()
    # Verify the peak travels down the tree, and both wave heads exist.
    for height in (0, .2, .4, .6, .8, 1):
        age = (height+.30)*CASCADE_DURATION
        for p, (_, y) in layout.items():
            if abs(y-height)<1e-8:
                assert abs(spatial_frame(layout, 'waterfall', age)[p]-1)<1e-8
    age = (0.8+.30)*CASCADE_DURATION
    f = spatial_frame(layout, 'double', age)
    assert f[LED_ORDER[4]] > .99 and f[LED_ORDER[2]] > .9
    for arm in range(4):
        f = spatial_frame(layout, 'twirl', arm*TWIRL_PERIOD/4)
        assert all(abs(f[p]-1)<1e-8 for p,(a,y) in layout.items() if a==arm)
        assert all(f[p]<.03 for p,(a,y) in layout.items() if a==(arm+2)%4)
    print('Directional tests OK')
    for mode in MODES:
        animation = Animation(load_layout() if LAYOUT_FILE.exists() else BUILTIN_LAYOUT.copy(), mode)
        for n in range(240 * FPS):
            frame = animation.frame(n / FPS)
            assert set(frame) == set(PINS)
            assert all(math.isfinite(v) and 0 <= v <= 1 for v in frame.values())
            assert STAR_MIN - 1e-9 <= frame[STAR_PIN] <= STAR_MAX + 1e-9
    for duration in (2.0, 9.0, 14.0):
        assert auto_transition_envelope(0, duration, AUTO_FADE_IN, AUTO_FADE_OUT) == 0
        assert auto_transition_envelope(duration, duration, AUTO_FADE_IN, AUTO_FADE_OUT) == 0
    print('Calibrated layout and transition endpoint tests OK')


# ============================================================================
# 10. STARTUP — read the command line and keep drawing frames.
# ============================================================================

def main():
    """Choose a mode, then play the animation until the service is stopped."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=MODES, default='auto')
    parser.add_argument('--calibrate', action='store_true')
    parser.add_argument('--test', action='store_true', help='Test animation without GPIO')
    args = parser.parse_args()
    if args.test:
        run_tests()
        return
    def terminate(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, terminate)
    try:
        layout = None if args.calibrate else load_layout()
        with Tree() as tree:
            if args.calibrate:
                calibrate(tree)
                return
            animation = Animation(layout, args.mode)
            started = time.monotonic()
            deadline = started
            while True:
                now = time.monotonic()
                # The clock tells the director where it is in the animation.
                # There is no speed multiplier here.
                tree.show(animation.frame(now-started))
                # Wait until the next frame, without accumulating timing drift.
                deadline += 1/FPS
                if deadline < now:
                    deadline = now+1/FPS
                time.sleep(max(0, deadline-time.monotonic()))
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
