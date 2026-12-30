import { createApp } from 'vue'
import { createPinia } from 'pinia'
import {
  ElAlert, ElAside, ElButton, ElCard, ElCol, ElCollapse, ElCollapseItem,
  ElContainer, ElDialog, ElDivider, ElDrawer, ElDropdown, ElDropdownItem,
  ElDropdownMenu, ElEmpty, ElForm, ElFormItem, ElHeader, ElIcon, ElInput,
  ElPageHeader, ElProgress, ElResult, ElRow, ElSkeleton, ElTag, vLoading,
} from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import { provideGlobalConfig } from 'element-plus/es/components/config-provider/src/hooks/use-global-config'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/aside/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/card/style/css'
import 'element-plus/es/components/col/style/css'
import 'element-plus/es/components/collapse/style/css'
import 'element-plus/es/components/collapse-item/style/css'
import 'element-plus/es/components/container/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/divider/style/css'
import 'element-plus/es/components/drawer/style/css'
import 'element-plus/es/components/dropdown/style/css'
import 'element-plus/es/components/empty/style/css'
import 'element-plus/es/components/form/style/css'
import 'element-plus/es/components/form-item/style/css'
import 'element-plus/es/components/header/style/css'
import 'element-plus/es/components/icon/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import 'element-plus/es/components/page-header/style/css'
import 'element-plus/es/components/progress/style/css'
import 'element-plus/es/components/result/style/css'
import 'element-plus/es/components/row/style/css'
import 'element-plus/es/components/skeleton/style/css'
import 'element-plus/es/components/tag/style/css'

import App from './App.vue'
import './styles/v2-theme.css'
import router from './router'

const app = createApp(App)

// 全局错误兜底：防止 Vue 调度器或组件更新过程中的错误以 unhandled rejection 形式
// 崩溃整个应用。具体恢复逻辑由 AppLayout 的 onErrorCaptured 处理。
app.config.errorHandler = (err, _instance, info) => {
  console.error('[EduMesh] Vue error:', info, err)
}

app.use(createPinia())
app.use(router)
provideGlobalConfig({ locale: zhCn }, app, true)
for (const component of [
  ElAlert, ElAside, ElButton, ElCard, ElCol, ElCollapse, ElCollapseItem,
  ElContainer, ElDialog, ElDivider, ElDrawer, ElDropdown, ElDropdownItem,
  ElDropdownMenu, ElEmpty, ElForm, ElFormItem, ElHeader, ElIcon, ElInput,
  ElPageHeader, ElProgress, ElResult, ElRow, ElSkeleton, ElTag,
]) {
  app.component(component.name!, component)
}
app.directive('loading', vLoading)

app.mount('#app')
