// SPDX-License-Identifier: GPL-3.0-or-later
import SwiftUI
import UIKit

/// Let UIKit track the keyboard and accessory, including hardware-keyboard
/// changes that can precede this controller's notification registration.
/// SwiftUI keyboard avoidance stays disabled to avoid applying the inset twice.
struct WorkspaceKeyboardContainer:UIViewControllerRepresentable {
    @ObservedObject var workspace:WorkspaceModel
    func makeUIViewController(context:Context)->WorkspaceKeyboardController { WorkspaceKeyboardController(workspace:workspace) }
    func updateUIViewController(_ controller:WorkspaceKeyboardController,context:Context) {controller.updateShortcutBar()}
    func sizeThatFits(_ proposal:ProposedViewSize,uiViewController:WorkspaceKeyboardController,context:Context)->CGSize? {
        guard let width=proposal.width,let height=proposal.height else {return nil}
        return CGSize(width:max(0,width),height:max(0,height))
    }
}
private struct WorkspaceHostedContent:View {
    let workspace:WorkspaceModel
    var body:some View {
        GeometryReader {proxy in
            WorkspaceView(workspace:workspace)
                .frame(width:proxy.size.width,height:proxy.size.height,alignment:.topLeading)
        }
    }
}

final class WorkspaceKeyboardController:UIViewController {
    private let workspace:WorkspaceModel
    private let content:UIHostingController<WorkspaceHostedContent>
    private var keyboardObservers:[NSObjectProtocol]=[]
    private let shortcutHost=UIView()
    private var shortcutHeight:NSLayoutConstraint!
    private var shortcutBottomLimit:NSLayoutConstraint!
    private var shortcutBar:TerminalKeyboardAccessory?
    init(workspace:WorkspaceModel) {
        self.workspace=workspace
        content=UIHostingController(rootView:WorkspaceHostedContent(workspace:workspace))
        super.init(nibName:nil,bundle:nil)
        content.safeAreaRegions = .container
    }
    required init?(coder:NSCoder) { fatalError("init(coder:) has not been implemented") }
    deinit {
        for observer in keyboardObservers {
            NotificationCenter.default.removeObserver(observer)
        }
    }
    override func loadView() {
        view=UIView();view.backgroundColor = .systemBackground
        addChild(content)
        let child=content.view!
        child.translatesAutoresizingMaskIntoConstraints=false
        child.clipsToBounds=true
        view.addSubview(child)
        let keyboard=view.keyboardLayoutGuide
        keyboard.followsUndockedKeyboard=false
        keyboard.usesBottomSafeArea=true
        let foreground:UILayoutGuide
        #if compiler(>=6.2)
        if #available(iOS 26.0, *) {
            foreground=view.layoutGuide(for:.margins(cornerAdaptation:.vertical))
        } else {foreground=view.safeAreaLayoutGuide}
        #else
        foreground=view.safeAreaLayoutGuide
        #endif
        // Corner adaptation is vertical. Layout margins also inset the sides,
        // shrinking the iPad terminal and its PTY by 20 points unnecessarily.
        let horizontal=view.safeAreaLayoutGuide
        shortcutHost.translatesAutoresizingMaskIntoConstraints=false
        shortcutHost.clipsToBounds=true
        shortcutHost.backgroundColor = .clear
        view.addSubview(shortcutHost)
        shortcutHeight=shortcutHost.heightAnchor.constraint(equalToConstant:0)
        shortcutBottomLimit=shortcutHost.bottomAnchor.constraint(lessThanOrEqualTo:view.bottomAnchor)
        let keyboardBottom=shortcutHost.bottomAnchor.constraint(equalTo:keyboard.topAnchor)
        keyboardBottom.priority = .init(999)
        NSLayoutConstraint.activate([
            child.topAnchor.constraint(equalTo:foreground.topAnchor),
            child.leadingAnchor.constraint(equalTo:horizontal.leadingAnchor),
            child.trailingAnchor.constraint(equalTo:horizontal.trailingAnchor),
            child.bottomAnchor.constraint(equalTo:shortcutHost.topAnchor),
            shortcutHost.leadingAnchor.constraint(equalTo:horizontal.leadingAnchor),
            shortcutHost.trailingAnchor.constraint(equalTo:horizontal.trailingAnchor),
            shortcutBottomLimit,
            shortcutHeight,
            keyboardBottom
        ])
        content.didMove(toParent:self)
        installKeyboardObservers()
        updateShortcutBar()
    }
    override func viewWillLayoutSubviews() {
        super.viewWillLayoutSubviews()
        let narrowPhone=traitCollection.userInterfaceIdiom == .phone && view.bounds.width < view.bounds.height
        view.keyboardLayoutGuide.usesBottomSafeArea=narrowPhone
        shortcutBottomLimit.constant=narrowPhone ? -view.safeAreaInsets.bottom : 0
    }
    func updateShortcutBar() {
        guard isViewLoaded else{return}
        var next:TerminalKeyboardAccessory?
        if !workspace.keyboardInputSuspended,let focused=workspace.layout.focused,
           case .terminal=focused,workspace.isVisible(focused) {
            next=workspace.session(for:focused)?.terminal.keyboardShortcutBar
        }
        guard shortcutBar !== next else{return}
        shortcutBar?.removeFromSuperview()
        shortcutBar=next
        shortcutHost.isHidden=next==nil
        shortcutHeight.constant=next?.intrinsicContentSize.height ?? 0
        if let next {
            next.frame=shortcutHost.bounds
            next.autoresizingMask=[.flexibleWidth,.flexibleHeight]
            shortcutHost.addSubview(next)
        }
    }
    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        shortcutBar?.frame=shortcutHost.bounds
    }
    private func installKeyboardObservers() {
        let center=NotificationCenter.default
        keyboardObservers.append(center.addObserver(forName:UIResponder.keyboardWillChangeFrameNotification,object:nil,queue:.main) { [weak self] note in
            MainActor.assumeIsolated { self?.updateKeyboardVisibility(from:note) }
        })
        keyboardObservers.append(center.addObserver(forName:UIResponder.keyboardWillHideNotification,object:nil,queue:.main) { [weak self] _ in
            MainActor.assumeIsolated { self?.setKeyboardPresented(false) }
        })
    }
    private func updateKeyboardVisibility(from notification:Notification) {
        guard let endFrame=(notification.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? NSValue)?.cgRectValue,
              let window=view.window else {
            setKeyboardPresented(false)
            return
        }
        let localFrame=view.convert(endFrame,from:window.screen.coordinateSpace)
        let overlap=view.bounds.intersection(localFrame).height
        setKeyboardPresented(overlap > 80)
    }
    private func setKeyboardPresented(_ presented:Bool) {
        workspace.keyboardVisible=presented
        if let focused=workspace.layout.focused,case .terminal=focused {
            workspace.session(for:focused)?.terminal.systemKeyboardPresented=presented
        }
    }
}
