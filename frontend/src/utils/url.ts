const LOOPBACK_HOSTS = new Set(['localhost', '::1', '0.0.0.0', '::'])

/** 判断地址是否指向本机回环地址（localhost / 127.0.0.1 / ::1 等）。 */
export function isLoopbackUrl(value?: string | null): boolean {
  const raw = (value ?? '').trim()
  if (!raw) return false
  try {
    const url = new URL(raw)
    const hostname = url.hostname.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '')
    return LOOPBACK_HOSTS.has(hostname) || hostname.endsWith('.localhost') || /^127\./.test(hostname) || /^::ffff:7f[0-9a-f]{2}:/.test(hostname)
  } catch {
    return false
  }
}

/** 只生成管理员明确配置、可供其他设备使用的站点链接。 */
export function publicSiteLink(href: string, env: { VITE_PUBLIC_SITE_URL?: string; VITE_API_BASE_URL?: string } = {
  VITE_PUBLIC_SITE_URL: import.meta.env.VITE_PUBLIC_SITE_URL,
  VITE_API_BASE_URL: import.meta.env.VITE_API_BASE_URL,
}) {
  const configured = (env.VITE_PUBLIC_SITE_URL ?? '').trim()
  const apiBase = (env.VITE_API_BASE_URL ?? '').trim()
  if (!configured || !href.startsWith('/') || href.startsWith('//')) return ''
  try {
    const site = new URL(configured)
    const api = new URL(apiBase || '/', site)
    for (const url of [site, api]) {
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || isLoopbackUrl(url.href)) return ''
    }
    if (site.search || site.hash || (site.protocol === 'https:' && api.protocol === 'http:')) return ''
    const link = new URL(site.pathname.replace(/\/+$/, '') + href, site.origin)
    return link.origin === site.origin ? link.href : ''
  } catch {
    return ''
  }
}
