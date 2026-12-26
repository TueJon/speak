// The text so far, like subtitles: words stay where they are, and when the lines are full they roll up by one.
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';

const LINES = 3;
const KEEP = 14;       // lines that stay in the layout, a long dictation must not get slower
const SETTLE = 900;    // ms without a change after which words count as final
const ROLL = 220;

export const Caption = GObject.registerClass({
    Properties: {'extent': GObject.ParamSpec.double('extent', null, null, GObject.ParamFlags.READWRITE, 0, 10000, 0)},
}, class SpeakCaption extends St.Widget {
    _init() {
        super._init({style_class: 'speak-caption', clip_to_allocation: true, x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        this._label = new St.Label({style_class: 'speak-text'});
        this._label.clutter_text.set({line_wrap: true, line_wrap_mode: Pango.WrapMode.WORD_CHAR, ellipsize: Pango.EllipsizeMode.NONE});
        this.add_child(this._label);
        this._extent = 0;
        this.connect('destroy', () => {
            this._settle(false);
            if (this._again)
                GLib.source_remove(this._again);
        });
        this.clear();
    }

    get extent() {
        return this._extent;
    }

    set extent(value) {
        if (this._extent === value)
            return;
        this._extent = value;
        this.notify('extent');
        this.queue_relayout();
    }

    clear() {
        this._settle(false);
        this._text = this._firm = '';
        this._cut = 0;
        this._goal = this._height = 0;
        this.remove_all_transitions();
        this._label.remove_all_transitions();
        this._label.translation_y = 0;
        this._label.text = '';
        this.extent = 0;
    }

    get empty() {
        return !this._text;
    }

    say(text) {
        text = text.replace(/\s+/g, ' ').trim();
        if (text === this._text || !text)
            return;
        // What an update leaves unchanged is firm, up to the last whole word.
        let same = 0;
        while (same < text.length && text[same] === this._text[same])
            same++;
        this._firm = text.slice(0, same < text.length ? text.lastIndexOf(' ', same) + 1 : same);
        this._text = text;
        this._draw();
        this._settle(true);
    }

    /** All of it is final. */
    done() {
        this._settle(false);
        this._firm = this._text;
        if (this._text)
            this._draw(false);
    }

    _settle(on) {
        if (this._timer)
            GLib.source_remove(this._timer);
        this._timer = on ? GLib.timeout_add(GLib.PRIORITY_DEFAULT, SETTLE, () => {
            this._timer = 0;
            this._firm = this._text;
            this._draw();
            return GLib.SOURCE_REMOVE;
        }) : 0;
    }

    _draw(cursor = true) {
        // The word joiner keeps the cursor on the line of the last word.
        const safe = text => GLib.markup_escape_text(text, -1);
        const firm = this._firm.slice(this._cut), loose = this._text.slice(Math.max(this._cut, this._firm.length));
        const blue = this.get_theme_node().get_color('-speak-cursor');
        const hex = [blue.red, blue.green, blue.blue].map(v => v.toString(16).padStart(2, '0')).join('');
        this._label.clutter_text.set_markup(
            `${safe(firm)}<span alpha="55%">${safe(loose)}</span>${cursor ? `<span foreground="#${hex}">\u2060▎</span>` : ''}`);
        this._roll();
    }

    _roll() {
        const width = this._width;
        if (!width)
            return;
        const height = this._label.get_preferred_height(width)[1];
        const line = this._label.get_preferred_height(-1)[1];
        const lines = Math.round(height / line);
        const goal = Math.min(height, LINES * line);
        if (goal !== this._goal) {
            this._goal = goal;
            // The first line is simply there, further ones open.
            if (this._extent === 0)
                this.extent = goal;
            else
                this.ease_property('extent', goal, {duration: ROLL, mode: Clutter.AnimationMode.EASE_OUT_CUBIC});
        }
        if (this._height && height > this._height && height > LINES * line) {
            this._label.remove_all_transitions();
            this._label.translation_y = Math.min(height - this._height, line);
            this._label.ease({translation_y: 0, duration: ROLL, mode: Clutter.AnimationMode.EASE_OUT_CUBIC});
        }
        this._height = height;
        if (lines > KEEP) {
            // Cut at the start of a line, so that the lines below keep their words.
            const layout = this._label.clutter_text.get_layout().copy();
            layout.set_width(width * Pango.SCALE);
            const start = layout.get_line_readonly(Math.max(0, layout.get_line_count() - LINES - 2)).start_index;
            const shown = new TextEncoder().encode(this._text.slice(this._cut));
            this._cut += new TextDecoder().decode(shown.slice(0, start)).length;
            this._height = 0;
            if (start)
                this._draw();
        }
    }

    vfunc_get_preferred_height() {
        return [this._extent, this._extent];
    }

    vfunc_allocate(area) {
        this.set_allocation(area);
        const width = area.get_width(), height = this._label.get_preferred_height(width)[1];
        // Held at the bottom: the newest line is always in view. While it opens, at the top.
        const top = this._extent < this._goal ? Math.min(0, this._goal - height) : area.get_height() - height;
        if (width !== this._width) {
            // Only now it is known where the lines break.
            this._width = width;
            this._again ||= GLib.idle_add(GLib.PRIORITY_HIGH_IDLE, () => {
                this._again = 0;
                if (this._text)
                    this._roll();
                return GLib.SOURCE_REMOVE;
            });
        }
        this._label.allocate(new Clutter.ActorBox({x1: 0, y1: top, x2: width, y2: top + height}));
    }
});
