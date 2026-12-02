// SPDX-License-Identifier: GPL-3.0-or-later
import SwiftUI
import UIKit

/// Let UIKit track the keyboard and accessory, including hardware-keyboard
/// changes that can precede this controller's notification registration.
/// SwiftUI keyboard avoidance stays disabled to avoid applying the inset twice.
struct WorkspaceKeyboardContainer:UIViewControllerRepresentable {
    let workspace:WorkspaceModel
    func makeUIViewController(context:Context)->WorkspaceKeyboardController { WorkspaceKeyboardController(workspace:workspace) }
    func updateUIViewController(_ controller:WorkspaceKeyboardController,context:Context) {}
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
        if #available(iOS 26.0, *) {
            foreground=view.layoutGuide(for:.margins(cornerAdaptation:.vertical))
        } else {foreground=view.safeAreaLayoutGuide}
        let keyboardBottom=child.bottomAnchor.constraint(equalTo:keyboard.topAnchor)
        keyboardBottom.priority = .init(999)
        NSLayoutConstraint.activate([
            child.topAnchor.constraint(equalTo:foreground.topAnchor),
            child.leadingAnchor.constraint(equalTo:foreground.leadingAnchor),
            child.trailingAnchor.constraint(equalTo:foreground.trailingAnchor),
            child.bottomAnchor.constraint(lessThanOrEqualTo:foreground.bottomAnchor),
            keyboardBottom
        ])
        content.didMove(toParent:self)
        installKeyboardObservers()
    }
    private func installKeyboardObservers() {
        let center=NotificationCenter.default
        keyboardObservers.append(center.addObserver(forName:UIResponder.keyboardWillChangeFrameNotification,object:nil,queue:.main) { [weak self] note in
            MainActor.assumeIsolated { self?.updateKeyboardVisibility(from:note) }
        })
        keyboardObservers.append(center.addObserver(forName:UIResponder.keyboardWillHideNotification,object:nil,queue:.main) { [weak self] _ in
            MainActor.assumeIsolated { self?.workspace.keyboardVisible=false }
        })
    }
    private func updateKeyboardVisibility(from notification:Notification) {
        guard let endFrame=(notification.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? NSValue)?.cgRectValue,
              let window=view.window else {
            workspace.keyboardVisible=false
            return
        }
        let localFrame=view.convert(endFrame,from:window.screen.coordinateSpace)
        let overlap=view.bounds.intersection(localFrame).height
        workspace.keyboardVisible = overlap > 80
    }
}
