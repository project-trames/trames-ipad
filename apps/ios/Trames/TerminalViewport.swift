// SPDX-License-Identifier: GPL-3.0-or-later
import UIKit
import SwiftTerm

private final class CollapsedTerminalKeyboard:UIInputView {
    override var intrinsicContentSize:CGSize {CGSize(width:UIView.noIntrinsicMetric,height:0)}
}
private final class TerminalKeyboardTap:NSObject,UIGestureRecognizerDelegate {
    weak var terminal:TerminalViewport?
    init(_ terminal:TerminalViewport) {self.terminal=terminal}
    @objc func tap(_ gesture:UITapGestureRecognizer) {
        if gesture.state == .ended {terminal?.showSystemKeyboard()}
    }
    func gestureRecognizerShouldBegin(_ gestureRecognizer:UIGestureRecognizer)->Bool {
        guard let terminal else{return false}
        return terminal.systemKeyboardHidden || !terminal.systemKeyboardPresented || !terminal.isFirstResponder
    }
    func gestureRecognizer(_ gestureRecognizer:UIGestureRecognizer,shouldRecognizeSimultaneouslyWith otherGestureRecognizer:UIGestureRecognizer)->Bool {true}
}

/// Terminal columns fit the viewport; only scrollback needs a scrolling axis.
final class TerminalViewport: TerminalView {
    #if DEBUG
    override func cursorStyleChanged(source:Terminal,newStyle:CursorStyle) {
        // Guest escape sequences can change the initial steady-cursor setting.
        // Keep the existing UI acceptance mode steady throughout the session.
        if ProcessInfo.processInfo.arguments.contains("--ui-acceptance"),newStyle != .steadyBlock {
            source.setCursorStyle(.steadyBlock)
            return
        }
        super.cursorStyleChanged(source:source,newStyle:newStyle)
    }
    #endif
    var onFocusRequested: (() -> Void)?
    var onGridLayout: ((Int,Int) -> Void)?
    // Query the live model even if UIKit is applying an older SwiftUI snapshot.
    var keyboardVisibility: (() -> Bool)?
    private var requestedKeyboardFocus = false
    private var wantsKeyboardFocus = false
    private var acceptsKeyboardFocus = true
    private var focusRevision: UInt64 = 0
    private var changingFocus = false
    private var keyboardTap:TerminalKeyboardTap?
    private(set) var keyboardShortcutBar:TerminalKeyboardAccessory?
    var systemKeyboardPresented=false
    var systemKeyboardHidden:Bool {inputView is CollapsedTerminalKeyboard}
    func showSystemKeyboard() {
        guard keyboardIsVisible else{return}
        if isFirstResponder {_=resignFirstResponder()}
        inputView=nil
        _=becomeFirstResponder()
        reloadInputViews()
    }
    func toggleSystemKeyboard() {
        if inputView != nil || !systemKeyboardPresented {showSystemKeyboard();return}
        else {
            let collapsed=CollapsedTerminalKeyboard(frame:.zero,inputViewStyle:.keyboard)
            collapsed.allowsSelfSizing=true
            inputView=collapsed
        }
        reloadInputViews()
        if !isFirstResponder {_=becomeFirstResponder()}
    }
    func setKeyboardFocus(_ value: Bool, visible: Bool = true, deferred: Bool = false) {
        // Resigning can synchronously redraw the still-visible old layout.
        // That stale request must not undo the transition already in progress.
        guard !changingFocus else { return }
        let wanted = value && visible
        // A status redraw must not reopen a keyboard the user just dismissed.
        // Hidden views still retry resignation if UIKit changed the responder.
        guard requestedKeyboardFocus != wanted || acceptsKeyboardFocus != visible
                || (!wanted && isFirstResponder) else { return }
        requestedKeyboardFocus = wanted
        acceptsKeyboardFocus = visible
        wantsKeyboardFocus = wanted
        focusRevision &+= 1
        if deferred { scheduleKeyboardFocus() }
        else { applyKeyboardFocus() }
    }
    private func scheduleKeyboardFocus() {
        let revision = focusRevision
        // UIViewRepresentable updates must not synchronously start a keyboard
        // transition: its safe-area resize can reenter the same SwiftUI update.
        DispatchQueue.main.async { [weak self] in
            guard let self, self.focusRevision == revision else { return }
            self.applyKeyboardFocus()
        }
    }
    private func applyKeyboardFocus() {
        guard !changingFocus else { return }
        #if DEBUG
        // Geometry fixtures open the keyboard by tapping the viewport, so
        // dragging a tab cannot start a keyboard transition mid-gesture.
        if wantsKeyboardFocus && ProcessInfo.processInfo.arguments.contains("--tap-for-keyboard") { return }
        #endif
        if wantsKeyboardFocus && window != nil && !isFirstResponder { _ = becomeFirstResponder() }
        else if !wantsKeyboardFocus && isFirstResponder { _ = resignFirstResponder() }
    }
    private var keyboardIsVisible: Bool { acceptsKeyboardFocus && (keyboardVisibility?() ?? true) }
    override var canBecomeFirstResponder: Bool { keyboardIsVisible && super.canBecomeFirstResponder }
    override func becomeFirstResponder() -> Bool {
        guard keyboardIsVisible else { return false }
        // UIKit can reenter while updating the keyboard during a resize.
        guard !isFirstResponder, !changingFocus else { return isFirstResponder }
        wantsKeyboardFocus = true
        changingFocus = true
        defer { changingFocus = false }
        let became = super.becomeFirstResponder()
        if became { onFocusRequested?() }
        return became
    }
    override func resignFirstResponder() -> Bool {
        guard isFirstResponder, !changingFocus else { return !isFirstResponder }
        // Invalidate any queued restoration. Keep the model's last request so
        // an unchanged redraw preserves a keyboard dismissed by the user.
        wantsKeyboardFocus = false
        focusRevision &+= 1
        changingFocus = true
        defer { changingFocus = false }
        return super.resignFirstResponder()
    }
    override func reloadInputViews() {
        // SwiftTerm's alternate keyboard starts with UIScreen dimensions. In
        // Stage Manager the keyboard belongs to this app window, not the screen.
        if let keyboard=inputView,!systemKeyboardHidden,let window {
            let size=CGSize(width:window.bounds.width,height:max(140,window.bounds.height/5))
            if keyboard.frame.size != size { keyboard.frame.size=size }
            keyboard.autoresizingMask = .flexibleWidth
            keyboard.accessibilityIdentifier="terminal-extended-keyboard"
        }
        super.reloadInputViews()
        keyboardShortcutBar?.refreshKeyboardState()
    }
    override func didMoveToWindow() {
        super.didMoveToWindow()
        applyAppearance()
        if window != nil { scheduleKeyboardFocus() }
    }

    override init(frame: CGRect, font: UIFont?) {
        super.init(frame: frame, font: font)
        configureScrolling()
    }

    required init?(coder: NSCoder) {
        super.init(coder: coder)
        configureScrolling()
    }

    private var mouseToast: UILabel?
    private var mouseToastWork: DispatchWorkItem?

    private func configureScrolling() {
        registerForTraitChanges([UITraitUserInterfaceStyle.self,UITraitAccessibilityContrast.self]) { (view:TerminalViewport, _:UITraitCollection) in
            view.applyAppearance()
        }
        applyAppearance()
        if let accessory=inputAccessoryView as? TerminalAccessory {
            let wrapper=TerminalKeyboardAccessory(accessory:accessory,terminal:self)
            wrapper.onMouseReportingChanged={ [weak self] enabled in self?.showMouseModeToast(enabled:enabled) }
            keyboardShortcutBar=wrapper
            inputAccessoryView=nil
        }
        let tap=TerminalKeyboardTap(self)
        keyboardTap=tap
        let recognizer=UITapGestureRecognizer(target:tap,action:#selector(TerminalKeyboardTap.tap(_:)))
        recognizer.delegate=tap
        recognizer.cancelsTouchesInView=false
        addGestureRecognizer(recognizer)
        contentInsetAdjustmentBehavior = .never
        alwaysBounceHorizontal = false
        showsHorizontalScrollIndicator = false
        isDirectionalLockEnabled = true
    }

    private func showMouseModeToast(enabled: Bool) {
        mouseToastWork?.cancel()
        let label = mouseToast ?? {
            let v = UILabel()
            v.font = .systemFont(ofSize: 13, weight: .medium)
            v.textColor = .white
            v.backgroundColor = UIColor.black.withAlphaComponent(0.76)
            v.textAlignment = .center
            v.numberOfLines = 1
            v.layer.cornerRadius = 14
            v.layer.masksToBounds = true
            v.isUserInteractionEnabled = false
            v.translatesAutoresizingMaskIntoConstraints = false
            v.accessibilityIdentifier = "terminal-mouse-mode-toast"
            return v
        }()
        mouseToast = label
        let text = L10n.text(enabled ? "鼠标模式：已开启（传给应用）" : "鼠标模式：已关闭（滚屏与选字）")
        label.text = "  \(text)  "
        if let host = superview, label.superview !== host {
            label.removeFromSuperview()
            host.addSubview(label)
            NSLayoutConstraint.activate([
                label.centerXAnchor.constraint(equalTo: host.centerXAnchor),
                label.bottomAnchor.constraint(equalTo: host.bottomAnchor, constant: -14),
                label.heightAnchor.constraint(equalToConstant: 28),
            ])
        }
        label.alpha = 1
        let work = DispatchWorkItem { [weak label] in
            UIView.animate(withDuration: 0.25) { label?.alpha = 0 }
        }
        mouseToastWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.6, execute: work)
    }

    private func applyAppearance() {
        // SwiftTerm stores concrete terminal RGB defaults, so dynamic UIColors
        // alone do not follow UIKit traits. Only refresh defaults on a trait
        // change; preserve text, ANSI palette, scrollback and guest state.
        let foreground=UIColor.label.resolvedColor(with:traitCollection)
        let background=UIColor.systemBackground.resolvedColor(with:traitCollection)
        nativeForegroundColor=foreground
        nativeBackgroundColor=background
        backgroundColor=background
        caretColor=foreground
        caretTextColor=background
        setNeedsDisplay()
    }

    override var contentSize: CGSize {
        get { super.contentSize }
        set { super.contentSize = CGSize(width: max(0, bounds.width), height: newValue.height) }
    }

    override var contentOffset: CGPoint {
        get { super.contentOffset }
        set {
            super.contentOffset = CGPoint(x: 0, y: newValue.y)
            if newValue.x != 0 { setNeedsDisplay(bounds) }
        }
    }

    // UIKit can change the scroll view's bounds directly during a gesture or
    // keyboard adjustment, without calling the public contentOffset setter.
    override var bounds: CGRect {
        get { super.bounds }
        set {
            super.bounds = CGRect(origin: CGPoint(x: 0, y: newValue.origin.y), size: newValue.size)
            if newValue.origin.x != 0 { setNeedsDisplay(bounds) }
        }
    }

    override func setContentOffset(_ contentOffset: CGPoint, animated: Bool) {
        super.setContentOffset(CGPoint(x: 0, y: contentOffset.y), animated: animated)
        if contentOffset.x != 0 { setNeedsDisplay(bounds) }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        let terminal=getTerminal()
        onGridLayout?(terminal.cols,terminal.rows)
        // A fractional resize can leave the column count unchanged. Keep the
        // scrolling width in sync even when SwiftTerm does not resize its grid.
        if contentSize.width != bounds.width {
            contentSize = CGSize(width: bounds.width, height: contentSize.height)
        }
    }
}
