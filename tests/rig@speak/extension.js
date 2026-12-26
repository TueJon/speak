// Only for tests/overlay_rig.sh: real clicks and keys, pictures, and where the parts of the bubble are.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const API = `<node><interface name="at.speak.Rig"><method name="Ready"/>
<method name="Shot"><arg type="s" direction="in"/><arg type="ai" direction="in"/></method>
<method name="Move"><arg type="d" direction="in"/><arg type="d" direction="in"/></method>
<method name="Tap"><arg type="d" direction="in"/><arg type="d" direction="in"/></method>
<method name="Type"><arg type="s" direction="in"/></method>
<method name="Track"><arg type="b" direction="in"/><arg type="s" direction="out"/></method>
<method name="Parts"><arg type="s" direction="out"/></method></interface></node>`;
const now = () => GLib.get_monotonic_time();

export default class Rig extends Extension {
    enable() {
        this._object = Gio.DBusExportedObject.wrapJSObject(API, this);
        this._object.export(Gio.DBus.session, '/at/speak/Rig');
        this._name = Gio.bus_own_name(Gio.BusType.SESSION, 'at.speak.Rig', 0, null, null, null);
        St.Settings.get().slow_down_factor = Number(GLib.getenv('RIG_SLOW')) || 1;
        const seat = Clutter.get_default_backend().get_default_seat();
        this._pointer = seat.create_virtual_device(Clutter.InputDeviceType.POINTER_DEVICE);
        this._keyboard = seat.create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
    }
    disable() { this._object.unexport(); Gio.bus_unown_name(this._name); }
    Ready() {
        Main.overview.hide();
        // Without a graphics card the Shell switches all animations off.
        const settings = St.Settings.get();
        for (let i = 0; i < 5 && !settings.enable_animations; i++)
            settings.uninhibit_animations();
        console.log(`rig@speak animations ${settings.enable_animations}`);
    }
    async ShotAsync([path, [x, y, width, height]], invocation) {
        const stream = Gio.File.new_for_path(path).replace(null, false, 0, null);
        const shot = new Shell.Screenshot();
        shot.screenshot_area(x, y, width, height, stream, (o, r) => {
            shot.screenshot_area_finish(r);
            stream.close(null);
            invocation.return_value(null);
        });
    }
    Move(x, y) { this._pointer.notify_absolute_motion(now(), x, y); }
    Tap(x, y) {
        this.Move(x, y);
        this._pointer.notify_button(now(), Clutter.BUTTON_PRIMARY, Clutter.ButtonState.PRESSED);
        this._pointer.notify_button(now(), Clutter.BUTTON_PRIMARY, Clutter.ButtonState.RELEASED);
    }
    Type(text) {
        for (const letter of text) {
            const symbol = letter === '\n' ? Clutter.KEY_Return : Clutter.unicode_to_keysym(letter.codePointAt(0));
            this._keyboard.notify_keyval(now(), symbol, Clutter.KeyState.PRESSED);
            this._keyboard.notify_keyval(now(), symbol, Clutter.KeyState.RELEASED);
        }
    }
    /** Between on and off: place, size and opacity of the bubble in every picture. */
    Track(on) {
        if (on) {
            this._track = [];
            // How long the bubble's own work takes in each picture.
            const speak = Main.extensionManager.lookup('speak@jonastuechler.at').stateObj, bubble = speak._bubble;
            const [step, say] = [bubble._step, bubble.say];
            const timed = work => (...args) => {
                const start = now(), result = work.apply(bubble, args);
                this._cost = (now() - start) / 1000;
                this._say = Math.max(this._say ?? 0, work === say ? this._cost : 0);
                return result;
            };
            [bubble._step, bubble.say] = [timed(step), timed(say)];
            this._paint = global.stage.connect('after-paint', () => {
                const box = Main.uiGroup.get_children().find(actor => actor.style_class?.includes('speak-bubble'));
                if (box?.visible)
                    this._track.push([box.moved * 1000, now() / 1000, box.x, box.y, box.width, box.height, box.opacity, box.scale_x, this._cost ?? 0]);
            });
            return '';
        }
        global.stage.disconnect(this._paint);
        return JSON.stringify(this._track);
    }
    Parts() {
        const out = {focus: global.display.focus_window?.title ?? ''};
        const visit = actor => {
            for (const name of [...actor.style_class?.split(' ') ?? [], actor.accessible_name ?? '']) {
                if (name && actor.mapped && !(name in out) && (name.startsWith('speak-') || actor.style_class?.includes('speak-'))) {
                    const area = actor.get_allocation_box();
                    out[name] = [...actor.get_transformed_position(), area.get_width(), area.get_height(), actor.text ?? actor.label ?? ''];
                }
            }
            actor.get_children().forEach(visit);
        };
        visit(Main.uiGroup);
        // The words of the caption in their order; the first label is only the ruler.
        const words = [];
        const collect = actor => {
            if (actor.style_class === 'speak-text')
                words.push(actor.text);
            actor.get_children().forEach(collect);
        };
        collect(Main.uiGroup);
        out.words = words.slice(1).join(' ');
        return JSON.stringify(out);
    }
}
