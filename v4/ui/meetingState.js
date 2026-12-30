// Applying a batch also commits its cursor. A partial stream can therefore
// reconnect from the previous committed batch without duplicating messages.
export function mergeMeeting(room, m) {
  if (!room || room.id !== m.room || (room.events.at(-1)?.seq || 0) > m.seq) return room;
  const cursor = room.events.at(-1)?.seq || 0;
  const result = {
    ...room,
    events: room.events.concat(m.events.filter(e => e.seq > cursor)),
    updated: Math.max(room.updated || 0, m.updated || 0),
  };
  if (!m.more && (m.updated || 0) >= (room.updated || 0)) {
    result.status = m.status;
    result.version = Math.max(m.version, room.version);
  }
  if (m.calls?.length) {
    const calls = new Map(room.calls.map(c => [c.id, c]));
    for (const c of m.calls) {
      const old = calls.get(c.id);
      if (!old || old.state === "sending" || c.state !== "sending") calls.set(c.id,c);
    }
    result.calls = Array.from(calls.values()).sort((a,b) => a.ts - b.ts);
  }
  if (m.cards) {
    result.cards = {...room.cards};
    for (const [key, card] of Object.entries(m.cards)) {
      if (!result.cards[key] || result.cards[key].rev <= card.rev) result.cards[key] = card;
    }
  }
  for (const field of ["files", "connection", "batches"]) {
    if (m[field] !== undefined) result[field] = m[field];
  }
  if (m.native) {
    const byId = new Map(room.native.map(r => [r.id,r]));
    result.native = m.native.map(({progressFrom, progress, ...r}) => {
      const old = byId.get(r.id)?.progress || [];
      return {...r, progress: old.slice(0,progressFrom).concat(progress)};
    });
  }
  if (m.reports?.length) {
    const byVersion = new Map(room.reports.map(r => [r.version,r]));
    for (const r of m.reports) byVersion.set(r.version,r);
    result.reports = Array.from(byVersion.values()).sort((a,b) => b.version - a.version);
  }
  return result;
}
