// The sign at the left. One drawing that turns from one thing into the next: five bars that follow the
// voice, the last seconds as a waveform, bars that work, a check mark that is drawn.
import Cairo from 'cairo';
import GObject from 'gi://GObject';
import St from 'gi://St';

import {clamp, mix, Spring} from './motion.js';

const BAR = 3, PITCH = 5, HEIGHT = 24;
const SHARES = [0.5, 0.82, 1, 0.74, 0.46];  // how far each of the five bars goes out
const STEP = 0.085;                         // seconds of sound in one bar of the waveform
const COUNT = 34;
export const SMALL = SHARES.length * PITCH - (PITCH - BAR);
export const LARGE = COUNT * PITCH - (PITCH - BAR);

export const Wave = GObject.registerClass(class SpeakWave extends St.DrawingArea {
    _init() {
        super._init({style_class: 'speak-wave'});
        const unit = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        this.set_size((LARGE + 2) * unit, HEIGHT * unit);
        this._bars = SHARES.map((_, i) => new Spring(0, 0.2 + 0.02 * Math.abs(i - 2), 0.8));
        this._long = new Spring(0, 0.42);   // 0 five bars, 1 waveform
        this._check = new Spring(0, 0.42);  // how much of the check mark is drawn
        this._warn = new Spring(0, 0.4);
        this._busy = new Spring(0, 0.4);
        this.reset(false);
    }

    reset(long) {
        this._history = [];
        this._time = this._cut = this._peak = this._level = 0;
        this._long.jump(long ? 1 : 0);
        [this._check, this._warn, this._busy, ...this._bars].forEach(spring => spring.jump(0));
        this.queue_repaint();
    }

    level(value) {
        this._level = value;
        this._peak = Math.max(this._peak, value);
    }

    set warning(on) {
        this._warn.goal = on ? 1 : 0;
    }

    work() {
        this._busy.goal = 1;
        this._long.goal = this._warn.goal = 0;
    }

    check() {
        this._check.goal = 1;
        this._long.goal = this._warn.goal = this._busy.goal = 0;
    }

    /** Its width at this moment, in logical pixels. */
    get extent() {
        return mix(SMALL, LARGE, this._long.value);
    }

    get goal() {
        return mix(SMALL, LARGE, this._long.goal);
    }

    step(seconds) {
        this._time += seconds;
        for (; this._time - this._cut >= STEP; this._cut += STEP) {
            this._history.unshift(this._peak);
            this._peak = this._level;
            this._history.length = Math.min(this._history.length, COUNT + 2);
        }
        const busy = this._busy.goal;
        this._bars.forEach((spring, i) => {
            // A light sway, so that a held tone still looks alive.
            const sway = 0.86 + 0.14 * Math.sin(this._time * 13 + i * 2.1);
            const work = 0.16 + 0.5 * (0.5 + 0.5 * Math.sin(this._time * 6.2 - i * 0.85)) ** 2;
            spring.goal = busy ? work : this._check.goal ? 0 : this._level * SHARES[i] * sway;
            spring.step(seconds);
        });
        [this._long, this._check, this._warn, this._busy].forEach(spring => spring.step(seconds));
        this.queue_repaint();
    }

    vfunc_repaint() {
        const cr = this.get_context(), node = this.get_theme_node();
        const unit = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        cr.scale(unit, unit);
        cr.setLineCap(Cairo.LineCap.ROUND);
        cr.setLineJoin(Cairo.LineJoin.ROUND);
        const [voice, amber, green] = ['-speak-voice', '-speak-warn', '-speak-ok'].map(name => {
            const {red, green: g, blue} = node.get_color(name);
            return [red / 255, g / 255, blue / 255];
        });
        const warn = clamp(this._warn.value);
        const paint = (color, alpha) => cr.setSourceRGBA(...color, clamp(alpha));
        const tone = voice.map((v, i) => mix(v, amber[i], warn));
        const bar = (x, size, alpha) => {
            const tall = clamp(size) * (HEIGHT - 2 - BAR);
            paint(tone, alpha);
            cr.moveTo(x, (HEIGHT - tall) / 2);
            cr.lineTo(x, (HEIGHT + tall) / 2);
            cr.stroke();
        };
        cr.setLineWidth(BAR);

        const long = clamp(this._long.value), check = clamp(this._check.value);
        if (long > 0.01) {
            const width = this.extent, slide = (this._time - this._cut) / STEP;
            for (let i = 0; i <= COUNT; i++) {
                const x = width - BAR / 2 - (i - 1 + slide) * PITCH;
                if (x < BAR / 2 || x > width - BAR / 2 + 0.01)
                    continue;
                // It grows out at the right, and leaves at the left as a fading dot.
                const born = clamp((i - 1 + slide) / 1.6), old = clamp((x - BAR / 2) / (width * 0.45));
                const known = this._history[i] !== undefined;
                bar(x, (this._history[i] ?? 0) * (1 - (1 - born) ** 3),
                    long * (known ? 0.3 + 0.7 * old : 0.22) * clamp(born * 2) * clamp((x - 1) / 8));
            }
        }
        const small = (1 - long) * (1 - clamp(check * 2.2));
        if (small > 0.01)
            this._bars.forEach((spring, i) => bar(BAR / 2 + i * PITCH, spring.value, small));
        if (check > 0.01) {
            // The mark, drawn along its line.
            const points = [[5, 12.5], [9.8, 17.2], [18.4, 7.4]];
            const lengths = [Math.hypot(4.8, 4.7), Math.hypot(8.6, 9.8)];
            let left = clamp((check - 0.15) / 0.85) * (lengths[0] + lengths[1]);
            if (left > 0) {
                cr.setLineWidth(2.6);
                paint(green, check * 3);
                cr.moveTo(...points[0]);
                lengths.forEach((length, i) => {
                    if (left <= 0)
                        return;
                    const share = Math.min(1, left / length);
                    cr.lineTo(mix(points[i][0], points[i + 1][0], share), mix(points[i][1], points[i + 1][1], share));
                    left -= length;
                });
                cr.stroke();
            }
        }
        cr.$dispose();
    }
});
