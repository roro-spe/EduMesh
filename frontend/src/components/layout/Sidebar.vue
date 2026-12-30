<template>
  <div class="sidebar" :class="{ 'sidebar-teacher': teacher }">
    <RouterLink v-if="!mobile" to="/dashboard" class="brand" @click="emit('navigate', $event)">
      <img class="brand-icon" src="@/assets/edu-brand-mark.svg" alt="" />
      <span>EduMesh</span>
    </RouterLink>

    <div class="workspace-badges" aria-label="当前身份">
      <span v-if="tenantName" class="tenant-badge">{{ tenantName }}</span>
      <span class="role-badge">{{ roleLabel }}</span>
    </div>
    <nav aria-label="工作台导航">
      <template v-for="group in groups" :key="group.key">
        <p v-if="group.label" class="nav-heading">{{ group.label }}</p>
        <RouterLink
          v-for="item in group.items"
          :key="item.key"
          :to="item.to"
          class="nav-item"
          :class="{ active: isActive(item) }"
          :aria-current="ariaCurrent(item)"
          @click="emit('navigate', $event)"
        >
          <el-icon aria-hidden="true"><component :is="item.icon" /></el-icon>
          {{ item.label }}
        </RouterLink>
      </template>
    </nav>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import type { NavItem, Workspace } from './navigation'

defineProps<{ mobile?: boolean; teacher: boolean; groups: Workspace['groups'] }>()
const emit = defineEmits<{ navigate: [event: MouseEvent] }>()
const route = useRoute()
const auth = useAuthStore()
const tenantName = computed(() => auth.user?.tenantName)
const roleLabel = computed(() => auth.user?.role === 'teacher' ? '教师' : auth.user?.role === 'admin' ? '管理员' : '学生')

function isActive(item: NavItem) {
  const path = item.to.path
  if (item.active) return route.path === path && item.active(route.query)
  return route.path === path || route.path.startsWith(path + '/')
}

function ariaCurrent(item: NavItem) {
  if (isActive(item)) {
    return route.path === item.to.path ? 'page' : 'location'
  }
  return undefined
}
</script>

<style scoped>
.sidebar { padding: 0 14px 16px; }
.brand { display: flex; align-items: center; gap: 10px; margin: 0 1px 12px; padding: 16px 7px; border-bottom: 1px solid var(--edu-border); color: var(--edu-ink); text-decoration: none; font-size: 17px; font-weight: 750; }
.brand-icon { display: block; width: 37px; height: 37px; object-fit: contain; }
.workspace-badges { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 7px 12px; }
.tenant-badge, .role-badge { max-width: 100%; padding: 3px 8px; border-radius: 6px; background: var(--edu-soft); color: var(--edu-accent); font-size: 12px; overflow-wrap: anywhere; }
.nav-item { display: flex; align-items: center; gap: 10px; min-height: 44px; padding: 0 11px; margin: 3px 0; border-radius: 9px; color: var(--edu-muted); text-decoration: none; font-size: 14px; transition: background-color 150ms ease, color 150ms ease, transform 120ms ease; }
.nav-item:active { transform: scale(.985); }
.nav-item:hover, .nav-item.active { color: var(--edu-accent); background: var(--edu-soft); }
.nav-item.active { font-weight: 700; color: white; background: var(--edu-gradient); }
.sidebar-teacher .nav-item:hover:not(.active) { color: var(--edu-teacher); background: #e4f7f4; }
.sidebar-teacher .nav-item.active { background: var(--edu-teacher); }
.nav-item .el-icon { font-size: 17px; flex: none; }
.nav-heading { margin: 25px 11px 8px; color: var(--edu-muted); font-size: 12px; }
</style>

