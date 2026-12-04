export function blogDisplayName(id: string | null | undefined, name: string | null | undefined): string {
  const employeeId = (id || '').trim()
  const employeeName = (name || '').trim()
  if (!employeeId) return employeeName || '匿名'
  if (!employeeName || employeeName === employeeId) return employeeId
  return `${employeeId} ${employeeName}`
}
