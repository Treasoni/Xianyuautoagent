export type Channel = 'local' | 'official' | 'partner'
export type Review = 'pending' | 'requested' | 'unavailable' | 'documented'
export interface Account {
  id: string
  version: number
  name: string
  channel: Channel
  checks: Record<string, Review>
  scope: string
  edition: string
  reference: string
  renew_soon: boolean
  expires: string
  blocked: boolean
  expired: boolean
  updated_at?: string
}
export interface Capability {
  key: string
  label: string
  reason: string
  enabled: false
}
export interface Product {
  id: string
  version: number
  account_id: string
  delivery: 'text' | 'card' | 'api' | 'parcel' | 'service'
  name: string
  variant: string
  price: number
  floor: number | null
  shipping: number
  stock: number
  faq: string
}
export interface Draft {
  intent: string
  reply: string
  reason: string
  handoff: boolean
  total: number | null
}
export interface SentContext {
  account_id: string
  account_version: number
  product_id: string
  version: number
  qty: number
  total: number | null
  topic: 'price' | 'delivery' | 'product'
}
export interface Rehearsal {
  reply: string
  total: number
  steps: string[]
  blocked: boolean
  reason: string
}
export interface Workspace {
  accounts: Account[]
  products: Product[]
  capabilities: Capability[]
  paused: boolean
}
