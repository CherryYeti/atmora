import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import com.cherryyeti.atmora

// Backups of the mod list (modlist.txt) and load order (plugins.txt), like
// Mod Organizer 2's backup and restore buttons.
Kirigami.Dialog {
    id: dialog

    // Emitted after a restore, so the window reloads the mod list.
    signal restored()

    title: i18nc("@title:window", "Backups")
    preferredWidth: Kirigami.Units.gridUnit * 30
    padding: Kirigami.Units.largeSpacing
    standardButtons: Kirigami.Dialog.Close

    ColumnLayout {
        spacing: Kirigami.Units.smallSpacing

        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: i18n("A backup keeps the mod list (which mods are enabled, and their priorities) and the plugin load order. Restoring one first backs up the current state.")
        }
        Controls.Button {
            text: i18nc("@action:button", "Back Up Now")
            icon.name: "document-save"
            onClicked: message.text = GameFiles.createBackup()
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
            Layout.preferredHeight: Kirigami.Units.gridUnit * 16

            ListView {
                id: list
                clip: true
                model: GameFiles.backups

                Kirigami.PlaceholderMessage {
                    anchors.centerIn: parent
                    width: parent.width - Kirigami.Units.gridUnit * 2
                    visible: list.count === 0
                    text: i18n("No backups yet")
                }

                delegate: Controls.ItemDelegate {
                    id: backupDelegate

                    required property var modelData

                    width: ListView.view.width
                    contentItem: RowLayout {
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0
                            Controls.Label {
                                text: backupDelegate.modelData.name
                            }
                            Controls.Label {
                                opacity: 0.7
                                font: Kirigami.Theme.smallFont
                                text: i18nc("@info", "%1 mods, %2 plugins", backupDelegate.modelData.mods, backupDelegate.modelData.plugins)
                            }
                        }
                        Controls.Button {
                            text: i18nc("@action:button", "Restore")
                            icon.name: "document-revert"
                            onClicked: {
                                message.text = GameFiles.restoreBackup(backupDelegate.modelData.name);
                                if (message.text.length === 0) {
                                    dialog.restored();
                                }
                            }
                        }
                        Controls.ToolButton {
                            icon.name: "edit-delete"
                            display: Controls.AbstractButton.IconOnly
                            text: i18nc("@action:button", "Delete Backup")
                            Controls.ToolTip.text: text
                            Controls.ToolTip.visible: hovered
                            onClicked: GameFiles.deleteBackup(backupDelegate.modelData.name)
                        }
                    }
                }
            }
        }
    }
}
