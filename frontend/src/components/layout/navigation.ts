import type { Component } from 'vue'
import type { LocationQuery } from 'vue-router'

export interface NavItem {
  key: string
  to: { path: string; query?: Record<string, string> }
  label: string
  icon: Component
  active?: (query: LocationQuery) => boolean
}

export interface Workspace {
  title: string
  accountLabel: string
  groups: Array<{ key: string; label: string; items: NavItem[] }>
}
