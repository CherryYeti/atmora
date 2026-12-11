import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import com.cherryyeti.atmora

// Creates, renames and removes profiles, like Mod Organizer 2's profiles
// dialog. Each profile has its own mod list and load order.
Kirigami.Dialog {
    id: dialog

    title: i18nc("@title:window", "Profiles")
    preferredWidth: Kirigami.Units.gridUnit * 28
    padding: Kirigami.Units.largeSpacing
    standardButtons: Kirigami.Dialog.Close
    onAboutToShow: {
        message.text = "";
        newName.text = "";
    }

    function show(error) {
        message.text = error;
    }

    ColumnLayout {
        spacing: Kirigami.Units.smallSpacing

        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: i18n("Each profile has its own mod list (which mods are enabled, and their priorities) and plugin load order. Installed mods are shared.")
        }

        RowLayout {
            Layout.fillWidth: true
            Controls.TextField {
                id: newName
                Layout.fillWidth: true
                placeholderText: i18nc("@info:placeholder", "New profile name")
            }
            Controls.Button {
                text: i18nc("@action:button", "Create Empty")
                icon.name: "list-add"
                enabled: newName.text.trim().length > 0
                Controls.ToolTip.text: i18n("A profile with every mod disabled.")
                Controls.ToolTip.visible: hovered
                onClicked: {
                    dialog.show(ModList.createProfile(newName.text, false));
                    if (message.text.length === 0) {
                        newName.text = "";
                    }
                }
            }
            Controls.Button {
                text: i18nc("@action:button", "Copy Current")
                icon.name: "edit-copy"
                enabled: newName.text.trim().length > 0
                Controls.ToolTip.text: i18n("A copy of %1's mod list and load order.", ModList.profile)
                Controls.ToolTip.visible: hovered
                onClicked: {
                    dialog.show(ModList.createProfile(newName.text, true));
                    if (message.text.length === 0) {
                        newName.text = "";
                    }
                }
            }
        }

        Kirigami.InlineMessage {
            id: message
            Layout.fillWidth: true
            type: Kirigami.MessageType.Error
            visible: text.length > 0
            showCloseButton: true
        }

        Controls.ScrollView {
            Layout.fillWidth: true
            Layout.preferredHeight: Kirigami.Units.gridUnit * 12

            ListView {
                clip: true
                model: ModList.profiles

                delegate: Controls.ItemDelegate {
                    id: profileDelegate

                    required property string modelData
                    readonly property bool current: modelData === ModList.profile
                    property bool renaming: false

                    width: ListView.view.width
                    onClicked: if (!renaming) dialog.show(ModList.selectProfile(modelData))

                    contentItem: RowLayout {
                        Controls.Label {
                            Layout.fillWidth: true
                            visible: !profileDelegate.renaming
                            elide: Text.ElideRight
                            font.bold: profileDelegate.current
                            text: profileDelegate.current ? i18nc("@item profile name", "%1 (current)", profileDelegate.modelData) : profileDelegate.modelData
                        }
                        Controls.TextField {
                            id: renameField
                            Layout.fillWidth: true
                            visible: profileDelegate.renaming
                            onAccepted: {
                                profileDelegate.renaming = false;
                                dialog.show(ModList.renameProfile(profileDelegate.modelData, text));
                            }
                            Keys.onEscapePressed: profileDelegate.renaming = false
                        }
                        Controls.ToolButton {
                            icon.name: "edit-rename"
                            display: Controls.AbstractButton.IconOnly
                            text: i18nc("@action:button", "Rename Profile")
                            Controls.ToolTip.text: text
                            Controls.ToolTip.visible: hovered
                            onClicked: {
                                renameField.text = profileDelegate.modelData;
                                profileDelegate.renaming = true;
                                renameField.forceActiveFocus();
                            }
                        }
                        Controls.ToolButton {
                            icon.name: "edit-delete"
                            display: Controls.AbstractButton.IconOnly
                            enabled: !profileDelegate.current
                            text: i18nc("@action:button", "Move Profile to Trash")
                            Controls.ToolTip.text: text
                            Controls.ToolTip.visible: hovered
                            onClicked: dialog.show(ModList.removeProfile(profileDelegate.modelData))
                        }
                    }
                }
            }
        }
    }
}
