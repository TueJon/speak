// Speak in the Shell: one bubble at the text cursor that shows the microphone, the text and every message.
//
// It only watches the files that `speak` writes anyway, so dictation works the same without it. While it runs,
// the file "overlay" in the runtime folder tells speak, listen.py and the top-bar icon to stay quiet.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {Bubble} from './bubble.js';

const POLL = 40;            // ms between looks at the growing recording; ffmpeg writes every 43 ms
const HEADER = 78;          // ffmpeg's WAV header
const ACTIVE = ['starting', 'recording', 'transcribing'];

const path = (...parts) => GLib.build_filenamev(parts);
const SPEAK = path(GLib.get_home_dir(), '.local/bin/speak');

function read(file) {
    try {
        return new TextDecoder().decode(GLib.file_get_contents(file)[1]);
    } catch {
        return '';
    }
}

/** Where the text cursor is. Apps tell the Shell through the input method, on every move. */
class Caret {
    constructor(changed) {
        this._changed = changed;
        this._method = Main.inputMethod;
        this._id = this._method.connect('cursor-location-changed', (_m, rect) => {
            const window = global.display.focus_window;
            // Relative to the window, so that the place stays right when the window moves.
            const frame = window?.get_frame_rect();
            this._last = window && rect.get_height() > 0
                ? {window, x: rect.get_x() - frame.x, y: rect.get_y() - frame.y, height: rect.get_height()} : null;
            this._changed();
        });
        this._focus = global.display.connect('notify::focus-window', () => this._changed());
    }

    destroy() {
        this._method.disconnect(this._id);
        global.display.disconnect(this._focus);
        this._last = null;
    }

    /** {x, y, height} on the stage, or null if the app does not tell. */
    get place() {
        const window = global.display.focus_window;
        if (!window || this._last?.window !== window || !this._method.currentFocus)
            return null;
        const frame = window.get_frame_rect();
        const {x, y, height} = this._last;
        // A cursor that was scrolled out of the window is no place to show anything.
        if (x < 0 || y < 0 || x > frame.width || y > frame.height)
            return null;
        return {x: frame.x + x, y: frame.y + y, height};
    }
}

export default class Speak extends Extension {
    enable() {
        this._run = path(GLib.getenv('XDG_RUNTIME_DIR') ?? `/tmp/speak-${new Gio.Credentials().get_unix_user()}`, 'speak');
        this._wav = path(GLib.get_user_state_dir(), 'speak/recordings/current.wav');
        this._config = path(GLib.get_user_config_dir(), 'speak/config.json');
        GLib.mkdir_with_parents(this._run, 0o700);
        this._state = 'idle';
        this._message = read(path(this._run, 'message'));
        this._bubble = new Bubble({
            stop: () => this._speak(),
            discard: () => this._speak('cancel'),
            open: () => this._speak('app'),
            unmute: () => this._spawn('pactl', 'set-source-mute', this._microphone || '@DEFAULT_SOURCE@', '0'),
            sound: () => this._spawn('gnome-control-center', 'sound'),
        });
        this._caret = new Caret(() => this._place());
        try {
            this._monitor = Gio.File.new_for_path(this._run).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, null);
            this._monitor.set_rate_limit(0);
            this._monitor.connect('changed', () => this._later());
        } catch {
            // The user's file watches are used up (128 by default). Then look, as the top-bar icon does.
            this._look = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 150, () => {
                this._update();
                return GLib.SOURCE_CONTINUE;
            });
        }
        const pid = new Gio.Credentials().get_unix_pid();
        GLib.file_set_contents(path(this._run, 'overlay'), `${pid}\n`);
        this._update();
    }

    disable() {
        GLib.unlink(path(this._run, 'overlay'));
        this._monitor?.cancel();
        if (this._look)
            GLib.source_remove(this._look);
        this._caret.destroy();
        this._listen(false);
        if (this._soon)
            GLib.source_remove(this._soon);
        this._bubble.destroy();
        this._soon = this._look = this._monitor = this._caret = this._bubble = null;
    }

    _spawn(...command) {
        try {
            Gio.Subprocess.new(command, Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE);
        } catch (e) {
            console.warn(`Speak: ${e.message}`);
        }
    }

    _speak(...args) {
        this._spawn(SPEAK, ...args);
    }

    /** One look for all the files that change at the same moment. */
    _later() {
        this._soon ||= GLib.timeout_add(GLib.PRIORITY_DEFAULT, 10, () => {
            this._soon = 0;
            this._update();
            return GLib.SOURCE_REMOVE;
        });
    }

    _setting(name) {
        try {
            return JSON.parse(read(this._config) || '{}')[name] ?? '';
        } catch {
            return '';
        }
    }

    _update() {
        const state = read(path(this._run, 'state')).trim() || 'idle';
        const began = state !== this._state;
        this._state = state;
        if (began && (state === 'starting' || state === 'recording') && !this._stream) {
            this._live = this._setting('live') === 'on';
            this._wish = this._setting('overlay_place') || 'cursor';
            this._bubble.start(this._live);
            this._place(true);
        }
        this._listen(state === 'starting' || state === 'recording');
        if (this._live && ACTIVE.includes(state))
            this._bubble.say(read(path(this._run, 'live.txt')));

        const message = read(path(this._run, 'message'));
        const fresh = message !== this._message && message;
        this._message = message;
        const [reason, microphone] = read(path(this._run, 'silent')).split('\n');
        this._microphone = microphone;

        if (state === 'recording' || state === 'starting')
            this._bubble.silent(reason);
        else if (state === 'transcribing')
            this._bubble.work();
        const pasting = state === 'transcribing' && GLib.file_test(path(this._run, 'pasting'), GLib.FileTest.EXISTS);
        if (pasting && !this._pasting)
            this._bubble.send(this._wish === 'cursor' ? this._caret.place : null);
        this._pasting = pasting;
        if (fresh) {
            const [, time, ...text] = message.split('\n');
            this._bubble.message(text.join('\n').trim(), Number(time) || 3000, ACTIVE.includes(state) && state !== 'transcribing');
            this._place();
        } else if (!ACTIVE.includes(state)) {
            this._bubble.finish();
        }
    }

    // The place ----------------------------------------------------------------
    _place(fresh = false) {
        if (!this._bubble)
            return;
        const caret = this._wish === 'cursor' ? this._caret.place : null;
        const monitor = caret
            ? Main.layoutManager.monitors.find(m => caret.x >= m.x && caret.x < m.x + m.width && caret.y >= m.y && caret.y < m.y + m.height)
            : null;
        const index = monitor?.index ?? global.display.focus_window?.get_monitor() ?? Main.layoutManager.primaryIndex;
        const area = Main.layoutManager.getWorkAreaForMonitor(index < 0 ? Main.layoutManager.primaryIndex : index);
        this._bubble.place(monitor ? caret : null, area, fresh);
    }

    // The microphone -------------------------------------------------------------
    /** Reads what the recorder adds to the file. Nothing is kept, only its loudness is shown. */
    _listen(on) {
        if (Boolean(this._timer) === on)
            return;
        if (!on) {
            GLib.source_remove(this._timer);
            this._timer = 0;
            this._ended.cancel();
            this._stream?.close_async(GLib.PRIORITY_LOW, null, null);
            this._stream = null;
            return;
        }
        this._ended = new Gio.Cancellable();
        this._reading = false;
        this._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, POLL, () => {
            this._hear().catch(() => {});
            return GLib.SOURCE_CONTINUE;
        });
    }

    async _hear() {
        if (this._reading)
            return;
        this._reading = true;
        const ended = this._ended;
        try {
            if (!this._stream) {
                const stream = await new Promise((done, fail) => Gio.File.new_for_path(this._wav).read_async(
                    GLib.PRIORITY_DEFAULT, ended, (file, result) => {
                        try {
                            done(file.read_finish(result));
                        } catch (e) {
                            fail(e);
                        }
                    }));
                if (ended.is_cancelled())
                    return;
                this._stream = stream;
                this._stream.seek(HEADER, GLib.SeekType.SET, null);
            }
            const bytes = await new Promise((done, fail) => this._stream.read_bytes_async(
                64000, GLib.PRIORITY_DEFAULT, ended, (stream, result) => {
                    try {
                        done(stream.read_bytes_finish(result).toArray());
                    } catch (e) {
                        fail(e);
                    }
                }));
            const samples = new Int16Array(bytes.buffer, bytes.byteOffset, bytes.byteLength >> 1);
            if (!samples.length || ended.is_cancelled())
                return;
            let sum = 0;
            for (const sample of samples)
                sum += sample * sample;
            // Loudness as people hear it: a quiet room is 0, a loud voice 1.
            const decibel = 10 * Math.log10(sum / samples.length + 1);
            this._bubble?.level(Math.min(1, Math.max(0, (decibel - 42) / 28)));
        } finally {
            if (ended === this._ended)
                this._reading = false;
        }
    }
}
