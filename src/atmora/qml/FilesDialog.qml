import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import com.cherryyeti.atmora

// Lists FileListing's files: what is inside a downloaded archive, or what an
// installed mod adds to the game folder.
Kirigami.Dialog {
    id: dialog
    objectName: "filesDialog"

    readonly property var shownFiles: {
        const filter = filterField.text.toLowerCase();
        return filter.length > 0 ? FileListing.files.filter(file => file.path.toLowerCase().includes(filter) || file.archive.toLowerCase().includes(filter) || file.note.toLowerCase().includes(filter)) : FileListing.files;
    }

    title: FileListing.kind === "mod" ? i18nc("@title:window %1 is a mod name", "Files of %1", FileListing.name)
        : i18nc("@title:window %1 is an archive file name", "Contents of %1", FileListing.name)
    preferredWidth: Kirigami.Units.gridUnit * 36
    padding: Kirigami.Units.largeSpacing
    standardButtons: Kirigami.Dialog.Close

    onAboutToShow: filterField.text = ""

    ColumnLayout {
        spacing: Kirigami.Units.smallSpacing

        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            opacity: 0.7
            text: FileListing.kind === "mod"
                ? i18n("Where the mod's files appear when it is mounted, relative to the game folder. When several enabled mods have the same file, the one with the highest priority wins. Files in the mod's archives (.bsa) are listed too: archives override each other in plugin load order, and loose files override every archive.")
                : i18n("The files in the archive, before installing.")
        }

        Kirigami.SearchField {
            id: filterField
            Layout.fillWidth: true
            placeholderText: i18nc("@info:placeholder", "Filter files…")
        }

        Kirigami.InlineMessage {
            Layout.fillWidth: true
            type: Kirigami.MessageType.Error
            visible: text.length > 0
            text: FileListing.error
        }

        // A fixed height, so the dialog does not grow to fit thousands of
        // files and scroll as a whole.
        Controls.ScrollView {
            Layout.fillWidth: true
            // Also fits small windows, where a taller dialog cannot be placed.
            Layout.preferredHeight: Math.min(Kirigami.Units.gridUnit * 22, applicationWindow().height * 0.5)

            ListView {
                id: fileList
                clip: true
                model: dialog.shownFiles

                Controls.BusyIndicator {
                    anchors.centerIn: parent
                    running: FileListing.busy
                }
                Kirigami.PlaceholderMessage {
                    anchors.centerIn: parent
                    width: parent.width - Kirigami.Units.gridUnit * 4
                    visible: !FileListing.busy && FileListing.error.length === 0 && fileList.count === 0
                    text: filterField.text.length > 0 ? i18n("No matching files") : i18n("No files")
                }

                delegate: RowLayout {
                    required property var modelData
                    width: ListView.view.width
                    spacing: Kirigami.Units.largeSpacing

                    Controls.Label {
                        Layout.fillWidth: true
                        elide: Text.ElideMiddle
                        padding: Kirigami.Units.smallSpacing
                        text: modelData.path
                        // Files another mod replaces are not mounted.
                        font.strikeout: modelData.overridden
                        opacity: modelData.overridden ? 0.6 : 1
                    }
                    Controls.Label {
                        Layout.maximumWidth: Kirigami.Units.gridUnit * 10
                        visible: text.length > 0
                        elide: Text.ElideMiddle
                        opacity: 0.7
                        text: modelData.archive
                    }
                    Controls.Label {
                        Layout.maximumWidth: Kirigami.Units.gridUnit * 14
                        visible: text.length > 0
                        elide: Text.ElideRight
                        rightPadding: Kirigami.Units.smallSpacing
                        color: modelData.overridden ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.positiveTextColor
                        text: modelData.note
                    }
                }
            }
        }

        Controls.Label {
            Layout.fillWidth: true
            visible: !FileListing.busy
            opacity: 0.7
            text: filterField.text.length > 0
                ? i18np("%2 of %1 file", "%2 of %1 files", FileListing.files.length, dialog.shownFiles.length)
                : i18np("%1 file", "%1 files", FileListing.files.length)
        }
    }
}
