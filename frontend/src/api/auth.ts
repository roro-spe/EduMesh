import axios from 'axios'
import client from './client'

export interface LoginRequest {
  username: string
  password: string
}

export interface TenantRegistrationRequest {
  org_name: string
  org_slug: string
  admin_username: string
  admin_email: string
  password: string
}

export interface LoginResponse {
  access_token: string
  token_type: string
  expires_in: number
  role: string
  user_id: string
  tenant_id?: string | null
  tenant_name?: string | null
}

export interface CurrentUserResponse {
  tenant_id?: string | null
  tenant_name?: string | null
}

export interface DemoAccount {
  role: string
  username: string
  password: string
}

export interface DemoTenant {
  tenant_id?: string
  tenant_name: string
  accounts: DemoAccount[]
}

interface DemoAccountsResponse {
  tenants?: DemoTenant[]
  organizations?: DemoTenant[]
}

export const authApi = {
  login: (data: LoginRequest) =>
    client.post<LoginResponse>('/auth/login', data),

  registerTenant: (data: TenantRegistrationRequest) =>
    client.post<LoginResponse>('/auth/register-tenant', data),

  me: () =>
    client.get<CurrentUserResponse>('/auth/me'),

  // Demo availability is optional; avoid global error notifications and auth redirects.
  demoAccounts: () => axios.get<DemoAccountsResponse>(
    (import.meta.env.VITE_API_BASE_URL ?? '') + '/api/v1/auth/demo-accounts',
    { timeout: 10_000 },
  ),
}
