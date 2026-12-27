// The text so far. Every word is a piece of its own: it comes in softly, stays where it is, and leaves with
// its line when the lines roll up. A lit cursor glides behind the last word, brighter while you speak.
import Clutter from 'gi://Clutter';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';

import {clamp, Spring} from './motion.js';

export const LINES = 3, PITCH = 22;
const KEEP = 9;          // lines with pieces; older ones are gone, a long dictation must not get slower
const SETTLE = 0.9;      // seconds without a change after which words count as final
const FLOW = 0.045;      // seconds between two words of the same update
const LOOSE = 0.5;       // how bright a word is that may still change

const bytes = text => new TextEncoder().encode(text).length;

export const Caption = GObject.registerClass(class SpeakCaption extends St.Widget {
    /** @param width  where lines break, in logical pixels */
    _init(width) {
        super._init({style_class: 'speak-caption', layout_manager: new Clutter.FixedLayout()});
        this._max = width;
        // Never seen: it only knows the font and where the lines break.
        this._ruler = new St.Label({style_class: 'speak-text', opacity: 0});
        this._ruler.clutter_text.set({ellipsize: Pango.EllipsizeMode.NONE});
        this.add_child(this._ruler);
        this._cursor = new St.Widget({style_class: 'speak-cursor'});
        this.add_child(this._cursor);
        this._cx = new Spring(0, 0.24);
        this._cy = new Spring(0, 0.24);
        this._ca = new Spring(0, 0.25);
        this._glow = new Spring(0, 0.3);
        this._scroll = new Spring(0, 0.5);
        this._words = [];
        this._gone = [];
        this.clear();
    }

    clear() {
        [...this._words, ...this._gone].forEach(word => word.label.destroy());
        this._words = [];
        this._gone = [];
        this._dropped = this._quiet = this._sweep = 0;
        this._busy = this._sent = false;
        this.lines = 0;
        this.end = 0;
        this._line = 0;
        [this._cx, this._cy, this._ca, this._glow, this._scroll].forEach(spring => spring.jump(0));
        this._cursor.opacity = 0;
    }

    get empty() {
        return !this._words.length;
    }

    level(value) {
        this._glow.goal = value;
    }

    /** True if something changed. */
    say(text) {
        const next = text.split(/\s+/).filter(Boolean).slice(this._dropped);
        if (!next.length || (next.length === this._words.length && next.every((word, i) => word === this._words[i].text)))
            return false;
        this._quiet = 0;
        let changed = next.findIndex((word, i) => word !== this._words[i]?.text);
        if (changed < 0)
            changed = next.length;
        for (const word of this._words.splice(next.length)) {
            word.alpha.goal = 0;
            word.wait = 0;
            this._gone.push(word);
        }
        this._words.forEach((word, i) => {
            word.firm = i < changed;
            if (word.text === next[i])
                return;
            // Corrected in its place, with a short dip.
            word.text = word.label.text = next[i];
            word.alpha.value = Math.min(word.alpha.value, 0.25);
        });
        const fresh = next.slice(this._words.length);
        const flow = Math.min(FLOW, 0.32 / fresh.length);
        // The first word waits until "Listening" has made room.
        const late = this._words.length ? Math.max(0, ...this._words.map(word => word.wait)) : 0.13;
        fresh.forEach((part, i) => {
            const label = new St.Label({style_class: 'speak-text', text: part, opacity: 0});
            label.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
            this.add_child(label);
            this._words.push({
                text: part, label, firm: false, wait: late + i * flow, line: -1, shine: 0,
                alpha: new Spring(0, 0.4), rise: new Spring(7, 0.42), x: new Spring(0, 0.34), y: 0, width: 0,
            });
        });
        this._break();
        return true;
    }

    /** All of it is final; a light runs over it while Speak works. */
    work() {
        this._busy = true;
        this._sweep = -60;
        this._ca.goal = 0;
        this._words.forEach(word => { word.firm = true; });
    }

    /** The words leave for the text cursor of the app: up or down, the first ones first. */
    send(up) {
        this._sent = true;
        const flow = Math.min(0.012, 0.12 / this._words.length);
        this._words.forEach((word, i) => {
            word.wait = i * flow;
            word.alpha.tune(0.34);
            word.rise.tune(0.5);
            word.away = up ? -14 : 14;
        });
    }

    // Where the lines break -------------------------------------------------------
    _break() {
        const unit = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        this._ruler.text = this._words.map(word => word.text).join(' ');
        const layout = this._ruler.clutter_text.get_layout().copy();
        layout.set_ellipsize(Pango.EllipsizeMode.NONE);
        layout.set_wrap(Pango.WrapMode.WORD_CHAR);
        layout.set_width(this._max * unit * Pango.SCALE);
        let at = 0;
        for (const word of this._words) {
            const [line, x] = layout.index_to_line_x(at, false);
            at += bytes(word.text) + 1;
            word.width = word.label.get_preferred_width(-1)[1] / unit;
            const place = Math.round(x / Pango.SCALE / unit);
            if (word.line === line) {
                word.x.goal = place;
            } else {
                // Across lines it does not fly, it comes in anew.
                if (word.line >= 0)
                    word.alpha.value = 0;
                word.x.jump(place);
                word.line = line;
            }
            word.y = line * PITCH;
        }
        const last = this._words.at(-1);
        this.lines = last.line + 1;
        this.end = last.x.goal + last.width;
        this._scroll.goal = Math.max(0, this.lines - LINES) * PITCH;
    }

    /** Forget the lines that rolled out long ago. What is in view does not move. */
    _trim() {
        const first = this.lines - LINES - 2;
        const kept = this._words.findIndex(word => word.line >= first);
        if (first <= 0 || kept <= 0)
            return;
        this._words.splice(0, kept).forEach(word => word.label.destroy());
        this._dropped += kept;
        const shift = first * PITCH;
        for (const word of [...this._words, ...this._gone]) {
            word.line -= first;
            word.y -= shift;
        }
        this.lines -= first;
        this._line -= first;
        for (const spring of [this._scroll, this._cy]) {
            spring.value -= shift;
            spring.goal -= shift;
        }
    }

    /** @param room, depth  how much of the width and height is open at this moment */
    step(seconds, room, depth) {
        const unit = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        this._quiet += seconds;
        if (this._quiet > SETTLE)
            this._words.forEach(word => { word.firm = true; });
        this._scroll.step(seconds);
        if (this.lines > KEEP)
            this._trim();
        if (this._busy)
            this._sweep = this._sweep > this._max + 160 ? -120 : this._sweep + seconds * 420;

        let last = null;
        for (const word of [...this._words, ...this._gone]) {
            word.wait -= seconds;
            const leaving = word.alpha.goal === 0 && this._gone.includes(word);
            if (this._sent) {
                if (word.wait <= 0 && word.alpha.goal) {
                    word.alpha.goal = 0;
                    word.rise.goal = word.away;
                }
            } else if (word.wait <= 0 && !leaving) {
                last = word;
                word.alpha.goal = word.firm ? 1 : LOOSE;
                word.rise.goal = 0;
            }
            [word.alpha, word.rise, word.x].forEach(spring => spring.step(seconds));
            const y = word.y - this._scroll.value;
            let alpha = word.alpha.value * clamp(1 + y / (PITCH * 0.75));
            // The bubble opens for a word before the word shows, it never cuts one off.
            alpha *= clamp((room - word.x.value - word.width) / 14 + 1) * (this._sent ? clamp((depth - y - PITCH) / 8 + 1) : 1);
            if (this._busy)
                alpha *= 0.42 + 0.58 * Math.exp(-(((word.x.value + word.width / 2 + y - this._sweep) / 70) ** 2));
            word.label.opacity = Math.round(255 * clamp(alpha));
            word.label.translation_x = word.x.value * unit;
            word.label.translation_y = (y + word.rise.value) * unit;
        }
        this._gone = this._gone.filter(word => {
            if (word.alpha.value > 0.02)
                return true;
            word.label.destroy();
            return false;
        });

        if (last && !this._busy) {
            this._cx.goal = last.x.goal + last.width + 3;
            this._cy.goal = last.y;
            if (last.line !== this._line || this._ca.goal === 0) {
                // On a new line it does not cross the text, it lights up there.
                this._cx.jump(this._cx.goal);
                this._cy.jump(this._cy.goal);
                this._ca.value = 0;
                this._ca.goal = 1;
                this._line = last.line;
            }
        }
        [this._cx, this._cy, this._ca, this._glow].forEach(spring => spring.step(seconds));
        this._cursor.opacity = Math.round(255 * clamp(this._ca.value) * (0.62 + 0.38 * clamp(this._glow.value * 1.4)));
        this._cursor.translation_x = Math.min(this._cx.value, room - 6) * unit;
        this._cursor.translation_y = (this._cy.value - this._scroll.value + 2) * unit;
    }
});
