// Pure preparation state, independent of page markup and storage.
export function setupState(trip, solo = false) {
  const members = trip.members.filter((m) => m.active);
  const ready = members.filter((m) => m.preferences);
  const missing = members.filter((m) => !m.preferences);
  const materials = trip.materials.filter((m) => !m.deleted && !m.superseded);
  const confirmed = materials.filter((m) => m.confirmed && m.place?.trim());
  const wishes = ready.filter((m) => m.preferences.wish?.trim());
  const hasInput =
    confirmed.length > 0 || wishes.length > 0 || !!trip.published?.items.length;
  const run = trip.runs.at(-1);
  const inviteFirst = trip.me === trip.owner && members.length === 1 && !solo;
  const stage =
    run?.status === "running"
      ? "running"
      : inviteFirst
        ? "invite"
        : hasInput
          ? "ready"
          : "place";
  return {
    members,
    ready,
    missing,
    confirmed,
    wishes,
    hasInput,
    run,
    stage,
    pending: materials.filter((m) => !m.confirmed),
    booked: confirmed.filter((m) => m.booked),
  };
}
