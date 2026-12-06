// Persist across reloads in one tab; isolate auth broadcasts between role-demo tabs.
export function authOptions(storage: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>) {
  const storageKey = 'tt-auth-' + crypto.randomUUID()
  const keyFor = (key: string) => key.replace(storageKey, 'tt-auth-session')
  return {
    persistSession: true, autoRefreshToken: true, detectSessionInUrl: false, storageKey,
    storage: {
      getItem: (key: string) => storage.getItem(keyFor(key)),
      setItem: (key: string, value: string) => storage.setItem(keyFor(key), value),
      removeItem: (key: string) => storage.removeItem(keyFor(key)),
    },
  }
}
