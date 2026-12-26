// The microphone as bars. In live mode a small meter, otherwise the last seconds, so that pauses and
// words can be told apart and everyone sees at once that something arrives.
import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import St from 'gi://St';

const FRAME = 33;                       // ms between two pictures
const STEP = 80;                        // ms of sound in one bar of the history
const BAR = 3, GAP = 2;
const METER = [0.45, 0.8, 1, 0.7, 0.4]; // how far each bar of the meter goes out
const HISTORY = 36;

export const Wave = GObject.registerClass(class SpeakWave extends St.DrawingArea {
    _init() {
        super._init({style_class: 'speak-wave', y_align: Clutter.ActorAlign.CENTER});
        this._mode = 'meter';
        this._level = this._shown = this._peak = this._time = 0;
        this._bars = [];
        this.connect('destroy', () => this._run(false));
        this.connect('notify::mapped', () => this._run(this.mapped));
    }

    /** meter | history | busy */
    setMode(mode) {
        this._mode = mode;
        const unit = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const bars = mode === 'history' ? HISTORY : METER.length;
        this.set_width((bars * (BAR + GAP) - GAP) * unit);
        this._run(this.mapped);
        this.queue_repaint();
    }

    clear() {
        this._bars = [];
        this._level = this._shown = this._peak = 0;
        this._last = GLib.get_monotonic_time();
    }

    level(value) {
        this._level = value;
        this._peak = Math.max(this._peak, value);
    }

    _run(on) {
        if (Boolean(this._timer) === on)
            return;
        if (this._timer)
            GLib.source_remove(this._timer);
        this._last = GLib.get_monotonic_time();
        this._timer = on ? GLib.timeout_add(GLib.PRIORITY_DEFAULT, FRAME, () => {
            this._time += FRAME;
            // Up at once, down slowly: the eye reads it as a voice.
            this._shown = this._level > this._shown ? this._shown + (this._level - this._shown) * 0.6 : this._shown * 0.82;
            const now = GLib.get_monotonic_time();
            for (; now - this._last >= STEP * 1000; this._last += STEP * 1000) {
                this._bars.push(this._peak);
                this._peak = this._level;
                if (this._bars.length > HISTORY + 1)
                    this._bars.shift();
            }
            this.queue_repaint();
            return GLib.SOURCE_CONTINUE;
        }) : 0;
    }

    vfunc_repaint() {
        const cr = this.get_context();
        const [width, height] = this.get_surface_size();
        const unit = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const color = this.get_theme_node().get_foreground_color();
        const bar = (x, size, alpha) => {
            const tall = Math.max(BAR * unit, size * height) - BAR * unit;
            cr.setSourceRGBA(color.red / 255, color.green / 255, color.blue / 255, alpha * color.alpha / 255);
            cr.moveTo(x + BAR * unit / 2, (height - tall) / 2);
            cr.lineTo(x + BAR * unit / 2, (height + tall) / 2);
            cr.stroke();
        };
        cr.setLineWidth(BAR * unit);
        cr.setLineCap(Cairo.LineCap.ROUND);
        const pitch = (BAR + GAP) * unit;
        if (this._mode === 'history') {
            const slide = (GLib.get_monotonic_time() - this._last) / (STEP * 1000);
            cr.rectangle(0, 0, width, height);
            cr.clip();
            for (let i = 0; i <= HISTORY; i++) {
                const value = this._bars[this._bars.length - 1 - i];
                const x = width - pitch * (i + Math.min(1, slide)) - BAR * unit + pitch;
                bar(x, value ?? 0, value === undefined ? 0.25 : 1 - 0.65 * i / HISTORY);
            }
        } else {
            METER.forEach((share, i) => {
                const busy = 0.5 + 0.5 * Math.sin(this._time / 140 - i * 0.9);
                const wobble = 0.82 + 0.18 * Math.sin(this._time / 70 + i * 2.1);
                bar(i * pitch, this._mode === 'busy' ? 0.2 + 0.4 * busy : this._shown * share * wobble,
                    this._mode === 'busy' ? 0.35 + 0.65 * busy : 1);
            });
        }
        cr.$dispose();
    }
});
