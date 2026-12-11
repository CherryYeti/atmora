import QtQuick
import org.kde.kirigami as Kirigami

// Drag and drop reordering for a ListView: a line shows where the dragged row
// would land, and the view scrolls while the row is dragged near its edges.
// Each delegate starts and follows a drag with a DragHandler:
//
//     DragHandler {
//         target: null
//         xAxis.enabled: false
//         onActiveChanged: active ? reorder.start(index) : reorder.finish()
//         onCentroidChanged: if (active) reorder.update(mapToItem(reorder.view, centroid.position.x, centroid.position.y).y)
//     }
Item {
    id: reorder

    required property ListView view
    // Rows above this one cannot be moved or dropped above (e.g. plugins the
    // game always loads first).
    property int firstSlot: 0

    // The row being dragged, the slot (0 to count) it would land in, and the
    // pointer's position in the view.
    property int dragFrom: -1
    property int dropSlot: -1
    property real dragY: 0

    // Emitted on drop with the row's index and its new index.
    signal moveRequested(int from, int to)

    function start(index) {
        dragFrom = index;
    }

    function update(viewY) {
        dragY = viewY;
        const y = viewY + view.contentY;
        const index = view.indexAt(view.width / 2, y);
        let slot;
        if (index < 0) {
            slot = y < view.originY ? 0 : view.count;
        } else {
            const row = view.itemAtIndex(index);
            slot = y < row.y + row.height / 2 ? index : index + 1;
        }
        dropSlot = Math.max(firstSlot, slot);
    }

    function finish() {
        // Dropping just above or below itself changes nothing.
        if (dragFrom >= 0 && dropSlot >= 0 && dropSlot !== dragFrom && dropSlot !== dragFrom + 1) {
            moveRequested(dragFrom, dropSlot > dragFrom ? dropSlot - 1 : dropSlot);
        }
        dragFrom = -1;
        dropSlot = -1;
    }

    // Where the dragged row would land.
    Rectangle {
        parent: reorder.view.contentItem
        z: 2
        visible: reorder.dragFrom >= 0 && reorder.dropSlot >= 0
        width: reorder.view.width
        height: 2
        color: Kirigami.Theme.highlightColor
        y: {
            const above = reorder.view.itemAtIndex(Math.max(0, Math.min(reorder.dropSlot, reorder.view.count - 1)));
            if (!above) {
                return 0;
            }
            return (reorder.dropSlot < reorder.view.count ? above.y : above.y + above.height) - height / 2;
        }
    }

    Timer {
        interval: 16
        repeat: true
        running: reorder.dragFrom >= 0
        onTriggered: {
            const view = reorder.view;
            const edge = Kirigami.Units.gridUnit * 2;
            const step = reorder.dragY < edge ? -(edge - reorder.dragY) / 3
                : reorder.dragY > view.height - edge ? (reorder.dragY - view.height + edge) / 3 : 0;
            const maximum = view.originY + view.contentHeight - view.height;
            if (step !== 0 && maximum > view.originY) {
                view.contentY = Math.max(view.originY, Math.min(view.contentY + step, maximum));
                reorder.update(reorder.dragY);
            }
        }
    }
}
