# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A channel in the list of the Telegram tab."""

from collections.abc import Callable

from gi.repository import Adw, Gtk

from ..telegram.channels import ChannelProfile, describe_profile


class ChannelRow(Adw.ActionRow):
    """The channel's name and a line about what is saved from it. Pressing the row edits the channel; the buttons
    at its end save only this channel now, include it (or not) when Start is pressed, and remove it."""

    def __init__(
        self,
        profile: ChannelProfile,
        on_edit: Callable[[str], None],
        on_run: Callable[[str], None],
        on_enabled: Callable[[str, bool], None],
        on_remove: Callable[[str], None],
    ) -> None:
        super().__init__(title=profile.channel, subtitle=describe_profile(profile), activatable=True, use_markup=False,
                         subtitle_lines=2)
        self.profile_id = profile.id
        self.run_button = Gtk.Button(
            icon_name="media-playback-start-symbolic", tooltip_text="Save only this channel now",
            valign=Gtk.Align.CENTER, css_classes=["flat"],
        )
        self.switch = Gtk.Switch(
            active=profile.enabled, valign=Gtk.Align.CENTER, tooltip_text="Include this channel when Start is pressed",
        )
        self.remove_button = Gtk.Button(
            icon_name="user-trash-symbolic", tooltip_text="Remove this channel from the list",
            valign=Gtk.Align.CENTER, css_classes=["flat"],
        )
        for widget in (self.run_button, self.switch, self.remove_button):
            self.add_suffix(widget)
        self.connect("activated", lambda _row: on_edit(profile.id))
        self.run_button.connect("clicked", lambda _button: on_run(profile.id))
        self.switch.connect("notify::active", lambda switch, _param: on_enabled(profile.id, switch.get_active()))
        self.remove_button.connect("clicked", lambda _button: on_remove(profile.id))
