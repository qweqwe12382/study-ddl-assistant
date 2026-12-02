export function formatDateTime(value) {
  if (!value) return '未设置'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

export function compactSourceLabel(value) {
  const firstLine = String(value ?? '').trim().split(/\r?\n/, 1)[0]
  const characters = Array.from(firstLine)
  const limit = 42
  return characters.length > limit ? `${characters.slice(0, limit).join('').trimEnd()}…` : firstLine
}

export function formatDate(value) {
  if (!value) return '未设置'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: 'numeric', day: 'numeric',
  }).format(date)
}

export function toDateInputValue(value = new Date()) {
  if (!(value instanceof Date) || Number.isNaN(value.getTime())) return ''
  const year = value.getFullYear()
  const month = String(value.getMonth() + 1).padStart(2, '0')
  const day = String(value.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function isOverdue(task) {
  return !['completed', 'canceled'].includes(task.status) && task.due_at && new Date(task.due_at).getTime() < Date.now()
}

export function statusLabel(status) {
  return {
    not_started: '未开始',
    in_progress: '进行中',
    completed: '已完成',
    overdue: '已逾期',
    canceled: '已取消',
  }[status] || status
}

export function statusType(status) {
  return {
    not_started: 'info',
    in_progress: 'warning',
    completed: 'success',
    overdue: 'danger',
    canceled: 'info',
  }[status] || 'info'
}

export function examDateParts(value) {
  const date = new Date(value)
  return {
    month: new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: 'short' }).format(date),
    day: new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', day: '2-digit' }).format(date),
    weekday: new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', weekday: 'short' }).format(date),
  }
}
