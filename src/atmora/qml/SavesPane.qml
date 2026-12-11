import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import com.cherryyeti.atmora

// The game's saves, newest first, like Mod Organizer 2's Saves tab: each
// save flags the plugins it was made with that are not enabled now, since
// loading it then loses whatever those plugins added.
ColumnLayout {
    id: pane

    // Lowercase names of the plugins the game loads with the current setup.
    readonly property var enabledPlugins: {
        const names = {};
        for (const plugin of ModList.plugins) {
            if (plugin.enabled) {
                names[plugin.name.toLowerCase()] = true;
            }
        }
        return names;
    }

    function missing(save) {
        return save.plugins.filter(name => !pane.enabledPlugins[name.toLowerCase()]);
    }

    spacing: 0
    Component.onCompleted: Saves.refresh()

    RowLayout {
        Layout.fillWidth: true
        Layout.margins: Kirigami.Units.smallSpacing

        Controls.Button {
            text: i18nc("@action:button", "Refresh")
            icon.name: "view-refresh"
            enabled: !Saves.busy
            onClicked: Saves.refresh()
        }
        Controls.BusyIndicator {
            visible: Saves.busy
            running: visible
            implicitWidth: Kirigami.Units.iconSizes.smallMedium
            implicitHeight: Kirigami.Units.iconSizes.smallMedium
        }
        Controls.Label {
            Layout.fillWidth: true
            elide: Text.ElideMiddle
            opacity: 0.7
            text: Saves.folder
        }
        Controls.ToolButton {
            icon.name: "document-open-folder"
            display: Controls.AbstractButton.IconOnly
            text: i18nc("@action:button", "Open Saves Folder")
            enabled: Saves.folder.length > 0
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: hovered
            onClicked: Qt.openUrlExternally("file://" + Saves.folder)
        }
    }

    Controls.ScrollView {
        Layout.fillWidth: true
        Layout.fillHeight: true

        ListView {
            id: saveList
            clip: true
            model: Saves.saves

            Kirigami.PlaceholderMessage {
                anchors.centerIn: parent
                width: parent.width - Kirigami.Units.gridUnit * 4
                visible: saveList.count === 0 && !Saves.busy
                icon.name: "document-save"
                text: i18n("No saves found")
            }

            delegate: Controls.ItemDelegate {
                id: saveDelegate

                required property var modelData
                readonly property var missingPlugins: pane.missing(modelData)

                width: ListView.view.width
                contentItem: RowLayout {
                    spacing: Kirigami.Units.largeSpacing

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0

                        Controls.Label {
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            text: i18nc("@info %1 player name, %2 level, %3 location", "%1, level %2, %3", saveDelegate.modelData.player, saveDelegate.modelData.level, saveDelegate.modelData.location)
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            elide: Text.ElideMiddle
                            opacity: 0.7
                            font: Kirigami.Theme.smallFont
                            text: i18nc("@info %1 date, %2 file name", "%1 · %2",
                                new Date(saveDelegate.modelData.modified * 1000).toLocaleString(Qt.locale(), Locale.ShortFormat), saveDelegate.modelData.file)
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            visible: saveDelegate.missingPlugins.length > 0
                            wrapMode: Text.WordWrap
                            color: Kirigami.Theme.negativeTextColor
                            font: Kirigami.Theme.smallFont
                            text: i18np("Needs %1 plugin that is not enabled: %2", "Needs %1 plugins that are not enabled: %2",
                                saveDelegate.missingPlugins.length, saveDelegate.missingPlugins.join(", "))
                        }
                    }
                    Kirigami.Icon {
                        implicitWidth: Kirigami.Units.iconSizes.smallMedium
                        implicitHeight: Kirigami.Units.iconSizes.smallMedium
                        source: saveDelegate.missingPlugins.length > 0 ? "dialog-warning" : "checkmark"
                        Controls.ToolTip.text: saveDelegate.missingPlugins.length > 0
                            ? i18n("Loading this save without these plugins loses what they added to it.")
                            : i18np("All %1 plugin of this save is enabled.", "All %1 plugins of this save are enabled.", saveDelegate.modelData.plugins.length)
                        Controls.ToolTip.visible: saveIconHover.hovered
                        HoverHandler {
                            id: saveIconHover
                        }
                    }
                }
            }
        }
    }
}
