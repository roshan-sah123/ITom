export function isReconciliationLanding(hash: string, explicit = false): boolean {
  return explicit || hash === "#dex-reconciliation";
}

export function visibleSnapshotErrors(errors: string[], endpointFocused: boolean): string[] {
  return endpointFocused
    ? errors.filter((key) => key !== "solarwinds" && key !== "groups")
    : errors;
}

export async function loadSnapshotRoutes(
  routes: Record<string, string>,
  fetchRoute: (route: string) => Promise<unknown>,
  publish: (key: string, value: unknown, error: boolean) => void,
): Promise<void> {
  await Promise.all(Object.entries(routes).map(async ([key, route]) => {
    try {
      publish(key, await fetchRoute(route), false);
    } catch {
      publish(key, undefined, true);
    }
  }));
}
