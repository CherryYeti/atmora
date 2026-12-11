import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import com.cherryyeti.atmora

// Shown while Installer installs an archive: the mod's name, and the choices
// a FOMOD installer asks for or the folder to install from archives Atmora
// cannot sort out by itself.
Kirigami.Dialog {
    id: dialog
    objectName: "installDialog"

    readonly property bool busy: Installer.state === "extracting" || Installer.state === "installing"
    readonly property var step: Installer.step
    readonly property int stepIndex: step.index !== undefined ? step.index : -1
    // The option whose description and image are shown: the one hovered,
    // otherwise the one last clicked, at first the step's first option.
    property var shownPlugin: null
    property var hoveredPlugin: null
    readonly property var describedPlugin: hoveredPlugin || shownPlugin

    visible: Installer.state !== "idle"
    title: i18nc("@title:window %1 is an archive file name", "Install %1", Installer.archiveName)
    modal: true
    closePolicy: busy ? Controls.Popup.NoAutoClose : Controls.Popup.CloseOnEscape
    showCloseButton: !busy
    preferredWidth: Installer.kind === "fomod" ? Kirigami.Units.gridUnit * 48 : Kirigami.Units.gridUnit * 30
    padding: Kirigami.Units.largeSpacing

    onRejected: Installer.cancel()
    onStepIndexChanged: {
        const groups = step.groups || [];
        shownPlugin = groups.length > 0 && groups[0].plugins.length > 0 ? groups[0].plugins[0] : null;
        hoveredPlugin = null;
    }

    customFooterActions: [
        Kirigami.Action {
            text: i18nc("@action:button", "Back")
            icon.name: "go-previous"
            visible: Installer.kind === "fomod" && !dialog.busy
            enabled: dialog.step.canGoBack === true
            onTriggered: Installer.previousStep()
        },
        Kirigami.Action {
            text: i18nc("@action:button", "Next")
            icon.name: "go-next"
            visible: Installer.kind === "fomod" && !dialog.busy && dialog.step.isLast === false
            enabled: dialog.step.valid === true
            onTriggered: Installer.nextStep()
        },
        Kirigami.Action {
            text: !Installer.modExists ? i18nc("@action:button", "Install")
                : Installer.merge ? i18nc("@action:button", "Merge") : i18nc("@action:button", "Replace")
            icon.name: "run-install"
            visible: !dialog.busy && (Installer.kind !== "fomod" || dialog.step.isLast !== false)
            enabled: Installer.canConfirm
            onTriggered: Installer.confirm()
        },
        Kirigami.Action {
            text: i18nc("@action:button", "Cancel")
            icon.name: "dialog-cancel"
            visible: !dialog.busy
            onTriggered: dialog.reject()
        }
    ]

    ColumnLayout {
        spacing: Kirigami.Units.largeSpacing

        RowLayout {
            visible: dialog.busy
            spacing: Kirigami.Units.largeSpacing

            Controls.BusyIndicator {
                running: dialog.busy
            }
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: Installer.state === "extracting" ? i18n("Extracting %1…", Installer.archiveName) : i18n("Installing %1…", Installer.modName)
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: !dialog.busy

            Controls.Label {
                text: i18nc("@label:textbox", "Mod name:")
            }
            Controls.TextField {
                Layout.fillWidth: true
                text: Installer.modName
                onTextEdited: Installer.setModName(text)
            }
        }

        Kirigami.InlineMessage {
            readonly property bool upgrading: Installer.upgrade.mod.length > 0 && Installer.modName.trim() === Installer.upgrade.mod

            Layout.fillWidth: true
            visible: !dialog.busy && text.length > 0
            type: Installer.nameError.length > 0 ? Kirigami.MessageType.Error
                : upgrading ? Kirigami.MessageType.Information
                : Kirigami.MessageType.Warning
            text: Installer.nameError.length > 0 ? Installer.nameError
                : Installer.modExists && Installer.merge ? i18n("A mod with this name is installed. Merging adds the archive's files to it, replacing files of the same name and keeping the others.")
                : upgrading && Installer.upgrade.from.length > 0 && Installer.upgrade.to.length > 0
                    ? i18n("Upgrades the installed %1 from version %2 to %3. Its old files are removed; its priority and whether it is enabled stay.", Installer.upgrade.mod, Installer.upgrade.from, Installer.upgrade.to)
                : upgrading ? i18n("Replaces the installed %1, a version of the same Nexus Mods file. Its old files are removed; its priority and whether it is enabled stay.", Installer.upgrade.mod)
                : Installer.modExists ? i18n("A mod with this name is installed. Replacing removes its old files.")
                : ""
            actions: Installer.modExists && Installer.nameError.length === 0 ? existingActions : []

            // Like Mod Organizer 2's question when the name is taken.
            readonly property list<Kirigami.Action> existingActions: [
                Kirigami.Action {
                    text: i18nc("@action:button", "Replace")
                    checkable: true
                    checked: !Installer.merge
                    onTriggered: Installer.setMerge(false)
                },
                Kirigami.Action {
                    text: i18nc("@action:button", "Merge")
                    checkable: true
                    checked: Installer.merge
                    onTriggered: Installer.setMerge(true)
                },
                Kirigami.Action {
                    text: i18nc("@action:button", "Rename")
                    icon.name: "edit-rename"
                    onTriggered: Installer.renameToFreeName()
                }
            ]
        }

        Controls.Label {
            Layout.fillWidth: true
            visible: !dialog.busy && Installer.kind === "simple"
            wrapMode: Text.WordWrap
            text: Installer.selectedFolder !== "."
                ? i18n("Installs the files in the archive's folder %1.", Installer.selectedFolder)
                : i18n("Installs the files at the top of the archive.")
        }

        // Archives without a recognisable layout: the user picks the folder
        // that holds what goes into the game's Data folder (or next to the
        // game, for ENB presets and similar).
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !dialog.busy && Installer.kind === "manual"

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: i18n("Atmora cannot tell which files of this archive to install. Select the folder that holds the mod's files, such as its meshes and textures folders or its plugins.")
            }
            // Fixed heights: the dialog would otherwise grow to fit the whole
            // list and scroll as a whole.
            Controls.ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: Kirigami.Units.gridUnit * 20

                ListView {
                    clip: true
                    model: Installer.folders
                    delegate: Controls.RadioDelegate {
                        required property string modelData
                        width: ListView.view.width
                        text: modelData !== "." ? modelData : i18nc("@item:inlistbox the top level of an archive", "(Archive root)")
                        checked: Installer.selectedFolder === modelData
                        onClicked: Installer.selectFolder(modelData)
                    }
                }
            }
        }

        // A FOMOD installer step: its groups of options on the left, the
        // described option on the right.
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !dialog.busy && Installer.kind === "fomod"
            spacing: Kirigami.Units.largeSpacing

            Kirigami.Heading {
                Layout.fillWidth: true
                level: 2
                wrapMode: Text.WordWrap
                text: Installer.moduleName.length > 0 && dialog.step.name ? i18nc("@title %1 is the mod, %2 the installer step", "%1: %2", Installer.moduleName, dialog.step.name) : (dialog.step.name || Installer.moduleName)
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.preferredHeight: Kirigami.Units.gridUnit * 22
                spacing: Kirigami.Units.largeSpacing

                Controls.ScrollView {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: 1
                    contentWidth: availableWidth

                    ColumnLayout {
                        width: parent.width
                        spacing: Kirigami.Units.largeSpacing

                        Repeater {
                            model: dialog.step.groups || []

                            delegate: ColumnLayout {
                                id: groupDelegate

                                required property var modelData
                                required property int index
                                readonly property bool exclusive: modelData.type === "SelectExactlyOne"

                                Layout.fillWidth: true
                                spacing: 0

                                Kirigami.Heading {
                                    Layout.fillWidth: true
                                    level: 4
                                    wrapMode: Text.WordWrap
                                    text: groupDelegate.modelData.name
                                }
                                Controls.Label {
                                    Layout.fillWidth: true
                                    visible: text.length > 0
                                    opacity: 0.7
                                    font: Kirigami.Theme.smallFont
                                    text: groupDelegate.modelData.type === "SelectAtLeastOne" ? i18n("Select at least one.")
                                        : groupDelegate.modelData.type === "SelectAtMostOne" ? i18n("Select one or none.")
                                        : ""
                                }

                                Repeater {
                                    model: groupDelegate.modelData.plugins

                                    delegate: RowLayout {
                                        id: pluginDelegate

                                        required property var modelData
                                        required property int index

                                        Layout.fillWidth: true

                                        // Also for options that cannot be
                                        // changed, so their description shows.
                                        HoverHandler {
                                            onHoveredChanged: dialog.hoveredPlugin = hovered ? pluginDelegate.modelData : null
                                        }

                                        Controls.RadioButton {
                                            visible: groupDelegate.exclusive
                                            autoExclusive: false
                                            checked: pluginDelegate.modelData.selected
                                            enabled: pluginDelegate.modelData.enabled
                                            onToggled: {
                                                dialog.shownPlugin = pluginDelegate.modelData;
                                                Installer.selectPlugin(groupDelegate.index, pluginDelegate.index, true);
                                            }
                                        }
                                        Controls.CheckBox {
                                            visible: !groupDelegate.exclusive
                                            checked: pluginDelegate.modelData.selected
                                            enabled: pluginDelegate.modelData.enabled
                                            onToggled: {
                                                dialog.shownPlugin = pluginDelegate.modelData;
                                                Installer.selectPlugin(groupDelegate.index, pluginDelegate.index, checked);
                                            }
                                        }
                                        Controls.Label {
                                            Layout.fillWidth: true
                                            wrapMode: Text.WordWrap
                                            text: pluginDelegate.modelData.name
                                            opacity: pluginDelegate.modelData.enabled ? 1 : 0.7
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                Kirigami.Separator {
                    Layout.fillHeight: true
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: 1
                    spacing: Kirigami.Units.largeSpacing

                    Image {
                        Layout.fillWidth: true
                        Layout.preferredHeight: Kirigami.Units.gridUnit * 12
                        visible: source.toString().length > 0
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                        source: dialog.describedPlugin ? dialog.describedPlugin.image : ""
                    }
                    Controls.ScrollView {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: availableWidth

                        Controls.Label {
                            width: parent.width
                            wrapMode: Text.WordWrap
                            text: dialog.describedPlugin ? dialog.describedPlugin.description : i18n("Point at an option to see its description.")
                            opacity: dialog.describedPlugin ? 1 : 0.7
                        }
                    }
                }
            }
        }
    }
}
