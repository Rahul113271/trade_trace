import test from 'node:test'
import assert from 'node:assert/strict'
import { createClient } from '@supabase/supabase-js'
import { authOptions } from '../src/authStorage.ts'

function memoryStorage() {
  const values = new Map()
  return { getItem: k => values.get(k) ?? null, setItem: (k,v) => values.set(k,v), removeItem: k => values.delete(k) }
}

test('reload persists one tab while other role tabs stay isolated', () => {
  const tab = memoryStorage(), otherTab = memoryStorage()
  const first = authOptions(tab), reload = authOptions(tab), other = authOptions(otherTab)
  first.storage.setItem(first.storageKey, 'operator session')
  other.storage.setItem(other.storageKey, 'auditor session')
  assert.equal(reload.storage.getItem(reload.storageKey), 'operator session')
  assert.notEqual(first.storageKey, reload.storageKey)
  reload.storage.removeItem(reload.storageKey)
  assert.equal(first.storage.getItem(first.storageKey), null)
  assert.equal(other.storage.getItem(other.storageKey), 'auditor session')
})

test('Supabase restores and refreshes an expired persisted session', async () => {
  const storage = memoryStorage(), auth = authOptions(storage)
  const user = { id: '30000000-0000-0000-0000-000000000001', aud: 'authenticated' }
  const jwt = exp => ['e30', Buffer.from(JSON.stringify({ sub:user.id,exp })).toString('base64url'),'sig'].join('.')
  auth.storage.setItem(auth.storageKey, JSON.stringify({ access_token:jwt(1), refresh_token:'old-refresh',
    expires_at:1, expires_in:1, token_type:'bearer', user }))
  let calls = 0
  const client = createClient('https://test.supabase.co','test-publishable', {
    auth, global:{fetch: async (url,options) => {
      assert.ok(String(url).includes('grant_type=refresh_token'))
      assert.equal(JSON.parse(options.body).refresh_token,'old-refresh')
      calls++
      return new Response(JSON.stringify({access_token:jwt(Math.floor(Date.now()/1000)+3600),
        refresh_token:'new-refresh',expires_in:3600,token_type:'bearer',user}),
        {status:200,headers:{'Content-Type':'application/json'}})
    }},
  })
  try {
    const {data,error}=await client.auth.getSession()
    assert.equal(error,null)
    assert.equal(data.session.refresh_token,'new-refresh')
    assert.equal(calls,1)
    const reload=authOptions(storage)
    assert.equal(JSON.parse(reload.storage.getItem(reload.storageKey)).refresh_token,'new-refresh')
  } finally { client.auth.stopAutoRefresh() }
})
