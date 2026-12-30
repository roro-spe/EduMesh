<template>
  <p v-if="failed" class="chart-unavailable" role="status">评分图暂时无法显示。</p>
  <div v-else ref="host" class="score-chart" :class="'chart-' + kind" aria-hidden="true"></div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { init, use, type EChartsType, type EChartsCoreOption } from 'echarts/core'
import { PieChart, RadarChart, BarChart } from 'echarts/charts'
import { RadarComponent, GridSimpleComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

// 静态评分图不需要轴指示器。
use([PieChart, RadarChart, BarChart, RadarComponent, GridSimpleComponent, CanvasRenderer])

const props = defineProps<{
  kind: 'ring' | 'radar' | 'bar'
  points: { label: string; value: number }[]
}>()

const host = ref<HTMLElement>()
const failed = ref(false)
let chart: EChartsType | undefined
let observer: ResizeObserver | undefined
let hasRendered = false

function render() {
  if (!chart) return
  const values = props.points.map(point => point.value)
  const labels = props.points.map(point => point.label)
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const common: EChartsCoreOption = {
    animation: !hasRendered && !reduceMotion,
    animationDuration: 500,
    animationDurationUpdate: 0,
    color: ['#345cde'],
  }

  if (props.kind === 'ring') {
    chart.setOption({ ...common, series: [{
      type: 'pie', silent: true, radius: ['70%', '88%'],
      label: { show: false },
      data: [{ value: values[0] }, { value: 100 - values[0], itemStyle: { color: '#e2eafa' } }],
    }] }, true)
  } else if (props.kind === 'radar') {
    chart.setOption({ ...common,
      radar: {
        radius: '57%', splitNumber: 4, axisName: { color: '#526580', fontSize: 11 },
        indicator: labels.map((name, index) => ({ name: `${index + 1}.${Array.from(name).slice(0, 4).join('')}`, max: 100 })),
      },
      series: [{ type: 'radar', silent: true, data: [{ value: values, areaStyle: { opacity: 0.18 } }] }],
    }, true)
  } else {
    chart.setOption({ ...common,
      grid: { left: 12, right: 12, top: 18, bottom: 12, containLabel: true },
      xAxis: { type: 'value', max: 100, splitNumber: 4, axisLabel: { color: '#526580' } },
      yAxis: { type: 'category', inverse: true, data: labels, axisLabel: { width: 66, overflow: 'truncate', color: '#526580' } },
      series: [{ type: 'bar', silent: true, barMaxWidth: 20, data: values,
        itemStyle: { borderRadius: [0, 4, 4, 0] },
      }],
    }, true)
  }
  hasRendered = true
}

function markChartUnavailable(error: unknown) {
  observer?.disconnect()
  chart?.dispose()
  chart = undefined
  failed.value = true
  console.error('[EduMesh] 评分图绘制失败', error)
}

function renderSafely() {
  try { render() } catch (error) { markChartUnavailable(error) }
}

onMounted(() => {
  if (!host.value) return
  try {
    chart = init(host.value)
    render()
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => chart?.resize())
      observer.observe(host.value)
    }
  } catch (error) { markChartUnavailable(error) }
})

watch(() => props.points, renderSafely)
onUnmounted(() => {
  observer?.disconnect()
  chart?.dispose()
})
</script>

<style scoped>
.score-chart { width: 100%; min-width: 0; height: 235px; }
.chart-ring { width: 112px; height: 112px; }
.chart-unavailable { margin: 0; color: var(--edu-muted); font-size: 14px; }
</style>
