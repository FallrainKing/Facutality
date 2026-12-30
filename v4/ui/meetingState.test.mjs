import assert from "node:assert/strict";
import test from "node:test";
import { mergeMeeting } from "./meetingState.js";

const room = {
  id: "a", updated: 1, version: 0, status: "running", cards: {}, calls: [],
  native: [{id:"1", progress:[0,1]}], events: [{seq:1}], reports: [],
};
const next = {
  room: "a", updated: 2, version: 1, status: "complete",
  events: [{seq:1},{seq:2}], seq: 2, reports:[{version:1, body:"ok"}],
  calls: [{id:"1",state:"ok",ts:2}], native:[{id:"1",progressFrom:2,progress:[2,3]}],
};
test("replayed or stale frames cannot duplicate a completed meeting", () => {
  const first = mergeMeeting(room,next);
  assert.equal(first.status,"complete");
  assert.equal(first.events.length,2);
  assert.deepEqual(first.native[0].progress,[0,1,2,3]);
  assert.deepEqual(mergeMeeting(first,next),first);
  assert.equal(mergeMeeting(first,{...next,seq:1}),first);
  assert.equal(mergeMeeting(first,{...next,room:"other"}),first);
});
test("a backlog page cannot terminate a running job", () => {
  assert.equal(mergeMeeting(room,{...next,more:true}).status,"running");
});
