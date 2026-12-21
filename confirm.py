#!/usr/bin/python3
"""Ask before a long recording is transcribed: `confirm.py SECONDS` prints yes, local, later or discard.

A forgotten stop press must not cost money. No answer within ANSWER_SECONDS, a closed window or an error
mean "later": the recording is kept and nothing is sent.
"""
import sys

import transcribe as core

ANSWER_SECONDS = 300


def main():
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gio, GLib, Gtk

    seconds = float(sys.argv[1])
    plan, local = core.estimate(seconds), core.estimate(seconds, "local")
    answer = ["later"]
    app = Adw.Application(application_id="at.jonastuechler.Speak.Confirm", flags=Gio.ApplicationFlags.NON_UNIQUE)

    def activate(_):
        window = Adw.ApplicationWindow(application=app, title="Speak", default_width=420, resizable=False)

        def choose(what):
            answer[0] = what
            window.close()

        def button(label, what, style=None):
            made = Gtk.Button(label=label)
            made.add_css_class("pill")
            if style:
                made.add_css_class(style)
            made.connect("clicked", lambda *_: choose(what))
            buttons.append(made)
            return made

        page = Adw.StatusPage(icon_name="at.jonastuechler.Speak", title=f"Transcribe {core.duration(seconds)}?",
                              description=GLib.markup_escape_text(
                                  f"{core.describe(plan)}.\nThe recording is saved either way."))
        page.add_css_class("compact")
        buttons = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER)
        default = button("Transcribe", "yes", "suggested-action")
        if plan["provider"] != "local" and core.local_model_ready():
            wait = f", {core.about(local['wait'])}" if local["wait"] else ""
            button(f"On this PC (free{wait})", "local")
        button("Keep for later", "later")
        button("Discard recording", "discard", "destructive-action")
        page.set_child(buttons)
        view = Adw.ToolbarView(content=page)
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        window.set_content(view)
        window.set_default_widget(default)
        window.present()
        default.grab_focus()
        GLib.timeout_add_seconds(ANSWER_SECONDS, window.close)

    app.connect("activate", activate)
    app.run([])
    print(answer[0])


if __name__ == "__main__":
    main()
