import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import FluentUI.Controls
import FluentUI.impl

Rectangle {
    id: banner

    required property string actionText
    property bool actionEnabled: true
    property bool dismissible: false
    signal actionClicked()
    signal dismissed()

    readonly property bool compact: width < 420
    implicitHeight: Math.max(131, bannerContent.implicitHeight + 32)
    color: "#22276e"
    radius: 6
    clip: true

    Image {
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        width: banner.compact ? 100 : 131
        height: banner.compact ? 85.5 : 110
        source: "qrc:/qt/qml/GoodbyeDPI_UI/res/image/cdpiui-banner.png"
        sourceClipRect: Qt.rect(0, 0, 200, 171)
    }

    ColumnLayout {
        id: bannerContent
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: banner.compact ? 104 : 160
        anchors.rightMargin: 16
        spacing: 6

        Label {
            Layout.fillWidth: true
            Layout.rightMargin: banner.dismissible ? 20 : 0
            text: backend.get_element_loc("cdpiui_update_title")
            font: Typography.subtitle
            color: "white"
            wrapMode: Text.WordWrap
        }

        Label {
            Layout.fillWidth: true
            text: backend.get_element_loc("cdpiui_update_title_tip")
            font: Typography.body
            color: "white"
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            HyperlinkButton {
                Layout.alignment: Qt.AlignLeft
                text: backend.get_element_loc("cdpiui_update_whats_new")
                FluentUI.textColor: hovered ? "white" : "#c9e5ff"
                onClicked: {
                    const locale = backend.getValue("GLOBAL", "language") === "RU" ? "ru-RU" : "en-US"
                    Qt.openUrlExternally("https://storik4pro.github.io/" + locale + "/cdpiui/")
                }
            }

            Button {
                Layout.alignment: Qt.AlignRight
                text: banner.actionText
                enabled: banner.actionEnabled
                highlighted: true

                onClicked: banner.actionClicked()
            }
        }

        
    }

    IconButton {
        id: dismissButton
        visible: banner.dismissible
        anchors.top: parent.top
        anchors.right: parent.right
        anchors.margins: 6
        width: 26
        height: 26
        padding: 0
        display: IconButton.IconOnly
        icon.name: FluentIcons.graph_ChromeClose
        icon.width: 12
        icon.height: 12
        FluentUI.textColor: hovered ? "#c9e5ff" : "white"
        background: FocusItem { target: dismissButton }
        text: backend.get_element_loc("cdpiui_update_hide_banner")
        ToolTip.visible: hovered
        ToolTip.delay: 500
        ToolTip.text: text
        onClicked: banner.dismissed()
    }
}
