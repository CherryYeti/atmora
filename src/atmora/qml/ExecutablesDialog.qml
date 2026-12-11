import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import com.cherryyeti.atmora

// Like Mod Organizer 2's Modify Executables: programs to start with Run, with
// the mods mounted, e.g. xEdit, Nemesis, Pandora, Synthesis or DynDOLOD.
Kirigami.Dialog {
    id: dialog

    // The executable being edited, or -1 for a new one.
    property int editing: -1

    function edit(index) {
        const executable = index >= 0 ? GameLauncher.executables[index] : { title: "", binary: "", arguments: "", workingDirectory: "" };
        editing = index;
        titleField.text = executable.title;
        binaryField.text = executable.binary;
        argumentsField.text = executable.arguments;
        folderField.text = executable.workingDirectory;
        error.text = "";
    }

    title: i18nc("@title:window", "Executables")
    preferredWidth: Kirigami.Units.gridUnit * 40
    padding: Kirigami.Units.largeSpacing
    standardButtons: Kirigami.Dialog.Close
    onAboutToShow: edit(-1)

    RowLayout {
        spacing: Kirigami.Units.largeSpacing

        // The custom executables; the built-in ones (SKSE, the game, BodySlide
        // and FNIS from mods) are always offered by Run.
        ColumnLayout {
            Layout.preferredWidth: Kirigami.Units.gridUnit * 12
            Layout.fillHeight: true

            Controls.ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: Kirigami.Units.gridUnit * 14

                ListView {
                    id: list
                    clip: true
                    model: GameLauncher.executables
                    currentIndex: dialog.editing

                    Kirigami.PlaceholderMessage {
                        anchors.centerIn: parent
                        width: parent.width - Kirigami.Units.gridUnit
                        visible: list.count === 0
                        text: i18n("No executables yet")
                    }

                    delegate: Controls.ItemDelegate {
                        required property var modelData
                        required property int index
                        width: ListView.view.width
                        highlighted: ListView.isCurrentItem
                        text: modelData.title || modelData.binary
                        onClicked: dialog.edit(index)
                    }
                }
            }
            RowLayout {
                Controls.Button {
                    text: i18nc("@action:button", "New")
                    icon.name: "list-add"
                    onClicked: dialog.edit(-1)
                }
                Controls.Button {
                    text: i18nc("@action:button", "Remove")
                    icon.name: "list-remove"
                    enabled: dialog.editing >= 0
                    onClicked: {
                        GameLauncher.removeExecutable(dialog.editing);
                        dialog.edit(-1);
                    }
                }
            }
        }

        Kirigami.FormLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop

            Controls.TextField {
                id: titleField
                Kirigami.FormData.label: i18nc("@label:textbox", "Title:")
                placeholderText: i18nc("@info:placeholder", "e.g. SSEEdit")
            }
            RowLayout {
                Kirigami.FormData.label: i18nc("@label:textbox", "Program:")
                Controls.TextField {
                    id: binaryField
                    Layout.fillWidth: true
                    placeholderText: i18nc("@info:placeholder", "A path, or relative to the game folder")
                }
                Controls.Button {
                    icon.name: "document-open"
                    text: i18nc("@action:button", "Browse…")
                    onClicked: {
                        const chosen = GameLauncher.chooseExecutable();
                        if (chosen.length > 0) {
                            binaryField.text = chosen;
                            if (titleField.text.length === 0) {
                                titleField.text = chosen.split("/").pop().replace(/\.[^.]+$/, "");
                            }
                        }
                    }
                }
            }
            Controls.TextField {
                id: argumentsField
                Kirigami.FormData.label: i18nc("@label:textbox", "Arguments:")
                placeholderText: i18nc("@info:placeholder", "e.g. -quickautoclean")
            }
            RowLayout {
                Kirigami.FormData.label: i18nc("@label:textbox", "Working folder:")
                Controls.TextField {
                    id: folderField
                    Layout.fillWidth: true
                    placeholderText: i18nc("@info:placeholder", "Default: the game folder")
                }
                Controls.Button {
                    icon.name: "document-open-folder"
                    text: i18nc("@action:button", "Browse…")
                    onClicked: {
                        const chosen = GameLauncher.chooseFolder();
                        if (chosen.length > 0) {
                            folderField.text = chosen;
                        }
                    }
                }
            }
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                opacity: 0.7
                font: Kirigami.Theme.smallFont
                text: i18n("Programs in a mod run from the mounted game folder, so they see every enabled mod; what they create goes to Overwrite. Pick one with Run, which mounts the mods first.")
            }
            Controls.Button {
                text: dialog.editing >= 0 ? i18nc("@action:button", "Save") : i18nc("@action:button", "Add")
                icon.name: dialog.editing >= 0 ? "document-save" : "list-add"
                onClicked: {
                    error.text = GameLauncher.saveExecutable(dialog.editing, titleField.text, binaryField.text, argumentsField.text, folderField.text);
                    if (error.text.length === 0 && dialog.editing < 0) {
                        dialog.edit(GameLauncher.executables.length - 1);
                    }
                }
            }
            Kirigami.InlineMessage {
                id: error
                Layout.fillWidth: true
                type: Kirigami.MessageType.Error
                visible: text.length > 0
            }
        }
    }
}
