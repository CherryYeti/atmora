import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Dialogs as Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import com.cherryyeti.atmora

// First-run setup, modelled on Mod Organizer 2's "Create a new instance"
// wizard: language, introduction, game, name, profile settings, paths and a
// confirmation page. Finish creates the instance on disk.
//
// Call start() to show it; finished() fires once the instance was created.
//
// This is a separate top-level window rather than popups inside the main
// window, so the main window can stay hidden until setup is done. Cancelling
// or closing it quits the app, since no other window is visible.
Window {
    id: onboarding

    // Game page
    property var game: null // { edition, gameName, path } or null
    property var detectedGames: []
    property var inaccessibleLibraries: []

    // Name page
    property string instanceName: ""
    property bool instanceNameEdited: false
    readonly property string nameError: InstanceManager.validateName(instanceName)

    // Profile page, with Mod Organizer 2's defaults
    property bool localSettings: true
    property bool localSaves: false
    property bool archiveInvalidation: true

    // Paths page
    property bool showAdvancedPaths: false
    property string baseDirectory: ""
    property bool baseDirectoryEdited: false
    property string downloadsDirectory: "%BASE_DIR%/downloads"
    property string modsDirectory: "%BASE_DIR%/mods"
    property string profilesDirectory: "%BASE_DIR%/profiles"
    property string overwriteDirectory: "%BASE_DIR%/overwrite"

    // Script extender page
    property var skse: ({})
    property string skseError: ""
    property bool skseJustInstalled: false

    function refreshSkse() {
        skse = game ? ScriptExtender.status(game.path, game.edition) : {};
    }

    Connections {
        target: ScriptExtender
        function onFinished(error) {
            onboarding.skseError = error;
            onboarding.skseJustInstalled = error.length === 0;
            onboarding.refreshSkse();
        }
    }

    // Proton page
    property var protons: []
    property string protonPath: ""

    // Confirmation page
    property string creationError: ""

    property int stepIndex: 0
    readonly property list<Component> steps: [languageStep, introStep, gameStep, skseStep, protonStep, nameStep, profileStep, pathsStep, nexusStep, confirmationStep]
    readonly property bool isFirstStep: stepIndex === 0
    readonly property bool isLastStep: stepIndex === steps.length - 1
    readonly property bool canAdvance: stepLoader.item ? stepLoader.item.canAdvance : false

    // Set once the instance is created: the window then only says that Atmora
    // is opened from Steam from now on.
    property bool setupComplete: false
    property string playError: ""

    signal finished

    function start() {
        stepIndex = 0;
        detectedGames = InstanceManager.detectGames();
        inaccessibleLibraries = InstanceManager.inaccessibleSteamLibraries();
        if (detectedGames.length > 0) {
            selectGame(detectedGames[0]);
        }
        show();
    }

    function selectGame(selected) {
        game = selected;
        if (!instanceNameEdited) {
            instanceName = selected.gameName;
        }
    }

    // Defaults the base directory to the instance folder until the user picks
    // another one.
    onInstanceNameChanged: {
        if (!baseDirectoryEdited) {
            baseDirectory = InstanceManager.instancePath(instanceName);
        }
    }

    function next() {
        if (!canAdvance) {
            return;
        }
        if (!isLastStep) {
            stepIndex++;
            return;
        }
        // Installs Atmora's compatibility tool and makes Steam run Skyrim with
        // it. Needs Steam closed the first time; the page shows the error.
        creationError = GameLauncher.setUpSteam(game.path, game.edition, protonPath);
        if (creationError.length > 0) {
            return;
        }
        creationError = InstanceManager.createInstance({
            name: instanceName,
            edition: game.edition,
            gameName: game.gameName,
            gamePath: game.path,
            protonPath: protonPath,
            baseDirectory: baseDirectory,
            downloadsDirectory: downloadsDirectory,
            modsDirectory: modsDirectory,
            profilesDirectory: profilesDirectory,
            overwriteDirectory: overwriteDirectory,
            localSettings: localSettings,
            localSaves: localSaves,
            archiveInvalidation: archiveInvalidation
        });
        if (creationError.length > 0) {
            return;
        }
        AppConfig.currentInstance = instanceName.trim();
        finished();
        setupComplete = true;
    }

    // Closing Atmora lets Steam's copy of it take over the single-instance
    // socket.
    function playInSteam() {
        if (GameLauncher.playNow()) {
            Qt.quit();
        } else {
            playError = i18n("Steam is not running. Start Steam, then press Play for Skyrim.");
        }
    }

    function back() {
        if (!isFirstStep) {
            stepIndex--;
        }
    }

    function localPath(url) {
        return decodeURIComponent(url.toString().replace(/^file:\/\//, ""));
    }

    function yesNo(value) {
        return value ? i18nc("@info setting is on", "Yes") : i18nc("@info setting is off", "No");
    }

    // Top-level window: don't attach to the (hidden) main window.
    transientParent: null
    flags: Qt.Dialog
    title: i18nc("@title:window", "Creating a new instance")
    color: Kirigami.Theme.backgroundColor

    width: Kirigami.Units.gridUnit * 32
    height: Math.max(Kirigami.Units.gridUnit * 22, layout.implicitHeight)
    minimumWidth: Kirigami.Units.gridUnit * 24
    minimumHeight: layout.implicitHeight

    // One wizard page. heading is shown in bold at the top, like Mod
    // Organizer 2; canAdvance controls the Next/Finish button.
    component SetupStep: ColumnLayout {
        property string heading
        property bool canAdvance: true

        spacing: Kirigami.Units.largeSpacing
    }

    // A path field with a folder picker.
    component FolderField: RowLayout {
        id: folderField

        property alias text: field.text
        property string dialogTitle
        signal edited(string path)

        Controls.TextField {
            id: field
            Layout.fillWidth: true
            onTextEdited: folderField.edited(text)
        }
        Controls.Button {
            icon.name: "document-open-folder"
            text: i18nc("@action:button", "Browse…")
            display: Controls.AbstractButton.IconOnly
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: hovered
            Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
            onClicked: picker.open()
        }
        Dialogs.FolderDialog {
            id: picker
            title: folderField.dialogTitle
            onAccepted: folderField.edited(onboarding.localPath(selectedFolder))
        }
    }

    ColumnLayout {
        id: layout

        anchors.fill: parent
        spacing: 0

        Kirigami.Heading {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.gridUnit
            Layout.bottomMargin: 0
            level: 3
            wrapMode: Text.WordWrap
            text: stepLoader.item ? stepLoader.item.heading : ""
        }

        Loader {
            id: stepLoader

            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.margins: Kirigami.Units.gridUnit
            sourceComponent: onboarding.setupComplete ? completeStep : onboarding.steps[onboarding.stepIndex]
        }

        Kirigami.Separator {
            Layout.fillWidth: true
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing
            spacing: Kirigami.Units.smallSpacing

            Item {
                Layout.fillWidth: true
            }

            Controls.Button {
                visible: !onboarding.setupComplete
                text: i18nc("@action:button", "Back")
                icon.name: "go-previous"
                enabled: !onboarding.isFirstStep
                onClicked: onboarding.back()
            }

            Controls.Button {
                visible: !onboarding.setupComplete
                text: onboarding.isLastStep ? i18nc("@action:button", "Finish") : i18nc("@action:button", "Next")
                icon.name: onboarding.isLastStep ? "dialog-ok" : "go-next"
                enabled: onboarding.canAdvance
                highlighted: true
                onClicked: onboarding.next()
            }

            Controls.Button {
                visible: !onboarding.setupComplete
                text: i18nc("@action:button", "Cancel")
                icon.name: "dialog-cancel"
                onClicked: onboarding.close()
            }

            Controls.Button {
                visible: onboarding.setupComplete
                text: i18nc("@action:button", "Play in Steam")
                icon.name: "media-playback-start"
                highlighted: true
                onClicked: onboarding.playInSteam()
            }

            Controls.Button {
                visible: onboarding.setupComplete
                text: i18nc("@action:button", "Close")
                icon.name: "window-close"
                onClicked: onboarding.close()
            }
        }
    }

    Component {
        id: completeStep

        SetupStep {
            heading: i18n("Atmora is set up.")

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: i18n("From now on, open Atmora by pressing Play for Skyrim in Steam. Opening Atmora any other way, such as from the application menu, starts it through Steam as well.")
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                type: Kirigami.MessageType.Error
                visible: text.length > 0
                text: onboarding.playError
            }

            Item {
                Layout.fillHeight: true
            }
        }
    }

    Component {
        id: languageStep

        SetupStep {
            heading: i18n("Choose the language Atmora should use:")

            Controls.ComboBox {
                Layout.preferredWidth: Kirigami.Units.gridUnit * 14
                model: AppConfig.availableLanguages
                textRole: "name"
                valueRole: "code"
                // Applies immediately, so the rest of setup is shown in the
                // chosen language.
                onActivated: AppConfig.language = currentValue
                Component.onCompleted: currentIndex = indexOfValue(AppConfig.language)
                onModelChanged: currentIndex = indexOfValue(AppConfig.language)
            }

            Item {
                Layout.fillHeight: true
            }
        }
    }

    Component {
        id: introStep

        SetupStep {
            heading: i18n("What is an instance?")

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: i18n("An instance is a full set of mods, downloads, profiles and configuration for one Skyrim installation. Atmora can manage several instances and switch between them freely.")
            }
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: i18n("This wizard will guide you through creating your first instance.")
            }

            Item {
                Layout.fillHeight: true
            }
        }
    }

    Component {
        id: gameStep

        SetupStep {
            heading: i18n("Select the game to manage.")
            canAdvance: onboarding.game !== null

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                type: Kirigami.MessageType.Information
                visible: onboarding.detectedGames.length === 0
                text: i18n("No Skyrim installation was found in your Steam libraries. Use Browse to select the game folder.")
            }

            Repeater {
                model: onboarding.detectedGames

                delegate: Controls.RadioDelegate {
                    required property var modelData

                    Layout.fillWidth: true
                    checked: onboarding.game !== null && onboarding.game.path === modelData.path
                    onClicked: onboarding.selectGame(modelData)

                    contentItem: RowLayout {
                        spacing: Kirigami.Units.largeSpacing

                        Kirigami.Icon {
                            implicitWidth: Kirigami.Units.iconSizes.medium
                            implicitHeight: Kirigami.Units.iconSizes.medium
                            source: "applications-games"
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0

                            Controls.Label {
                                Layout.fillWidth: true
                                text: modelData.gameName
                                font.bold: true
                            }
                            Controls.Label {
                                Layout.fillWidth: true
                                text: modelData.path
                                elide: Text.ElideMiddle
                                opacity: 0.7
                            }
                        }
                    }
                }
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                type: Kirigami.MessageType.Warning
                visible: onboarding.inaccessibleLibraries.length > 0
                text: i18np("This Steam library cannot be read, so games in it are not listed:<br>%2",
                            "These Steam libraries cannot be read, so games in them are not listed:<br>%2",
                            onboarding.inaccessibleLibraries.length, onboarding.inaccessibleLibraries.join("<br>"))
            }

            // A game picked with Browse that was not auto-detected.
            Kirigami.InlineMessage {
                Layout.fillWidth: true
                type: Kirigami.MessageType.Positive
                visible: onboarding.game !== null && !onboarding.detectedGames.some(g => g.path === onboarding.game.path)
                text: onboarding.game ? i18n("%1 in %2", onboarding.game.gameName, onboarding.game.path) : ""
            }

            Kirigami.InlineMessage {
                id: notSkyrimMessage
                Layout.fillWidth: true
                type: Kirigami.MessageType.Error
                text: i18n("No Skyrim executable was found in this folder.")
            }

            Controls.Button {
                text: i18nc("@action:button", "Browse…")
                icon.name: "document-open-folder"
                onClicked: gamePicker.open()
            }

            Dialogs.FolderDialog {
                id: gamePicker
                title: i18nc("@title:window", "Select the Skyrim game folder")
                onAccepted: {
                    const found = InstanceManager.identifyGame(onboarding.localPath(selectedFolder));
                    notSkyrimMessage.visible = found.edition === undefined;
                    if (found.edition !== undefined) {
                        onboarding.selectGame(found);
                    }
                }
            }

            Item {
                Layout.fillHeight: true
            }
        }
    }

    Component {
        id: skseStep

        SetupStep {
            heading: i18n("Install the Skyrim Script Extender (SKSE).")
            // Optional, but don't leave while files are being written.
            canAdvance: !ScriptExtender.busy

            Component.onCompleted: {
                onboarding.skseError = "";
                onboarding.skseJustInstalled = false;
                onboarding.refreshSkse();
            }

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: i18n("Many mods require SKSE. It is installed directly into the game folder:<br><b>%1</b>", onboarding.game ? onboarding.game.path : "")
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: true
                type: onboarding.skse.upToDate ? Kirigami.MessageType.Positive
                    : onboarding.skse.installed ? Kirigami.MessageType.Warning
                    : Kirigami.MessageType.Information
                text: onboarding.skseJustInstalled ? i18n("SKSE was installed.")
                    : onboarding.skse.upToDate ? i18n("SKSE for game version %1 is already installed.", onboarding.skse.gameVersion)
                    : onboarding.skse.installed ? i18n("The installed SKSE does not support game version %1. Install the matching version.", onboarding.skse.gameVersion)
                    : i18n("SKSE is not installed. You can also skip this and install it later.")
            }

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                visible: !onboarding.skse.downloadUrl
                text: onboarding.skse.skseVersion
                    ? i18n("SKSE %1 for game version %2 is only available on Nexus Mods. Download it there, then install it from the archive.", onboarding.skse.skseVersion, onboarding.skse.gameVersion)
                    : i18n("No known SKSE build matches game version %1. Download it from the SKSE website, then install it from the archive.", onboarding.skse.gameVersion || "?")
            }

            RowLayout {
                spacing: Kirigami.Units.smallSpacing

                Controls.Button {
                    visible: !!onboarding.skse.downloadUrl
                    enabled: !ScriptExtender.busy
                    text: i18nc("@action:button", "Download and Install SKSE %1", onboarding.skse.skseVersion)
                    icon.name: "download"
                    onClicked: {
                        onboarding.skseError = "";
                        onboarding.skseJustInstalled = false;
                        ScriptExtender.download(onboarding.game.path, onboarding.game.edition);
                    }
                }
                Controls.Button {
                    visible: !onboarding.skse.downloadUrl
                    text: onboarding.skse.skseVersion ? i18nc("@action:button", "Open Nexus Mods") : i18nc("@action:button", "Open SKSE Website")
                    icon.name: "internet-services"
                    onClicked: Qt.openUrlExternally(onboarding.skse.manualUrl)
                }
                Controls.Button {
                    enabled: !ScriptExtender.busy
                    text: i18nc("@action:button", "Install from Archive…")
                    icon.name: "archive-extract"
                    onClicked: archivePicker.open()
                }
            }

            Controls.ProgressBar {
                Layout.fillWidth: true
                visible: ScriptExtender.busy
                indeterminate: ScriptExtender.progress < 0
                value: Math.max(0, ScriptExtender.progress)
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                type: Kirigami.MessageType.Error
                visible: text.length > 0
                text: onboarding.skseError
            }

            Dialogs.FileDialog {
                id: archivePicker
                title: i18nc("@title:window", "Select the SKSE archive")
                nameFilters: [i18n("Archives (*.7z *.zip)")]
                onAccepted: {
                    onboarding.skseError = "";
                    onboarding.skseJustInstalled = false;
                    ScriptExtender.installArchive(onboarding.game.path, onboarding.game.edition, onboarding.localPath(selectedFile));
                }
            }

            Item {
                Layout.fillHeight: true
            }
        }
    }

    Component {
        id: protonStep

        SetupStep {
            id: protonPage

            readonly property string gamePath: onboarding.game ? onboarding.game.path : ""
            readonly property string edition: onboarding.game ? onboarding.game.edition : ""
            property bool steamSetUp: false
            property bool prefixExists: false
            property bool creatingPrefix: false
            property string error: ""

            function refresh() {
                steamSetUp = GameLauncher.toolSelected(gamePath, edition);
                prefixExists = GameLauncher.prefixExists(gamePath, edition);
                if (prefixExists) {
                    creatingPrefix = false;
                }
            }

            heading: i18n("Select the Proton version to run Skyrim with.")
            canAdvance: onboarding.protonPath.length > 0 && steamSetUp && prefixExists

            Component.onCompleted: {
                onboarding.protons = onboarding.game ? GameLauncher.protons(onboarding.game.path) : [];
                if (!onboarding.protons.some(proton => proton.path === onboarding.protonPath)) {
                    onboarding.protonPath = onboarding.protons.length > 0 ? onboarding.protons[0].path : "";
                }
                refresh();
            }

            // Notices when Proton has created the prefix.
            Timer {
                interval: 2000
                repeat: true
                running: protonPage.creatingPrefix
                onTriggered: protonPage.refresh()
            }

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: i18n("Atmora adds a compatibility tool to Steam and sets Skyrim to use it. Pressing Play for Skyrim in Steam then opens Atmora, and Atmora's Run button starts SKSE, the launcher or the game with this Proton version, inside Skyrim's usual Proton prefix.")
            }

            Controls.ComboBox {
                Layout.fillWidth: true
                visible: onboarding.protons.length > 0
                model: onboarding.protons.map(proton => proton.recommended ? i18nc("@item:inlistbox %1 is a Proton version", "%1 (recommended)", proton.name) : proton.name)
                currentIndex: onboarding.protons.findIndex(proton => proton.path === onboarding.protonPath)
                onActivated: index => onboarding.protonPath = onboarding.protons[index].path
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: onboarding.protons.length === 0
                type: Kirigami.MessageType.Error
                text: i18n("No Proton version is installed. Install Proton 10.0 in Steam (it is listed in the Library under Tools), then come back to this page.")
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: onboarding.protons.length > 0 && !onboarding.protons.some(proton => proton.recommended)
                type: Kirigami.MessageType.Information
                text: i18n("Proton 10.0-4 is recommended. You can install Proton 10.0 in Steam; it is listed in the Library under Tools.")
            }

            // Step 1: install the tool and select it for Skyrim.
            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: true
                type: protonPage.steamSetUp ? Kirigami.MessageType.Positive : Kirigami.MessageType.Information
                text: protonPage.steamSetUp
                    ? i18n("Skyrim uses Atmora's compatibility tool. If Steam was closed for this, start it again now.")
                    : i18n("Close Steam, then click Set Up Steam to install Atmora's compatibility tool and select it for Skyrim.")
                actions: [
                    Kirigami.Action {
                        visible: !protonPage.steamSetUp
                        enabled: onboarding.protonPath.length > 0
                        text: i18nc("@action:button", "Set Up Steam")
                        icon.name: "dialog-ok-apply"
                        onTriggered: {
                            protonPage.error = GameLauncher.setUpSteam(protonPage.gamePath, protonPage.edition, onboarding.protonPath);
                            protonPage.refresh();
                        }
                    }
                ]
            }

            // Step 2: run the game once so Proton creates the prefix.
            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: protonPage.steamSetUp
                type: protonPage.prefixExists ? Kirigami.MessageType.Positive : Kirigami.MessageType.Information
                text: protonPage.prefixExists ? i18n("Skyrim's Proton prefix exists.")
                    : protonPage.creatingPrefix ? i18n("Waiting for Proton to create the prefix. When the Skyrim launcher opens, close it.")
                    : i18n("Skyrim has no Proton prefix yet. With Steam running, click Create Prefix: Steam starts the Skyrim launcher once with this Proton version, which creates the prefix. Close the launcher when it opens.")
                actions: [
                    Kirigami.Action {
                        visible: !protonPage.prefixExists
                        text: i18nc("@action:button", "Create Prefix")
                        icon.name: "media-playback-start"
                        onTriggered: {
                            protonPage.error = GameLauncher.setUpSteam(protonPage.gamePath, protonPage.edition, onboarding.protonPath)
                                || GameLauncher.createPrefix(protonPage.gamePath, protonPage.edition);
                            protonPage.creatingPrefix = protonPage.error.length === 0;
                        }
                    }
                ]
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                type: Kirigami.MessageType.Error
                visible: text.length > 0
                text: protonPage.error
            }

            Item {
                Layout.fillHeight: true
            }
        }
    }

    Component {
        id: nameStep

        SetupStep {
            heading: i18n("Customize the name for this %1 instance.", onboarding.game ? onboarding.game.gameName : "")
            canAdvance: onboarding.nameError.length === 0

            Component.onCompleted: nameField.forceActiveFocus()

            Kirigami.FormLayout {
                Layout.fillWidth: true

                Controls.TextField {
                    id: nameField
                    Kirigami.FormData.label: i18nc("@label:textbox", "Instance name:")
                    text: onboarding.instanceName
                    onTextEdited: {
                        onboarding.instanceName = text;
                        onboarding.instanceNameEdited = true;
                    }
                    onAccepted: onboarding.next()
                }
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                type: Kirigami.MessageType.Error
                visible: text.length > 0
                text: onboarding.nameError
            }

            Item {
                Layout.fillHeight: true
            }
        }
    }

    Component {
        id: profileStep

        SetupStep {
            heading: i18n("Configure your profile settings.")
            spacing: Kirigami.Units.smallSpacing

            Controls.CheckBox {
                text: i18nc("@option:check", "Use profile-specific game INI files")
                checked: onboarding.localSettings
                onToggled: onboarding.localSettings = checked
            }
            Controls.CheckBox {
                text: i18nc("@option:check", "Use profile-specific save games")
                checked: onboarding.localSaves
                onToggled: onboarding.localSaves = checked
            }
            Controls.CheckBox {
                text: i18nc("@option:check", "Automatic archive invalidation")
                checked: onboarding.archiveInvalidation
                onToggled: onboarding.archiveInvalidation = checked
            }

            Item {
                Layout.fillHeight: true
            }
        }
    }

    Component {
        id: pathsStep

        SetupStep {
            heading: i18n("Select a folder where the data should be stored.")
            canAdvance: [onboarding.baseDirectory, onboarding.downloadsDirectory, onboarding.modsDirectory, onboarding.profilesDirectory, onboarding.overwriteDirectory].every(path => path.trim().length > 0)

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: i18n("This includes downloads, mods, profiles and overwrite for your %1 instance. If there is enough space on this drive, you should use the default folder.", onboarding.game ? onboarding.game.gameName : "")
            }

            Kirigami.FormLayout {
                Layout.fillWidth: true

                FolderField {
                    Kirigami.FormData.label: onboarding.showAdvancedPaths ? i18nc("@label:textbox", "Base directory:") : i18nc("@label:textbox", "Location:")
                    Layout.fillWidth: true
                    dialogTitle: i18nc("@title:window", "Select the base directory")
                    text: onboarding.baseDirectory
                    onEdited: path => {
                        onboarding.baseDirectory = path;
                        onboarding.baseDirectoryEdited = true;
                    }
                }
                FolderField {
                    Kirigami.FormData.label: i18nc("@label:textbox", "Downloads:")
                    Layout.fillWidth: true
                    visible: onboarding.showAdvancedPaths
                    dialogTitle: i18nc("@title:window", "Select the downloads folder")
                    text: onboarding.downloadsDirectory
                    onEdited: path => onboarding.downloadsDirectory = path
                }
                FolderField {
                    Kirigami.FormData.label: i18nc("@label:textbox", "Mods:")
                    Layout.fillWidth: true
                    visible: onboarding.showAdvancedPaths
                    dialogTitle: i18nc("@title:window", "Select the mods folder")
                    text: onboarding.modsDirectory
                    onEdited: path => onboarding.modsDirectory = path
                }
                FolderField {
                    Kirigami.FormData.label: i18nc("@label:textbox", "Profiles:")
                    Layout.fillWidth: true
                    visible: onboarding.showAdvancedPaths
                    dialogTitle: i18nc("@title:window", "Select the profiles folder")
                    text: onboarding.profilesDirectory
                    onEdited: path => onboarding.profilesDirectory = path
                }
                FolderField {
                    Kirigami.FormData.label: i18nc("@label:textbox", "Overwrite:")
                    Layout.fillWidth: true
                    visible: onboarding.showAdvancedPaths
                    dialogTitle: i18nc("@title:window", "Select the overwrite folder")
                    text: onboarding.overwriteDirectory
                    onEdited: path => onboarding.overwriteDirectory = path
                }
            }

            Controls.Label {
                Layout.fillWidth: true
                visible: onboarding.showAdvancedPaths
                wrapMode: Text.WordWrap
                font: Kirigami.Theme.smallFont
                text: i18n("Use %BASE_DIR% to refer to the base directory.")
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                type: Kirigami.MessageType.Warning
                visible: InstanceManager.isNonEmptyPath(onboarding.baseDirectory)
                text: i18n("Warning: This folder already exists.")
            }

            Controls.CheckBox {
                text: i18nc("@option:check", "Show advanced options")
                checked: onboarding.showAdvancedPaths
                onToggled: onboarding.showAdvancedPaths = checked
            }

            Item {
                Layout.fillHeight: true
            }
        }
    }

    Component {
        id: nexusStep

        SetupStep {
            heading: i18n("Link Atmora with your Nexus Mods account.")
            canAdvance: !Nexus.busy

            NexusAccount {
                Layout.fillWidth: true
            }

            Item {
                Layout.fillHeight: true
            }
        }
    }

    Component {
        id: confirmationStep

        SetupStep {
            heading: i18n("The instance is about to be created. Review the information below and press Finish.")

            Controls.ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: Kirigami.Units.gridUnit * 8

                Controls.TextArea {
                    readOnly: true
                    wrapMode: Text.Wrap
                    textFormat: TextEdit.PlainText
                    font.family: "monospace"
                    text: {
                        const base = onboarding.baseDirectory;
                        const resolve = path => InstanceManager.resolvePath(path, base);
                        return [
                            i18n("Instance name: %1", onboarding.instanceName.trim()),
                            i18n("Instance location: %1", InstanceManager.instancePath(onboarding.instanceName)),
                            "",
                            i18n("Game: %1", onboarding.game ? onboarding.game.gameName : ""),
                            i18n("Game location: %1", onboarding.game ? onboarding.game.path : ""),
                            i18n("Proton: %1", (onboarding.protons.find(proton => proton.path === onboarding.protonPath) || {name: ""}).name),
                            "",
                            i18n("Profile settings:"),
                            "  " + i18n("Use profile-specific game INI files: %1", onboarding.yesNo(onboarding.localSettings)),
                            "  " + i18n("Use profile-specific save games: %1", onboarding.yesNo(onboarding.localSaves)),
                            "  " + i18n("Automatic archive invalidation: %1", onboarding.yesNo(onboarding.archiveInvalidation)),
                            "",
                            i18n("Paths:"),
                            "  " + i18n("Base directory: %1", base),
                            "  " + i18n("Downloads: %1", resolve(onboarding.downloadsDirectory)),
                            "  " + i18n("Mods: %1", resolve(onboarding.modsDirectory)),
                            "  " + i18n("Profiles: %1", resolve(onboarding.profilesDirectory)),
                            "  " + i18n("Overwrite: %1", resolve(onboarding.overwriteDirectory))
                        ].join("\n");
                    }
                }
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                type: Kirigami.MessageType.Error
                visible: text.length > 0
                text: onboarding.creationError
            }
        }
    }
}
