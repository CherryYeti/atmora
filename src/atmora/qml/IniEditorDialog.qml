import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import com.cherryyeti.atmora

// Edits the game's INI files (Skyrim.ini, SkyrimPrefs.ini, SkyrimCustom.ini)
// in its Proton prefix, like Mod Organizer 2's INI editor.
Kirigami.Dialog {
    id: dialog

    property bool modified: false

    function load() {
        editor.text = GameFiles.readIni(fileBox.currentText);
        modified = false;
        message.text = "";
    }

    title: i18nc("@title:window", "Edit INI Files")
    preferredWidth: Kirigami.Units.gridUnit * 44
    padding: Kirigami.Units.largeSpacing
    standardButtons: Kirigami.Dialog.NoButton
    onAboutToShow: load()

    customFooterActions: [
        Kirigami.Action {
            text: i18nc("@action:button", "Save")
            icon.name: "document-save"
            enabled: dialog.modified
            onTriggered: {
                const error = GameFiles.writeIni(fileBox.currentText, editor.text);
                message.type = error.length > 0 ? Kirigami.MessageType.Error : Kirigami.MessageType.Positive;
                message.text = error.length > 0 ? error : i18n("Saved %1. The previous version is kept as %1.atmora-backup.", fileBox.currentText);
                dialog.modified = error.length > 0;
            }
        },
        Kirigami.Action {
            text: i18nc("@action:button", "Revert")
            icon.name: "document-revert"
            enabled: dialog.modified
            onTriggered: dialog.load()
        },
        Kirigami.Action {
            text: i18nc("@action:button", "Close")
            icon.name: "dialog-close"
            onTriggered: dialog.close()
        }
    ]

    ColumnLayout {
        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Controls.Label {
                text: i18nc("@label:listbox", "File:")
            }
            Controls.ComboBox {
                id: fileBox
                model: GameFiles.iniFiles
                // Switching files drops unsaved changes, so only when saved.
                enabled: !dialog.modified
                onActivated: dialog.load()
            }
            Controls.Label {
                Layout.fillWidth: true
                visible: dialog.modified
                opacity: 0.7
                text: i18n("Save or revert to switch files.")
            }
        }

        Kirigami.InlineMessage {
            id: message
            Layout.fillWidth: true
            visible: text.length > 0
            showCloseButton: true
        }

        // A fixed height, so long files scroll here instead of growing the
        // dialog; also fits small windows.
        Controls.ScrollView {
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(Kirigami.Units.gridUnit * 26, applicationWindow().height * 0.55)

            Controls.TextArea {
                id: editor
                font.family: "monospace"
                wrapMode: TextEdit.NoWrap
                placeholderText: i18n("This file does not exist yet; saving creates it.")
                onTextChanged: if (activeFocus) dialog.modified = true
            }
        }
    }
}
