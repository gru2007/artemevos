#!/usr/bin/env python3
"""artemevOS — Fortnite setup: Easy Anti-Cheat readiness, Secure Boot keys, Epic Games Launcher."""

import os
import subprocess
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core  # noqa: E402

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

APP_ID = "org.artemevos.Fortnite"
ICONS = {"ok": "object-select-symbolic", "fail": "dialog-error-symbolic", "warn": "dialog-warning-symbolic"}
CSS = {"ok": "success", "fail": "error", "warn": "warning"}


def run_async(argv, done):
    """Run argv without blocking the UI; done(returncode, output) on the main loop."""
    def work():
        try:
            res = subprocess.run(argv, capture_output=True, text=True)
            rc, out = res.returncode, (res.stdout + res.stderr).strip()
        except OSError as e:
            rc, out = 127, str(e)
        GLib.idle_add(done, rc, out)
    threading.Thread(target=work, daemon=True).start()


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Fortnite на artemevOS")
        self.set_default_size(760, 860)
        self.status = None
        self.downloading = False
        self.cancel = False

        self.toasts = Adw.ToastOverlay()
        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Проверить снова")
        self.refresh_btn.connect("clicked", lambda *_: self.refresh(rerun=True))
        header.pack_end(self.refresh_btn)
        view.add_top_bar(header)

        self.page = Adw.PreferencesPage()
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_child(self.page)
        view.set_content(scroller)
        self.toasts.set_child(view)
        self.set_content(self.toasts)

        # --- groups (rebuilt on refresh) ---
        self.g_launcher = Adw.PreferencesGroup(
            title="1. Epic Games Launcher",
            description="Официальный лаунчер Epic для Linux. Через него ставится и запускается Fortnite.")
        self.g_sb = Adw.PreferencesGroup(
            title="2. Secure Boot",
            description="Easy Anti-Cheat требует Secure Boot с ключом CachyOS — им подписаны ядро и загрузчик.")
        self.g_eac = Adw.PreferencesGroup(title="3. Готовность к Easy Anti-Cheat")
        self.g_howto = Adw.PreferencesGroup(title="Как играть")
        for g in (self.g_launcher, self.g_sb, self.g_eac, self.g_howto):
            self.page.add(g)
        self._rows = {g: [] for g in (self.g_launcher, self.g_eac, self.g_sb)}
        self.build_howto()
        self.refresh(rerun=True)

    # ---------------------------------------------------------------- helpers
    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=5))

    def clear(self, group):
        for r in self._rows[group]:
            group.remove(r)
        self._rows[group] = []

    def add(self, group, row):
        group.add(row)
        self._rows[group].append(row)
        return row

    def row(self, group, title, subtitle="", icon=None, state=None):
        r = Adw.ActionRow(title=GLib.markup_escape_text(title), subtitle=GLib.markup_escape_text(subtitle))
        r.set_subtitle_lines(4)
        if icon:
            img = Gtk.Image(icon_name=icon)
            if state:
                img.add_css_class(CSS[state])
            r.add_prefix(img)
        return self.add(group, r)

    def button(self, label, cb, suggested=False, destructive=False):
        b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
        if suggested:
            b.add_css_class("suggested-action")
        if destructive:
            b.add_css_class("destructive-action")
        b.connect("clicked", lambda *_: cb())
        return b

    def confirm(self, heading, body, action_label, cb, destructive=False):
        d = Adw.AlertDialog(heading=heading, body=body)
        d.add_response("cancel", "Отмена")
        d.add_response("go", action_label)
        d.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE if destructive
                                  else Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("cancel")
        d.connect("response", lambda _d, resp: cb() if resp == "go" else None)
        d.present(self)

    # ---------------------------------------------------------------- refresh
    def refresh(self, rerun=False):
        if rerun:
            self.refresh_btn.set_sensitive(False)
            run_async(["systemctl", "start", "artemevos-eac-status.service"], lambda rc, out: self._refreshed(rc, out))
        self.status = core.read_status()
        self.build_launcher()
        self.build_eac()
        self.build_sb()

    def _refreshed(self, rc, out):
        self.refresh_btn.set_sensitive(True)
        if rc != 0:
            self.toast("Проверка не запустилась: " + (out.splitlines()[-1] if out else "код %d" % rc))
        self.refresh()

    # ---------------------------------------------------------------- launcher
    def build_launcher(self):
        g = self.g_launcher
        self.clear(g)
        installed = core.launcher_installed()
        if self.downloading:
            r = self.row(g, "Скачиваю Epic Games Launcher…", core.LAUNCHER_URL.split("/")[-1],
                         icon="folder-download-symbolic")
            self.progress = Gtk.ProgressBar(valign=Gtk.Align.CENTER, hexpand=True, show_text=True)
            r.add_suffix(self.progress)
            r.add_suffix(self.button("Отмена", self.cancel_download))
            return
        if installed:
            r = self.row(g, "Установлен", core.launcher_path(), icon=ICONS["ok"], state="ok")
            r.add_suffix(self.button("Запустить", self.start_launcher, suggested=True))
            r2 = self.row(g, "Переустановить", "Скачать свежую версию с сайта Epic")
            r2.add_suffix(self.button("Скачать", self.install_launcher))
        else:
            r = self.row(g, "Не установлен", "Скачается с launcher.epicgames.com (~200 МБ), "
                         "в меню появится «Epic Games Launcher»", icon="folder-download-symbolic")
            r.add_suffix(self.button("Установить", self.install_launcher, suggested=True))

        present = installed and core.steam_shortcut_present()
        if not core.steam_userdata_dirs():
            self.row(g, "Ярлык в Steam", "Steam ещё не настроен: запустите его и войдите в аккаунт, "
                     "потом вернитесь сюда", icon="dialog-information-symbolic")
        elif present:
            self.row(g, "Ярлык в Steam добавлен", "В игровом режиме: Библиотека → Не из Steam → "
                     "Epic Games Launcher", icon=ICONS["ok"], state="ok")
        else:
            r = self.row(g, "Ярлык в Steam", "Чтобы запускать лаунчер (и Fortnite) из игрового режима",
                         icon="applications-games-symbolic")
            b = self.button("Добавить", self.add_to_steam)
            b.set_sensitive(installed)
            r.add_suffix(b)

    def install_launcher(self):
        if self.downloading:
            return
        self.downloading, self.cancel = True, False
        self.build_launcher()

        def progress(done, total):
            frac = done / total if total else 0
            GLib.idle_add(self._progress, frac, done, total)

        def work():
            try:
                core.install_launcher(progress, lambda: self.cancel)
                GLib.idle_add(self._installed, None)
            except Exception as e:  # noqa: BLE001 — shown to the user
                GLib.idle_add(self._installed, str(e))
        threading.Thread(target=work, daemon=True).start()

    def _progress(self, frac, done, total):
        if getattr(self, "progress", None):
            self.progress.set_fraction(frac)
            self.progress.set_text("%d / %d МБ" % (done >> 20, total >> 20) if total else "%d МБ" % (done >> 20))

    def _installed(self, err):
        self.downloading = False
        self.toast("Epic Games Launcher установлен" if not err else "Не удалось скачать: " + err)
        self.build_launcher()

    def cancel_download(self):
        self.cancel = True

    def start_launcher(self):
        try:
            subprocess.Popen([core.launcher_path()], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.toast("Запускаю Epic Games Launcher…")
        except OSError as e:
            self.toast("Не запустился: %s" % e)

    def add_to_steam(self):
        if core.steam_running():
            self.confirm("Steam запущен", "Steam перезапишет список ярлыков при выходе. Закройте Steam "
                         "(Steam → Выход) и нажмите «Добавить» ещё раз.", "Понятно", lambda: None)
            return
        try:
            res = core.add_steam_shortcut()
            n = sum(1 for _, s in res if s == "added")
            self.toast("Ярлык добавлен в Steam" if n else "Ярлык уже был в Steam")
        except Exception as e:  # noqa: BLE001
            self.toast("Не получилось: %s" % e)
        self.build_launcher()

    # ---------------------------------------------------------------- EAC
    def build_eac(self):
        g = self.g_eac
        self.clear(g)
        st = self.status
        if not st:
            g.set_description("")
            self.row(g, "Проверка ещё не запускалась", "Нажмите ⟳ вверху", icon="dialog-question-symbolic")
            return
        g.set_description(st.get("summary", ""))
        for c in st.get("checks", []):
            self.row(g, c.get("title", ""), c.get("hint", "") if c.get("state") != "ok" else "",
                     icon=ICONS.get(c.get("state"), "dialog-question-symbolic"), state=c.get("state"))

    # ---------------------------------------------------------------- Secure Boot
    def build_sb(self):
        g = self.g_sb
        self.clear(g)
        step = core.secure_boot_step(self.status)
        if step == "unknown":
            self.row(g, "Состояние неизвестно", "Сначала проверьте систему (⟳)")
        elif step == "enroll":
            r = self.row(g, "Записать ключи Secure Boot",
                         "Прошивка в режиме Setup Mode — artemevOS может сам записать ключи: ваши, Microsoft "
                         "(Windows продолжит загружаться) и CachyOS EAC CA. Потребуется пароль.",
                         icon="security-high-symbolic")
            r.add_suffix(self.button("Записать", self.enroll, suggested=True))
        elif step == "clear":
            r = self.row(g, "Сначала сбросьте ключи в BIOS",
                         "В прошивке записаны чужие ключи, добавить к ним CachyOS нельзя. В настройках "
                         "Secure Boot выберите «Delete/Clear all keys» или «Reset to Setup Mode», Secure Boot "
                         "оставьте выключенным, загрузите artemevOS и вернитесь сюда.",
                         icon="dialog-warning-symbolic", state="warn")
            r.add_suffix(self.button("Открыть BIOS", self.firmware))
        elif step == "enable":
            r = self.row(g, "Включите Secure Boot в BIOS",
                         "Ключи записаны. Перезагрузитесь в настройки прошивки, включите Secure Boot "
                         "(режим «Custom/User»), сохраните и загрузите artemevOS.",
                         icon="dialog-warning-symbolic", state="warn")
            r.add_suffix(self.button("Открыть BIOS", self.firmware, suggested=True))
        else:
            self.row(g, "Secure Boot включён, ключ CachyOS на месте", "", icon=ICONS["ok"], state="ok")

    def enroll(self):
        self.confirm(
            "Записать ключи Secure Boot?",
            "Будут записаны ваши собственные ключи, ключи Microsoft и CachyOS EAC CA.\n\n"
            "Если в Windows включён BitLocker, он один раз попросит ключ восстановления — "
            "найдите его заранее (account.microsoft.com/devices/recoverykey).",
            "Записать", self._enroll)

    def _enroll(self):
        self.toast("Записываю ключи…")
        run_async(["pkexec", "/usr/bin/artemevos-eac", "enroll", "--yes"], self._enrolled)

    def _enrolled(self, rc, out):
        last = out.strip().splitlines()[-3:] if out.strip() else []
        if rc == 0:
            self.confirm("Ключи записаны", "Теперь включите Secure Boot в настройках прошивки.\n\n" + "\n".join(last),
                         "Открыть BIOS", self.firmware)
        elif rc in (126, 127):
            self.toast("Отменено")
        else:
            self.confirm("Не получилось", "\n".join(last) or "код %d" % rc, "Понятно", lambda: None)
        self.refresh(rerun=True)

    def firmware(self):
        self.confirm("Перезагрузить в BIOS?", "Компьютер сразу перезагрузится в настройки прошивки. "
                     "Сохраните открытые файлы.", "Перезагрузить",
                     lambda: run_async(["systemctl", "reboot", "--firmware-setup"],
                                       lambda rc, out: self.toast(out or "Не получилось") if rc else None),
                     destructive=True)

    # ---------------------------------------------------------------- how-to
    def build_howto(self):
        g = self.g_howto
        steps = [
            ("Установите лаунчер и войдите", "В режиме «Рабочий стол»: кнопка выше, затем вход в аккаунт Epic "
             "и установка Fortnite из библиотеки."),
            ("Первый запуск — в рабочем столе", "Easy Anti-Cheat попросит установить свою службу и пароль "
             "администратора. В игровом режиме окно пароля не появится."),
            ("Дальше — откуда удобно", "Из GNOME или из игрового режима через ярлык «Epic Games Launcher» в Steam."),
            ("Чего нет на Linux", "Турниры Fortnite пока не поддерживаются Epic на Linux. Steam Deck не поддерживается."),
        ]
        for title, sub in steps:
            r = Adw.ActionRow(title=title, subtitle=sub)
            r.set_subtitle_lines(4)
            g.add(r)
        r = Adw.ActionRow(title="Подробнее", subtitle="/usr/share/artemevos/docs/fortnite.md")
        r.add_suffix(self.button("Открыть", lambda: Gio.AppInfo.launch_default_for_uri(
            "file:///usr/share/artemevos/docs/fortnite.md", None)))
        g.add(r)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self):
        win = self.props.active_window or Window(self)
        win.present()


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
