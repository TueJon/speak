// The bubble. Small and out of the way while all is well, with words and a button when something is wrong.
// It never takes the keyboard: the app with the text cursor must keep it for the paste.
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {Caption} from './caption.js';
import {Wave} from './wave.js';

const {CENTER, START, END} = Clutter.ActorAlign;
const OUT = Clutter.AnimationMode.EASE_OUT_CUBIC;
const GAP = 8;             // between the text cursor and the bubble
const ROOM = 150;          // the most height it needs
const EDGE = 12;
const MOVE = 160, SHOW = 140, HIDE = 180;
const DONE = 650;          // the pasted text itself is the news, so the check mark goes quickly

const SILENT = {
    muted: ['Your microphone is muted', 'Unmute', 'unmute'],
    quiet: ['I can’t hear you', 'Sound settings', 'sound'],
};

function button(icon, name, action, ...classes) {
    const widget = new St.Button({
        style_class: ['speak-round', ...classes].join(' '), accessible_name: name, y_align: CENTER,
        child: new St.Icon({icon_name: icon, style_class: 'speak-icon'}),
    });
    widget.connect('clicked', action);
    return widget;
}

function label(style_class) {
    const widget = new St.Label({style_class, y_align: CENTER, x_expand: true});
    widget.clutter_text.set({line_wrap: true, line_wrap_mode: Pango.WrapMode.WORD_CHAR, ellipsize: Pango.EllipsizeMode.NONE});
    return widget;
}

export class Bubble {
    /** @param actions  stop, discard, open, unmute, sound */
    constructor(actions) {
        this._actions = actions;
        this._reason = '';
        // Keeps its size, so that the bubble can grow up or down without a new place. Clicks go through it.
        this._frame = new St.Widget({layout_manager: new Clutter.BinLayout(), reactive: false, visible: false});
        this._box = new St.BoxLayout({
            style_class: 'speak-bubble', orientation: Clutter.Orientation.VERTICAL, reactive: true, track_hover: true,
            x_expand: true, y_expand: true, x_align: START, y_align: START, opacity: 0,
        });
        this._frame.add_child(this._box);

        this._row = new St.BoxLayout({style_class: 'speak-row'});
        this._wave = new Wave();
        this._caption = new Caption();
        this._hint = new St.Label({style_class: 'speak-hint', y_align: CENTER, x_expand: true});
        this._clock = new St.Label({style_class: 'speak-clock', x_align: END, x_expand: true, y_align: CENTER});
        // The clock and the buttons share one place, so nothing moves when the pointer comes.
        this._buttons = new St.BoxLayout({style_class: 'speak-buttons', x_align: END, x_expand: true, y_align: CENTER, opacity: 0});
        this._buttons.add_child(button('window-close-symbolic', 'Discard', () => actions.discard()));
        this._buttons.add_child(button('object-select-symbolic', 'Stop and paste', () => actions.stop(), 'speak-primary'));
        this._side = new St.Widget({layout_manager: new Clutter.BinLayout(), style_class: 'speak-side', y_align: CENTER});
        this._side.add_child(this._clock);
        this._side.add_child(this._buttons);
        [this._wave, this._caption, this._hint, this._side].forEach(part => this._row.add_child(part));

        this._note = new St.BoxLayout({style_class: 'speak-note', visible: false});
        this._noteIcon = new St.Icon({style_class: 'speak-note-icon', y_align: CENTER});
        this._noteText = label('speak-note-text');
        this._noteButton = new St.Button({style_class: 'speak-button', y_align: CENTER});
        this._noteButton.connect('clicked', () => {
            const action = this._noteAction;
            if (action === 'unmute')
                this._write('audio-input-microphone-symbolic', 'Microphone on, say it again', '', '', false);
            else
                this._dismiss();
            actions[action]?.();
        });
        this._noteClose = button('window-close-symbolic', 'Close', () => this._dismiss());
        [this._noteIcon, this._noteText, this._noteButton, this._noteClose].forEach(part => this._note.add_child(part));

        this._box.add_child(this._row);
        this._box.add_child(this._note);
        this._box.connect('notify::hover', () => this._hover());
        Main.layoutManager.addTopChrome(this._frame, {affectsStruts: false, trackFullscreen: false});

        const settings = St.Settings.get();
        this._look = ['color-scheme', 'high-contrast'].map(name => settings.connect(`notify::${name}`, () => this._style()));
        this._style();
    }

    destroy() {
        this._look.forEach(id => St.Settings.get().disconnect(id));
        this._tick(false);
        this._expire(0);
        this._frame.destroy();
        this._frame = null;
    }

    _style() {
        const settings = St.Settings.get();
        const set = (name, on) => on ? this._box.add_style_class_name(name) : this._box.remove_style_class_name(name);
        set('speak-light', settings.color_scheme === St.SystemColorScheme.PREFER_LIGHT);
        set('speak-contrast', settings.high_contrast);
    }

    // What happens ------------------------------------------------------------
    start(live) {
        this._expire(0);
        this._live = live;
        this._reason = this._dismissed = '';
        this._heard = false;
        this._note.hide();
        this._row.show();
        this._side.show();
        this._caption.clear();
        this._caption.hide();
        this._wave.show();
        this._wave.clear();
        this._wave.setMode(live ? 'meter' : 'history');
        this._hint.visible = live;
        this._hint.text = 'Listening…';
        // Beside a waveform the clock keeps to the right edge, whatever is written below.
        this._side.x_expand = !live;
        this._side.opacity = 255;
        this._mood('');
        this._size();
        this._began = GLib.get_monotonic_time();
        this._tick(true);
        this._show();
    }

    level(value) {
        this._wave.level(value);
    }

    say(text) {
        if (!text.trim())
            return;
        this._caption.show();
        this._hint.hide();
        this._size();
        this._caption.say(text);
    }

    /** `reason`: muted, quiet or nothing. */
    silent(reason) {
        if (reason === this._reason)
            return;
        this._reason = reason;
        const [text, action, name] = SILENT[reason] ?? [];
        if (text) {
            this._write('microphone-disabled-symbolic', text, action, name, true);
            this._mood('speak-warning');
        } else {
            this._note.hide();
            this._mood('');
        }
    }

    busy() {
        this._tick(false);
        this._reason = '';
        this._note.hide();
        this._mood('speak-busy');
        this._wave.setMode('busy');
        this._caption.done();
        // Text that is already there must not wrap anew, so the place of the clock stays.
        this._side.opacity = 0;
        this._side.visible = !this._caption.empty;
        if (this._caption.empty) {
            this._hint.text = 'Transcribing…';
            this._hint.show();
        }
    }

    /** `beside`: a recording goes on, so the message comes below it. */
    message(text, time, beside) {
        const done = text.startsWith('✓');
        if (!beside) {
            this._tick(false);
            this._row.hide();
            this._box.remove_style_class_name('speak-wide');
        }
        if (done && !text.startsWith('✓ On the clipboard')) {
            this._write('object-select-symbolic', 'Pasted', '', '', false);
            time = DONE;
        } else {
            const problem = /not transcribed|failed|nothing heard|no audio|interrupted/i.test(text);
            this._write(done ? 'edit-paste-symbolic' : text.startsWith('▶') ? 'media-playback-start-symbolic' : problem ? 'dialog-warning-symbolic' : 'dialog-information-symbolic',
                text.replace(/^[✓▶] /, ''), /open speak/i.test(text) ? 'Open Speak' : '', 'open', time > 3000 || problem);
            this._mood(problem ? 'speak-warning' : '');
            if (problem)
                time = Math.max(time, 6000);
        }
        if (done)
            this._mood('speak-done');
        this._expire(time);
        this._show();
    }

    /** Speak is idle. A message that is still up stays for its time. */
    finish() {
        this._tick(false);
        if (!this._timeout)
            this._hide();
    }

    // How it looks --------------------------------------------------------------
    _mood(name) {
        for (const other of ['speak-warning', 'speak-busy', 'speak-done'])
            this._box.remove_style_class_name(other);
        if (name)
            this._box.add_style_class_name(name);
    }

    _write(icon, text, action, name, close) {
        this._noteIcon.icon_name = icon;
        this._noteText.text = text;
        this._noteButton.label = action ?? '';
        this._noteButton.visible = Boolean(action);
        this._noteAction = name;
        this._noteClose.visible = close;
        this._note.show();
        this._note.opacity = 0;
        this._note.ease({opacity: 255, duration: SHOW, mode: OUT});
    }

    _dismiss() {
        this._note.hide();
        this._mood('');
        if (!this._row.visible)
            this._hide();
    }

    /** Live text needs a fixed width, or every word would move the bubble. */
    _size() {
        const wide = this._live && this._caption.visible;
        if (wide)
            this._box.add_style_class_name('speak-wide');
        else
            this._box.remove_style_class_name('speak-wide');
    }

    _hover() {
        const on = this._box.hover && this._row.visible;
        this._buttons.ease({opacity: on ? 255 : 0, duration: 100, mode: OUT});
        this._clock.ease({opacity: on ? 0 : 255, duration: 100, mode: OUT});
    }

    _tick(on) {
        if (this._second)
            GLib.source_remove(this._second);
        const write = () => {
            const seconds = Math.floor((GLib.get_monotonic_time() - this._began) / 1e6);
            this._clock.text = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
            return GLib.SOURCE_CONTINUE;
        };
        this._second = on ? GLib.timeout_add(GLib.PRIORITY_DEFAULT, 250, write) : 0;
        if (on)
            write();
    }

    _expire(time) {
        if (this._timeout)
            GLib.source_remove(this._timeout);
        this._timeout = time ? GLib.timeout_add(GLib.PRIORITY_DEFAULT, time, () => {
            this._timeout = 0;
            if (this._row.visible)
                this._dismiss();
            else
                this._hide();
            return GLib.SOURCE_REMOVE;
        }) : 0;
    }

    _show() {
        if (this._up)
            return;
        this._up = true;
        this._frame.show();
        this._box.remove_all_transitions();
        this._box.translation_y = this._above ? 6 : -6;
        this._box.ease({opacity: 255, translation_y: 0, duration: SHOW, mode: OUT});
    }

    _hide() {
        if (!this._up)
            return;
        this._up = false;
        this._box.ease({opacity: 0, duration: HIDE, mode: OUT, onComplete: () => this._frame?.hide()});
    }

    // Where it is ----------------------------------------------------------------
    /** Below the text cursor, above it if there is no room, or at the bottom of the screen without one. */
    place(caret, area, fresh) {
        const unit = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const room = ROOM * unit, gap = GAP * unit, edge = EDGE * unit;
        const width = Math.min(460 * unit, area.width - 2 * edge);
        let x, y;
        if (caret) {
            this._above = caret.y + caret.height + gap + room > area.y + area.height;
            x = Math.max(area.x + edge, Math.min(caret.x - 14 * unit, area.x + area.width - width - edge));
            y = this._above ? caret.y - gap - room : caret.y + caret.height + gap;
        } else {
            this._above = true;
            x = area.x + (area.width - width) / 2;
            y = area.y + area.height - room - 40 * unit;
        }
        this._box.y_align = this._above ? END : START;
        this._box.x_align = caret ? START : CENTER;
        this._frame.set_size(width, room);
        this._frame.remove_all_transitions();
        [x, y] = [Math.round(x), Math.round(y)];
        if (fresh || !this._up)
            this._frame.set_position(x, y);
        else
            this._frame.ease({x, y, duration: MOVE, mode: OUT});
    }
}
