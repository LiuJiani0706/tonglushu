// Pure selectors for the latest server snapshot. All writes still go through act().
export function approvals(trip) {
  const d = trip.draft;
  if (!d) return [];
  return (trip.interactions || []).filter(
    (q) =>
      q.run_id === d.run_id &&
      q.draft_id === d.id &&
      q.version === trip.version,
  );
}

export function running(trip) {
  return trip.runs.some((run) => run.status === "running");
}

export function mayGenerate(trip) {
  return trip.me === trip.owner && trip.permissions?.can_generate !== false;
}

export function reviewBlock(trip) {
  if (!trip.draft) return "还没有草稿";
  if (running(trip)) return "正在整理，请稍后查看";
  if (trip.draft.stale || trip.draft.base_version !== trip.version)
    return "资料或版本有变化，需重新审核";
  const answers = approvals(trip);
  if (answers.some((q) => q.status === "rejected"))
    return "有成员拒绝，请先修改草稿";
  if (answers.some((q) => !["approved", "waiting"].includes(q.status)))
    return "确认已失效，请重新审核";
  if (answers.some((q) => q.status === "waiting")) return "等待同行人确认";
  return "";
}

export function adjustable(trip) {
  return (trip.published?.items || []).filter((item) =>
    ["计划", "候选"].includes(item.status),
  );
}

export function currentReminder(trip, item) {
  // The server appends replacements and keeps previously fired reminders.
  return (trip.reminders || [])
    .slice()
    .reverse()
    .find(
      (r) =>
        r.version === trip.version &&
        r.item_id === item.id &&
        ["fired", "scheduled"].includes(r.status),
    );
}

export function bookingTime(trip, item) {
  if (!trip.start || !item.time || item.status !== "已预订") return null;
  const day = new Date(trip.start + "T00:00:00Z");
  day.setUTCDate(day.getUTCDate() + item.day - 1);
  const date = day.toISOString().slice(0, 10);
  if (
    !trip.materials.some(
      (s) =>
        s.confirmed &&
        !s.deleted &&
        s.booked &&
        item.source_ids.includes(s.id) &&
        s.place === item.place &&
        s.time === item.time &&
        s.date === date,
    )
  )
    return null;
  return Date.parse(date + "T" + item.time + ":00+08:00");
}

export function beijingTime(value) {
  return new Date(value).toLocaleString("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
}
