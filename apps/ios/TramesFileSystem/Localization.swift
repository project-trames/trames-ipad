// SPDX-License-Identifier: GPL-3.0-or-later
import Foundation

/// Device UI language preference. Never changes guest LANG, LC_* or environment names.
enum AppLanguage: String, CaseIterable, Identifiable {
    static let defaultsKey = "appLanguage"
    case system
    case zhHans = "zh-Hans"
    case en

    var id: String { rawValue }

    var locale: Locale {
        switch self {
        case .system: return .autoupdatingCurrent
        case .zhHans: return Locale(identifier: "zh-Hans")
        case .en: return Locale(identifier: "en")
        }
    }

    var displayName: String {
        switch self {
        case .system: return L10n.text("跟随系统")
        case .zhHans: return "简体中文"
        case .en: return "English"
        }
    }

    static var current: AppLanguage {
        guard let raw = UserDefaults.standard.string(forKey: defaultsKey),
              let language = AppLanguage(rawValue: raw) else {
            return .system
        }
        return language
    }
}

/// Native UI only. Never changes guest LANG, LC_* or environment names.
enum L10n {
    private static let bundleLock = NSLock()
    private static var bundleCache: [String: Bundle] = [:]

    private static func bundle(for language: AppLanguage) -> Bundle {
        guard language != .system else { return .main }
        let code = language.rawValue
        bundleLock.lock()
        defer { bundleLock.unlock() }
        if let cached = bundleCache[code] {
            return cached
        }
        if let path = Bundle.main.path(forResource: code, ofType: "lproj"),
           let bundle = Bundle(path: path) {
            bundleCache[code] = bundle
            return bundle
        }
        return .main
    }

    static func text(_ key: String, _ arguments: CVarArg...) -> String {
        let language = AppLanguage.current
        let targetBundle = bundle(for: language)
        let value = targetBundle.localizedString(forKey: key, value: nil, table: nil)
        return arguments.isEmpty ? value : String(format: value, locale: language.locale, arguments: arguments)
    }
}
