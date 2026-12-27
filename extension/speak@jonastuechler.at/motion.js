// Movement. Everything that moves is a spring: it keeps its speed when the goal changes on the way, so
// nothing ever starts, stops or turns with a jerk. One clock per bubble steps them once per picture.
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import St from 'gi://St';

export const clamp = (value, low = 0, high = 1) => Math.min(high, Math.max(low, value));
export const mix = (a, b, share) => a + (b - a) * share;
export const slowness = () => St.Settings.get().slow_down_factor || 1;

export class Spring {
    /**
     * @param value     where it rests
     * @param response  seconds of one swing: how quick it is
     * @param damping   1 arrives without overshoot, below that it swings a little
     * @param ease      seconds in which it gathers speed; for large shapes, which must not dart off
     */
    constructor(value = 0, response = 0.36, damping = 1, ease = 0) {
        this.value = this.goal = this._aim = value;
        this._ease = ease;
        this.speed = 0;
        this.tune(response, damping);
    }

    tune(response, damping = 1, ease = this._ease) {
        this._ease = ease;
        const omega = 2 * Math.PI / response;
        this._pull = omega * omega;
        this._drag = 2 * damping * omega;
        return this;
    }

    jump(value) {
        this.value = this.goal = this._aim = value;
        this.speed = 0;
    }

    get resting() {
        return this.value === this.goal && this.speed === 0;
    }

    step(seconds) {
        if (this.resting)
            return false;
        if (!St.Settings.get().enable_animations) {
            this.jump(this.goal);
            return true;
        }
        for (let left = seconds; left > 0; left -= 0.002) {
            const dt = Math.min(left, 0.002);
            this._aim = this._ease ? this._aim + (this.goal - this._aim) * dt / this._ease : this.goal;
            this.speed += (this._pull * (this._aim - this.value) - this._drag * this.speed) * dt;
            this.value += this.speed * dt;
        }
        if (Math.abs(this.goal - this.value) < 0.002 && Math.abs(this.speed) < 0.02)
            this.jump(this.goal);
        return true;
    }
}

/** Calls `step(seconds)` for every picture of the monitor the actor is on, until it returns false. */
export class Clock {
    constructor(actor, step) {
        this._line = new Clutter.Timeline({actor, duration: 1000, repeat_count: -1});
        this._line.connect('new-frame', () => {
            const now = GLib.get_monotonic_time();
            // A late picture shows where things are by then, or a slow moment would look like a stutter. Only
            // after a real standstill it goes on from where it was.
            const seconds = Math.min(0.1, (now - this._last) / 1e6) / slowness();
            this._last = now;
            if (!step(seconds))
                this.stop();
        });
    }

    wake() {
        if (this._line.is_playing())
            return;
        this._last = GLib.get_monotonic_time();
        this._line.start();
    }

    stop() {
        this._line.stop();
    }
}
