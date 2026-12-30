<template>
  <router-view />
</template>

<style>
.edu-brand { display: inline-flex; align-items: center; gap: 9px; font: 750 22px/1 "Segoe UI", sans-serif; letter-spacing: -.8px; color: #192d57; text-decoration: none; }
.edu-brand svg { width: 37px; height: 37px; }
.workspace-page { max-width: 1152px; margin: 0 auto; }
.page-intro { display: flex; align-items: center; gap: 16px; margin: 0 0 24px; }
.page-intro svg { width: 74px; height: 70px; flex: none; }
.page-intro h1 { margin: 0; font-size: clamp(23px, 3vw, 28px); line-height: 1.35; }
.page-intro p { margin: 6px 0 0; color: var(--edu-muted); line-height: 1.6; font-size: 14px; }
.tool-columns { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr); gap: 22px; align-items: start; }
.paper-panel { min-width: 0; padding: clamp(17px, 2vw, 26px); border: 1px solid var(--edu-border); border-radius: 16px; box-shadow: var(--edu-shadow); background: white; }
.paper-panel h2 { font-size: 18px; margin: 0 0 20px; }
.panel-heading { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.panel-heading h2 { margin: 0; }
.panel-note { margin: 24px 0; line-height: 1.7; font-size: 14px; text-align: center; color: var(--edu-muted); }
.record-list { list-style: none; margin: 10px 0 0; padding: 0; }
.record-list li { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 15px 0; font-size: 14px; }
.record-list li + li { border-top: 1px solid var(--edu-border); }
.record-list a { color: var(--edu-accent); font-weight: 600; text-decoration: none; padding: 8px 0; }
.record-list a:hover { text-decoration: underline; }
.record-title { display: grid; gap: 5px; flex: 1; min-width: 120px; overflow-wrap: anywhere; }
.record-title time { color: var(--edu-muted); font-size: 12px; }
.tool-columns .el-button--primary:not(.is-text) { min-height: 43px; min-width: 120px; }
@media (max-width: 1000px) {
  .tool-columns { grid-template-columns: minmax(0, 1fr); gap: 16px; }
}
@media (max-width: 600px) {
  .page-intro { gap: 10px; margin-bottom: 16px; }
  .page-intro svg { width: 54px; height: 54px; }
  .page-intro p { font-size: 13px; }
  .el-card { --el-card-padding: 15px; }
  .el-message { max-width: 92vw; }
}
</style>
