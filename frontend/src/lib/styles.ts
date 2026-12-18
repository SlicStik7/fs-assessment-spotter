/** Shared text-input classes, red when the field has an error. */
export function inputClass(invalid: boolean): string {
  return `w-full rounded-md border bg-white px-3 py-2 text-sm shadow-sm outline-none focus:ring-2 disabled:bg-slate-100 ${
    invalid ? 'border-red-400 focus:ring-red-200' : 'border-slate-300 focus:border-sky-500 focus:ring-sky-100'
  }`
}
