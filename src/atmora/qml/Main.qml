import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import com.cherryyeti.atmora

Kirigami.ApplicationWindow {
    id: root

    // Set by main.py, in the shape KAboutData provides to C++ apps.
    readonly property var aboutData: globalAboutData

    title: ModList.instance.length > 0 ? i18nc("@title:window %1 is the instance name", "Atmora – %1", ModList.instance) : i18nc("@title:window", "Atmora")
    width: Kirigami.Units.gridUnit * 60
    height: Kirigami.Units.gridUnit * 36
    minimumWidth: Kirigami.Units.gridUnit * 36
    minimumHeight: Kirigami.Units.gridUnit * 24

    // Hidden while first-run setup runs; after it, Atmora closes and is opened
    // again from Steam.
    visible: AppConfig.onboardingCompleted && !onboarding.setupComplete && !onboarding.visible

    Onboarding {
        id: onboarding
        onFinished: {
            AppConfig.onboardingCompleted = true;
            GameLauncher.refresh();
            ModList.refresh();
        }
    }

    // text with the characters that are markup in rich text escaped.
    function escaped(text) {
        return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    }

    Component.onCompleted: {
        if (!AppConfig.onboardingCompleted) {
            onboarding.start();
        }
    }

    globalDrawer: Kirigami.GlobalDrawer {
        isMenu: true
        actions: [
            Kirigami.Action {
                text: i18nc("@action:inmenu", "Executables…")
                icon.name: "system-run"
                onTriggered: executablesDialog.open()
            },
            Kirigami.Action {
                text: i18nc("@action:inmenu", "Edit INI Files…")
                icon.name: "document-edit"
                onTriggered: iniEditorDialog.open()
            },
            Kirigami.Action {
                text: i18nc("@action:inmenu", "Backups…")
                icon.name: "backup"
                onTriggered: backupsDialog.open()
            },
            Kirigami.Action {
                text: i18nc("@action:inmenu", "Nexus Mods Account…")
                icon.name: "internet-services"
                onTriggered: nexusDialog.open()
            },
            Kirigami.Action {
                text: i18n("About Atmora")
                icon.name: "help-about"
                onTriggered: root.pageStack.pushDialogLayer(aboutPage)
            },
            Kirigami.Action {
                text: i18n("Quit")
                icon.name: "application-exit"
                shortcut: StandardKey.Quit
                onTriggered: Qt.quit()
            }
        ]
    }

    Component {
        id: aboutPage
        Kirigami.AboutPage {
            aboutData: root.aboutData
        }
    }

    // Programs from mods (BodySlide, FNIS) are offered while their mod is
    // installed and enabled.
    Connections {
        target: ModList
        function onChanged() {
            GameLauncher.refreshTargets();
        }
    }

    Connections {
        target: GameLauncher
        function onRunFailed(error) {
            runMessage.type = Kirigami.MessageType.Error;
            runMessage.text = error;
        }
        // A program exited: show the loose files it created.
        function onStateChanged() {
            if (GameLauncher.state === "idle") {
                ModList.refresh();
            }
        }
        function onPluginsFailed(text) {
            runMessage.type = Kirigami.MessageType.Warning;
            runMessage.text = text;
        }
        function onNotice(text) {
            runMessage.type = Kirigami.MessageType.Information;
            runMessage.text = text;
        }
    }

    InstallDialog {
    }

    FilesDialog {
        id: filesDialog
    }

    ExecutablesDialog {
        id: executablesDialog
    }

    IniEditorDialog {
        id: iniEditorDialog
    }

    BackupsDialog {
        id: backupsDialog
        onRestored: {
            ModList.refresh();
            installMessage.type = Kirigami.MessageType.Positive;
            installMessage.text = i18n("Restored the mod list and load order.");
        }
    }

    // Archives dropped onto the window are added to Downloads and installed
    // one after another, as in Mod Organizer 2.
    property var installQueue: []

    function installNext() {
        if (installQueue.length > 0 && Installer.state === "idle") {
            const next = installQueue[0];
            installQueue = installQueue.slice(1);
            Installer.install(next);
        }
    }

    DropArea {
        anchors.fill: parent
        // Above the page, so the hint shows over it.
        z: 1000
        onEntered: drag => drag.accepted = drag.hasUrls
        onDropped: drop => {
            for (const url of drop.urls) {
                Downloads.addArchiveToInstall(url.toString());
            }
            drop.acceptProposedAction();
        }

        // Shows that dropping installs.
        Rectangle {
            anchors.fill: parent
            visible: parent.containsDrag
            color: Qt.alpha(Kirigami.Theme.highlightColor, 0.15)
            border.color: Kirigami.Theme.highlightColor
            border.width: 2
            z: 100

            Kirigami.PlaceholderMessage {
                anchors.centerIn: parent
                icon.name: "run-install"
                text: i18n("Drop archives to install them")
            }
        }
    }

    Connections {
        target: Downloads
        function onReadyToInstall(path) {
            root.installQueue = root.installQueue.concat([path]);
            root.installNext();
        }
    }

    Connections {
        target: Installer
        function onChanged() {
            root.installNext();
        }
    }

    // Turns the loose files into a regular mod, so they can be disabled,
    // reordered or kept apart per program.
    Kirigami.Dialog {
        id: overwriteModDialog

        title: i18nc("@title:window", "Create Mod from Loose Files")
        preferredWidth: Kirigami.Units.gridUnit * 24
        padding: Kirigami.Units.largeSpacing
        standardButtons: Kirigami.Dialog.NoButton
        customFooterActions: [
            Kirigami.Action {
                text: i18nc("@action:button", "Create Mod")
                icon.name: "list-add"
                enabled: overwriteModName.text.trim().length > 0
                onTriggered: {
                    const error = Installer.createModFromOverwrite(overwriteModName.text);
                    installMessage.type = error.length > 0 ? Kirigami.MessageType.Error : Kirigami.MessageType.Positive;
                    installMessage.text = error.length > 0 ? error : i18n("Created the mod %1 from the loose files.", overwriteModName.text.trim());
                    ModList.refresh();
                    overwriteModDialog.close();
                }
            },
            Kirigami.Action {
                text: i18nc("@action:button", "Cancel")
                icon.name: "dialog-cancel"
                onTriggered: overwriteModDialog.close()
            }
        ]

        ColumnLayout {
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: i18n("The loose files move into a new mod with the highest priority, for example \"FNIS Output\".")
            }
            Controls.TextField {
                id: overwriteModName
                Layout.fillWidth: true
                placeholderText: i18nc("@info:placeholder", "Mod name")
            }
        }
    }

    Kirigami.PromptDialog {
        id: clearOverwriteDialog

        title: i18nc("@title:window", "Clear Loose Files")
        subtitle: i18n("Move all loose files in the overwrite folder to the trash? Programs such as FNIS create them again when run.")
        standardButtons: Kirigami.Dialog.NoButton
        customFooterActions: [
            Kirigami.Action {
                text: i18nc("@action:button", "Move to Trash")
                icon.name: "edit-delete"
                onTriggered: {
                    installMessage.type = Kirigami.MessageType.Error;
                    installMessage.text = Installer.clearOverwrite();
                    ModList.refresh();
                    clearOverwriteDialog.close();
                }
            },
            Kirigami.Action {
                text: i18nc("@action:button", "Cancel")
                icon.name: "dialog-cancel"
                onTriggered: clearOverwriteDialog.close()
            }
        ]
    }

    Kirigami.PromptDialog {
        id: deleteArchiveDialog

        property string archivePath
        property string archiveName

        title: i18nc("@title:window", "Delete Archive")
        subtitle: i18n("Move %1 to the trash? Mods installed from it stay installed.", archiveName)
        standardButtons: Kirigami.Dialog.NoButton
        customFooterActions: [
            Kirigami.Action {
                text: i18nc("@action:button", "Move to Trash")
                icon.name: "edit-delete"
                onTriggered: {
                    installMessage.type = Kirigami.MessageType.Error;
                    installMessage.text = Downloads.deleteArchive(deleteArchiveDialog.archivePath);
                    deleteArchiveDialog.close();
                }
            },
            Kirigami.Action {
                text: i18nc("@action:button", "Cancel")
                icon.name: "dialog-cancel"
                onTriggered: deleteArchiveDialog.close()
            }
        ]
    }

    // Uninstalling deletes the mod's folder, so it is confirmed first.
    Kirigami.PromptDialog {
        id: uninstallDialog

        property var modNames: []

        title: i18ncp("@title:window", "Uninstall Mod", "Uninstall Mods", modNames.length)
        subtitle: i18np("Uninstall %2? Its folder is deleted, including any changes made to its files. Its archive stays in Downloads, so it can be installed again.",
                        "Uninstall these %1 mods? Their folders are deleted, including any changes made to their files. Their archives stay in Downloads, so they can be installed again.<br>%2",
                        modNames.length, modNames.join(", "))
        standardButtons: Kirigami.Dialog.NoButton
        customFooterActions: [
            Kirigami.Action {
                text: i18nc("@action:button", "Uninstall")
                icon.name: "edit-delete"
                onTriggered: {
                    Installer.uninstallMany(uninstallDialog.modNames);
                    uninstallDialog.close();
                }
            },
            Kirigami.Action {
                text: i18nc("@action:button", "Cancel")
                icon.name: "dialog-cancel"
                onTriggered: uninstallDialog.close()
            }
        ]
    }

    Connections {
        target: Loot
        function onFinished(error) {
            installMessage.type = error.length > 0 ? Kirigami.MessageType.Error : Kirigami.MessageType.Positive;
            installMessage.text = error.length > 0 ? error : i18n("LOOT sorted the load order.");
            ModList.refresh();
        }
    }

    Connections {
        target: ModUpdates
        function onFinished(message) {
            installMessage.type = Kirigami.MessageType.Information;
            installMessage.text = message;
            ModList.refresh();
        }
    }

    Connections {
        target: Installer
        function onFinished(archivePath, archiveName, error) {
            installMessage.type = error.length > 0 ? Kirigami.MessageType.Error : Kirigami.MessageType.Positive;
            installMessage.text = error.length > 0 ? error : i18n("Installed %1.", archiveName);
            ModList.refresh();
            Downloads.refreshAll();
        }
        function onUninstalled(modName, archivePath, error) {
            installMessage.type = error.length > 0 ? Kirigami.MessageType.Error : Kirigami.MessageType.Positive;
            installMessage.text = error.length > 0 ? error : i18n("Uninstalled %1.", modName);
            ModList.refresh();
            Downloads.refreshAll();
        }
    }

    // Like Mod Organizer 2's lock: shown while a program started with Run is
    // starting or running, since changing mods meanwhile would affect it.
    Kirigami.Dialog {
        id: lockDialog
        objectName: "lockDialog"

        visible: GameLauncher.state !== "idle"
        title: GameLauncher.state === "running" ? i18nc("@title:window", "Locked") : i18nc("@title:window", "Starting")
        modal: true
        closePolicy: Controls.Popup.NoAutoClose
        showCloseButton: false
        preferredWidth: Kirigami.Units.gridUnit * 22
        padding: Kirigami.Units.largeSpacing

        customFooterActions: [
            Kirigami.Action {
                text: i18nc("@action:button", "Unlock")
                icon.name: "unlock"
                onTriggered: GameLauncher.unlock()
            }
        ]

        RowLayout {
            spacing: Kirigami.Units.largeSpacing

            Controls.BusyIndicator {
                running: lockDialog.visible
            }
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: GameLauncher.state === "running" ? i18n("%1 is running. Atmora is locked until it exits.", GameLauncher.runningName)
                    : GameLauncher.state === "mounting" ? i18n("Mounting the mods in the game folder…")
                    : i18n("Starting %1 through Steam…", GameLauncher.runningName)
            }
        }
    }

    Kirigami.Dialog {
        id: nexusDialog
        objectName: "nexusDialog"

        title: i18nc("@title:window", "Nexus Mods Account")
        preferredWidth: Kirigami.Units.gridUnit * 26
        padding: Kirigami.Units.largeSpacing
        standardButtons: Kirigami.Dialog.Close

        // Shows whether a key is saved each time the dialog opens.
        onAboutToShow: nexusAccount.refresh()

        NexusAccount {
            id: nexusAccount
            checkOnLoad: false
        }
    }

    // Laid out like Mod Organizer 2: the mod list on the left; what to run
    // and the Plugins and Downloads tabs on the right.
    pageStack.initialPage: Kirigami.Page {
        title: i18nc("@title", "Mods")
        padding: 0

        Controls.SplitView {
            anchors.fill: parent
            orientation: Qt.Horizontal

            // Left: the mod list.
            ModListPane {
                Controls.SplitView.preferredWidth: parent.width * 0.55
                Controls.SplitView.minimumWidth: Kirigami.Units.gridUnit * 16
                onShowFilesRequested: name => {
                    FileListing.listMod(name);
                    filesDialog.open();
                }
                onUninstallRequested: names => {
                    uninstallDialog.modNames = names;
                    uninstallDialog.open();
                }
                onCreateModFromOverwriteRequested: {
                    overwriteModName.text = "";
                    overwriteModDialog.open();
                }
                onClearOverwriteRequested: clearOverwriteDialog.open()
            }

            // Right: what to run, then the Plugins and Downloads tabs.
            ColumnLayout {
                Controls.SplitView.minimumWidth: Kirigami.Units.gridUnit * 16
                spacing: 0

                RowLayout {
                    Layout.fillWidth: true
                    Layout.margins: Kirigami.Units.smallSpacing
                    spacing: Kirigami.Units.smallSpacing

                    Controls.ComboBox {
                        id: targetBox
                        Layout.fillWidth: true
                        model: GameLauncher.targets
                        textRole: "name"
                        valueRole: "id"
                        enabled: count > 0
                        onActivated: GameLauncher.target = currentValue
                        // Re-sync after the instance or the saved choice changes;
                        // a plain binding would break on the first selection.
                        Component.onCompleted: currentIndex = indexOfValue(GameLauncher.target)
                        Connections {
                            target: GameLauncher
                            function onChanged() {
                                targetBox.currentIndex = targetBox.indexOfValue(GameLauncher.target);
                            }
                        }
                    }
                    Controls.ToolButton {
                        icon.name: "configure"
                        display: Controls.AbstractButton.IconOnly
                        text: i18nc("@action:button", "Executables…")
                        enabled: GameLauncher.state === "idle"
                        Controls.ToolTip.text: i18n("Add programs to run with the mods mounted, such as xEdit, Nemesis or Synthesis")
                        Controls.ToolTip.visible: hovered
                        onClicked: executablesDialog.open()
                    }
                    Controls.Button {
                        text: i18nc("@action:button", "Run")
                        icon.name: "media-playback-start"
                        enabled: targetBox.count > 0 && GameLauncher.state === "idle" && !Loot.busy
                        onClicked: {
                            runMessage.type = Kirigami.MessageType.Error;
                            runMessage.text = GameLauncher.run();
                        }
                    }
                }

                Kirigami.InlineMessage {
                    id: runMessage
                    Layout.fillWidth: true
                    Layout.margins: Kirigami.Units.smallSpacing
                    type: Kirigami.MessageType.Error
                    visible: text.length > 0
                    showCloseButton: true
                }

                Kirigami.InlineMessage {
                    id: installMessage
                    Layout.fillWidth: true
                    Layout.margins: Kirigami.Units.smallSpacing
                    visible: text.length > 0
                    showCloseButton: true
                }

                Controls.TabBar {
                    id: tabs
                    Layout.fillWidth: true

                    Controls.TabButton {
                        text: i18nc("@title:tab", "Plugins")
                        // Points to the missing masters warning on the tab.
                        icon.name: ModList.missingMasters > 0 ? "dialog-warning" : ""
                    }
                    Controls.TabButton {
                        text: i18nc("@title:tab", "Downloads")
                    }
                    Controls.TabButton {
                        text: i18nc("@title:tab", "Saves")
                    }
                }

                StackLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    currentIndex: tabs.currentIndex

                    PluginsPane {
                    }

                    // Archives in the instance's downloads folder and the
                    // downloads started in this session.
                    ColumnLayout {
                        id: downloadsPane

                        // The downloads matching the search and status filter,
                        // in the chosen order.
                        readonly property var shownDownloads: {
                            const search = downloadSearch.text.trim().toLowerCase();
                            const status = statusFilter.currentValue;
                            const matches = Downloads.downloads.filter(entry => {
                                if (search.length > 0 && !entry.name.toLowerCase().includes(search) && !entry.modName.toLowerCase().includes(search)) {
                                    return false;
                                }
                                // Hidden archives only show under Hidden.
                                if (entry.hidden !== (status === "hidden")) {
                                    return false;
                                }
                                switch (status) {
                                case "downloaded":
                                case "installed":
                                case "uninstalled": return entry.state === "done" && entry.status === status;
                                case "inProgress": return ["resolving", "downloading", "paused", "copying"].includes(entry.state);
                                case "failed": return entry.state === "failed";
                                default: return true;
                                }
                            });
                            const byName = (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base", numeric: true });
                            switch (sortOrder.currentValue) {
                            case "oldest": return matches.sort((a, b) => a.added - b.added);
                            case "nameAscending": return matches.sort(byName);
                            case "nameDescending": return matches.sort((a, b) => byName(b, a));
                            default: return matches.sort((a, b) => b.added - a.added);
                            }
                        }

                        spacing: 0

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.margins: Kirigami.Units.smallSpacing

                            Controls.Button {
                                text: i18nc("@action:button", "Add Archives…")
                                icon.name: "list-add"
                                onClicked: {
                                    if (Downloads.chooseArchives() > 0) {
                                        tabs.currentIndex = 1;
                                    }
                                }
                            }
                            Kirigami.SearchField {
                                id: downloadSearch
                                Layout.fillWidth: true
                                placeholderText: i18nc("@info:placeholder", "Search by name…")
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.leftMargin: Kirigami.Units.smallSpacing
                            Layout.rightMargin: Kirigami.Units.smallSpacing
                            Layout.bottomMargin: Kirigami.Units.smallSpacing

                            Controls.Label {
                                text: i18nc("@label:listbox", "Show:")
                            }
                            Controls.ComboBox {
                                id: statusFilter
                                Layout.fillWidth: true
                                textRole: "text"
                                valueRole: "value"
                                model: [
                                    { value: "all", text: i18nc("@item:inlistbox download status", "All") },
                                    { value: "downloaded", text: i18nc("@item:inlistbox download status: never installed", "Downloaded") },
                                    { value: "installed", text: i18nc("@item:inlistbox download status", "Installed") },
                                    { value: "uninstalled", text: i18nc("@item:inlistbox download status: installed before, not anymore", "Uninstalled") },
                                    { value: "inProgress", text: i18nc("@item:inlistbox download status", "Downloading") },
                                    { value: "failed", text: i18nc("@item:inlistbox download status", "Failed") },
                                    { value: "hidden", text: i18nc("@item:inlistbox download status", "Hidden") }
                                ]
                            }
                            Controls.Label {
                                text: i18nc("@label:listbox", "Sort:")
                            }
                            Controls.ComboBox {
                                id: sortOrder
                                Layout.fillWidth: true
                                textRole: "text"
                                valueRole: "value"
                                model: [
                                    { value: "newest", text: i18nc("@item:inlistbox sort order", "Newest first") },
                                    { value: "oldest", text: i18nc("@item:inlistbox sort order", "Oldest first") },
                                    { value: "nameAscending", text: i18nc("@item:inlistbox sort order", "Name (A–Z)") },
                                    { value: "nameDescending", text: i18nc("@item:inlistbox sort order", "Name (Z–A)") }
                                ]
                            }
                        }

                        Controls.ScrollView {
                            Layout.fillWidth: true
                            Layout.fillHeight: true

                            ListView {
                                id: downloadList
                                clip: true
                                model: downloadsPane.shownDownloads

                                Kirigami.PlaceholderMessage {
                                    anchors.centerIn: parent
                                    width: parent.width - Kirigami.Units.gridUnit * 4
                                    visible: downloadList.count === 0 && Downloads.downloads.length === 0
                                    icon.name: "download"
                                    text: i18n("No downloads yet")
                                    explanation: i18n("Click \"Mod Manager Download\" on a mod's Files tab on Nexus Mods to download it here, or add archives you downloaded yourself.")
                                    helpfulAction: Kirigami.Action {
                                        text: i18nc("@action:button", "Nexus Mods Account…")
                                        icon.name: "internet-services"
                                        onTriggered: nexusDialog.open()
                                    }
                                }

                                Kirigami.PlaceholderMessage {
                                    anchors.centerIn: parent
                                    width: parent.width - Kirigami.Units.gridUnit * 4
                                    visible: downloadList.count === 0 && Downloads.downloads.length > 0
                                    icon.name: "edit-find"
                                    text: i18n("No matching downloads")
                                }

                                delegate: Controls.ItemDelegate {
                                    id: downloadDelegate

                                    required property var modelData

                                    width: ListView.view.width
                                    // Opens the folder containing the finished download.
                                    onClicked: {
                                        if (modelData.state === "done") {
                                            Qt.openUrlExternally("file://" + modelData.path.substring(0, modelData.path.lastIndexOf("/")));
                                        }
                                    }

                                    contentItem: ColumnLayout {
                                        spacing: Kirigami.Units.smallSpacing

                                        RowLayout {
                                            Layout.fillWidth: true

                                            Kirigami.Icon {
                                                implicitWidth: Kirigami.Units.iconSizes.smallMedium
                                                implicitHeight: Kirigami.Units.iconSizes.smallMedium
                                                source: downloadDelegate.modelData.state === "done" ? "checkmark"
                                                    : downloadDelegate.modelData.state === "failed" ? "dialog-error"
                                                    : "download"
                                            }
                                            Controls.Label {
                                                Layout.fillWidth: true
                                                text: downloadDelegate.modelData.name
                                                elide: Text.ElideMiddle
                                            }
                                            Controls.Label {
                                                opacity: 0.7
                                                text: downloadDelegate.modelData.state === "resolving" ? i18nc("@info:status", "Waiting for Nexus Mods…")
                                                    : downloadDelegate.modelData.state === "downloading" ? i18nc("@info:status", "Downloading")
                                                    : downloadDelegate.modelData.state === "copying" ? i18nc("@info:status", "Copying")
                                                    : downloadDelegate.modelData.state === "paused" ? i18nc("@info:status", "Paused")
                                                    : downloadDelegate.modelData.state !== "done" ? i18nc("@info:status", "Failed")
                                                    : downloadDelegate.modelData.status === "installed" ? i18nc("@info:status", "Installed")
                                                    : downloadDelegate.modelData.status === "uninstalled" ? i18nc("@info:status installed before, not anymore", "Uninstalled")
                                                    : i18nc("@info:status never installed", "Downloaded")
                                            }
                                            // Pause, resume, retry and remove unfinished downloads.
                                            Controls.ToolButton {
                                                visible: downloadDelegate.modelData.state === "downloading"
                                                icon.name: "media-playback-pause"
                                                display: Controls.AbstractButton.IconOnly
                                                text: i18nc("@action:button", "Pause")
                                                Controls.ToolTip.text: text
                                                Controls.ToolTip.visible: hovered
                                                onClicked: Downloads.pause(downloadDelegate.modelData.id)
                                            }
                                            Controls.ToolButton {
                                                visible: downloadDelegate.modelData.state === "paused"
                                                icon.name: "media-playback-start"
                                                display: Controls.AbstractButton.IconOnly
                                                text: i18nc("@action:button", "Resume")
                                                Controls.ToolTip.text: text
                                                Controls.ToolTip.visible: hovered
                                                onClicked: Downloads.resume(downloadDelegate.modelData.id)
                                            }
                                            Controls.ToolButton {
                                                visible: downloadDelegate.modelData.state === "failed"
                                                icon.name: "view-refresh"
                                                display: Controls.AbstractButton.IconOnly
                                                text: i18nc("@action:button", "Retry")
                                                Controls.ToolTip.text: text
                                                Controls.ToolTip.visible: hovered
                                                onClicked: Downloads.retry(downloadDelegate.modelData.id)
                                            }
                                            Controls.ToolButton {
                                                visible: ["paused", "failed"].includes(downloadDelegate.modelData.state)
                                                icon.name: "edit-delete-remove"
                                                display: Controls.AbstractButton.IconOnly
                                                text: i18nc("@action:button", "Remove from List")
                                                Controls.ToolTip.text: i18n("Removes this entry and its partly downloaded file")
                                                Controls.ToolTip.visible: hovered
                                                onClicked: Downloads.cancel(downloadDelegate.modelData.id)
                                            }
                                            Controls.ToolButton {
                                                visible: downloadDelegate.modelData.state === "done"
                                                icon.name: downloadDelegate.modelData.hidden ? "view-visible" : "view-hidden"
                                                display: Controls.AbstractButton.IconOnly
                                                text: downloadDelegate.modelData.hidden ? i18nc("@action:button", "Show in List") : i18nc("@action:button", "Hide from List")
                                                Controls.ToolTip.text: downloadDelegate.modelData.hidden ? text : i18n("Hides this archive from the list without deleting it; Show: Hidden lists it again")
                                                Controls.ToolTip.visible: hovered
                                                onClicked: Downloads.setHidden(downloadDelegate.modelData.path, !downloadDelegate.modelData.hidden)
                                            }
                                            Controls.BusyIndicator {
                                                visible: downloadDelegate.modelData.lookup === "busy"
                                                running: visible
                                                implicitWidth: Kirigami.Units.iconSizes.smallMedium
                                                implicitHeight: Kirigami.Units.iconSizes.smallMedium
                                            }
                                            Controls.ToolButton {
                                                visible: downloadDelegate.modelData.state === "done"
                                                icon.name: "document-preview-archive"
                                                display: Controls.AbstractButton.IconOnly
                                                text: i18nc("@action:button", "Show Contents")
                                                Controls.ToolTip.text: text
                                                Controls.ToolTip.visible: hovered
                                                onClicked: {
                                                    FileListing.listArchive(downloadDelegate.modelData.path);
                                                    filesDialog.open();
                                                }
                                            }
                                            Controls.ToolButton {
                                                visible: downloadDelegate.modelData.state === "done" && downloadDelegate.modelData.lookup !== "busy"
                                                icon.name: "search"
                                                display: Controls.AbstractButton.IconOnly
                                                text: i18nc("@action:button", "Look Up on Nexus Mods")
                                                Controls.ToolTip.text: text
                                                Controls.ToolTip.visible: hovered
                                                onClicked: Downloads.lookUp(downloadDelegate.modelData.path)
                                            }
                                            Controls.ToolButton {
                                                visible: downloadDelegate.modelData.state === "done"
                                                // Not while it is being installed.
                                                enabled: Installer.state === "idle"
                                                icon.name: "edit-delete"
                                                display: Controls.AbstractButton.IconOnly
                                                text: i18nc("@action:button", "Delete Archive")
                                                Controls.ToolTip.text: text
                                                Controls.ToolTip.visible: hovered
                                                onClicked: {
                                                    deleteArchiveDialog.archivePath = downloadDelegate.modelData.path;
                                                    deleteArchiveDialog.archiveName = downloadDelegate.modelData.name;
                                                    deleteArchiveDialog.open();
                                                }
                                            }
                                            Controls.Button {
                                                visible: downloadDelegate.modelData.state === "done"
                                                enabled: Installer.state === "idle"
                                                icon.name: "run-install"
                                                text: downloadDelegate.modelData.installed ? i18nc("@action:button", "Reinstall") : i18nc("@action:button", "Install")
                                                onClicked: {
                                                    installMessage.text = "";
                                                        Installer.install(downloadDelegate.modelData.path);
                                                }
                                            }
                                        }
                                        // The mod on Nexus Mods, from the archive's .meta file.
                                        Controls.Label {
                                            Layout.fillWidth: true
                                            visible: downloadDelegate.modelData.modName.length > 0 || downloadDelegate.modelData.lookup === "notFound"
                                            elide: Text.ElideRight
                                            textFormat: Text.StyledText
                                            onLinkActivated: link => Qt.openUrlExternally(link)
                                            text: downloadDelegate.modelData.lookup === "notFound" ? i18n("Not found on Nexus Mods")
                                                : downloadDelegate.modelData.url.length > 0
                                                ? "<a href=\"%1\">%2</a>".arg(downloadDelegate.modelData.url).arg(root.escaped(downloadDelegate.modelData.version.length > 0
                                                    ? i18nc("@info %1 is a mod name, %2 its version", "%1 %2", downloadDelegate.modelData.modName, downloadDelegate.modelData.version)
                                                    : downloadDelegate.modelData.modName))
                                                : root.escaped(downloadDelegate.modelData.modName)
                                            HoverHandler {
                                                cursorShape: parent.hoveredLink.length > 0 ? Qt.PointingHandCursor : Qt.ArrowCursor
                                            }
                                        }
                                        Controls.ProgressBar {
                                            Layout.fillWidth: true
                                            visible: ["resolving", "downloading", "paused", "copying"].includes(downloadDelegate.modelData.state)
                                            indeterminate: downloadDelegate.modelData.progress < 0
                                            value: Math.max(0, downloadDelegate.modelData.progress)
                                        }
                                        // Size and download speed, e.g. "3.1 MB of 6.6 MB, 2.4 MB/s".
                                        Controls.Label {
                                            Layout.fillWidth: true
                                            visible: text.length > 0 && downloadDelegate.modelData.state !== "failed"
                                            opacity: 0.7
                                            font: Kirigami.Theme.smallFont
                                            // With the date it was added, once finished.
                                            text: downloadDelegate.modelData.state === "done"
                                                ? i18nc("@info %1 is a size, %2 a date", "%1, added %2", downloadDelegate.modelData.detail,
                                                    new Date(downloadDelegate.modelData.added * 1000).toLocaleString(Qt.locale(), Locale.ShortFormat))
                                                : downloadDelegate.modelData.detail
                                        }
                                        Controls.Label {
                                            Layout.fillWidth: true
                                            visible: text.length > 0
                                            wrapMode: Text.WordWrap
                                            color: Kirigami.Theme.negativeTextColor
                                            text: downloadDelegate.modelData.error
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // Created when first shown, so the saves are read then.
                    Loader {
                        active: tabs.currentIndex === 2 || item !== null
                        sourceComponent: SavesPane {
                        }
                    }
                }
            }
        }
    }
}
