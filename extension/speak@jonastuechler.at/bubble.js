// The bubble: one shape that turns into whatever the moment needs. It grows out of the text cursor, makes room
// for words, opens for a warning, and closes to a check mark. Small and quiet while all is well.
//
// It never takes the keyboard: the app with the text cursor must keep it for the paste.
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Graphene from 'gi://Graphene';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {Caption, LINES, PITCH} from './caption.js';
import {clamp, Clock, slowness, Spring} from './motion.js';
import {Wave} from './wave.js';

const GAP = 10;                 // between the text cursor and the bubble
const EDGE = 12;                // to the edge of the screen
const PAD = 15, TOP = 11;       // inside, left and right, above and below
const ROW = 22;                 // one line; with TOP it makes a pill of 44
const TEXT = 340;               // where live text breaks
const NOTE = 290;               // where a message breaks
const BUTTONS = 60;             // Discard and Stop
const WIDEST = PAD + 23 + 13 + TEXT + BUTTONS + 10 + PAD;
const HIGHEST = 2 * TOP + LINES * PITCH + 46;
const DONE = 620;               // ms; the pasted text itself is the news

const SILENT = {
    muted: ['Your microphone is muted', 'Unmute', 'unmute'],
    quiet: ['I can’t hear you', 'Sound settings', 'sound'],
};

/** A part of the bubble: it fades and glides to its place. */
class Part {
    constructor(actor, response = 0.3) {
        this.actor = actor;
        this.fits = false;
        this.alpha = new Spring(0, response);
        this.x = new Spring(0, 0.36);
        this.y = new Spring(0, 0.36);
        actor.opacity = 0;
        actor.visible = false;
    }

    /** Show it there. A part that was not there yet appears in its place, slightly below. */
    at(x, y, rise = 5) {
        if (this.alpha.goal === 0 && this.alpha.value < 0.05) {
            this.x.jump(x);
            this.y.jump(y + rise);
        }
        this.x.goal = x;
        this.y.goal = y;
        this.alpha.goal = 1;
        this.actor.visible = true;
    }

    gone() {
        this.alpha.goal = 0;
    }

    jumpOut() {
        this.alpha.jump(0);
        this.step(0, 1, 0);
    }

    /** @param room  the inner width at this moment: a part shows once the shape is open for it */
    step(seconds, unit, room) {
        [this.alpha, this.x, this.y].forEach(spring => spring.step(seconds));
        const alpha = clamp(this.alpha.value) * (this.fits ? clamp((room - this.x.value - this.actor.width / unit) / 12 + 1) : 1);
        this.actor.visible = alpha > 0.01 || this.alpha.goal > 0;
        this.actor.opacity = Math.round(255 * alpha);
        this.actor.translation_x = this.x.value * unit;
        this.actor.translation_y = this.y.value * unit;
    }
}

function button(icon, name, action, ...classes) {
    const widget = new St.Button({
        style_class: ['speak-round', ...classes].join(' '), accessible_name: name,
        child: new St.Icon({icon_name: icon, style_class: 'speak-icon'}),
    });
    widget.connect('clicked', action);
    return widget;
}

export class Bubble {
    /** @param actions  stop, discard, open, unmute, sound */
    constructor(actions) {
        this._unit = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        this._mode = 'none';     // record, work, sent, done, message
        this._reason = '';
        this._note = null;

        this._box = new St.Widget({
            style_class: 'speak-bubble', reactive: true, track_hover: true, visible: false, opacity: 0,
            layout_manager: new Clutter.FixedLayout(),
        });
        this._inside = new St.Widget({layout_manager: new Clutter.FixedLayout(), clip_to_allocation: true});
        this._box.add_child(this._inside);

        this._wave = new Wave();
        this._caption = new Caption(TEXT);
        this._hintLabel = new St.Label({style_class: 'speak-hint'});
        this._clockLabel = new St.Label({style_class: 'speak-clock', text: '0:00'});
        const buttons = new St.BoxLayout({style_class: 'speak-buttons'});
        buttons.add_child(button('window-close-symbolic', 'Discard', () => actions.discard()));
        buttons.add_child(button('object-select-symbolic', 'Stop and paste', () => actions.stop(), 'speak-primary'));

        this._noteIcon = new St.Icon({style_class: 'speak-note-icon'});
        this._noteText = new St.Label({style_class: 'speak-note-text'});
        this._noteText.clutter_text.set({line_wrap: true, line_wrap_mode: Pango.WrapMode.WORD_CHAR, ellipsize: Pango.EllipsizeMode.NONE});
        this._noteButton = new St.Button({style_class: 'speak-button'});
        this._noteButton.connect('clicked', () => {
            const {action} = this._note ?? {};
            if (action === 'unmute')
                this._write({icon: 'audio-input-microphone-symbolic', text: 'Microphone on, say it again'});
            else
                this._dismiss();
            actions[action]?.();
        });
        this._noteClose = button('window-close-symbolic', 'Close', () => this._dismiss());

        this._parts = {
            wave: new Part(this._wave), caption: new Part(this._caption, 0.2), hint: new Part(this._hintLabel, 0.17),
            clock: new Part(this._clockLabel), buttons: new Part(buttons, 0.24), icon: new Part(this._noteIcon),
            text: new Part(this._noteText), button: new Part(this._noteButton), close: new Part(this._noteClose),
        };
        ['buttons', 'button', 'close', 'clock'].forEach(name => { this._parts[name].fits = true; });
        Object.values(this._parts).forEach(part => this._inside.add_child(part.actor));

        this._show = new Spring(0, 0.38, 0.76);
        this._width = new Spring(44, 0.42, 0.9, 0.07);
        this._height = new Spring(44, 0.42, 0.9, 0.07);
        this._left = new Spring(0, 0.45);   // the text cursor
        this._top = new Spring(0, 0.45);
        this._align = 0;
        this._above = false;

        // The cursor that brings the text to the app, outside the bubble.
        this._spark = new St.Widget({style_class: 'speak-spark', visible: false, opacity: 0});
        this._flight = {x: new Spring(0, 0.4), y: new Spring(0, 0.46), height: new Spring(0, 0.4), alpha: new Spring(0, 0.2)};
        this._flying = false;

        this._box.connect('notify::hover', () => this._layout());
        Main.uiGroup.add_child(this._box);
        Main.uiGroup.add_child(this._spark);
        this._clock = new Clock(this._box, seconds => this._step(seconds));

        const settings = St.Settings.get();
        this._look = ['color-scheme', 'high-contrast'].map(name => settings.connect(`notify::${name}`, () => this._style()));
        this._style();
    }

    destroy() {
        this._look.forEach(id => St.Settings.get().disconnect(id));
        this._expire(0);
        this._clock.stop();
        this._box.destroy();
        this._spark.destroy();
        this._box = this._spark = null;
    }

    _style() {
        const settings = St.Settings.get();
        const set = (name, on) => on ? this._box.add_style_class_name(name) : this._box.remove_style_class_name(name);
        set('speak-light', settings.color_scheme === St.SystemColorScheme.PREFER_LIGHT);
        set('speak-contrast', settings.high_contrast);
    }

    // What happens --------------------------------------------------------------
    start(live) {
        this._expire(0);
        this._live = live;
        this._mode = 'record';
        this._reason = '';
        this._note = null;
        this._began = GLib.get_monotonic_time();
        this._unit = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        this._caption.clear();
        this._wave.reset(!live);
        this._hintLabel.text = 'Listening';
        if (this._show.value < 0.05)
            Object.values(this._parts).forEach(part => part.jumpOut());
        this._layout();
        this._measure = 2;
        // It appears with its content, the whole fades in as one.
        if (this._show.value < 0.05)
            Object.values(this._parts).filter(part => part.alpha.goal).forEach(part => part.alpha.jump(1));
        this._open();
    }

    level(value) {
        this._wave.level(value);
        this._caption.level(value);
    }

    say(text) {
        if (this._caption.say(text))
            this._layout();
    }

    /** `reason`: muted, quiet or nothing. */
    silent(reason) {
        if (reason === this._reason)
            return;
        this._reason = reason;
        const [text, label, action] = SILENT[reason] ?? [];
        this._wave.warning = Boolean(text);
        if (text)
            this._write({icon: 'microphone-disabled-symbolic', text, label, action, close: true, warn: true});
        else
            this._dismiss();
    }

    work() {
        if (this._mode === 'work' || this._mode === 'sent')
            return;
        this._mode = 'work';
        this._reason = '';
        this._note = null;
        this._wave.work();
        this._caption.work();
        this._hintLabel.text = 'Transcribing';
        this._layout();
    }

    /** The paste is on its way: the words leave towards the text cursor, and a lit cursor flies there. */
    send(caret) {
        if (this._mode !== 'work' || !caret)
            return;
        this._mode = 'sent';
        this._caption.send(!this._above);
        const unit = this._unit, words = this._parts.caption, scale = 0.7 + 0.3 * this._show.value;
        const tall = PITCH - 4;
        // From behind the last word, as far as the bubble is open.
        const inside = this._caption.empty ? this._width.value - PAD : Math.min(words.x.value + this._caption.end + 3, this._width.value - PAD);
        const x = this._left.value + inside * unit * scale;
        const y = this._top.value + (this._above ? -this._height.value : 0) * unit + (this._height.value - TOP - PITCH / 2 - tall / 2) * unit;
        // Only a short way: a cursor that crosses the screen would be a distraction.
        if (St.Settings.get().enable_animations && Math.hypot(caret.x - this._left.value, caret.y - this._top.value) < 420 * unit) {
            const {height, alpha} = this._flight;
            [[this._flight.x, x, caret.x], [this._flight.y, y, caret.y], [height, tall * unit, caret.height]].forEach(([spring, from, to]) => {
                spring.jump(from);
                spring.goal = to;
            });
            alpha.jump(0);
            alpha.goal = 1;
            this._flying = true;
        }
        this._layout();
    }

    _fly(seconds) {
        const {x, y, height, alpha} = this._flight;
        [x, y, height, alpha].forEach(spring => spring.step(seconds));
        // Arrived, it melts into the text cursor of the app.
        if (Math.abs(x.goal - x.value) < 3 && Math.abs(y.goal - y.value) < 3)
            alpha.goal = 0;
        if (alpha.goal === 0 && alpha.value < 0.02)
            this._flying = false;
        this._spark.visible = this._flying;
        this._spark.opacity = Math.round(255 * clamp(alpha.value));
        this._spark.set_size(2 * this._unit, height.value);
        this._spark.set_position(x.value, y.value);
    }

    /** `beside`: a recording goes on, so the message comes below it. */
    message(text, time, beside) {
        const pasted = text.startsWith('✓') && !text.startsWith('✓ On the clipboard');
        if (pasted && !beside) {
            this._mode = 'done';
            this._note = null;
            this._wave.check();
            this._layout();
            this._expire(DONE);
        } else {
            const problem = /not transcribed|failed|nothing heard|no audio|interrupted/i.test(text);
            const icon = text.startsWith('✓') ? 'edit-paste-symbolic' : text.startsWith('▶') ? 'media-playback-start-symbolic'
                : problem ? 'dialog-warning-symbolic' : 'dialog-information-symbolic';
            const open = /open speak/i.test(text);
            if (!beside)
                this._mode = 'message';
            this._write({
                icon, text: text.replace(/^[✓▶] /, ''), label: open ? 'Open Speak' : '', action: 'open',
                close: time > 3000 || problem, warn: problem,
            });
            this._expire(problem ? Math.max(time, 6000) : time);
        }
        this._open();
    }

    /** Speak is idle. A message that is still up stays for its time. */
    finish() {
        if (!this._timeout)
            this._close();
    }

    _write(note) {
        const swap = this._note && this._parts.text.alpha.value > 0.05;
        this._note = note;
        this._noteIcon.icon_name = note.icon;
        this._noteText.text = note.text;
        this._noteButton.label = note.label ?? '';
        this._noteIcon[note.warn ? 'add_style_class_name' : 'remove_style_class_name']('speak-warn');
        if (swap) {
            this._parts.text.alpha.value = this._parts.icon.alpha.value = 0;
        }
        this._measure = 2;
        this._layout();
    }

    _dismiss() {
        this._note = null;
        if (this._mode === 'message')
            this._close();
        else
            this._layout();
    }

    _expire(time) {
        if (this._timeout)
            GLib.source_remove(this._timeout);
        this._timeout = time ? GLib.timeout_add(GLib.PRIORITY_DEFAULT, time * slowness(), () => {
            this._timeout = 0;
            this._mode === 'record' || this._mode === 'work' || this._mode === 'sent' ? this._dismiss() : this._close();
            return GLib.SOURCE_REMOVE;
        }) : 0;
    }

    _open() {
        this._show.tune(0.38, 0.76);
        this._show.goal = 1;
        this._box.visible = true;
        this._clock.wake();
    }

    _close() {
        this._show.tune(0.3);
        this._show.goal = 0;
        this._clock.wake();
    }

    // Where everything goes ---------------------------------------------------------
    _size(actor, width = -1) {
        actor.set_size(-1, -1);
        const wide = Math.min(actor.get_preferred_width(-1)[1], width < 0 ? Infinity : width * this._unit);
        return [Math.ceil(wide / this._unit), Math.ceil(actor.get_preferred_height(wide)[1] / this._unit)];
    }

    /** Sets the goals; the springs do the rest. */
    _layout() {
        const {wave, caption, hint, clock, buttons, icon, text, button: action, close} = this._parts;
        let width = 0, bottom = TOP;
        const row = ['record', 'work', 'sent', 'done'].includes(this._mode);
        if (row) {
            const working = this._mode === 'record', sent = this._mode === 'sent', done = sent || this._mode === 'done';
            const lines = done ? 1 : clamp(this._caption.lines, 1, LINES);
            const height = lines * PITCH, middle = TOP + height / 2;
            let x = PAD + this._wave.goal;
            // The check mark closes to a circle.
            wave.at(done ? 10.5 : PAD, middle - 12, 0);
            const words = !this._caption.empty && !done;
            const said = !words && !done && (this._live || !working);
            if (words) {
                caption.at(x + 13, TOP, 0);
                // Room for the word that comes next, and never narrower than it was while listening.
                x += 13 + (this._caption.lines > 1 ? TEXT : clamp(this._caption.end + 34, this._size(this._hintLabel)[0], TEXT));
            } else if (!sent) {     // sent words leave one by one
                caption.gone();
            }
            if (said) {
                const [wide, tall] = this._size(this._hintLabel);
                hint.at(x + 13, middle - tall / 2, 0);
                x += 13 + wide;
            } else {
                hint.gone();
            }
            if (working && !this._live) {
                const [wide, tall] = this._size(this._clockLabel);
                clock.at(x + 14, middle - tall / 2, 0);
                x += 14 + Math.max(wide, 28);
            } else {
                clock.gone();
            }
            if (working && this._box.hover) {
                buttons.at(x + 10, middle - 14, 0);
                x += 10 + BUTTONS - 6;
            } else {
                buttons.gone();
            }
            width = done ? 2 * TOP + ROW : x + PAD;
            bottom += height;
        } else {
            [wave, caption, hint, clock, buttons].forEach(part => part.gone());
        }
        if (this._note) {
            const [wide, tall] = this._size(this._noteText, NOTE);
            const height = Math.max(tall, ROW), y = bottom + (row ? 12 : 0), middle = y + height / 2;
            let x = PAD;
            icon.at(x, middle - 8);
            x += 16 + 11;
            this._noteText.set_width(wide * this._unit);
            text.at(x, middle - tall / 2);
            x += wide;
            if (this._note.label) {
                const [w, h] = this._size(this._noteButton);
                action.at(x + 16, middle - h / 2);
                x += 16 + w;
            } else {
                action.gone();
            }
            if (this._note.close) {
                close.at(x + 6, middle - 14);
                x += 6 + 28 - 8;
            } else {
                close.gone();
            }
            width = Math.max(width, x + PAD);
            bottom = y + height;
        } else {
            [icon, text, action, close].forEach(part => part.gone());
        }
        // For the next word it opens quickly, into another shape it moves with more weight.
        const change = Math.abs(width - this._width.value);
        this._width.tune(change < 110 ? 0.3 : 0.42, 0.9, change < 110 ? 0.03 : 0.07);
        this._width.goal = Math.ceil(width);
        this._height.goal = Math.ceil(bottom + TOP);
        if (this._show.value < 0.05 && this._show.goal === 0) {
            this._width.jump(this._width.goal);
            this._height.jump(this._height.goal);
        }
        this._clock?.wake();
    }

    /** Below the text cursor, above it if there is no room, or at the bottom of the screen without one. */
    place(caret, area, fresh) {
        // From the stop press on it stays: the paste moves the text cursor, and nobody wants to look after it.
        if (!fresh && ['work', 'sent', 'done'].includes(this._mode))
            return;
        const unit = this._unit;
        let x, y;
        if (caret) {
            this._above = caret.y + caret.height + (GAP + HIGHEST) * unit > area.y + area.height;
            this._align = 0;
            x = clamp(caret.x - 18 * unit, area.x + EDGE * unit, Math.max(area.x + EDGE * unit, area.x + area.width - (WIDEST + EDGE) * unit));
            y = this._above ? caret.y - GAP * unit : caret.y + caret.height + GAP * unit;
        } else {
            this._above = true;
            this._align = 0.5;
            x = area.x + area.width / 2;
            y = area.y + area.height - 48 * unit;
        }
        const pivot = caret ? clamp((caret.x - x) / (120 * unit), 0, 0.5) : 0.5;
        this._box.pivot_point = new Graphene.Point({x: pivot, y: this._above ? 1 : 0});
        [this._left, this._top].forEach((spring, i) => {
            const goal = Math.round([x, y][i]);
            if (fresh || this._show.value < 0.05)
                spring.jump(goal);
            else
                spring.goal = goal;
        });
        this._clock.wake();
    }

    // Every picture -------------------------------------------------------------------
    _step(seconds) {
        const unit = this._unit;
        this._box.moved = (this._box.moved ?? 0) + seconds;     // read by tests/rig@speak
        [this._show, this._width, this._height, this._left, this._top].forEach(spring => spring.step(seconds));
        if (this._show.goal === 0 && this._show.value < 0.01) {
            this._show.jump(0);
            this._mode = 'none';
            this._box.visible = this._spark.visible = this._flying = false;
            return false;
        }
        if (this._mode === 'record') {
            const time = Math.floor((GLib.get_monotonic_time() - this._began) / 1e6 / slowness());
            const text = `${Math.floor(time / 60)}:${String(time % 60).padStart(2, '0')}`;
            if (this._clockLabel.text !== text)
                this._clockLabel.text = text;
        }
        // A text knows its real size only once it has been drawn.
        if (this._measure > 0 && this._measure-- > 0)
            this._layout();
        const width = this._width.value * unit, height = this._height.value * unit;
        this._box.set_size(width, height);
        this._inside.set_size(width, height);
        this._box.set_position(this._left.value - this._align * width, this._top.value - (this._above ? height : 0));
        if (this._flying)
            this._fly(seconds);
        const show = this._show.value;
        this._box.opacity = Math.round(255 * clamp(show * 1.5));
        this._box.set_scale(0.7 + 0.3 * show, 0.7 + 0.3 * show);
        this._wave.step(seconds);
        this._caption.step(seconds, this._width.value - this._parts.caption.x.value - 6, this._height.value - TOP);
        Object.values(this._parts).forEach(part => part.step(seconds, unit, this._width.value - 7));
        return true;
    }
}
