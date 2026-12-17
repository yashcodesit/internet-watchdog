export const units = [[86400, "day"], [3600, "hour"], [60, "minute"], [1, "second"]] as const

export function interval(seconds: number) {
  for (const [size, unit] of units) {
    if (seconds % size === 0) {
      const count = seconds / size
      return count === 1 ? "Every " + unit : "Every " + count + " " + unit + "s"
    }
  }
}
