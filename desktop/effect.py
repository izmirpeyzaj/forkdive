"""Did an action change anything on the screen?

A picture is taken just before each click, key or text and compared with a later one. Parts that were already moving
by themselves (a video, a blinking caret) do not count. When it is not certain, nothing is claimed: a missed dead
click costs a turn, a wrong "nothing happened" makes the model press a button twice.
"""
from PIL import ImageChops

BLOCK = 16                                    # pixels per side of the squares that are compared
FAINT = 3                                     # smaller colour differences are not a change
POINTED = {"click", "double", "right", "middle", "drag", "scroll"}
WATCHED = POINTED | {"key", "type"}


def changed(a, b):
    """The squares (column, row) that differ between two pictures; None when they cannot be compared."""
    if a is None or b is None or a.size != b.size: return None
    marks = ImageChops.difference(a, b).point(lambda v: 255 * (v > FAINT)).convert("L")
    if not marks.getbbox(): return set()
    small = marks.reduce(BLOCK)
    return {(i % small.width, i // small.width) for i, v in enumerate(small.tobytes()) if v}


class Effect:
    def __init__(self): self.start(None)

    def start(self, picture):
        """A new turn: `picture` is what the model is looking at."""
        self.first, self.moving = picture, None
        self.forget()

    def forget(self):
        self.base, self.quiet = None, []      # the screen before the oldest action without a visible effect, and those actions

    def follows(self, verb, points=()):
        """Can the effect of this action be judged at all? False saves taking a picture."""
        if verb not in WATCHED or self.first is None: return False
        if not self.moving: return True
        if verb not in POINTED: return False  # the keys may well be for the part that moves
        near = {(int(x) // BLOCK + i, int(y) // BLOCK + j) for x, y in points for i in range(-3, 4) for j in range(-3, 4)}
        return not near & self.moving

    def before(self, name, verb, points, picture):
        """Called just before an action, with the screen as it is now."""
        if self.moving is None: self.moving = changed(self.first, picture)
        if self.moving is None or not self.follows(verb, points): return self.forget()
        if self.nothing(picture): self.quiet.append(name)
        else: self.base, self.quiet = picture, [name]

    def nothing(self, picture):
        """True when there are actions to judge and none of them has changed anything up to this picture."""
        if not self.quiet: return False
        now = changed(self.base, picture)
        return now is not None and not now - self.moving
