// SPDX-License-Identifier: GPL-3.0-or-later
import UIKit
import SwiftTerm

private final class TerminalKeyScrollView: UIScrollView {
    override func touchesShouldCancel(in view: UIView) -> Bool {
        // A swipe may start on a key. Cancelling sends touchCancel to stop
        // upstream arrow-key autorepeat as soon as the row starts scrolling.
        view is UIButton || super.touchesShouldCancel(in: view)
    }
}

/// Vend one accessory view to UIKit. The original upstream row owns its key
/// layout/actions; the surrounding view reserves the system resize corner and
/// replaces unclear upstream controls with explicit terminal controls.
final class TerminalKeyboardAccessory: UIInputView {
    let accessory: TerminalAccessory
    private let keyScrollView = TerminalKeyScrollView()
    private let dismissKeyboardButton = UIButton(type:.system)
    static let keyboardDismissWidth:CGFloat = 44
    private weak var terminal: TerminalView?
    private let rowHeight: CGFloat
    private var bottomClearance:CGFloat = 0
    private var notificationObservers: [NSObjectProtocol] = []
    private var boundsObserver: NSKeyValueObservation?
    private var layerBoundsObserver: NSKeyValueObservation?
    private var sublayersObserver: NSKeyValueObservation?
    private var bindingScheduled = false
    private weak var mouseButton: UIButton?
    private weak var keyboardButton: UIButton?
    var onMouseReportingChanged: ((Bool) -> Void)?
    static var trailingClearance: CGFloat {
        UIDevice.current.userInterfaceIdiom == .pad ? 48 : 0
    }

    init(accessory: TerminalAccessory, terminal: TerminalView) {
        self.accessory = accessory
        self.terminal = terminal
        rowHeight = max(44, accessory.bounds.height)
        super.init(frame: CGRect(x: 0, y: 0, width: accessory.bounds.width, height: rowHeight), inputViewStyle: .keyboard)
        allowsSelfSizing = true
        accessory.allowsSelfSizing = false
        accessibilityIdentifier = "terminal-accessory"
        keyScrollView.accessibilityIdentifier = "terminal-accessory-scroll"
        keyScrollView.contentInsetAdjustmentBehavior = .never
        keyScrollView.isDirectionalLockEnabled = true
        keyScrollView.showsVerticalScrollIndicator = false
        keyScrollView.delaysContentTouches = true
        keyScrollView.canCancelContentTouches = true
        addSubview(keyScrollView)
        keyScrollView.addSubview(accessory)
        dismissKeyboardButton.setImage(UIImage(systemName:"keyboard.chevron.compact.down"),for:.normal)
        dismissKeyboardButton.accessibilityIdentifier="toggle-system-keyboard"
        dismissKeyboardButton.accessibilityLabel=L10n.text("系统软键盘")
        dismissKeyboardButton.addTarget(self,action:#selector(dismissKeyboard),for:.touchUpInside)
        addSubview(dismissKeyboardButton)

        // SwiftTerm rebuilds its buttons in every bounds setter (`setupUI()`),
        // removing old buttons and adding fresh ones. Observe UIView.bounds,
        // CALayer.bounds, CALayer.sublayers, and keyboard presentation events
        // so custom icons/actions are never lost on initial launch or resize.
        boundsObserver = accessory.observe(\.bounds, options: [.new]) { [weak self] _, _ in
            MainActor.assumeIsolated { self?.scheduleKeyBinding() }
        }
        layerBoundsObserver = accessory.layer.observe(\.bounds, options: [.new]) { [weak self] _, _ in
            MainActor.assumeIsolated { self?.scheduleKeyBinding() }
        }
        sublayersObserver = accessory.layer.observe(\.sublayers, options: [.new]) { [weak self] _, _ in
            MainActor.assumeIsolated { self?.scheduleKeyBinding() }
        }

        // SwiftTerm casts inputAccessoryView to TerminalAccessory. A wrapper
        // instead bridges its original sticky Ctrl to the public modifier API.
        let center = NotificationCenter.default
        notificationObservers.append(
            center.addObserver(forName: .terminalViewControlModifierReset, object: terminal, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.accessory.controlModifier = false }
            }
        )
        for name: Notification.Name in [
            UIResponder.keyboardWillShowNotification,
            UIResponder.keyboardDidShowNotification,
            UIResponder.keyboardDidChangeFrameNotification,
        ] {
            notificationObservers.append(
                center.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated {
                        self?.bindKeys()
                        self?.scheduleKeyBinding()
                    }
                }
            )
        }

        registerForTraitChanges([UITraitUserInterfaceStyle.self]) { (view: TerminalKeyboardAccessory, _: UITraitCollection) in
            view.bindKeys()
            view.scheduleKeyBinding()
        }

        bindKeys()
        scheduleKeyBinding()
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
    deinit {
        for observer in notificationObservers {
            NotificationCenter.default.removeObserver(observer)
        }
    }
    override var intrinsicContentSize: CGSize { CGSize(width: UIView.noIntrinsicMetric, height: rowHeight + bottomClearance) }

    override func safeAreaInsetsDidChange() {
        super.safeAreaInsetsDidChange()
        setNeedsLayout()
        scheduleKeyBinding()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        var insets=safeAreaInsets
        if let window=terminal?.window ?? window {
            let frame=convert(bounds,to:window)
            var rootInsets=window.safeAreaInsets
            if #available(iOS 26.0, *) {
                rootInsets=window.edgeInsets(for:.safeArea(cornerAdaptation:.vertical))
            }
            let safe=window.bounds.inset(by:rootInsets)
            insets.left=max(insets.left,safe.minX-frame.minX)
            insets.right=max(insets.right,frame.maxX-safe.maxX)
            // The accessory lives in a separate keyboard window whose safe
            // area can be zero. Use the terminal's app window for Home/corner
            // clearance, and add it only when the row reaches that edge.
            insets.bottom=max(0,min(rootInsets.bottom,frame.maxY-safe.maxY))
        }
        if #available(iOS 26.0, *) {
            let margins=edgeInsets(for:.margins(cornerAdaptation:.horizontal))
            insets.left=max(insets.left,margins.left)
            insets.right=max(insets.right,margins.right)
        }
        if bottomClearance != insets.bottom {
            bottomClearance=insets.bottom
            invalidateIntrinsicContentSize()
        }
        let right=bounds.width-insets.right-Self.trailingClearance
        dismissKeyboardButton.frame=CGRect(x:max(insets.left,right-Self.keyboardDismissWidth),y:0,width:Self.keyboardDismissWidth,height:rowHeight)
        keyScrollView.frame = CGRect(x: insets.left, y: 0, width: max(0, right - insets.left - Self.keyboardDismissWidth), height: rowHeight)
        // SwiftTerm adds optional function keys when its row grows. Give those
        // keys room too, rather than squeezing the whole strip into a phone.
        var width = max(keyScrollView.bounds.width, 13 * 48 + 4)
        let control = accessory.controlModifier
        for _ in 0..<3 {
            let rect = CGRect(x: 0, y: 0, width: width, height: rowHeight)
            if accessory.frame != rect || !accessory.subviews.contains(where: { $0 is UIButton }) {
                accessory.frame = rect
                accessory.setupUI()
            }
            let required = CGFloat(accessory.subviews.filter { $0 is UIButton }.count) * 48 + 4
            if required <= width { break }
            width = required
        }
        accessory.controlModifier = control
        accessory.layoutIfNeeded()
        bindKeys()
        keyScrollView.contentSize = accessory.bounds.size
        let maximumOffset = max(0, keyScrollView.contentSize.width - keyScrollView.bounds.width)
        keyScrollView.contentOffset = CGPoint(x: min(max(0, keyScrollView.contentOffset.x), maximumOffset), y: 0)
        // UIKit can assign the nested input view's bounds after this parent's
        // layout. SwiftTerm recreates every key in that setter, so rebind the
        // final buttons once the native layout pass has completed.
        scheduleKeyBinding()
    }

    private func scheduleKeyBinding() {
        guard !bindingScheduled else { return }
        bindingScheduled = true
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            self.bindingScheduled = false
            self.bindKeys()
        }
    }

    private func bindKeys() {
        let buttons = accessory.subviews.compactMap { $0 as? UIButton }
        let count = CGFloat(buttons.count)
        let width = max(44, (accessory.bounds.width - 4 - max(0, count - 1) * 4) / max(1, count))
        for (index, button) in buttons.enumerated() {
            button.frame = CGRect(x: 2 + CGFloat(index) * (width + 4), y: 4, width: width, height: rowHeight - 8)
            let actions = button.actions(forTarget: accessory, forControlEvent: .touchDown) ?? []
            if actions.contains("toggleInputKeyboard:") || button.accessibilityIdentifier == "terminal-extended-keyboard-toggle" {
                button.removeTarget(accessory,action:NSSelectorFromString("toggleInputKeyboard:"),for:.touchDown)
                button.removeTarget(self,action:#selector(toggleExtendedKeyboard(_:)),for:.touchDown)
                button.addTarget(self,action:#selector(toggleExtendedKeyboard(_:)),for:.touchDown)
                button.accessibilityIdentifier = "terminal-extended-keyboard-toggle"
                button.accessibilityLabel = L10n.text("扩展键盘")
                button.toolTip = L10n.text("切换扩展功能键面板")
                keyboardButton = button
                refreshKeyboardButton(button)
            }
            if actions.contains("toggleTouch:") || button.accessibilityIdentifier == "terminal-mouse-mode-toggle" {
                // Upstream SwiftTerm renders `hand.draw` with inverted selection
                // for `allowMouseReporting`. Replace it with a clear mouse icon,
                // positive selection state, tooltip, and status feedback.
                button.removeTarget(accessory, action: NSSelectorFromString("toggleTouch:"), for: .touchDown)
                button.removeTarget(self, action: #selector(toggleMouseReporting), for: .touchDown)
                button.addTarget(self, action: #selector(toggleMouseReporting), for: .touchDown)
                button.accessibilityIdentifier = "terminal-mouse-mode-toggle"
                button.accessibilityLabel = L10n.text("终端鼠标模式")
                button.toolTip = L10n.text("终端鼠标模式：开启后将点击与滚动发送给终端应用；关闭后用于滚屏与选字")
                mouseButton = button
                refreshMouseButton(button)
            }
            if actions.contains("ctrl:") {
                // Upstream ctrl: only toggles controlModifier. Forward that
                // same operation to the public fallback modifier as well.
                button.removeTarget(accessory, action: NSSelectorFromString("ctrl:"), for: .touchDown)
                button.removeTarget(self, action: #selector(toggleControl), for: .touchDown)
                button.addTarget(self, action: #selector(toggleControl), for: .touchDown)
                button.accessibilityIdentifier = "terminal-control-modifier"
            }
        }
    }

    func refreshKeyboardState() {
        bindKeys()
        if let keyboardButton { refreshKeyboardButton(keyboardButton) }
        let hidden=(terminal as? TerminalViewport)?.systemKeyboardHidden ?? false
        dismissKeyboardButton.accessibilityValue=L10n.text(hidden ? "已收起":"已展开")
        dismissKeyboardButton.setImage(UIImage(systemName:hidden ? "keyboard":"keyboard.chevron.compact.down"),for:.normal)
    }

    private func resolvedNormalTint(for button: UIButton) -> UIColor {
        (button.titleColor(for: .normal) ?? UIColor.label).resolvedColor(with: traitCollection)
    }

    private func refreshKeyboardButton(_ button: UIButton) {
        let expanded = terminal?.inputView != nil && !((terminal as? TerminalViewport)?.systemKeyboardHidden ?? false)
        button.isSelected = false
        button.accessibilityValue = L10n.text(expanded ? "已展开" : "已收起")
        let tint = resolvedNormalTint(for: button)
        let icon = Self.keyboardArrowIcon(expanded: expanded, tint: tint)
        button.setImage(icon, for: .normal)
        button.setImage(icon, for: .selected)
        button.setImage(icon, for: .highlighted)
    }

    private static func keyboardArrowIcon(expanded: Bool, tint: UIColor) -> UIImage? {
        let size = CGSize(width: 20, height: 18)
        let renderer = UIGraphicsImageRenderer(size: size)
        let keyboardConfig = UIImage.SymbolConfiguration(pointSize: 11.5, weight: .regular)
        let arrowConfig = UIImage.SymbolConfiguration(pointSize: 9.5, weight: .semibold)
        guard let keyboard = UIImage(systemName: "keyboard", withConfiguration: keyboardConfig)?
                .withTintColor(tint, renderingMode: .alwaysOriginal),
              let arrow = UIImage(systemName: expanded ? "chevron.compact.down" : "chevron.compact.up", withConfiguration: arrowConfig)?
                .withTintColor(tint, renderingMode: .alwaysOriginal) else {
            return nil
        }
        return renderer.image { _ in
            let kbSize = keyboard.size
            let arSize = arrow.size
            let kbOrigin = CGPoint(x: (size.width - kbSize.width) / 2, y: 0.5)
            keyboard.draw(in: CGRect(origin: kbOrigin, size: kbSize))
            let arOrigin = CGPoint(x: (size.width - arSize.width) / 2, y: size.height - arSize.height - 0.5)
            arrow.draw(in: CGRect(origin: arOrigin, size: arSize))
        }.withRenderingMode(.alwaysOriginal)
    }

    private func refreshMouseButton(_ button: UIButton) {
        let enabled = terminal?.allowMouseReporting ?? true
        button.isSelected = enabled
        button.accessibilityValue = L10n.text(enabled ? "已开启" : "已关闭")
        let symbolName = enabled ? "computermouse.fill" : "computermouse"
        let tint = enabled ? UIColor.white : resolvedNormalTint(for: button)
        if let image = UIImage(systemName: symbolName, withConfiguration: UIImage.SymbolConfiguration(pointSize: 14.0)) {
            let rendered = image.withTintColor(tint, renderingMode: .alwaysOriginal)
            button.setImage(rendered, for: .normal)
            button.setImage(rendered, for: .selected)
            button.setImage(rendered, for: .highlighted)
        }
    }

    @objc private func toggleMouseReporting() {
        guard let terminal else { return }
        UIDevice.current.playInputClick()
        terminal.allowMouseReporting.toggle()
        if let mouseButton { refreshMouseButton(mouseButton) }
        onMouseReportingChanged?(terminal.allowMouseReporting)
    }

    @objc private func toggleControl() {
        accessory.controlModifier.toggle()
        terminal?.controlModifier = accessory.controlModifier
    }

    @objc private func dismissKeyboard() {
        (terminal as? TerminalViewport)?.toggleSystemKeyboard()
        refreshKeyboardState()
    }

    @objc private func toggleExtendedKeyboard(_ sender:UIButton) {
        if let terminal=terminal as? TerminalViewport,terminal.systemKeyboardHidden {terminal.inputView=nil}
        accessory.perform(NSSelectorFromString("toggleInputKeyboard:"),with:sender)
    }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        if window != nil {
            bindKeys()
            scheduleKeyBinding()
        }
        if window == nil {
            // Preserve upstream autorepeat cancellation when the wrapped row
            // leaves UIKit's keyboard hierarchy during dismissal or teardown.
            for case let button as UIButton in accessory.subviews { button.sendActions(for: .touchCancel) }
        }
    }
}
