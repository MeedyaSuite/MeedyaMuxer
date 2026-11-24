import Security
import SwiftUI

struct TVDBCredentials: Codable {
    var key = ""
    var pin = ""

    private static var query: [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            // Keep the service stable across bundle ID upgrades.
            kSecAttrService as String: AppIdentity.legacyBundleID,
            kSecAttrAccount as String: "TheTVDB"
        ]
    }

    static func load() throws -> Self {
        var request = query
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        if status == errSecItemNotFound { return Self() }
        try check(status)
        guard let data = result as? Data else { throw CocoaError(.fileReadCorruptFile) }
        return try JSONDecoder().decode(Self.self, from: data)
    }

    func save() throws {
        let trimmed = Self(key: key.trimmingCharacters(in: .whitespacesAndNewlines),
                           pin: pin.trimmingCharacters(in: .whitespacesAndNewlines))
        if trimmed.key.isEmpty {
            let status = SecItemDelete(Self.query as CFDictionary)
            if status != errSecItemNotFound { try Self.check(status) }
            return
        }
        let attributes: [String: Any] = [kSecValueData as String: try JSONEncoder().encode(trimmed)]
        let status = SecItemUpdate(Self.query as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            try Self.check(SecItemAdd(Self.query.merging(attributes) { _, new in new } as CFDictionary, nil))
        } else {
            try Self.check(status)
        }
    }

    private static func check(_ status: OSStatus) throws {
        if status != errSecSuccess {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(status))
        }
    }
}

@MainActor
private final class CatalogSettingsModel: ObservableObject {
    @Published var credentials = TVDBCredentials()
    @Published private(set) var status = ""
    @Published private(set) var loaded = false

    func load() {
        guard !loaded else { return }
        do {
            credentials = try TVDBCredentials.load()
            loaded = true
            status = ""
        } catch {
            status = "Could not read TheTVDB settings from Keychain."
        }
    }

    func save() {
        do {
            try credentials.save()
            let enabled = !credentials.key.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            if !enabled { credentials = TVDBCredentials() }
            status = enabled ? "TheTVDB settings saved." : "TheTVDB lookup disabled."
        } catch {
            status = "Could not save TheTVDB settings to Keychain."
        }
    }
}

struct CatalogSettings: View {
    @StateObject private var model = CatalogSettingsModel()

    var body: some View {
        Form {
            SecureField("TheTVDB API Key", text: $model.credentials.key)
            SecureField("Subscriber PIN (Optional)", text: $model.credentials.pin)
            Text("Enter your key to enable TheTVDB lookups. Save with an empty key to disable them.")
                .font(.callout)
                .foregroundStyle(.secondary)
            Button("Save TheTVDB Settings", action: model.save).disabled(!model.loaded)
            if !model.status.isEmpty {
                Text(model.status).font(.callout)
            }
        }
        .padding(20)
        .frame(width: 420)
        .onAppear(perform: model.load)
    }
}
