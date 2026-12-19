// SPDX-License-Identifier: GPL-3.0-or-later
import SwiftUI
import TramesKit
@main
struct TramesApp: App {
    @StateObject private var workspace = WorkspaceModel()
    @AppStorage(InterfaceStyle.defaultsKey) private var interfaceStyle = "system"
    @AppStorage(AppLanguage.defaultsKey) private var appLanguage = AppLanguage.system.rawValue
    @Environment(\.scenePhase) private var scenePhase
    var body: some Scene {
        WindowGroup {
            GeometryReader { proxy in
                WorkspaceKeyboardContainer(workspace: workspace)
                    .frame(width:proxy.size.width,height:proxy.size.height)
            }
                // UIKit below owns container and keyboard insets together.
                // Applying SwiftUI's container inset here as well can shift
                // the entire workspace above the screen during rotation.
                .ignoresSafeArea()
                .preferredColorScheme((InterfaceStyle(rawValue:interfaceStyle) ?? .system).colorScheme)
                .environment(\.locale, (AppLanguage(rawValue: appLanguage) ?? .system).locale)
                .onChange(of: scenePhase) { _, phase in
                    if phase == .inactive { workspace.inactive() }
                    else if phase == .background { workspace.background() }
                    else if phase == .active { workspace.foreground() }
                }
        }
    }
}
struct WorkspaceView: View {
    @ObservedObject var workspace: WorkspaceModel
    @AppStorage(AppLanguage.defaultsKey) private var appLanguage = AppLanguage.system.rawValue
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass
    #if TRAMES_ENABLE_PIP
    @ObservedObject private var pictureInPicture:WindowPictureInPicture
    init(workspace:WorkspaceModel) {self.workspace=workspace;self.pictureInPicture=workspace.pictureInPicture}
    #else
    init(workspace:WorkspaceModel) {self.workspace=workspace}
    #endif
    @State private var managerSheet = false
    @State private var managerDestination: ManagerDestination?
    @State private var tabSwitcherSheet = false
    @State private var frames: [String:CGRect] = [:]
    @State private var draggedTab: WorkspaceItemID?
    @State private var dragLocation = CGPoint.zero
    private var isCompact: Bool { horizontalSizeClass == .compact }
    private var activeTabs: [WorkspaceItemID] {
        workspace.layout.tabs.filter { workspace.session(for: $0) != nil || workspace.webTab(for: $0) != nil }
    }
    var body: some View {
        VStack(spacing: 0) {
            if isCompact {
                compactHeader
            } else {
                regularHeader
            }
            GeometryReader { proxy in
                ZStack(alignment:.topLeading) {
                    // A terminal/Metal view has exactly one SwiftUI host for its
                    // entire lifetime. Docking changes geometry, never parents.
                    ForEach(workspace.items,id:\.self) { item in
                        WorkspaceWindow(workspace:workspace,item:item,viewport:proxy.size)
                            .zIndex(workspace.layout.placement(item) == .floating
                                ? Double((workspace.layout.floating.firstIndex(of:item) ?? 0)+2)
                                : workspace.layout.selected == item ? 1 : 0)
                    }
                }.frame(width:proxy.size.width,height:proxy.size.height,alignment:.topLeading)
                .overlay {
                    if workspace.layout.selected == nil && workspace.layout.floating.isEmpty {
                        if workspace.profiles.isEmpty {
                            ContentUnavailableView {Label(L10n.text("尚未创建环境"),systemImage:"square.stack.3d.up")} actions: {Button(L10n.text("新建环境")) {openManager(destination: nil)}}
                        } else {ContentUnavailableView(L10n.text("打开一个终端"),systemImage:"terminal",description:Text(L10n.text("从顶部标签栏恢复窗口，或打开环境与设置。")))}
                    }
                }
            .onAppear {
                if scenePhase == .active { workspace.setCompactLayout(isCompact) }
                workspace.updateViewport(proxy.size)
            }
            .onChange(of:proxy.size) { _,size in workspace.updateViewport(size) }
            // Background snapshots can briefly report compact width. Docking
            // changes window placement permanently, so use the active scene.
            .onChange(of:scenePhase) { _,phase in
                if phase == .active { workspace.setCompactLayout(isCompact) }
            }
            .onChange(of:isCompact) { _,compact in
                guard scenePhase == .active else { return }
                workspace.setCompactLayout(compact)
                if !compact { tabSwitcherSheet = false }
            }
            }.workspaceFrame("body")
        }
        .coordinateSpace(name:"workspace")
        .onReceive(NotificationCenter.default.publisher(for:Notification.Name("TramesShowEnvironments"))) { _ in openManager(destination: nil) }
        .onPreferenceChange(WorkspaceFramesKey.self) { frames=$0 }
        .overlay(alignment:.topLeading) {
            if !isCompact, let item=draggedTab, workspace.session(for: item) != nil || workspace.webTab(for: item) != nil {
                WorkspaceTabLabel(workspace: workspace, item: item).padding(10).background(.ultraThinMaterial)
                    .clipShape(RoundedRectangle(cornerRadius:6)).offset(x:dragLocation.x-40,y:dragLocation.y-18).allowsHitTesting(false)
            }
        }
        .overlay(alignment: .top) {
            if let notice = workspace.inboxNotice {
                HStack(spacing: 10) {
                    Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
                    Text(notice.message).font(.callout).lineLimit(2)
                    Button(L10n.text("复制路径")) {
                        UIPasteboard.general.string = notice.guestPath
                        workspace.dismissInboxNotice()
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    Button {
                        workspace.dismissInboxNotice()
                    } label: {
                        Image(systemName: "xmark").font(.caption)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(L10n.text("关闭"))
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
                .shadow(radius: 6, y: 2)
                .padding(.top, 56)
                .padding(.horizontal, 16)
                .transition(.move(edge: .top).combined(with: .opacity))
            }
        }
        #if TRAMES_ENABLE_PIP
        .overlay(alignment:.bottomTrailing) {
            PictureInPictureSource(controller:pictureInPicture)
                .frame(width:pictureInPicture.item != nil ? 160 : 1,height:pictureInPicture.item != nil ? 100 : 1)
                .opacity(pictureInPicture.item != nil ? 1 : 0.01).allowsHitTesting(false).accessibilityHidden(true)
        }
        #endif
        .background(Color(uiColor:.systemBackground))
        .onChange(of:managerSheet) {_,shown in workspace.keyboardInputSuspended=shown || tabSwitcherSheet}
        .onChange(of:tabSwitcherSheet) {_,shown in workspace.keyboardInputSuspended=shown || managerSheet}
        .fullScreenCover(isPresented:$managerSheet) {EnvironmentManagerView(workspace:workspace, initialDestination: managerDestination)}
        .sheet(isPresented: $tabSwitcherSheet) {
            CompactTabSwitcherSheet(
                workspace: workspace,
                onOpenManager: {
                    tabSwitcherSheet = false
                    openManager(destination: nil)
                }
            )
        }
        .alert("Trames", isPresented: Binding(get: { workspace.error != nil }, set: { if !$0 { workspace.error = nil } })) {
            Button(L10n.text("好")) { workspace.error = nil }
        } message: { Text(workspace.error ?? "") }
    }
    private var compactHeader: some View {
        HStack(spacing: 6) {
            Menu {
                ForEach(activeTabs,id:\.self) { item in
                    Button {workspace.select(item)} label:{
                        HStack {
                            WorkspaceTabLabel(workspace:workspace,item:item)
                            if workspace.layout.selected==item {Image(systemName:"checkmark")}
                        }
                    }
                    .accessibilityIdentifier("quick-switch-\(item.token)")
                }
            } label: {
                HStack(spacing: 6) {
                    if let selected = workspace.layout.selected,
                       workspace.session(for: selected) != nil || workspace.webTab(for: selected) != nil {
                        WorkspaceTabLabel(workspace: workspace, item: selected)
                            .font(.subheadline.weight(.medium))
                            .lineLimit(1)
                    } else {
                        Text("TRAMES")
                            .font(.system(.subheadline, design: .monospaced).weight(.semibold))
                            .foregroundStyle(Color.accentColor)
                    }
                    Spacer(minLength: 4)
                    Image(systemName: "chevron.up.chevron.down")
                        .font(.caption2.weight(.semibold))
                        .foregroundStyle(.secondary)
                }
                .padding(.horizontal, 10)
                .frame(minHeight: 36)
                .background(Color(uiColor: .secondarySystemBackground), in: RoundedRectangle(cornerRadius: 8))
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("compact-active-tab")
            .accessibilityLabel(L10n.text("切换标签页"))

            Button {
                tabSwitcherSheet = true
            } label: {
                Text("\(activeTabs.count)")
                    .font(.system(size: 12, weight: .semibold, design: .rounded))
                    .monospacedDigit()
                    .frame(minWidth: 22, minHeight: 22)
                    .padding(.horizontal, 3)
                    .overlay(
                        RoundedRectangle(cornerRadius: 6)
                            .stroke(Color.primary.opacity(0.65), lineWidth: 1.5)
                    )
                    .frame(minWidth: 40, minHeight: 40)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("compact-tab-switcher")
            .accessibilityLabel(L10n.text("全部标签页"))

            Button { openManager(destination: nil) } label: {
                Label(L10n.text("环境与设置"), systemImage: "slider.horizontal.3")
                    .labelStyle(.iconOnly).frame(minWidth: 40, minHeight: 40)
            }.accessibilityIdentifier("open-manager")

            newItemMenu(buttonSize: 40)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 4)
        .workspaceFrame("header")
    }
    private var regularHeader: some View {
        HStack {
            Text("TRAMES").font(.system(.headline, design: .monospaced)).foregroundStyle(Color.accentColor)
            ScrollView(.horizontal,showsIndicators:false) {
                HStack(spacing:4) {
                    ForEach(workspace.layout.tabs,id:\.self) { item in
                        if workspace.session(for: item) != nil || workspace.webTab(for: item) != nil {
                            HStack(spacing:0) {
                                Button { workspace.select(item) } label: {
                                    WorkspaceTabLabel(workspace: workspace, item: item).lineLimit(1)
                                        .padding(.horizontal,8).frame(minHeight:44).contentShape(Rectangle())
                                }.buttonStyle(.plain)
                                    .accessibilityIdentifier("tab-\(item.token)")
                                    .simultaneousGesture(DragGesture(minimumDistance:10,coordinateSpace:.named("workspace"))
                                        .onChanged { value in draggedTab=item;dragLocation=value.location }
                                        .onEnded { value in finishTabDrag(item,at:value.location) })
                                    .contextMenu {
                                        Button(L10n.text("移到浮动窗口"),systemImage:"rectangle.on.rectangle") { workspace.detach(item) }
                                        Button(L10n.text("关闭"),role:.destructive) { workspace.closeItem(item) }
                                    }
                                Button { workspace.closeItem(item) } label: {
                                    Image(systemName:"xmark").font(.system(size:12))
                                        .frame(width:44,height:44).contentShape(Rectangle())
                                }.buttonStyle(.plain).accessibilityLabel(L10n.text("关闭标签页"))
                                    .accessibilityIdentifier("close-tab-\(item.token)")
                            }
                            .background(workspace.layout.selected == item ? Color.accentColor.opacity(0.14) : .clear)
                            .clipShape(RoundedRectangle(cornerRadius:6))
                            .workspaceFrame(item.token)
                        }
                    }
                }
            }.workspaceFrame("tabs")
            #if TRAMES_ENABLE_PIP
            if let active=workspace.layout.focused ?? workspace.layout.selected,pictureInPicture.supported {
                Button {workspace.preview(active)} label: {Image(systemName:pictureInPicture.item == active ? "pip.exit" : "pip.enter").frame(width:44,height:44)}
                    .accessibilityLabel(L10n.text("画中画")).accessibilityIdentifier("window-pip")
            }
            #endif
            Button { openManager(destination: nil) } label: {
                Label(L10n.text("环境与设置"), systemImage: "slider.horizontal.3")
                    .labelStyle(.iconOnly).frame(minWidth: 44, minHeight: 44)
            }.accessibilityIdentifier("open-manager")
            newItemMenu(buttonSize: 44)
        }.padding(.horizontal,12).padding(.vertical,6).workspaceFrame("header")
    }
    private func newItemMenu(buttonSize: CGFloat) -> some View {
        Menu {
            Button {
                if workspace.profiles.isEmpty { openManager(destination: nil) }
                else { workspace.openLocal() }
            } label: {
                Label(L10n.text("新建终端"), systemImage: "terminal")
            }
            .accessibilityIdentifier("new-terminal-action")
            Button {
                workspace.openWebBrowser()
            } label: {
                Label(L10n.text("内置浏览器"), systemImage: "globe")
            }
            .accessibilityIdentifier("new-browser-action")
        } label: {
            Label(L10n.text("新建"), systemImage: "plus")
                .labelStyle(.iconOnly).frame(minWidth: buttonSize, minHeight: buttonSize)
        }.accessibilityIdentifier("session-actions")
    }
    private func openManager(destination: ManagerDestination?) {
        workspace.keyboardInputSuspended = true
        managerDestination = destination
        managerSheet = true
    }
    private func finishTabDrag(_ item: WorkspaceItemID, at point: CGPoint) {
        defer { draggedTab=nil }
        let body=frames["body"] ?? .zero
        if body.contains(point) {
            workspace.detach(item,at:CGPoint(x:max(0,point.x-body.minX-60),y:max(0,point.y-body.minY-20)))
        } else if (frames["header"] ?? .zero).contains(point) {
            let target=workspace.layout.tabs.first { candidate in
                candidate != item && (frames[candidate.token].map { point.x < $0.midX } ?? false)
            }
            workspace.dock(item,before:target)
        }
    }

}
struct SessionView: View {
    @ObservedObject var workspace: WorkspaceModel
    @ObservedObject var session: TerminalSession
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass
    @State private var showingMetricsPopover = false
    private var isCompact: Bool { horizontalSizeClass == .compact }
    var body: some View {
        VStack(spacing: 0) {
            GeometryReader { proxy in
                TerminalPane(session:session,workspace:workspace,onFocus:{ [weak workspace, weak session] in if let session { workspace?.focus(.terminal(session.id)) } })
                    .frame(width:proxy.size.width,height:proxy.size.height)
            }.frame(minHeight:0,maxHeight:.infinity).clipped()
            if !(isCompact && workspace.keyboardVisible) {
                statusBar
            }
        }
    }
    @ViewBuilder
    private var statusBar: some View {
        if isCompact {
            Button {
                showingMetricsPopover = true
            } label: {
                HStack(spacing: 8) {
                    Text(session.state).lineLimit(1).accessibilityIdentifier("session-state")
                    Spacer(minLength: 6)
                    if let cpu = session.cpuPercent {
                        Text("CPU \(cpu)%").monospacedDigit().accessibilityIdentifier("cpu-usage")
                            .accessibilityHint(L10n.text("App CPU 用量，一个核心满载为百分之百"))
                    }
                    if let memory = session.memoryBytes {
                        Text(ByteCountFormatter.string(fromByteCount: Int64(memory), countStyle: .binary))
                            .monospacedDigit().accessibilityIdentifier("memory-usage")
                    }
                }
                .font(.caption).foregroundStyle(.secondary)
                .padding(.horizontal, 12).padding(.vertical, 5)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .fixedSize(horizontal: false, vertical: true)
            .layoutPriority(1)
            .popover(isPresented: $showingMetricsPopover) {
                VStack(alignment: .leading, spacing: 8) {
                    Text(session.state).font(.subheadline.weight(.medium))
                    if let cpu = session.cpuPercent {
                        LabeledContent("CPU", value: "\(cpu)%").monospacedDigit()
                    }
                    if let memory = session.memoryBytes {
                        LabeledContent(L10n.text("内存"), value: ByteCountFormatter.string(fromByteCount: Int64(memory), countStyle: .binary)).monospacedDigit()
                    }
                    if let capacity = session.capacity {
                        LabeledContent(
                            L10n.text("磁盘"),
                            value: "\(ByteCountFormatter.string(fromByteCount: Int64(capacity.used_bytes), countStyle: .binary)) / \(ByteCountFormatter.string(fromByteCount: Int64(capacity.budget_bytes), countStyle: .binary))"
                        ).monospacedDigit()
                    }
                }
                .font(.caption)
                .padding()
                .frame(minWidth: 220)
                .presentationCompactAdaptation(.popover)
            }
        } else {
            HStack(spacing: 10) {
                Text(session.state).lineLimit(1).accessibilityIdentifier("session-state")
                Spacer(minLength: 8)
                if let cpu = session.cpuPercent {
                    Text("CPU \(cpu)%").monospacedDigit().accessibilityIdentifier("cpu-usage")
                        .accessibilityHint(L10n.text("App CPU 用量，一个核心满载为百分之百"))
                }
                if let memory = session.memoryBytes {
                    Text(L10n.text("内存 %@", ByteCountFormatter.string(fromByteCount: Int64(memory), countStyle: .binary)))
                        .monospacedDigit().accessibilityIdentifier("memory-usage")
                }
                if let capacity = session.capacity {
                    Text(L10n.text("磁盘 %@ / %@",
                                   ByteCountFormatter.string(fromByteCount: Int64(capacity.used_bytes), countStyle: .binary),
                                   ByteCountFormatter.string(fromByteCount: Int64(capacity.budget_bytes), countStyle: .binary)))
                        .monospacedDigit().accessibilityIdentifier("disk-usage")
                }
            }.font(.caption).foregroundStyle(.secondary).padding(.horizontal,12)
                .padding(.vertical,6).fixedSize(horizontal:false,vertical:true)
                .layoutPriority(1)
        }
    }
}

private struct CompactTabSwitcherSheet: View {
    @ObservedObject var workspace: WorkspaceModel
    let onOpenManager: () -> Void
    @Environment(\.dismiss) private var dismiss

    private var tabs: [WorkspaceItemID] {
        workspace.layout.tabs.filter { workspace.session(for: $0) != nil || workspace.webTab(for: $0) != nil }
    }

    private let columns = [
        GridItem(.flexible(), spacing: 12),
        GridItem(.flexible(), spacing: 12),
    ]

    var body: some View {
        NavigationStack {
            Group {
                if tabs.isEmpty {
                    ContentUnavailableView {
                        Label(L10n.text("暂无打开的标签页"), systemImage: "square.on.square")
                    } actions: {
                        Button(L10n.text("新建终端")) {
                            if workspace.profiles.isEmpty { onOpenManager() }
                            else { workspace.openLocal(); dismiss() }
                        }
                        .buttonStyle(.borderedProminent)
                        Button(L10n.text("内置浏览器")) {
                            workspace.openWebBrowser()
                            dismiss()
                        }
                        .buttonStyle(.bordered)
                    }
                } else {
                    ScrollView {
                        LazyVGrid(columns: columns, spacing: 12) {
                            ForEach(tabs, id: \.self) { item in
                                tabCard(for: item)
                            }
                        }
                        .padding(16)
                    }
                }
            }
            .background(Color(uiColor: .systemGroupedBackground))
            .navigationTitle(L10n.text("标签页"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Menu {
                        Button {
                            if workspace.profiles.isEmpty { onOpenManager() }
                            else { workspace.openLocal(); dismiss() }
                        } label: {
                            Label(L10n.text("新建终端"), systemImage: "terminal")
                        }
                        Button {
                            workspace.openWebBrowser()
                            dismiss()
                        } label: {
                            Label(L10n.text("内置浏览器"), systemImage: "globe")
                        }
                    } label: {
                        Label(L10n.text("新建"), systemImage: "plus")
                    }
                    .accessibilityIdentifier("compact-switcher-new")
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button(L10n.text("完成")) { dismiss() }
                }
            }
        }
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
    }

    private func tabCard(for item: WorkspaceItemID) -> some View {
        let selected = workspace.layout.selected == item
        return VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 6) {
                WorkspaceTabLabel(workspace: workspace, item: item)
                    .font(.caption.weight(.semibold))
                    .lineLimit(1)
                Spacer(minLength: 4)
                Button {
                    workspace.closeItem(item)
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .frame(width: 28, height: 28)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(L10n.text("关闭标签页"))
                .accessibilityIdentifier("close-tab-\(item.token)")
            }
            .padding(.leading, 10)
            .padding(.trailing, 4)
            .padding(.vertical, 6)
            .background(Color(uiColor: .secondarySystemGroupedBackground))

            Divider()

            tabCardPreview(for: item)
                .frame(maxWidth: .infinity, minHeight: 74, alignment: .topLeading)
                .padding(10)
                .background(Color(uiColor: .tertiarySystemGroupedBackground))
        }
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .overlay(
            RoundedRectangle(cornerRadius: 12)
                .stroke(selected ? Color.accentColor : Color(uiColor: .separator).opacity(0.45), lineWidth: selected ? 2 : 0.5)
        )
        .contentShape(RoundedRectangle(cornerRadius: 12))
        .onTapGesture {
            workspace.select(item)
            dismiss()
        }
        .accessibilityIdentifier("tab-\(item.token)")
    }

    @ViewBuilder
    private func tabCardPreview(for item: WorkspaceItemID) -> some View {
        switch item {
        case .terminal:
            if let session = workspace.session(for: item) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(session.state)
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                    Spacer(minLength: 0)
                    HStack(spacing: 6) {
                        if let cpu = session.cpuPercent {
                            Text("CPU \(cpu)%").monospacedDigit()
                        }
                        if let memory = session.memoryBytes {
                            Text(ByteCountFormatter.string(fromByteCount: Int64(memory), countStyle: .binary)).monospacedDigit()
                        }
                    }
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
                    .lineLimit(1)
                }
            }
        case .wayland(_, let windowID):
            if let session = workspace.session(for: item),
               let window = session.waylandWindows.first(where: { $0.id == windowID }) {
                VStack(alignment: .leading, spacing: 4) {
                    if !window.app_id.isEmpty {
                        Text(window.app_id)
                            .font(.caption2.monospaced())
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }
                    Spacer(minLength: 0)
                    Text("\(window.width) × \(window.height)")
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.tertiary)
                }
            }
        case .web:
            if let tab = workspace.webTab(for: item) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(tab.currentURL?.absoluteString ?? L10n.text("起始页"))
                        .font(.caption2.monospaced())
                        .foregroundStyle(.secondary)
                        .lineLimit(3)
                    Spacer(minLength: 0)
                }
            }
        }
    }
}
