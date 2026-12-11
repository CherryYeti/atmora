import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import com.cherryyeti.atmora

// Connects Atmora to the user's Nexus Mods account with a personal API key,
// which is saved in Atmora's configuration. Used by onboarding and the main
// window.
ColumnLayout {
    id: account

    // Whether a key is saved. Checked by refresh(): when loaded, unless
    // checkOnLoad is false (then the user of this item calls it).
    property bool hasSavedKey: false
    property bool checkOnLoad: true
    property string error: ""

    function refresh() {
        error = "";
        hasSavedKey = Nexus.hasApiKey();
    }

    spacing: Kirigami.Units.largeSpacing

    Component.onCompleted: {
        if (checkOnLoad) {
            refresh();
        }
    }

    Connections {
        target: Nexus
        function onConnectFinished(error) {
            account.error = error;
            if (error.length === 0) {
                account.hasSavedKey = true;
                keyField.clear();
            }
        }
    }

    Controls.Label {
        Layout.fillWidth: true
        wrapMode: Text.WordWrap
        text: i18n("Linking with Nexus Mods lets the \"Mod Manager Download\" buttons on the Nexus Mods website send downloads straight to Atmora. This is optional.")
    }

    Kirigami.InlineMessage {
        Layout.fillWidth: true
        visible: account.hasSavedKey
        type: Kirigami.MessageType.Positive
        text: Nexus.account.length > 0 ? i18n("Connected as %1.", Nexus.account) : i18n("A Nexus Mods API key is saved.")
        actions: [
            Kirigami.Action {
                text: i18nc("@action:button", "Disconnect")
                icon.name: "network-disconnect"
                onTriggered: {
                    Nexus.disconnectAccount();
                    account.hasSavedKey = false;
                }
            }
        ]
    }

    Controls.Label {
        Layout.fillWidth: true
        visible: !account.hasSavedKey
        wrapMode: Text.WordWrap
        text: i18n("Copy your personal API key from the Nexus Mods website and paste it here:")
    }

    RowLayout {
        Layout.fillWidth: true
        visible: !account.hasSavedKey
        spacing: Kirigami.Units.smallSpacing

        Kirigami.PasswordField {
            id: keyField
            Layout.fillWidth: true
            placeholderText: i18nc("@info:placeholder", "API key")
            onAccepted: connectButton.clicked()
        }
        Controls.Button {
            id: connectButton
            text: i18nc("@action:button", "Connect")
            icon.name: "network-connect"
            enabled: !Nexus.busy && keyField.text.trim().length > 0
            onClicked: {
                account.error = "";
                Nexus.connectAccount(keyField.text);
            }
        }
    }

    Controls.Button {
        visible: !account.hasSavedKey
        text: i18nc("@action:button", "Get Your API Key")
        icon.name: "internet-services"
        onClicked: Qt.openUrlExternally(Nexus.apiKeyPage)
    }

    Controls.BusyIndicator {
        Layout.alignment: Qt.AlignHCenter
        visible: Nexus.busy
        running: visible
    }

    Kirigami.InlineMessage {
        Layout.fillWidth: true
        type: Kirigami.MessageType.Error
        visible: text.length > 0
        text: account.error
    }
}
