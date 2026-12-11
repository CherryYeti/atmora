import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import com.cherryyeti.atmora

// The game's plugins in load order, as the game reads them: checkboxes enable
// or disable them and dragging reorders them, both saved to plugins.txt, as in
// Mod Organizer 2. LOOT can sort them too. Plugins the game always loads first
// (base game, Creation Club) stay locked at the top.
ColumnLayout {
    id: pane

    // How many plugins are locked at the top.
    readonly property int lockedCount: ModList.plugins.filter(plugin => plugin.locked).length

    spacing: 0

    RowLayout {
        Layout.fillWidth: true
        Layout.margins: Kirigami.Units.smallSpacing

        Controls.Button {
            text: Loot.busy ? i18nc("@action:button", "Sorting with LOOT…") : i18nc("@action:button", "Sort with LOOT")
            icon.name: "view-sort"
            // Not while a program uses the mounted mods.
            enabled: !Loot.busy && GameLauncher.state === "idle"
            Controls.ToolTip.text: i18n("Mounts the mods, has LOOT sort the load order of the enabled plugins and save it, and unmounts them again. Needs LOOT, e.g. from Flathub (io.github.loot.loot).")
            Controls.ToolTip.visible: hovered
            Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
            onClicked: Loot.sort()
        }
        Controls.BusyIndicator {
            visible: Loot.busy
            running: visible
            implicitWidth: Kirigami.Units.iconSizes.smallMedium
            implicitHeight: Kirigami.Units.iconSizes.smallMedium
        }
        Controls.Label {
            Layout.fillWidth: true
            elide: Text.ElideRight
            opacity: 0.7
            text: i18n("Drag plugins to change the load order.")
        }
    }

    // Like Mod Organizer 2's missing masters flag.
    Kirigami.InlineMessage {
        Layout.fillWidth: true
        Layout.margins: Kirigami.Units.smallSpacing
        type: Kirigami.MessageType.Warning
        visible: ModList.missingMasters > 0
        text: i18np("%1 enabled plugin needs masters that are not enabled or not installed. The game will not load it, or crash. Install and enable the missing masters, or disable the plugin's mod.",
                    "%1 enabled plugins need masters that are not enabled or not installed. The game will not load them, or crash. Install and enable the missing masters, or disable the plugins' mods.",
                    ModList.missingMasters)
    }

    Controls.ScrollView {
        Layout.fillWidth: true
        Layout.fillHeight: true

        ListView {
            id: pluginList
            objectName: "pluginList"
            clip: true
            model: ModList.plugins

            DragReorder {
                id: reorder
                view: pluginList
                firstSlot: pane.lockedCount
                onMoveRequested: (from, to) => ModList.movePlugin(ModList.plugins[from].name, to)
            }

            Kirigami.PlaceholderMessage {
                anchors.centerIn: parent
                width: parent.width - Kirigami.Units.gridUnit * 4
                visible: pluginList.count === 0
                icon.name: "extension"
                text: i18n("No plugins found")
            }

            delegate: Controls.ItemDelegate {
                id: pluginDelegate

                required property var modelData
                required property int index

                width: ListView.view.width
                opacity: reorder.dragFrom === index ? 0.5 : 1

                DragHandler {
                    target: null
                    enabled: !pluginDelegate.modelData.locked
                    xAxis.enabled: false
                    onActiveChanged: active ? reorder.start(pluginDelegate.index) : reorder.finish()
                    onCentroidChanged: {
                        if (active) {
                            reorder.update(pluginDelegate.mapToItem(pluginList, centroid.position.x, centroid.position.y).y);
                        }
                    }
                }

                contentItem: RowLayout {
                    spacing: Kirigami.Units.largeSpacing

                    Kirigami.Icon {
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: Kirigami.Units.iconSizes.small
                        source: "handle-sort"
                        opacity: pluginDelegate.modelData.locked ? 0 : pluginDelegate.hovered ? 0.8 : 0.3
                        HoverHandler {
                            cursorShape: pluginDelegate.modelData.locked ? Qt.ArrowCursor : Qt.SizeVerCursor
                        }
                    }
                    Controls.CheckBox {
                        checked: pluginDelegate.modelData.enabled
                        enabled: !pluginDelegate.modelData.locked
                        onToggled: ModList.setPluginEnabled(pluginDelegate.modelData.name, checked)
                    }
                    Controls.Label {
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        text: pluginDelegate.modelData.name
                        opacity: pluginDelegate.modelData.locked || !pluginDelegate.modelData.enabled ? 0.7 : 1
                    }
                    Kirigami.Icon {
                        visible: pluginDelegate.modelData.missingMasters.length > 0
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: Kirigami.Units.iconSizes.small
                        source: "dialog-warning"
                        Controls.ToolTip.text: i18n("Missing masters: %1", pluginDelegate.modelData.missingMasters.join(", "))
                        Controls.ToolTip.visible: mastersHover.hovered
                        HoverHandler {
                            id: mastersHover
                        }
                    }
                    Kirigami.Icon {
                        visible: pluginDelegate.modelData.locked
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: Kirigami.Units.iconSizes.small
                        source: "object-locked"
                        Controls.ToolTip.text: i18n("Always loaded by the game")
                        Controls.ToolTip.visible: lockHover.hovered
                        HoverHandler {
                            id: lockHover
                        }
                    }
                    Controls.Label {
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 3
                        horizontalAlignment: Text.AlignRight
                        opacity: 0.7
                        text: pluginDelegate.index
                    }
                }
            }
        }
    }
}
