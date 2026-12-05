extension DeviceActionSigner {
    /// The signer of a workspace (its notices scope), or nil: no push keychain in this build or process, push off
    /// for the workspace, or no paired page has asked to register a key. Never makes a key. Whether hz still takes
    /// it is hz's answer to the signed request.
    static func ready(workspace: String) -> DeviceActionSigner? {
        guard let store = PushKeyStore.current, let identity = store.load(workspace: workspace),
              let key = store.actionKey(workspace: workspace) else { return nil }
        return DeviceActionSigner(device: identity.device, signing: key)
    }
}
