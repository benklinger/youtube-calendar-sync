// Run: node --test chrome-extension/
const test = require("node:test");
const assert = require("node:assert");
const { YtcalSession } = require("./session.js");

function run(samples) {
  const s = new YtcalSession("c-1", "dQw4w9WgXcQ", samples[0][0]);
  for (const [t, pos] of samples) s.advance(pos, 600, t);
  return s;
}

test("normal playback counts wall time", () => {
  const s = run([[100, 0], [101, 1], [102, 2], [130, 30]]);
  assert.strictEqual(s.watched, 30);
  assert.strictEqual(s.startedAt, 100);
  assert.strictEqual(s.updatedAt, 130);
});

test("a pause does not count", () => {
  const s = run([[100, 0], [110, 10], [200, 10], [210, 20]]);
  assert.strictEqual(s.watched, 20);
});

test("2x speed counts wall time, not video time", () => {
  const s = run([[100, 0], [110, 20], [120, 40]]);
  assert.strictEqual(s.watched, 20);
});

test("a seek forward or back does not count", () => {
  const s = run([[100, 0], [110, 10], [111, 300], [121, 310], [122, 5], [132, 15]]);
  assert.strictEqual(s.watched, 30);
});

test("reset (ad) sets a new baseline", () => {
  const s = new YtcalSession("c-1", "dQw4w9WgXcQ", 100);
  s.advance(0, 600, 100);
  s.advance(10, 600, 110);
  s.reset(115); // ad starts
  s.advance(10, 600, 140); // first sample after the ad: baseline only
  s.advance(20, 600, 150);
  assert.strictEqual(s.watched, 20);
});

test("no report under 1 second", () => {
  const s = run([[100, 0], [100.5, 0.5]]);
  assert.strictEqual(s.report(), null);
  const r = run([[100, 0], [161, 61]]).report();
  assert.deepStrictEqual(r, {
    session: "c-1", video_id: "dQw4w9WgXcQ", started_at: 100, updated_at: 161, watched: 61, duration: 600,
  });
});
