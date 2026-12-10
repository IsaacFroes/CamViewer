"""Closed-loop pointing: after "go to position", nudge the camera until the live picture lines
up with the position's reference picture.

The camera only understands "move at this speed" and "stop" (ContinuousMove), and its motors
slip, so the loop measures the error in the picture, sends a short pulse, measures again, and
learns how far one second of movement shifts the picture (per camera, saved between runs).

Video on a weak link can run seconds behind, so "the picture stopped changing" isn't proof that
a move is over: after each pulse the loop first waits to *see* the move, then for stillness.
"""
import statistics
import time

import numpy as np

from . import align

COARSE, FINE = 0.3, 0.1        # pulse speeds: big corrections, then small ones
FINE_BELOW = 0.5               # use the fine speed when a coarse pulse would be shorter than this
TOL_X, TOL_Y = 0.012, 0.016    # "lined up" = within ~1.2% of the picture width / 1.6% of its height
MAX_STEPS = 10
MAX_PULSE = 2.5                # seconds
MIN_PULSE = 0.08
DAMPING = 0.85                 # aim a little short: overshooting costs a full extra round trip
STILL = 0.004                  # two pictures closer than this (fraction) = no movement
MAX_LAG = 12.0                 # longest the video may take to show a move
FROZEN = 8.0                   # identical pictures for this long = the video has stalled
MIN_QUALITY = 0.45             # weaker matches are ignored (broken frames, night, wrong place)
AGREE = 0.012                  # readings of one position must agree within this
UNTRUSTED_PULSE = 0.12         # first pulse on an axis is a short probe (its speed is unknown)


class _Axis:
    """Learned response of one axis (pan or tilt) at one speed."""

    def __init__(self, gain: float, shortest: float = MIN_PULSE):
        self.gain = gain          # picture shift per second of raw + movement (signed)
        self.shortest = shortest  # shortest pulse that really moves the motor
        self.measured = False     # until it is, pulses stay short (the default gain is a guess)

    def learn(self, before: float, after: float, t: float):
        moved = after - before
        if abs(moved) < STILL:
            if abs(t) <= self.shortest * 1.01:
                self.shortest = min(0.6, self.shortest * 1.5)   # too short to turn the motor
            return
        seen = moved / t
        self.measured = True
        new = seen if (seen > 0) != (self.gain > 0) else 0.5 * self.gain + 0.5 * seen
        self.gain = max(0.005, min(3.0, abs(new))) * (1 if new > 0 else -1)


class Aligner:
    def __init__(self, ptz, grab, cam_id: str, flip_pan: bool, aborted=lambda: False,
                 sleep=time.sleep, now=time.monotonic, log=None, progress=None):
        """ptz: has move(pan, tilt, zoom) and stop(); grab(): the live picture (BGR array) or None."""
        self.ptz, self.grab, self.cam_id = ptz, grab, cam_id
        self.frozen = False
        self.aborted, self.sleep, self.now = aborted, sleep, now
        self.log = log or (lambda *_: None)
        # progress(stage, estimate or None, step, axis or None): stage is measure / move / wait
        self.progress = progress or (lambda *_: None)
        c = align.load_calib(cam_id)
        # +pan normally turns right, so the scene slides left (negative gain); "swap left and
        # right" cameras do the opposite. +tilt turns up, so the scene slides down (positive).
        gx = 0.2 if flip_pan else -0.2
        self.axes = {
            ("x", COARSE): _Axis(c.get("x_coarse", gx), c.get("x_coarse_min", MIN_PULSE)),
            ("x", FINE): _Axis(c.get("x_fine", gx / 3), c.get("x_fine_min", MIN_PULSE)),
            ("y", COARSE): _Axis(c.get("y_coarse", 0.2), c.get("y_coarse_min", MIN_PULSE)),
            ("y", FINE): _Axis(c.get("y_fine", 0.2 / 3), c.get("y_fine_min", MIN_PULSE)),
        }

    # -------------------------------------------------------------- helpers
    def _wait(self, seconds: float) -> bool:
        end = self.now() + seconds
        while self.now() < end:
            if self.aborted():
                return False
            self.sleep(min(0.1, end - self.now()))
        return True

    def _grab(self):
        for _ in range(3):
            f = self.grab()
            if f is not None:
                return f
            if not self._wait(0.5):
                return None
        return None

    def measure(self, ref, frame=None):
        """A trustworthy estimate of where the camera points, or None.

        Weak links deliver broken frames (smeared blocks) that can match the wrong place, so a
        position counts only when at least two of three readings agree."""
        es = []
        for i in range(3):
            f = frame if (i == 0 and frame is not None) else self._grab()
            if f is None:
                return None
            e = align.estimate(ref, f)
            if e.ok and e.quality >= MIN_QUALITY:
                es.append(e)
            if len(es) >= 2:
                a, b = es[-2], es[-1]
                if abs(a.dx - b.dx) < AGREE and abs(a.dy - b.dy) < AGREE:
                    return align.Estimate((a.dx + b.dx) / 2, (a.dy + b.dy) / 2,
                                          min(a.quality, b.quality), a.method)
            if i < 2 and not self._wait(0.5):
                return None
        if len(es) >= 2:   # three readings: take the middle one if two of them are close
            mx, my = statistics.median(e.dx for e in es), statistics.median(e.dy for e in es)
            close = [e for e in es if abs(e.dx - mx) < AGREE and abs(e.dy - my) < AGREE]
            if len(close) >= 2:
                return align.Estimate(mx, my, min(e.quality for e in close), close[0].method)
        return None

    def wait_still(self, settle: float = 1.0, timeout: float = 20.0):
        """The live picture once it stops changing."""
        if not self._wait(settle):
            return None
        end = self.now() + timeout
        prev, still = self._grab(), 0
        same_since = self.now()
        while prev is not None and self.now() < end:
            if not self._wait(0.6):
                return None
            cur = self._grab()
            if cur is None:
                return None
            if np.array_equal(prev, cur):
                # live video always has some noise: a byte-identical picture means it stalled
                if self.now() - same_since > FROZEN:
                    self.frozen = True
                    return None
                continue
            same_since = self.now()
            still = still + 1 if align.difference(prev, cur) < STILL else 0
            if still >= 2:
                return cur
            prev = cur
        return prev

    def wait_moved(self, before, expected: float):
        """Wait (up to MAX_LAG) until the video shows the move, then until it settles."""
        need = max(STILL * 1.5, 0.35 * expected)
        end = self.now() + MAX_LAG
        while self.now() < end:
            if not self._wait(0.5):
                return None
            cur = self._grab()
            if cur is None:
                return None
            if align.difference(before, cur) >= need:
                break
        return self.wait_still(settle=0.6)

    def _pulse(self, pan: float, tilt: float, seconds: float) -> bool:
        self.ptz.move(pan, tilt, 0.0)
        ok = self._wait(seconds)
        self.ptz.stop()
        return ok

    def _save(self):
        c = {}
        for (axis, speed), a in self.axes.items():
            name = f"{axis}_{'coarse' if speed == COARSE else 'fine'}"
            c[name], c[name + "_min"] = round(a.gain, 4), round(a.shortest, 3)
        align.save_calib(self.cam_id, c)

    def _tol(self, axis: str, base: float) -> float:
        """Tolerance for an axis: some motors can't take steps smaller than ~5% of the picture
        (this camera's tilt ignores the speed asked for), so "lined up" is the nearest it can get."""
        fine = self.axes[(axis, FINE)]
        if not fine.measured:
            return base
        return max(base, 0.55 * abs(fine.gain) * fine.shortest)

    def _plan(self, axis: str, err: float, tol: float):
        """(speed, signed seconds) of the pulse that should cancel err, or None if within tol."""
        if abs(err) < tol:
            return None
        speed = COARSE
        t = -err / self.axes[(axis, COARSE)].gain * DAMPING
        if abs(t) < FINE_BELOW:
            speed = FINE
            t = -err / self.axes[(axis, FINE)].gain * DAMPING
        a = self.axes[(axis, speed)]
        size = min(MAX_PULSE if a.measured else UNTRUSTED_PULSE, max(a.shortest, abs(t)))
        return speed, (size if t > 0 else -size)

    @staticmethod
    def _settled(errs: list[float], tol: float) -> bool:
        """Within tolerance now, or hopping across the target in small steps (sign flips twice
        while staying within 2.5x the tolerance): the best this motor can do."""
        if errs and abs(errs[-1]) < tol:
            return True
        last = errs[-3:]
        if len(last) < 3 or any(abs(x) > 2.5 * tol for x in last):
            return False
        return (last[0] > 0) != (last[1] > 0) and (last[1] > 0) != (last[2] > 0)

    # -------------------------------------------------------------- the loop
    def run(self, ref) -> tuple[str, int]:
        """Returns (result, pulses): aligned / no-picture / no-match / gave-up / aborted."""
        pulses = 0

        def stopped():
            if self.aborted():
                return "aborted", pulses
            return ("frozen" if self.frozen else "no-picture"), pulses

        self.progress("measure", None, 0, None)
        frame = self.wait_still()
        if frame is None:
            return stopped()
        e = self.measure(ref, frame)
        first = None
        flips: dict[str, list[float]] = {}
        for step in range(MAX_STEPS):
            self.log(f"step {step}: {e}")
            self.progress("measure", e, step, None)
            if e is None:
                return ("aborted" if self.aborted() else "no-match"), pulses
            tx_, ty_ = self._tol("x", TOL_X), self._tol("y", TOL_Y)
            size = max(abs(e.dx) / TOL_X, abs(e.dy) / TOL_Y)
            first = first or size
            if size > 2 * first + 4:          # getting worse: stop rather than wander off
                self._save()
                return "gave-up", pulses
            if abs(e.dx) < tx_ and abs(e.dy) < ty_:
                self._save()
                return "aligned", pulses
            # overshooting back and forth on an axis: the motor's smallest step is too big
            for axis, err in (("x", e.dx), ("y", e.dy)):
                hist = flips.setdefault(axis, [])
                hist.append(err)
            if all(self._settled(flips.get(ax, []), tol) for ax, tol in (("x", tx_), ("y", ty_))):
                self._save()
                return "aligned", pulses
            # one axis per step, the worse one first: each measurement then teaches one gain
            px, py = self._plan("x", e.dx, tx_), self._plan("y", e.dy, ty_)
            if px and (not py or abs(e.dx) / tx_ >= abs(e.dy) / ty_):
                axis, (speed, t), err = "x", px, e.dx
            else:
                axis, (speed, t), err = "y", py, e.dy
            v = speed if t > 0 else -speed
            self.progress("move", e, step, axis)
            if not self._pulse(v if axis == "x" else 0.0, v if axis == "y" else 0.0, abs(t)):
                return "aborted", pulses
            pulses += 1
            self.progress("wait", e, step, axis)
            expected = abs(self.axes[(axis, speed)].gain * t)
            frame = self.wait_moved(frame, expected)
            if frame is None:
                return stopped()
            e2 = self.measure(ref, frame)
            if e2 is not None:
                after = e2.dx if axis == "x" else e2.dy
                self.axes[(axis, speed)].learn(err, after, t)
            e = e2
        self._save()
        if e is not None and abs(e.dx) < self._tol("x", TOL_X) and abs(e.dy) < self._tol("y", TOL_Y):
            return "aligned", pulses
        return "gave-up", pulses
