import logging
import os
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QMessageBox

# Importing these registers their QML types under com.cherryyeti.atmora.
from atmora import __version__, downloads, filelist, gamefiles, installer, instancemanager, launcher, loot, modlist, nexus, saves, scriptextender, updates  # noqa: F401
from atmora import i18n
from atmora import steam
from atmora.appconfig import read_setting
from atmora.launcher import STEAM_SESSION_ARGUMENT, current_steam_game, play_in_steam
from atmora.i18n import i18nc

APP_ID = "com.cherryyeti.atmora"
QML_MODULE = "com.cherryyeti.atmora"


def server_name() -> str:
    """Path of the local socket the running instance listens on, so a second
    launch (e.g. for an nxm:// link from the browser) hands its arguments over
    and exits."""
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.RuntimeLocation)
    return str(Path(runtime_dir) / f"{APP_ID}.socket")


def about_data() -> dict:
    """Application metadata in the shape Kirigami.AboutPage expects
    (what KAboutData provides for C++ apps)."""
    return {
        "displayName": i18nc("@title", "Atmora"),
        "productName": "atmora",
        "componentName": "atmora",
        "shortDescription": i18n.i18n("A KDE application"),
        "homepage": "",
        "bugAddress": "",
        "version": __version__,
        "otherText": "",
        "authors": [
            {
                "name": i18nc("@info:credit", "Jason Javandel"),
                "task": i18nc("@info:credit", "Developer"),
                "emailAddress": "",
                "webAddress": "",
                "ocsUsername": "",
            }
        ],
        "credits": [],
        "translators": [],
        "licenses": [
            {
                "name": "GNU General Public License v3.0 or later",
                "text": "This program is distributed under the terms of the GNU General Public License, version 3 or (at your option) any later version.",
                "spdx": "GPL-3.0-or-later",
            }
        ],
        "copyrightStatement": i18n.i18n("© 2026 Jason Javandel"),
        "desktopFileName": APP_ID,
    }


def forward_to_running_instance(urls: list[str]) -> bool:
    """Sends urls to an already running Atmora. Returns False if none runs."""
    socket = QLocalSocket()
    socket.connectToServer(server_name())
    if not socket.waitForConnected(500):
        return False
    # An empty message just asks the running instance to show itself.
    socket.write(("\n".join(urls) + "\n").encode())
    socket.waitForBytesWritten(1000)
    socket.disconnectFromServer()
    return True


def listen_for_other_instances(engine: QQmlApplicationEngine, handle_urls) -> QLocalServer:
    server = QLocalServer(engine)
    # Clears a socket left behind by a crashed instance.
    QLocalServer.removeServer(server_name())
    server.listen(server_name())

    def on_connection() -> None:
        socket = server.nextPendingConnection()

        def on_disconnected() -> None:
            urls = [line for line in socket.readAll().data().decode().splitlines() if line]
            socket.deleteLater()
            handle_urls(urls)
            for window in engine.rootObjects():
                if window.isVisible():
                    window.raise_()
                    window.requestActivate()

        socket.disconnected.connect(on_disconnected)

    server.newConnection.connect(on_connection)
    return server


# How long to wait for Steam to start when Atmora is opened while Steam is
# closed.
STEAM_START_TIMEOUT_MS = 120_000


def pending_links_file() -> Path:
    """nxm:// links received while Atmora handed over to Steam; the instance
    Steam opens downloads them."""
    data = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
    return Path(data) / "atmora/pending-nxm-links"


def take_pending_links() -> list[str]:
    try:
        links = pending_links_file().read_text(encoding="utf-8").split()
        pending_links_file().unlink()
    except OSError:
        return []
    return links


def hand_over_to_steam(app: QApplication, root: Path, edition: str, nxm_links: list[str]) -> int:
    """After onboarding, Atmora only runs inside a Steam session (opened with
    Play), so its programs run through Steam with the overlay and playtime.
    Started any other way, it asks Steam to start the game, which opens
    Atmora again through the compatibility tool, and exits."""
    if nxm_links:
        pending_links_file().parent.mkdir(parents=True, exist_ok=True)
        with pending_links_file().open("a", encoding="utf-8") as file:
            file.write("".join(link + "\n" for link in nxm_links))
    if play_in_steam(root, edition):
        return 0

    # Steam is not running: start it, then send the command once it listens.
    QDesktopServices.openUrl(QUrl(f"steam://rungameid/{steam.STEAM_APP_IDS[edition]}"))
    timer = QTimer()
    waited = 0

    def poll() -> None:
        nonlocal waited
        waited += timer.interval()
        if play_in_steam(root, edition):
            app.exit(0)
        elif waited >= STEAM_START_TIMEOUT_MS:
            timer.stop()
            QMessageBox.warning(
                None,
                i18n.i18nc("@title:window", "Atmora"),
                i18n.i18n("Atmora runs from Steam. Start Steam and press Play for Skyrim to open Atmora."),
            )
            app.exit(1)

    timer.timeout.connect(poll)
    timer.start(1000)
    return app.exec()


def main() -> None:
    # Goes to stderr, which ends up in the journal when Steam opens Atmora
    # (journalctl --user -u 'atmora-steam-*'). ATMORA_DEBUG=1 adds details.
    logging.basicConfig(
        level=logging.DEBUG if os.environ.get("ATMORA_DEBUG") else logging.INFO,
        format="%(asctime)s atmora.%(module)s %(levelname)s: %(message)s",
    )
    app = QApplication(sys.argv)
    nxm_links = [arg for arg in sys.argv[1:] if arg.lower().startswith("nxm://")]
    if forward_to_running_instance(nxm_links):
        return
    app.setApplicationName("atmora")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon.fromTheme(APP_ID))

    # Default to the Breeze-like desktop style unless the user overrides it.
    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        QQuickStyle.setStyle("org.kde.desktop")

    # Apply the language picked during onboarding, if any.
    i18n.set_language(read_setting("Language"))

    # Once set up, run only inside a Steam session. If Steam is not set up to
    # run Skyrim through Atmora (anymore), open normally so Atmora can show
    # what is wrong.
    if read_setting("OnboardingCompleted", "false") == "true" and STEAM_SESSION_ARGUMENT not in sys.argv:
        if game := current_steam_game():
            sys.exit(hand_over_to_steam(app, *game, nxm_links))

    engine = QQmlApplicationEngine()
    i18n.setup_localized_context(engine)
    engine.rootContext().setContextProperty("globalAboutData", about_data())
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parent / "qml/Main.qml")))
    if not engine.rootObjects():
        sys.exit(-1)

    download_manager = engine.singletonInstance(QML_MODULE, "Downloads")

    def handle_urls(urls: list[str]) -> None:
        for url in urls:
            download_manager.handleNxmLink(url)

    listen_for_other_instances(engine, handle_urls)
    handle_urls(take_pending_links() + nxm_links)

    sys.exit(app.exec())
