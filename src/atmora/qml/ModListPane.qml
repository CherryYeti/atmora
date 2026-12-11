import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import com.cherryyeti.atmora

// The mod list, laid out like Mod Organizer 2's: lowest priority first, with
// separators, categories, search, filters, sortable columns, multi-select, a
// context menu and drag and drop reordering, and the Overwrite row at the end.
ColumnLayout {
    id: pane

    // Asks the window to show a mod's files, or to confirm uninstalling.
    signal showFilesRequested(string name)
    signal uninstallRequested(var names)
    signal createModFromOverwriteRequested()
    signal clearOverwriteRequested()

    // "priority", "name", "category" or "version", and the direction.
    property string sortColumn: "priority"
    property bool sortAscending: true
    // Names of the selected mods, and the row a Shift selection extends from.
    property var selection: []
    property int selectionAnchor: -1

    readonly property bool filtering: search.text.trim().length > 0 || stateFilter.currentValue !== "all" || categoryFilter.currentIndex > 0
    // Dragging changes priorities, so only in the full list in priority order.
    readonly property bool reorderable: sortColumn === "priority" && sortAscending && !filtering

    readonly property var shownMods: {
        const text = search.text.trim().toLowerCase();
        const state = stateFilter.currentValue;
        const category = categoryFilter.currentIndex === 0 ? null : categoryFilter.currentIndex === 1 ? "" : categoryFilter.currentText;
        const mods = ModList.mods.filter(mod => {
            if (mod.separator) {
                // Dividers only make sense in the full list in priority order.
                return !filtering && sortColumn === "priority";
            }
            if (text.length > 0 && !mod.name.toLowerCase().includes(text) && !mod.category.toLowerCase().includes(text)) {
                return false;
            }
            if (category !== null && mod.category !== category) {
                return false;
            }
            switch (state) {
            case "enabled": return mod.enabled;
            case "disabled": return !mod.enabled;
            case "conflicts": return mod.overrides > 0 || mod.overridden > 0;
            case "overridden": return mod.overridden > 0;
            case "updates": return mod.updateVersion.length > 0;
            default: return true;
            }
        });
        const key = {
            "name": mod => mod.name.toLowerCase(),
            "category": mod => mod.category.toLowerCase(),
            "version": mod => mod.version,
            "priority": mod => mod.priority,
        }[sortColumn];
        return mods.sort((a, b) => {
            const left = key(a), right = key(b);
            const order = typeof left === "number" ? left - right : left.localeCompare(right, undefined, { numeric: true, sensitivity: "base" });
            return (sortAscending ? order : -order) || a.priority - b.priority;
        });
    }

    function isSelected(name) {
        return selection.indexOf(name) >= 0;
    }

    // Selects like a file manager: plain click one, Ctrl toggles, Shift a range.
    function select(index, modifiers) {
        const name = shownMods[index].name;
        if (modifiers & Qt.ShiftModifier && selectionAnchor >= 0) {
            const from = Math.min(selectionAnchor, index), to = Math.max(selectionAnchor, index);
            selection = shownMods.slice(from, to + 1).map(mod => mod.name);
            return;
        }
        if (modifiers & Qt.ControlModifier) {
            selection = isSelected(name) ? selection.filter(other => other !== name) : selection.concat([name]);
        } else {
            selection = [name];
        }
        selectionAnchor = index;
    }

    // The mods an action applies to: the selection, without separators.
    function selectedMods() {
        return ModList.mods.filter(mod => isSelected(mod.name) && !mod.separator);
    }

    // A column header; clicking it sorts by the column, again reverses.
    component SortHeader: Controls.ToolButton {
        required property string column
        flat: true
        font.bold: true
        icon.name: pane.sortColumn === column ? (pane.sortAscending ? "view-sort-ascending" : "view-sort-descending") : ""
        onClicked: {
            pane.sortAscending = pane.sortColumn === column ? !pane.sortAscending : true;
            pane.sortColumn = column;
        }
    }

    spacing: 0

    RowLayout {
        Layout.fillWidth: true
        Layout.margins: Kirigami.Units.smallSpacing
        spacing: Kirigami.Units.smallSpacing

        Controls.Label {
            text: i18nc("@label:listbox", "Profile:")
        }
        Controls.ComboBox {
            Layout.fillWidth: true
            model: ModList.profiles
            currentIndex: ModList.profiles.indexOf(ModList.profile)
            onActivated: errorMessage.text = ModList.selectProfile(currentText)
        }
        Controls.ToolButton {
            icon.name: "configure"
            display: Controls.AbstractButton.IconOnly
            text: i18nc("@action:button", "Manage Profiles…")
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: hovered
            onClicked: profilesDialog.open()
        }
        Controls.BusyIndicator {
            visible: ModUpdates.busy
            running: visible
            implicitWidth: Kirigami.Units.iconSizes.smallMedium
            implicitHeight: Kirigami.Units.iconSizes.smallMedium
        }
        Controls.Button {
            text: i18nc("@action:button", "Check for Updates")
            icon.name: "view-refresh"
            enabled: !ModUpdates.busy
            Controls.ToolTip.text: i18n("Asks Nexus Mods whether the installed mods have newer files. Only mods downloaded from Nexus Mods or whose archive was found there can be checked.")
            Controls.ToolTip.visible: hovered
            Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
            onClicked: ModUpdates.check()
        }
    }

    // Search and filters, like Mod Organizer 2's filter box and panel.
    RowLayout {
        Layout.fillWidth: true
        Layout.leftMargin: Kirigami.Units.smallSpacing
        Layout.rightMargin: Kirigami.Units.smallSpacing
        Layout.bottomMargin: Kirigami.Units.smallSpacing
        spacing: Kirigami.Units.smallSpacing

        Kirigami.SearchField {
            id: search
            Layout.fillWidth: true
            placeholderText: i18nc("@info:placeholder", "Search mods…")
        }
        Controls.ComboBox {
            id: stateFilter
            textRole: "text"
            valueRole: "value"
            model: [
                { value: "all", text: i18nc("@item:inlistbox mod filter", "All mods") },
                { value: "enabled", text: i18nc("@item:inlistbox mod filter", "Enabled") },
                { value: "disabled", text: i18nc("@item:inlistbox mod filter", "Disabled") },
                { value: "conflicts", text: i18nc("@item:inlistbox mod filter", "With conflicts") },
                { value: "overridden", text: i18nc("@item:inlistbox mod filter", "Overridden") },
                { value: "updates", text: i18nc("@item:inlistbox mod filter", "Update available") }
            ]
        }
        Controls.ComboBox {
            id: categoryFilter
            model: [i18nc("@item:inlistbox", "All categories"), i18nc("@item:inlistbox", "No category")].concat(ModList.categories)
        }
    }

    Kirigami.Separator {
        Layout.fillWidth: true
    }

    // Column headers; clicking one sorts by it, again reverses.
    RowLayout {
        Layout.fillWidth: true
        Layout.leftMargin: Kirigami.Units.largeSpacing
        Layout.rightMargin: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.largeSpacing

        SortHeader {
            column: "name"
            text: i18nc("@title:column", "Mod Name")
        }
        Item {
            Layout.fillWidth: true
        }
        SortHeader {
            Layout.preferredWidth: Kirigami.Units.gridUnit * 6
            column: "category"
            text: i18nc("@title:column", "Category")
        }
        SortHeader {
            Layout.preferredWidth: Kirigami.Units.gridUnit * 5
            column: "version"
            text: i18nc("@title:column", "Version")
        }
        SortHeader {
            Layout.preferredWidth: Kirigami.Units.gridUnit * 6
            column: "priority"
            text: i18nc("@title:column", "Priority")
        }
    }

    Controls.ScrollView {
        Layout.fillWidth: true
        Layout.fillHeight: true

        ListView {
            id: modList
            objectName: "modList"
            clip: true
            model: pane.shownMods
            keyNavigationEnabled: false

            DragReorder {
                id: reorder
                view: modList
                onMoveRequested: (from, to) => ModList.move(pane.shownMods[from].name, to)
            }

            Kirigami.PlaceholderMessage {
                anchors.centerIn: parent
                width: parent.width - Kirigami.Units.gridUnit * 4
                visible: modList.count === 0
                icon.name: pane.filtering ? "edit-find" : "package-x-generic"
                text: pane.filtering ? i18n("No matching mods") : i18n("No mods installed")
                explanation: pane.filtering ? "" : i18n("Mods in this instance's mods folder are listed here.")
            }

            // Like Mod Organizer 2's Overwrite entry: the loose files programs
            // created while the mods were mounted, mounted above every mod.
            footer: Controls.ItemDelegate {
                id: overwriteDelegate

                readonly property int files: ModList.overwrite.files || 0

                width: ListView.view.width
                Controls.ToolTip.text: i18n("Loose files that programs created while the mods were mounted. They are mounted above every mod.")
                Controls.ToolTip.visible: hovered
                Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
                onClicked: pane.showFilesRequested("*overwrite")
                contentItem: RowLayout {
                    spacing: Kirigami.Units.largeSpacing

                    Kirigami.Icon {
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: Kirigami.Units.iconSizes.small
                        source: "document-save"
                    }
                    Controls.Label {
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        font.italic: true
                        text: i18np("Overwrite (%1 loose file)", "Overwrite (%1 loose files)", overwriteDelegate.files)
                        opacity: overwriteDelegate.files > 0 ? 1 : 0.7
                    }
                    Controls.Label {
                        visible: (ModList.overwrite.overrides || 0) > 0
                        color: Kirigami.Theme.positiveTextColor
                        text: i18nc("@info number of files this mod overrides", "+%1", ModList.overwrite.overrides || 0)
                        Controls.ToolTip.visible: overwriteOverridesHover.hovered
                        Controls.ToolTip.text: i18np("Overrides %1 file of %2", "Overrides %1 files of %2",
                            ModList.overwrite.overrides || 0, (ModList.overwrite.overridesMods || []).join(", "))
                        HoverHandler {
                            id: overwriteOverridesHover
                        }
                    }
                    Controls.ToolButton {
                        icon.name: "list-add"
                        display: Controls.AbstractButton.IconOnly
                        text: i18nc("@action:button", "Create Mod from Loose Files")
                        enabled: overwriteDelegate.files > 0
                        Controls.ToolTip.text: text
                        Controls.ToolTip.visible: hovered
                        onClicked: pane.createModFromOverwriteRequested()
                    }
                    Controls.ToolButton {
                        icon.name: "edit-clear-all"
                        display: Controls.AbstractButton.IconOnly
                        text: i18nc("@action:button", "Clear Loose Files")
                        enabled: overwriteDelegate.files > 0
                        Controls.ToolTip.text: text
                        Controls.ToolTip.visible: hovered
                        onClicked: pane.clearOverwriteRequested()
                    }
                }
            }

            delegate: Item {
                id: modDelegate

                required property var modelData
                required property int index
                readonly property bool selected: pane.isSelected(modelData.name)

                width: ListView.view.width
                implicitHeight: row.implicitHeight + Kirigami.Units.smallSpacing * 2
                opacity: reorder.dragFrom === index ? 0.5 : 1

                Rectangle {
                    anchors.fill: parent
                    color: modDelegate.selected ? Kirigami.Theme.highlightColor
                        : rowHover.hovered ? Qt.alpha(Kirigami.Theme.highlightColor, 0.2)
                        : modDelegate.modelData.separator ? Qt.alpha(Kirigami.Theme.textColor, 0.06)
                        : "transparent"
                    opacity: modDelegate.selected ? 0.35 : 1
                }

                HoverHandler {
                    id: rowHover
                }
                // Click selects (Ctrl toggles, Shift extends), double click shows
                // the files, right click opens the menu. Below the row's
                // contents, so the checkbox and buttons get their own clicks.
                MouseArea {
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    onClicked: mouse => {
                        if (mouse.button === Qt.RightButton) {
                            if (!modDelegate.selected) {
                                pane.select(modDelegate.index, Qt.NoModifier);
                            }
                            contextMenu.forPriority = modDelegate.modelData.priority;
                            contextMenu.popup();
                        } else {
                            pane.select(modDelegate.index, mouse.modifiers);
                        }
                    }
                    onDoubleClicked: mouse => {
                        if (mouse.button === Qt.LeftButton && !modDelegate.modelData.separator) {
                            pane.showFilesRequested(modDelegate.modelData.name);
                        }
                    }
                }
                // Dragging moves the mod (or separator); lower in the list means
                // higher priority. Only in the unfiltered list in priority order.
                DragHandler {
                    target: null
                    enabled: pane.reorderable
                    xAxis.enabled: false
                    onActiveChanged: active ? reorder.start(modDelegate.index) : reorder.finish()
                    onCentroidChanged: {
                        if (active) {
                            reorder.update(modDelegate.mapToItem(modList, centroid.position.x, centroid.position.y).y);
                        }
                    }
                }

                RowLayout {
                    id: row
                    anchors.fill: parent
                    anchors.leftMargin: Kirigami.Units.largeSpacing
                    anchors.rightMargin: Kirigami.Units.largeSpacing
                    spacing: Kirigami.Units.largeSpacing

                    Kirigami.Icon {
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: Kirigami.Units.iconSizes.small
                        source: "handle-sort"
                        visible: pane.reorderable
                        opacity: rowHover.hovered || reorder.dragFrom === modDelegate.index ? 0.8 : 0.3
                        HoverHandler {
                            cursorShape: Qt.SizeVerCursor
                        }
                    }
                    Controls.CheckBox {
                        visible: !modDelegate.modelData.separator
                        checked: modDelegate.modelData.enabled
                        onToggled: {
                            // A selected row toggles the whole selection.
                            const names = modDelegate.selected ? pane.selectedMods().map(mod => mod.name) : [modDelegate.modelData.name];
                            ModList.setEnabledMany(names, checked);
                        }
                    }
                    Controls.Label {
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        text: modDelegate.modelData.displayName
                        font.bold: modDelegate.modelData.separator
                        font.italic: modDelegate.modelData.separator
                        opacity: modDelegate.modelData.enabled || modDelegate.modelData.separator ? 1 : 0.7
                    }
                    // A newer file on Nexus Mods, found by Check for Updates.
                    Controls.ToolButton {
                        visible: modDelegate.modelData.updateVersion.length > 0
                        icon.name: "update-low"
                        text: i18nc("@action:button %1 is a version", "Update %1", modDelegate.modelData.updateVersion)
                        Controls.ToolTip.text: i18n("Version %1 is on Nexus Mods. Open the mod's files page to download it.", modDelegate.modelData.updateVersion)
                        Controls.ToolTip.visible: hovered
                        onClicked: Qt.openUrlExternally(modDelegate.modelData.nexusUrl)
                    }
                    // Conflicts with other enabled mods: files this mod wins (+)
                    // and loses (−).
                    Controls.Label {
                        visible: modDelegate.modelData.overrides > 0
                        color: Kirigami.Theme.positiveTextColor
                        text: i18nc("@info number of files this mod overrides", "+%1", modDelegate.modelData.overrides)
                        Controls.ToolTip.visible: overridesHover.hovered
                        Controls.ToolTip.text: i18np("Overrides %1 file of %2", "Overrides %1 files of %2",
                            modDelegate.modelData.overrides, modDelegate.modelData.overridesMods.join(", "))
                        HoverHandler {
                            id: overridesHover
                        }
                    }
                    Controls.Label {
                        visible: modDelegate.modelData.overridden > 0
                        color: Kirigami.Theme.negativeTextColor
                        text: i18nc("@info number of files of this mod that others override", "−%1", modDelegate.modelData.overridden)
                        Controls.ToolTip.visible: overriddenHover.hovered
                        Controls.ToolTip.text: i18np("%1 file overridden by %2", "%1 files overridden by %2",
                            modDelegate.modelData.overridden, modDelegate.modelData.overriddenBy.join(", "))
                        HoverHandler {
                            id: overriddenHover
                        }
                    }
                    Controls.Label {
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 6
                        horizontalAlignment: Text.AlignHCenter
                        elide: Text.ElideRight
                        opacity: 0.8
                        text: modDelegate.modelData.category
                    }
                    Controls.Label {
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 5
                        horizontalAlignment: Text.AlignHCenter
                        elide: Text.ElideRight
                        text: modDelegate.modelData.version
                    }
                    Controls.Label {
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 6
                        horizontalAlignment: Text.AlignHCenter
                        text: modDelegate.modelData.priority
                    }
                }
            }
        }
    }

    // Acts on the selected mods.
    Controls.Menu {
        id: contextMenu

        // Where Add Separator puts the new separator: above the clicked row.
        property int forPriority: 0
        readonly property var mods: pane.selection.length > 0 ? pane.selectedMods() : []
        readonly property var single: mods.length === 1 ? mods[0] : null

        Controls.MenuItem {
            text: i18nc("@action:inmenu", "Enable")
            icon.name: "checkbox"
            enabled: contextMenu.mods.length > 0
            onTriggered: ModList.setEnabledMany(contextMenu.mods.map(mod => mod.name), true)
        }
        Controls.MenuItem {
            text: i18nc("@action:inmenu", "Disable")
            icon.name: "dialog-cancel"
            enabled: contextMenu.mods.length > 0
            onTriggered: ModList.setEnabledMany(contextMenu.mods.map(mod => mod.name), false)
        }
        Controls.MenuSeparator {}
        Controls.MenuItem {
            text: i18nc("@action:inmenu", "Show Files")
            icon.name: "document-preview"
            enabled: contextMenu.single !== null
            onTriggered: pane.showFilesRequested(contextMenu.single.name)
        }
        Controls.MenuItem {
            text: i18nc("@action:inmenu", "Open on Nexus Mods")
            icon.name: "internet-services"
            enabled: contextMenu.single !== null && contextMenu.single.nexusUrl.length > 0
            onTriggered: Qt.openUrlExternally(contextMenu.single.nexusUrl)
        }
        Controls.MenuItem {
            text: i18nc("@action:inmenu", "Rename…")
            icon.name: "edit-rename"
            enabled: contextMenu.single !== null
            onTriggered: {
                renameDialog.name = contextMenu.single.name;
                renameField.text = contextMenu.single.displayName;
                renameDialog.open();
            }
        }
        Controls.MenuItem {
            text: i18nc("@action:inmenu", "Set Category…")
            icon.name: "tag"
            enabled: contextMenu.mods.length > 0
            onTriggered: {
                categoryDialog.names = contextMenu.mods.map(mod => mod.name);
                categoryField.editText = contextMenu.single ? contextMenu.single.category : "";
                categoryDialog.open();
            }
        }
        Controls.MenuItem {
            text: i18nc("@action:inmenu", "Add Separator Above…")
            icon.name: "insert-horizontal-rule"
            enabled: pane.reorderable
            onTriggered: {
                separatorName.text = "";
                separatorDialog.open();
            }
        }
        Controls.MenuSeparator {}
        Controls.MenuItem {
            text: pane.selection.length > 1 ? i18nc("@action:inmenu", "Uninstall Selected…") : i18nc("@action:inmenu", "Uninstall…")
            icon.name: "edit-delete"
            enabled: pane.selection.length > 0
            // Separators are removed the same way.
            onTriggered: pane.uninstallRequested(pane.selection.slice())
        }
    }

    Kirigami.Dialog {
        id: categoryDialog

        property var names: []

        title: i18nc("@title:window", "Set Category")
        preferredWidth: Kirigami.Units.gridUnit * 20
        padding: Kirigami.Units.largeSpacing
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onAccepted: ModList.setCategory(names, categoryField.editText)

        ColumnLayout {
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: i18np("Category for %1 mod; leave empty for none:", "Category for %1 mods; leave empty for none:", categoryDialog.names.length)
            }
            Controls.ComboBox {
                id: categoryField
                Layout.fillWidth: true
                editable: true
                model: ModList.categories
            }
        }
    }

    Kirigami.Dialog {
        id: separatorDialog

        title: i18nc("@title:window", "Add Separator")
        preferredWidth: Kirigami.Units.gridUnit * 20
        padding: Kirigami.Units.largeSpacing
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onAccepted: {
            const error = ModList.addSeparator(separatorName.text, contextMenu.forPriority);
            if (error.length > 0) {
                errorMessage.text = error;
            }
        }

        Controls.TextField {
            id: separatorName
            placeholderText: i18nc("@info:placeholder", "Separator name, e.g. Graphics")
        }
    }

    Kirigami.Dialog {
        id: renameDialog

        property string name: ""

        title: i18nc("@title:window", "Rename Mod")
        preferredWidth: Kirigami.Units.gridUnit * 20
        padding: Kirigami.Units.largeSpacing
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onOpened: renameField.forceActiveFocus()
        onAccepted: {
            errorMessage.text = ModList.renameMod(name, renameField.text);
            // The selection holds the old name.
            if (errorMessage.text.length === 0) {
                pane.selection = [];
            }
        }

        Controls.TextField {
            id: renameField
            onAccepted: renameDialog.accept()
        }
    }

    ProfilesDialog {
        id: profilesDialog
    }

    // Errors of the actions above.
    Kirigami.InlineMessage {
        id: errorMessage
        Layout.fillWidth: true
        type: Kirigami.MessageType.Error
        visible: text.length > 0
        showCloseButton: true
    }
}
