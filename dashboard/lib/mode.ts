// Demo mode is opt-in per request (?mode=demo). Live is the default and the only mode that touches the sheet.
export const isDemoMode = (mode?: string): boolean => mode === "demo";
